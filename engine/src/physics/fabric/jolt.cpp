#include "jolt.hpp"
#include <Jolt/Jolt.h>
#include <Jolt/Core/Factory.h>
#include <Jolt/Core/TempAllocator.h>
#include <Jolt/RegisterTypes.h>
#include <Jolt/Physics/PhysicsSystem.h>
#include <Jolt/Physics/StateRecorder.h>
#include <Jolt/Physics/Collision/ObjectLayerPairFilterMask.h>
#include <Jolt/Physics/Collision/BroadPhase/ObjectVsBroadPhaseLayerFilterMask.h>
#include <Jolt/Physics/Collision/Shape/CapsuleShape.h>
#include <Jolt/Physics/Collision/Shape/SphereShape.h>
#include <Jolt/Physics/Body/BodyCreationSettings.h>
#include <Jolt/Physics/SoftBody/SoftBodyCreationSettings.h>
#include <Jolt/Physics/SoftBody/SoftBodyMotionProperties.h>
#include <Jolt/Physics/SoftBody/SoftBodyContactListener.h>
#include <Jolt/Physics/SoftBody/SoftBodyManifold.h>
#include <algorithm>
#include <cmath>
#include <cstring>
#include <mutex>
#include <stdexcept>
#include <string>
#include <string_view>

namespace ifscape::fabric {
struct History {
    Frame frame;
    std::vector<JPH::Vec3> speed;
    std::string body;
};

namespace {
using V = JPH::Vec3;
using Q = JPH::Quat;
using Shared = JPH::SoftBodySharedSettings;
using Layers = JPH::ObjectLayerPairFilterMask;

// Jolt writes several small values per vertex, rod and skin target. Retain
// its complete SaveState format, but stream directly to/from the pose
// instead of copying every snapshot through a stringstream on each tick.
struct PoseStream final : JPH::StateRecorder {
    std::string bytes;
    std::string_view remaining;

    void WriteBytes(const void* src, size_t n) override {
        bytes.append(static_cast<const char*>(src), n);
    }
    void ReadBytes(void* dest, size_t n) override {
        if (n > remaining.size())
            throw std::runtime_error("incomplete soft body snapshot");
        std::memcpy(dest, remaining.data(), n);
        remaining.remove_prefix(n);
    }
    bool IsEOF() const override { return remaining.empty(); }
    bool IsFailed() const override { return false; }
};

struct Runtime {
    bool owns = !JPH::Factory::sInstance;
    Runtime() {
        if (owns) {
            JPH::RegisterDefaultAllocator();
            JPH::Factory::sInstance = new JPH::Factory();
            JPH::RegisterTypes();
        }
    }
    ~Runtime() {
        if (owns) {
            JPH::UnregisterTypes();
            delete JPH::Factory::sInstance;
            JPH::Factory::sInstance = nullptr;
        }
    }
};

V vec(glm::vec3 p) { return V(p.x, p.y, p.z); }
glm::vec3 vector(V p) { return {p.GetX(), p.GetY(), p.GetZ()}; }
Q quat(glm::quat q) { return Q(q.x, q.y, q.z, q.w); }
V limited(V value, float maxLength) {
    const auto len = value.Length();
    return len > maxLength ? value * (maxLength / len) : value;
}
V center(const Segment& s) { return vec(.5f * (s.a + s.b)); }
V direction(const Segment& s) { return vec(s.b - s.a).NormalizedOr(V::sAxisY()); }

JPH::RefConst<Shared> cook(const Settings& settings) {
    JPH::Ref<Shared> mesh = new Shared;
    std::vector<Shared::VertexAttributes> attributes;
    std::vector<int> sheetByVertex, bases;
    for (const auto& p : settings.sheets) {
        const int cols = p.columns, base = int(attributes.size());
        const int rows = int(p.rows.size()) + 1;
        sheetByVertex.insert(sheetByVertex.end(), p.rest.size(), int(bases.size()));
        bases.push_back(base);
        for (int i = 0; i < int(p.rest.size()); ++i) {
            const int y = i / cols;
            const auto& m = p.rows[std::max(0, y - 1)];
            const auto v = p.rest[i];
            mesh->mVertices.emplace_back(JPH::Float3(v.x, v.y, v.z), JPH::Float3(0, 0, 0), y ? 1.f / p.mass : 0);
            const float reach = glm::distance(v, p.rest[i % cols]);
            mesh->mInvBindMatrices.emplace_back(base + i, JPH::Mat44::sIdentity());
            auto& skin = mesh->mSkinnedConstraints.emplace_back(base + i, p.reach * reach, p.backstop * reach, p.backRadius);
            skin.mWeights[0] = Shared::SkinWeight(base + i, 1);
            attributes.emplace_back(m.stretch, m.shear, m.bend, Shared::ELRAType::GeodesicDistance, p.tether);
        }
        auto face = [&](unsigned a, unsigned b, unsigned c) {
            if (p.flip)
                std::swap(b, c);
            mesh->AddFace({a, b, c});
        };
        // Alternating bias avoids a preferred fold direction in motion.
        for (int y = 1; y < rows; ++y)
            for (int x = 0; x < (p.closed ? cols : cols - 1); ++x) {
                const int a = base + (y - 1) * cols + x, b = base + (y - 1) * cols + (x + 1) % cols;
                if ((x + y) & 1) {
                    face(a, a + cols, b);
                    face(b, a + cols, b + cols);
                } else {
                    face(a, a + cols, b + cols);
                    face(a, b + cols, b);
                }
            }
    }
    mesh->CreateConstraints(attributes.data(), JPH::uint(attributes.size()), Shared::EBendType::Dihedral);
    // Keep Jolt's diagonals. Only the immediate edges in the warp direction
    // have a rigid length. Weft and shear have independent compliance.
    for (auto& edge : mesh->mEdgeConstraints) {
        const int sheet = sheetByVertex[edge.mVertex[0]];
        const auto& p = settings.sheets[sheet];
        const int a = int(edge.mVertex[0]) - bases[sheet], b = int(edge.mVertex[1]) - bases[sheet];
        const auto& row = p.rows[std::max(0, std::max(a, b) / p.columns - 1)];
        if (std::abs(a - b) == p.columns)
            edge.mCompliance = 0;
        else if (a / p.columns == b / p.columns)
            edge.mCompliance = row.stretch;
        else if (a % p.columns != b % p.columns)
            edge.mCompliance = row.shear;
    }
    for (size_t s = 0; s < settings.sheets.size(); ++s) {
        const auto& p = settings.sheets[s];
        if (p.twist < 0)
            continue;
        for (int x = 0; x < p.columns; ++x)
            for (int y = 1; y <= int(p.rows.size()); ++y) {
                const int i = bases[s] + y * p.columns + x;
                const auto rod = mesh->mRodStretchShearConstraints.size();
                mesh->mRodStretchShearConstraints.emplace_back(i - p.columns, i, 0.f);
                if (y > 1)
                    mesh->mRodBendTwistConstraints.emplace_back(rod - 1, rod, p.twist);
            }
    }
    mesh->CalculateRodProperties();
    for (const auto& seam : settings.seams) {
        auto& e = mesh->mEdgeConstraints.emplace_back(seam.a, seam.b, seam.compliance);
        e.mRestLength = seam.length;
    }
    mesh->CalculateSkinnedConstraintNormals();
    mesh->Optimize();
    return mesh;
}

class Simulation final : public Solver, private JPH::SoftBodyContactListener {
    Settings config;
    // Only scratch is shared. All dynamic history lives on the pose so
    // checkpoints, editor previews and multiple actors may interleave.
    std::mutex lock;
    JPH::BroadPhaseLayerInterfaceMask layers{1};
    JPH::ObjectVsBroadPhaseLayerFilterMask vs{layers};
    Layers filter;
    JPH::PhysicsSystem world;
    JPH::TempAllocatorImplWithMallocFallback temp{256 * 1024};
    std::vector<JPH::BodyID> ids;
    std::vector<float> margins;
    JPH::Body* body;
    JPH::SoftBodyMotionProperties* props;
    std::string initial;
    std::vector<V> impulses, air, rest;
    std::vector<JPH::Mat44> skin;
    std::vector<glm::vec3> points, directors;
    std::vector<Contact> contacts;

    // Only the dynamic branch of Jolt's soft contacts evaluates relative
    // surface velocity. Give the driven bodies infinite effective mass on
    // this pair so sliding feels their motion but never alters the pose.
    JPH::SoftBodyValidateResult OnSoftBodyContactValidate(const JPH::Body&, const JPH::Body&,
                                                         JPH::SoftBodyContactSettings& contact) override {
        contact.mInvMassScale2 = contact.mInvInertiaScale2 = 0;
        return JPH::SoftBodyValidateResult::AcceptContact;
    }

    // Jolt owns the contact search. Preserve the supporting half-spaces
    // while applying skinned contacts and inter-layer constraints.
    void OnSoftBodyContactAdded(const JPH::Body&, const JPH::SoftBodyManifold& manifold) override {
        const auto& vertices = manifold.GetVertices();
        for (size_t i = 0; i < vertices.size(); ++i) {
            const auto& v = vertices[i];
            if (manifold.HasContact(v)) {
                const V n = -manifold.GetContactNormal(v);
                // Jolt supports the coarse sheet on a padded shape, even
                // at rest. Let skin and layer pressure compress the padding
                // down to the body radius plus the cloth thickness.
                const auto id = manifold.GetContactBodyID(v).GetIndex();
                const float thickness = config.radius - margins[id];
                contacts.push_back({i, vector(manifold.GetLocalContactPoint(v) + n * thickness), vector(n)});
            }
        }
    }

    // An iteration in Jolt advances time. Split a fixed integration budget
    // into more frequent collision refreshes as animated capsules speed up.
    int refreshes(const Frame& old, const Frame& now, float seconds, bool reset) {
        int steps = std::max(1, int(std::ceil(seconds * (60.f * config.substeps) - 1.e-4f)));
        int iterations = config.iterations;
        // Hard skinning moves vertices before Jolt recomputes its search
        // bounds. Leave another broad-phase refresh within this same tick
        // when a single reset step would only see the old bind bounds.
        if (reset && steps == 1 && !ids.empty()) {
            const auto& bounds = props->GetLocalBounds();
            if (std::any_of(now.target.begin(), now.target.end(),
                            [&](glm::vec3 x) { return !bounds.Contains(vec(x)); })) {
                steps = iterations % 2 == 0 || iterations == 1 ? 2 : iterations;
                iterations = std::max(1, iterations / steps);
            }
        }
        if (config.maxTravel > 0) {
            float demand = 0;
            for (size_t i = 0; i < ids.size(); ++i) {
                const auto& a = old.capsules[i];
                const auto& b = now.capsules[i];
                const float distance = std::max(glm::distance(a.a, b.a), glm::distance(a.b, b.b));
                demand = std::max(demand, distance / (config.maxTravel * config.capsules[i].radius));
            }
            while (iterations > 1 && float(steps) < demand) {
                const int divisor = iterations % 2 == 0 ? 2 : iterations;
                iterations /= divisor;
                steps *= divisor;
            }
        }
        props->SetNumIterations(iterations);
        return steps;
    }

    std::string save() const {
        PoseStream stream;
        stream.bytes.reserve(initial.size());
        props->SaveState(stream);
        return std::move(stream.bytes);
    }
    void restore(const std::string& data) {
        PoseStream stream;
        stream.remaining = data;
        props->RestoreState(stream);
        if (!stream.IsEOF())
            throw std::runtime_error("mismatched soft body snapshot");
    }

    void drive(History& next, const History* prior, glm::vec3 wind, float dt, int steps) {
        const auto& now = next.frame;
        const auto& old = prior ? prior->frame : now;
        const float inv = 1 / (now.scale * dt);
        const V root = vec(now.origin - old.origin) * inv;
        const V pivot = vec(now.pivot - old.pivot) * inv;
        const auto rotation = quat(now.rotation), last = quat(old.rotation);
        size_t start = 0;
        for (const auto& p : config.sheets) {
            const float alpha = p.halfLife > 0 ? 1 - std::exp2(-dt / p.halfLife) : 1;
            for (int i = p.columns; i < int(p.rest.size()); ++i) {
                const size_t j = start + i;
                const auto spin = (rotation * vec(now.target[j]) - last * vec(old.target[j])) / dt;
                const V velocity = root + config.animation * (pivot + spin);
                auto& speed = next.speed[j];
                const V delta = alpha * (velocity - speed);
                speed += delta;
                const float w = p.rows[i / p.columns - 1].response;
                impulses[j] = (rotation.Conjugated() * limited(delta, config.maxImpulse)) * (w * p.inertia / steps);
                air[j] = rotation.Conjugated() * (vec(wind) * (p.wind / now.scale) - speed);
            }
            start += p.rest.size();
        }
    }

    void forces(float h) {
        size_t start = 0;
        for (const auto& p : config.sheets) {
            auto particles = props->GetVertices().data() + start;
            const float blend = .5f * (1 - std::exp(-p.viscosity * h));
            auto share = [&](int a, int b) {
                const V impulse = (particles[a].mVelocity - particles[b].mVelocity) * blend;
                particles[a].mVelocity -= impulse;
                particles[b].mVelocity += impulse;
            };
            for (int i = p.columns; i < int(p.rest.size()); ++i) {
                if (i >= 2 * p.columns)
                    share(i - p.columns, i);
                if (i % p.columns)
                    share(i - 1, i);
                else if (p.closed)
                    share(i + p.columns - 1, i);
            }
            const float omega = p.frequency * 2 * JPH::JPH_PI;
            // Evaluate the restoring force at the predicted end position.
            // Jolt's internal iterations subdivide integration but do not
            // re-sample this force. Explicit kicks can excite a stiff sheet.
            const float stiffness = h * omega * omega;
            const float implicit = 1.f / (1.f + h * stiffness);
            for (int i = p.columns; i < int(p.rest.size()); ++i) {
                auto& v = particles[i];
                v.mVelocity += world.GetGravity() * (h * p.gravity);
                v.mVelocity -= impulses[start + i];
                const float response = p.rows[i / p.columns - 1].response;
                const int x = i % p.columns;
                const int l = x ? i - 1 : (p.closed ? i + p.columns - 1 : i);
                const int r = x + 1 < p.columns ? i + 1 : (p.closed ? i - p.columns + 1 : i);
                const V n = (particles[r].mPosition - particles[l].mPosition)
                                .Cross(v.mPosition - particles[i - p.columns].mPosition).NormalizedOr(V::sZero());
                const auto flow = air[start + i];
                const float vn = (flow - v.mVelocity).Dot(n);
                const float gain = p.pressure * response * std::abs(vn) * h;
                v.mVelocity += flow * (response * p.drag * h) + n * (vn * gain / (1 + gain));
                const auto goal = rest[start + i] + skin[start + i].GetTranslation();
                v.mVelocity = (v.mVelocity + (goal - v.mPosition) * stiffness) * implicit;
            }
            start += p.rest.size();
        }
    }

    void advance(const Frame& old, const Frame& now, float dt, int steps, bool reset) {
        auto& bi = world.GetBodyInterface();
        const float h = dt / steps;
        for (int step = 1; step <= steps; ++step) {
            const float t = float(step) / steps;
            for (size_t i = 0; i < ids.size(); ++i) {
                const auto& a = old.capsules[i];
                const auto& b = now.capsules[i];
                const auto na = direction(a), nb = direction(b);
                const V delta = center(b) - center(a);
                const V normal = (na + t * (nb - na)).NormalizedOr(nb);
                V axis;
                float angle;
                Q::sFromTo(na, nb).GetAxisAngle(axis, angle);
                bi.SetPositionRotationAndVelocity(ids[i], center(a) + t * delta, Q::sFromTo(V::sAxisY(), normal),
                                                  delta / dt, axis * (angle / dt));
            }
            auto frame = quat(old.rotation).SLERP(quat(now.rotation), t);
            world.SetGravity(frame.Conjugated() * V(0, -9.81f / now.scale, 0));
            for (size_t i = 0; i < skin.size(); ++i)
                skin[i].SetTranslation(vec(glm::mix(old.target[i], now.target[i], t)) - rest[i]);
            props->SkinVertices(JPH::Mat44::sIdentity(), skin.data(), JPH::uint(skin.size()), reset && step == 1, temp);
            forces(h);
            contacts.clear();
            props->CustomUpdate(h, *body, world);
        }
    }

  public:
    explicit Simulation(Settings input) : config(std::move(input)) {
        world.Init(128, 0, 1024, 1024, layers, vs, filter);
        world.SetSoftBodyContactListener(this);
        const auto mesh = cook(config);
        JPH::SoftBodyCreationSettings cs(mesh, V::sZero(), Q::sIdentity(), Layers::sGetObjectLayer(1, 2));
        cs.mNumIterations = config.iterations;
        cs.mLinearDamping = config.damping;
        cs.mVertexRadius = config.radius;
        // All sheets see their own gravity in the implicit target solve.
        // A body-wide contribution here would be integrated separately
        // and would let the first material bias every other material.
        cs.mGravityFactor = 0;
        cs.mUpdatePosition = false;
        cs.mAllowSleeping = false;
        cs.mFriction = config.friction;
        auto& bi = world.GetBodyInterface();
        // A detached body is advanced only by CustomUpdate, independent of the scene clock.
        body = bi.CreateSoftBody(cs);
        props = static_cast<JPH::SoftBodyMotionProperties*>(body->GetMotionProperties());
        const auto n = props->GetVertices().size();
        rest.reserve(n);
        for (const auto& sheet : config.sheets)
            for (const auto position : sheet.rest)
                rest.push_back(vec(position));
        impulses.resize(n);
        air.resize(n);
        skin.resize(n, JPH::Mat44::sIdentity());
        points.resize(n);
        if (!mesh->mRodStretchShearConstraints.empty())
            directors.resize(n, glm::vec3(0));
        contacts.reserve(n);
        for (const auto& c : config.capsules) {
            JPH::RefConst<JPH::Shape> shape;
            if (c.length > 1.e-5f)
                shape = new JPH::CapsuleShape(.5f * c.length, c.radius + c.margin);
            else
                shape = new JPH::SphereShape(c.radius + c.margin);
            JPH::BodyCreationSettings def(shape, V::sZero(), Q::sIdentity(), JPH::EMotionType::Dynamic,
                                          Layers::sGetObjectLayer(2, 1));
            def.mFriction = c.friction;
            ids.push_back(bi.CreateAndAddBody(def, JPH::EActivation::DontActivate));
            const auto slot = size_t(ids.back().GetIndex());
            if (margins.size() <= slot)
                margins.resize(slot + 1);
            margins[slot] = c.margin;
        }
        world.OptimizeBroadPhase();
        initial = save();
    }

    ~Simulation() override {
        auto& bi = world.GetBodyInterface();
        bi.DestroyBody(body->GetID());
        for (auto id : ids) {
            bi.RemoveBody(id);
            bi.DestroyBody(id);
        }
    }

    Snapshot step(const Snapshot& prior, Frame frame, glm::vec3 wind, float seconds,
                  const Projection& project) override {
        const std::lock_guard guard(lock);
        auto next = std::make_shared<History>();
        next->frame = std::move(frame);
        const auto& now = next->frame;
        const auto& old = prior ? prior->frame : now;
        if (prior)
            next->speed = prior->speed;
        else
            next->speed.assign(points.size(), V::sZero());
        restore(prior ? prior->body : initial);
        const int steps = refreshes(old, now, seconds, !prior);
        drive(*next, prior.get(), wind, seconds, steps);
        advance(old, now, seconds, steps, !prior);
        for (size_t i = 0; i < points.size(); ++i) {
            const V v = props->GetVertices()[i].mPosition;
            if (!(v.LengthSq() < 1.e12f))
                throw std::runtime_error("non-finite soft body vertex");
            points[i] = vector(v);
        }
        // CalculateRodProperties can exchange endpoints at an obtuse
        // turn, and Optimize can reorder rods. Rows were cooked from
        // root to tip, so the greater index is always downstream.
        const auto& rods = props->GetSettings()->mRodStretchShearConstraints;
        for (JPH::uint i = 0; i < rods.size(); ++i) {
            const auto a = rods[i].mVertex[0], b = rods[i].mVertex[1];
            const auto direction = vector(props->GetRodRotation(i).RotateAxisZ());
            directors[std::max(a, b)] = a < b ? direction : -direction;
        }
        project(points, directors, contacts, steps);
        // Keep Jolt's positions and rotations consistent. Transfer only
        // the velocity contribution of the residual contacts to the next tick.
        for (size_t i = 0; i < points.size(); ++i) {
            auto& v = props->GetVertices()[i];
            if (v.mInvMass > 0)
                v.mVelocity += limited((vec(points[i]) - v.mPosition) * (config.feedback / seconds), 2.f);
        }
        next->body = save();
        return next;
    }
};
} // namespace

std::unique_ptr<Solver> Solver::create(Settings settings) {
    static Runtime runtime;
    return std::make_unique<Simulation>(std::move(settings));
}
} // namespace ifscape::fabric

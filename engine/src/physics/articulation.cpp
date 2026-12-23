#include "articulation.hpp"
#include "pose_stream.hpp"
#include "skin_constraint.hpp"
#include "primitive.hpp"
#include <Jolt/Core/JobSystemSingleThreaded.h>
#include <Jolt/Core/JobSystemThreadPool.h>
#include <Jolt/Core/TempAllocator.h>
#include <Jolt/Physics/PhysicsSystem.h>
#include <Jolt/Physics/Collision/BroadPhase/ObjectVsBroadPhaseLayerFilterMask.h>
#include <Jolt/Physics/Collision/ContactListener.h>
#include <Jolt/Physics/Collision/Shape/BoxShape.h>
#include <Jolt/Physics/Collision/Shape/CapsuleShape.h>
#include <Jolt/Physics/Collision/Shape/CylinderShape.h>
#include <Jolt/Physics/Collision/Shape/SphereShape.h>
#include <Jolt/Physics/Collision/Shape/SubShapeIDPair.h>
#include <Jolt/Physics/Constraints/SixDOFConstraint.h>
#include <algorithm>
#include <atomic>
#include <cmath>
#include <memory>
#include <mutex>
#include <numbers>
#include <system_error>
#include <thread>
#include <tuple>

namespace ifscape::articulation {
namespace {
using jolt::fromJolt;
using jolt::toJolt;
using V = JPH::Vec3;
using Q = JPH::Quat;
using Filter = JPH::ObjectLayerPairFilterMask;
using Six = JPH::SixDOFConstraintSettings;
using Motion = JPH::EMotionType;
constexpr auto activate = JPH::EActivation::Activate;
constexpr unsigned scenery = 1u << 16;
static_assert(Filter::cNumBits >= 17);

// Bullet retains pow(1-d, h) of the velocity over h seconds. Jolt retains
// 1 - h*c. Recompute c for the actual collision step, including d >= 1.
float damping(float d, float h) {
    return d >= 1 ? 1 / h : -std::expm1(h * std::log1p(-d)) / h;
}

const JPH::Shape* box(Vec3 half) {
    return new JPH::BoxShape(toJolt(half), std::min({.04f, .1f * half.x, .1f * half.y, .1f * half.z}));
}

const JPH::Shape* shape(const Body& body) {
    if (body.shape == 1)
        return box(body.size);
    if (body.shape == 2 && .5f * body.size.y > 0)
        return new JPH::CapsuleShape(.5f * body.size.y, body.size.x);
    return new JPH::SphereShape(body.size.x);
}

JPH::Constraint* connect(JPH::PhysicsSystem& world, const Joint& j, JPH::Body& a, JPH::Body& b) {
    Six s;
    s.mNumVelocityStepsOverride = j.iterations;
    s.mConstraintPriority = j.priority;
    s.mSwingType = JPH::ESwingType::Pyramid;
    auto rot = toJolt(j.bind.rotation);
    s.mAxisX1 = s.mAxisX2 = rot.RotateAxisX();
    s.mAxisY1 = s.mAxisY2 = rot.RotateAxisY();
    s.mPosition1 = s.mPosition2 = toJolt(j.bind.center);
    // A fully locked translation in Jolt uses a point constraint. Move
    // its A anchor to encode any authored nonzero rest displacement.
    Vec3 bias(0);
    for (int i = 0; i < 3; ++i)
        if (j.minTravel[i] == j.maxTravel[i])
            bias[i] = j.minTravel[i];
    s.mPosition1 += rot * toJolt(bias);
    unsigned motors = 0;
    for (int k = 0; k < 6; ++k) {
        auto axis = Six::EAxis(k);
        auto i = k % 3;
        auto lo = k < 3 ? j.minTravel[i] - bias[i] : j.minAngle[i];
        auto hi = k < 3 ? j.maxTravel[i] - bias[i] : j.maxAngle[i];
        // Reversed ranges are free in PMX. Jolt's reversed ranges lock.
        if (lo <= hi)
            s.SetLimitedAxis(axis, lo, hi);
        const auto stiffness = k < 3 ? j.spring[i] : j.torque[i];
        if (stiffness > 0 && lo != hi) {
            s.mMotorSettings[k].mSpringSettings = {JPH::ESpringMode::StiffnessAndDamping, stiffness, 0};
            motors |= 1u << k;
        }
    }
    auto* constraint = static_cast<JPH::SixDOFConstraint*>(s.Create(a, b));
    // In a redundant lattice, opposing impulses can cancel in velocity
    // space and therefore survive every iteration. Reapplying them in
    // the next pose's changed joint frames then injects energy. Give the
    // initial guess a finite memory (~231 solves per half-life), keeping
    // the sustained load on long chains. Do not damp the solved velocity.
    constraint->SetWarmStartFactor(.997f);
    for (int k = 0; k < 6; ++k)
        if (motors & (1u << k))
            constraint->SetMotorState(Six::EAxis(k), JPH::EMotorState::Position);
    world.AddConstraint(constraint);
    return constraint;
}

// Reuse one pool across large rigs. The last rig releases the threads
// before the Jolt runtime shuts down. The caller also executes jobs.
struct Workers {
    std::mutex gate;
    JPH::JobSystemThreadPool jobs;
};

std::shared_ptr<Workers> workersFor([[maybe_unused]] const Settings& config) {
#ifdef __EMSCRIPTEN__
    return {};
#else
    constexpr auto threshold = JPH::LargeIslandSplitter::cLargeIslandTreshold;
    if (config.joints.size() < threshold ||
        std::count_if(config.bodies.begin(), config.bodies.end(), [](const Body& b) { return b.mode != 0; }) < threshold)
        return {};
    const auto cpus = std::thread::hardware_concurrency();
    if (cpus < 2)
        return {};
    static std::mutex mutex;
    static std::weak_ptr<Workers> cache;
    std::scoped_lock guard(mutex);
    if (auto pool = cache.lock())
        return pool;
    auto pool = std::make_shared<Workers>();
    try {
        // Initialize an already-owned pool so that partial thread creation
        // also joins any workers started before a system resource error.
        pool->jobs.Init(JPH::cMaxPhysicsJobs, JPH::cMaxPhysicsBarriers, int(std::min(4u, cpus - 1)));
    } catch (const std::system_error&) {
        return {};
    }
    cache = pool;
    return pool;
#endif
}

class Simulation final : public Solver, private JPH::ContactListener {
    Settings config;
    std::shared_ptr<Workers> workers = workersFor(config);
    std::mutex mutex;
    JPH::BroadPhaseLayerInterfaceMask layers{1};
    JPH::ObjectVsBroadPhaseLayerFilterMask vs{layers};
    Filter filter;
    JPH::PhysicsSystem world;
    // The contact solver reserves against *capacity* on every update.
    JPH::TempAllocatorImplWithMallocFallback temp{
        std::max(1024u * 1024, 8192u * unsigned(config.bodies.size() + SpringTick3D::maxObstacles))};
    JPH::JobSystemSingleThreaded jobs{JPH::cMaxPhysicsJobs};
    std::vector<JPH::Body*> bodies;
    std::vector<float> retention;
    struct Proxy {
        JPH::Body* body{};
        Vec3 size{0};
        bool round{};
    };
    std::array<Proxy, SpringTick3D::maxObstacles> proxies;
    std::string initial;
    uint64_t serial{}, loaded{};
    float lastStep = 0;
    std::vector<JPH::Constraint*> constraints; // owned and checkpointed by world
    std::atomic<size_t> contacts{0}, obstacles{0}, reactionCount{0};

    // User data: 0 = simulated, 1 = scenery, 2+i = animated body i.
    // Collect after the velocity solve. Walking approximated penetration
    // depths cannot recover constraint transmission or sliding friction.
    struct Wrench {
        Vec3 linear{0}, angular{0};
        bool enabled{};
    };
    std::vector<Wrench> feedback;
    // Jolt serializes a body pair, not all contacts of a kinematic.
    // Each discrete primitive pair can report once per collision step.
    struct Reaction {
        uint64_t key;
        uint32_t index, other;
        Vec3 linear, angular;
    };
    std::vector<Reaction> reactions;
    void OnContactSolved(const JPH::Body& a, const JPH::Body& b, const JPH::SolvedContactManifold& m) override {
        const bool first = a.GetUserData() >= 2;
        const auto index = uint32_t((first ? a : b).GetUserData() - 2);
        const auto linear = fromJolt(first ? -m.mLinearImpulse : m.mLinearImpulse);
        const auto angular = fromJolt(first ? m.mAngularImpulse1 : m.mAngularImpulse2);
        if (!workers) {
            feedback[index].linear += linear;
            feedback[index].angular += angular;
            return;
        }
        const auto slot = reactionCount.fetch_add(1, std::memory_order_relaxed);
        if (slot < reactions.size()) {
            const auto key = JPH::SubShapeIDPair(a.GetID(), m.mSubShapeID1, b.GetID(), m.mSubShapeID2).GetHash();
            reactions[slot] = {key, index, (first ? b : a).GetID().GetIndex(), linear, angular};
        }
    }

    JPH::EPhysicsUpdateError update(float h) {
        if (!workers)
            return world.Update(h, 1, &temp, &jobs);
        // One job and barrier budget. If another world is using the pool,
        // solve locally instead of queuing behind it or exhausting the pool.
        std::unique_lock lock(workers->gate, std::try_to_lock);
        JPH::JobSystem* scheduler = &jobs;
        if (lock.owns_lock())
            scheduler = &workers->jobs;
        reactionCount.store(0, std::memory_order_relaxed);
        const auto result = world.Update(h, 1, &temp, scheduler);
        const auto count = reactionCount.load(std::memory_order_relaxed);
        if (count > reactions.size())
            throw std::runtime_error("rigidRig exceeded Jolt reaction capacity");
        // Update has joined the workers. Use Jolt's contact sort key and
        // break ties by body ID so additions never depend on callback order.
        std::sort(reactions.begin(), reactions.begin() + count, [](const Reaction& a, const Reaction& b) {
            return std::tie(a.key, a.index, a.other) < std::tie(b.key, b.index, b.other);
        });
        for (size_t i = 0; i < count; ++i) {
            const auto& r = reactions[i];
            feedback[r.index].linear += r.linear;
            feedback[r.index].angular += r.angular;
        }
        return result;
    }

    void OnContactAdded(const JPH::Body& a, const JPH::Body& b, const JPH::ContactManifold&,
                        JPH::ContactSettings& settings) override {
        contacts.fetch_add(1, std::memory_order_relaxed);
        const auto tag = std::max(a.GetUserData(), b.GetUserData());
        if (tag == 1)
            obstacles.fetch_add(1, std::memory_order_relaxed);
        else if (tag >= 2 && !feedback.empty())
            settings.mReportContactSolved = feedback[tag - 2].enabled;
    }
    void OnContactPersisted(const JPH::Body& a, const JPH::Body& b, const JPH::ContactManifold& m,
                            JPH::ContactSettings& s) override {
        OnContactAdded(a, b, m, s);
    }

    JPH::Body* add(JPH::BodyCreationSettings& settings) {
        auto& api = world.GetBodyInterfaceNoLock();
        auto* body = jolt::createPrimitive(api, settings, "rigidRig");
        if (!body)
            throw std::runtime_error("rigidRig body capacity exceeded");
        api.AddBody(body->GetID(), activate);
        return body;
    }

    void add(const Body& b) {
        const auto layer = Filter::sGetObjectLayer(1u << b.group, b.mask | (b.mode && b.mask ? scenery : 0));
        JPH::BodyCreationSettings def(shape(b), toJolt(b.bind.center), toJolt(b.bind.rotation),
                                      b.mode ? Motion::Dynamic : Motion::Kinematic, layer);
        if (!b.mode)
            def.mUserData = 2 + bodies.size();
        def.mFriction = b.friction;
        def.mRestitution = b.restitution;
        def.mAllowSleeping = false;
        def.mLinearDamping = def.mAngularDamping = 0;
        if (b.mode) {
            def.mOverrideMassProperties = JPH::EOverrideMassProperties::CalculateInertia;
            def.mMassPropertiesOverride.mMass = b.mass;
            if (b.shape == 2) {
                // btCapsuleShape estimates inertia using its bounding box.
                const auto diameter = 2 * b.size.x, length = diameter + b.size.y;
                def.mOverrideMassProperties = JPH::EOverrideMassProperties::MassAndInertiaProvided;
                def.mMassPropertiesOverride.SetMassAndInertiaOfSolidBox(V(diameter, length, diameter),
                                                                        b.mass / (diameter * length * diameter));
            }
        }
        bodies.push_back(add(def));
    }

    std::string save(size_t reserve) const {
        jolt::PoseStream stream;
        stream.bytes.reserve(reserve);
        world.SaveState(stream);
        return std::move(stream.bytes);
    }
    void restore(const std::string& data) {
        jolt::PoseStream stream;
        stream.remaining = data;
        if (!world.RestoreState(stream) || !stream.IsEOF())
            throw std::runtime_error("mismatched rigidRig checkpoint");
    }

    // Jolt records only bodies in the broad phase. Recreate membership
    // before restoring a checkpoint, keeping IDs and joint order stable.
    // A null snapshot means the original all-bodies bind pose.
    void selectBodies(const History* snapshot) {
        auto& api = world.GetBodyInterfaceNoLock();
        for (size_t i = 0; i < bodies.size(); ++i) {
            auto* body = bodies[i];
            const bool enabled = !snapshot || config.bodies[i].filter.active(snapshot->disabledParts);
            if (enabled == body->IsInBroadPhase())
                continue;
            if (enabled)
                api.AddBody(body->GetID(), activate);
            else
                api.RemoveBody(body->GetID());
        }
    }

    void switchParts(const History& now, const History* before, float seconds) {
        selectBodies(&now);
        if (before) {
            auto& api = world.GetBodyInterfaceNoLock();
            for (size_t i = 0; i < bodies.size(); ++i) {
                auto* body = bodies[i];
                if (!body->IsInBroadPhase() || config.bodies[i].filter.active(before->disabledParts))
                    continue;
                // Seed only new pieces at this step's starting pose. Use
                // the animated sweep for initial COM and angular velocity.
                const auto& start = before->targets[i];
                const auto& end = now.targets[i];
                api.SetPositionAndRotation(body->GetID(), toJolt(start.center), toJolt(start.rotation), activate);
                body->MoveKinematic(toJolt(end.center), toJolt(end.rotation), seconds);
                api.InvalidateContactCache(body->GetID());
            }
        }
        for (size_t i = 0; i < constraints.size(); ++i) {
            auto* constraint = constraints[i];
            if (!constraint)
                continue;
            const auto& j = config.joints[i];
            const bool enabled = bodies[j.a]->IsInBroadPhase() && bodies[j.b]->IsInBroadPhase();
            if (constraint->GetEnabled() != enabled) {
                constraint->ResetWarmStart();
                constraint->SetEnabled(enabled);
            }
        }
    }

    void borders(std::span<const SpringObstacle3D> input, Vec3 origin, float metres) {
        auto& api = world.GetBodyInterfaceNoLock();
        for (size_t i = 0; i < proxies.size(); ++i) {
            auto& p = proxies[i];
            auto id = p.body->GetID();
            // Idle shapes can be very large after a scale change. Parking
            // them far away is insufficient to exclude future overlaps.
            api.SetObjectLayer(id, Filter::sGetObjectLayer(scenery, i < input.size() ? 0xffffu : 0u));
            if (i >= input.size()) {
                api.SetPositionAndRotationWhenChanged(id, V(0, -1.e5f, 0), Q::sIdentity(), activate);
                p.body->SetLinearVelocity(V::sZero());
                continue;
            }
            const auto& obstacle = input[i];
            auto half = obstacle.size * (.5f / metres);
            if (p.size != half || p.round != obstacle.round) {
                auto* geometry = obstacle.round
                                     ? static_cast<const JPH::Shape*>(new JPH::CylinderShape(half.y, half.x, 0))
                                     : box(half);
                api.SetShape(id, geometry, false, activate);
                p.size = half;
                p.round = obstacle.round;
            } else {
                // SetShape invalidates the contact cache. Do the same even
                // when dimensions match, since they may belong to a different
                // actor than the one whose checkpoint we just restored.
                api.InvalidateContactCache(id);
            }
            const auto q = Q::sRotation(V::sAxisY(), glm::radians(obstacle.yaw));
            api.SetPositionAndRotationWhenChanged(id, toJolt((obstacle.center - origin) / metres), q, activate);
        }
    }
    JPH::Ref<SkinConstraint> contactRows;
    std::vector<MotionSample> motion;
    void press(Surface& surface, float t, float fraction, float h, SpringReport3D& report) {
        motion.clear();
        motion.reserve(bodies.size());
        for (auto* body : bodies)
            motion.push_back({{fromJolt(body->GetPosition()), fromJolt(body->GetRotation())},
                              fromJolt(body->GetLinearVelocity()),
                              fromJolt(body->GetAngularVelocity())});
        surface.sample(motion, t, fraction, h, report);
        contactRows->prepare(surface, bodies, h);
    }

    void setDamping(float h) {
        if (lastStep == h)
            return;
        retention.resize(bodies.size());
        for (size_t i = 0; i < bodies.size(); ++i) {
            auto* properties = bodies[i]->GetMotionProperties();
            // Bullet damps the incoming velocity *before* integrating
            // gravity. Jolt normally damps after forces. At d=1 that
            // difference alone would completely cancel gravity and wind.
            retention[i] = std::pow(std::max(0.f, 1.f - config.bodies[i].drag), h);
            properties->SetAngularDamping(damping(config.bodies[i].spin, h));
            // Jolt defaults to a quarter pi per step at 60 Hz. Keep the
            // same angular budget per actual solver step for fast chains.
            if (config.bodies[i].mode)
                properties->SetMaxAngularVelocity(.25f * JPH::JPH_PI / h);
        }
        lastStep = h;
    }

  public:
    explicit Simulation(Settings settings) : config(std::move(settings)) {
        const auto capacity = unsigned(config.bodies.size() + proxies.size());
        const auto maxContacts = std::max(512u, capacity * 8);
        world.Init(capacity, 0, std::max(1024u, capacity * 16), maxContacts, layers, vs, filter);
        if (workers)
            reactions.resize(maxContacts);
        auto physics = world.GetPhysicsSettings();
        physics.mNumVelocitySteps = config.iterations;
        physics.mNumPositionSteps = 2;
        physics.mAllowSleeping = false;
        physics.mPenetrationSlop = .005f;
        world.SetPhysicsSettings(physics);
        world.SetContactListener(this);
        world.SetCombineFriction(
            [](const JPH::Body& a, const JPH::SubShapeID&, const JPH::Body& b, const JPH::SubShapeID&) {
                return std::min(10.f, a.GetFriction() * b.GetFriction());
            });
        world.SetCombineRestitution([](const JPH::Body& a, const JPH::SubShapeID&, const JPH::Body& b,
                                       const JPH::SubShapeID&) { return a.GetRestitution() * b.GetRestitution(); });
        world.SetGravity(toJolt(config.gravity));
        for (const auto& body : config.bodies)
            add(body);
        for (const auto& j : config.joints)
            // Some PMX editors emit self-links for isolated ballast bodies.
            // Preserve source indices, never give Jolt a body paired with itself.
            constraints.push_back(j.a != j.b ? connect(world, j, *bodies[j.a], *bodies[j.b]) : nullptr);
        for (auto& p : proxies) {
            JPH::BodyCreationSettings def(new JPH::SphereShape(.01f), V(0, -1.e5f, 0), Q::sIdentity(),
                                          Motion::Kinematic, Filter::sGetObjectLayer(scenery, 0));
            def.mUserData = 1;
            p.body = add(def);
        }
        contactRows = new SkinConstraint;
        world.AddConstraint(contactRows);
        world.OptimizeBroadPhase();
        initial = save(0);
    }

    void step(History& now, const History* before, Vec3 origin, float metres, const SpringTick3D& tick,
              SpringReport3D& report, Surface* surface) override {
        std::scoped_lock guard(mutex);
        // A single actor normally resumes exactly where it stopped. Preserve
        // the full immutable checkpoint for forks, retries and other actors.
        const bool resume = loaded && before && before->checkpoint == loaded;
        loaded = 0;
        now.disabledParts = tick.disabledParts;
        if (!resume) {
            selectBodies(before);
            restore(before ? before->snapshot : initial);
        }
        auto& api = world.GetBodyInterfaceNoLock();
        float seconds = tick.seconds > 1.e-6f ? tick.seconds : 1.f / 60;
        const unsigned steps = std::max(1u, unsigned(std::ceil(seconds * 60 * config.substeps - 1.e-4f)));
        const auto h = seconds / float(steps);
        setDamping(h);
        if (!before || before->disabledParts != now.disabledParts)
            switchParts(now, before, seconds);
        borders(tick.obstacles, before ? before->origin : origin, metres);
        // A translating, nonrotating frame avoids both large coordinates
        // and spurious drag at constant speed. Acceleration and turns remain.
        now.velocity = before ? (origin - before->origin) / seconds : Vec3(0);
        now.origin = origin;
        if (!before) {
            for (size_t i = 0; i < bodies.size(); ++i) {
                const auto& target = now.targets[i];
                api.SetPositionAndRotation(bodies[i]->GetID(), toJolt(target.center), toJolt(target.rotation),
                                           activate);
            }
        }

        auto* boundary = surface ? surface->boundary : nullptr;
        feedback.resize(boundary ? bodies.size() : 0);
        if (boundary)
            for (size_t i = 0; i < bodies.size(); ++i)
                feedback[i].enabled = bodies[i]->IsInBroadPhase() && boundary->tracks(i);
        const unsigned count = before ? steps : config.warmup;
        // Spread the full frame acceleration over the substeps. In particular,
        // take-off and landing must deliver their impulse on the vertical axis.
        const auto dv = before ? toJolt((before->velocity - now.velocity) / (metres * steps)) : V::sZero();
        const auto gust = toJolt(tick.wind / metres);
        for (unsigned n = 0; n < count; ++n) {
            const float t = float(n + 1) / float(count);
            // Scenery is stationary in the world, moving in this frame.
            // Carry its surface velocity through contact and friction.
            for (size_t i = 0; i < tick.obstacles.size(); ++i)
                proxies[i].body->SetLinearVelocityClamped(toJolt(-now.velocity / metres));
            for (size_t i = 0; i < bodies.size(); ++i) {
                auto* body = bodies[i];
                const auto& b = config.bodies[i];
                if (b.mode && body->IsInBroadPhase()) {
                    body->SetLinearVelocityClamped(body->GetLinearVelocity() * retention[i] + dv);
                    // Ambient gust is an external force. In still air a moving
                    // costume retains exactly its authored damping.
                    if (b.wind > 0)
                        body->AddForce(gust * (b.mass * b.wind));
                }
            }
            if (surface)
                press(*surface, float(n) / float(count), 1.f / float(count), h, report);
            const auto animated = [&](size_t i) {
                const auto& f = now.targets[i];
                const auto& old = before ? before->targets[i] : f;
                return Frame{glm::mix(old.center, f.center, t), glm::slerp(old.rotation, f.rotation, t)};
            };
            for (size_t i = 0; i < bodies.size(); ++i) {
                if (config.bodies[i].mode || !bodies[i]->IsInBroadPhase())
                    continue;
                auto target = animated(i);
                if (boundary) {
                    target = boundary->transfer(i, target);
                    feedback[i].linear = feedback[i].angular = Vec3(0);
                }
                bodies[i]->MoveKinematic(toJolt(target.center), toJolt(target.rotation), h);
            }
            contacts.store(0, std::memory_order_relaxed);
            obstacles.store(0, std::memory_order_relaxed);
            const auto result = update(h);
            if (surface)
                contactRows->finish(report);
            if (result != JPH::EPhysicsUpdateError::None)
                throw std::runtime_error("rigidRig exceeded Jolt collision capacity");
            // Use the pre-step COM for the torque reference.
            for (size_t i = 0; i < feedback.size(); ++i) {
                const auto& hit = feedback[i];
                if (!hit.enabled)
                    continue;
                // Native kinematics advanced to the unloaded prediction.
                // The next step starts at the actual solved endpoint.
                const auto solved = boundary->transfer(i, animated(i));
                api.SetPositionAndRotationWhenChanged(bodies[i]->GetID(), toJolt(solved.center),
                                                     toJolt(solved.rotation), activate);
                if (hit.linear != Vec3(0) || hit.angular != Vec3(0)) {
                    boundary->solved(i, motion[i].pose.center, hit.linear, hit.angular);
                    ++report.rigidReactions;
                }
            }
        }
        report.contacts = count ? contacts.load(std::memory_order_relaxed) : 0;
        report.obstacles = count ? obstacles.load(std::memory_order_relaxed) : 0;
        report.rigidBodies = std::count_if(bodies.begin(), bodies.end(), [](auto* b) { return b->IsInBroadPhase(); });
        report.constraints = std::count_if(constraints.begin(), constraints.end(),
                                           [](auto* c) { return c && c->GetEnabled(); });
        report.rigidSubsteps = count;
        now.solved.reserve(bodies.size());
        for (auto* body : bodies) {
            if (!body->IsInBroadPhase()) {
                now.solved.push_back(now.targets[now.solved.size()]);
                continue;
            }
            auto p = fromJolt(body->GetPosition());
            auto q = fromJolt(body->GetRotation());
            if (!(glm::dot(p, p) < 1.e12f && std::abs(glm::dot(q, q) - 1) < .001f))
                throw std::runtime_error("rigidRig invalid Jolt transform");
            now.solved.push_back({p, q});
        }
        now.snapshot = save(before ? before->snapshot.size() : initial.size());
        now.checkpoint = loaded = ++serial;
    }
};
} // namespace

std::unique_ptr<Solver> create(Settings settings) {
    jolt::initialize();
    return std::make_unique<Simulation>(std::move(settings));
}
} // namespace ifscape::articulation

#include "skin_constraint.hpp"
#include <Jolt/Physics/PhysicsSystem.h>
#include <algorithm>
#include <numbers>
#include <cmath>

namespace ifscape::articulation {
using jolt::fromJolt;
using jolt::toJolt;

SkinConstraint::SkinConstraint() : JPH::Constraint(Settings{}) {
}

JPH::Ref<JPH::ConstraintSettings> SkinConstraint::GetConstraintSettings() const {
    auto* settings = new Settings;
    ToConstraintSettings(*settings);
    return settings;
}

void SkinConstraint::BuildIslands(JPH::uint32 index, JPH::IslandBuilder& islands, JPH::BodyManager&) {
    // Sleeping is disabled in the character solver. The angular drives
    // are shared across contacts, so the entire patch belongs to one island.
    const auto first = owner->GetIndexInActiveBodiesInternal();
    for (const auto& term : terms) {
        JPH_ASSERT(term.body->IsDynamic() && term.body->IsActive());
        const auto next = term.body->GetIndexInActiveBodiesInternal();
        if (next != first)
            islands.LinkBodies(first, next);
    }
    islands.LinkConstraint(index, first);
}

JPH::uint SkinConstraint::BuildIslandSplits(JPH::LargeIslandSplitter& splitter) const {
    JPH::uint split = terms.empty() ? splitter.AssignToNonParallelSplit(owner) : 0;
    for (const auto& term : terms)
        split = splitter.AssignToNonParallelSplit(term.body);
    return split;
}

float SkinConstraint::inverse(const Row& row, V axis) const {
    float value = row.tracked != untracked ? boundary->inverseMass(row.tracked, fromJolt(axis)) : 0;
    for (const auto& t : span(row)) {
        const auto spin = t.torque ? t.torque->Multiply3x3(axis) : t.lever.Cross(axis);
        const auto* p = t.body->GetMotionProperties();
        const auto angular = p->MultiplyWorldSpaceInverseInertiaByVector(t.body->GetRotation(), spin);
        if (t.torque)
            value += t.weight * t.weight * p->GetInverseMass() + spin.Dot(angular);
        else
            value += t.weight * t.weight * (p->GetInverseMass() + spin.Dot(angular));
    }
    return value;
}

JPH::Vec3 SkinConstraint::closing(const Row& row) const {
    auto result = row.velocity;
    if (row.tracked != untracked)
        result += toJolt(boundary->velocityChange(row.tracked));
    for (const auto& t : span(row))
        result -= t.motion();
    return result;
}

void SkinConstraint::apply(Row& row, V impulse) {
    // Jolt clamps at the end of the velocity solve. Clamping individual
    // increments here would lose the momentum of a later counter-impulse.
    for (const auto& t : span(row)) {
        auto* p = t.body->GetMotionProperties();
        const auto force = impulse * t.weight;
        p->AddLinearVelocityStep(force * p->GetInverseMass());
        const auto twist = t.torque ? t.torque->Multiply3x3(impulse) : t.lever.Cross(force);
        p->AddAngularVelocityStep(p->MultiplyWorldSpaceInverseInertiaByVector(t.body->GetRotation(), twist));
    }
    if (row.tracked != untracked)
        row.reacted |= boundary->apply(row.tracked, -fromJolt(impulse));
}

void SkinConstraint::prepare(Surface& surface, std::span<JPH::Body* const> bodies, float h) {
    terms.clear();
    rows.clear();
    boundary = surface.boundary;
    const auto omega = 2 * std::numbers::pi_v<float> * surface.frequency;
    const auto commit = [&](Row& r, float depth, float share, float stiffness = 0, float dissipation = 0) {
        const auto inv = inverse(r, r.normal);
        if (inv <= 1.e-10f || share <= 0 || omega <= 0) {
            terms.resize(r.start);
            rows.pop_back();
            return;
        }
        if (depth <= 0 && !stiffness) {
            // Only prevent travel beyond the contact plane. Allow all
            // closing motion up to the predicted time of impact.
            r.spring.CalculateSpringPropertiesWithMassNormalizedStiffnessAndDamping(
                h, inv, -depth / h, 0, share * omega * omega, 2 * share * omega, r.mass);
        } else if (stiffness) {
            r.depth = depth;
            r.stiffness = stiffness;
            r.dissipation = dissipation;
            r.inverseMass = inv;
        } else
            r.spring.CalculateSpringPropertiesWithMassNormalizedStiffnessAndDamping(
                h, inv, 0, -depth, share * omega * omega, 2 * share * omega, r.mass);
        r.u = r.normal.GetNormalizedPerpendicular();
        r.v = r.normal.Cross(r.u);
        if (r.friction > 0) {
            r.massU = 1 / std::max(1.e-10f, inverse(r, r.u));
            r.massV = 1 / std::max(1.e-10f, inverse(r, r.v));
        }
    };
    for (const auto& p : surface.pressures) {
        const auto delta = toJolt(p.separation);
        const auto depth = delta.Length();
        if (depth < 1.e-7f)
            continue;
        auto& row = rows.emplace_back();
        row.start = terms.size();
        row.count = 1;
        row.tracked = boundary ? p.body : untracked;
        row.normal = delta / depth;
        row.velocity = toJolt(p.velocity);
        row.friction = p.friction;
        auto* body = bodies[p.body];
        terms.push_back({body, 1, toJolt(p.point) - body->GetCenterOfMassPosition(), {}});
        commit(row, depth, p.share);
    }
    for (const auto& p : surface.pairs) {
        auto& row = rows.emplace_back();
        row.start = terms.size();
        row.count = p.count;
        row.tracked = p.tracked;
        row.paired = true;
        row.normal = toJolt(p.normal);
        row.velocity = toJolt(p.closing);
        row.friction = p.friction;
        // Remove the velocity of the simulated components of the two
        // surfaces. The remaining term is the animated part of the motion.
        for (const auto& [i, weight, torque] : std::span(surface.shares).subspan(p.first, p.count)) {
            auto* body = bodies[i];
            const auto lever = toJolt(p.point) - body->GetCenterOfMassPosition();
            auto& term = terms.emplace_back(Term{body, weight, lever, {}});
            if (torque) {
                auto& matrix = term.torque.emplace(JPH::Mat44::sIdentity());
                for (int j = 0; j < 3; ++j)
                    matrix.SetColumn3(j, toJolt((*torque)[j]));
            }
            row.velocity += term.motion();
        }
        commit(row, p.depth, 1, p.stiffness, p.dissipation);
    }
    // A driven limb can touch an entirely animated part of the support.
    // Schedule that row on an active island even when the only finite
    // inertia in the batch is the limb. The owner receives no impulse.
    owner = terms.empty() ? nullptr : terms.front().body;
    if (!owner && !rows.empty()) {
        const auto i = std::find_if(bodies.begin(), bodies.end(), [](auto* b) { return b->IsDynamic() && b->IsActive(); });
        if (i != bodies.end())
            owner = *i;
        else
            rows.clear(); // the last dynamic part has been removed
    }
}

// Implicit Hunt-Crossley, with closing speed positive. The velocity
// before this row's impulse is v0. Solve p = h k [x + h v]+ [1 + d v]+
// with v = v0 - inverseMass p. Use the smaller root, rationalized to
// preserve accuracy for soft contact and very light dynamic bodies.
static float normalImpulse(double h, double inv, double k, double d, double x, double v0) {
    const double a = x + h * v0;
    const double b = 1 + d * v0;
    if (a <= 0 || b <= 0)
        return 0;
    const double m = h * k * inv;
    const double sum = m * (a * d + b * h);
    const double difference = m * (x * d - h);
    return float(2 * h * k * a * b / (1 + sum + std::sqrt(1 + 2 * sum + difference * difference)));
}

bool SkinConstraint::SolveVelocityConstraint(float h) {
    bool active = false;
    for (auto& r : rows) {
        const auto speed = closing(r).Dot(r.normal);
        const float lambda = r.stiffness ? normalImpulse(h, r.inverseMass, r.stiffness, r.dissipation, r.depth,
                                                         double(speed) + double(r.inverseMass) * r.lambda)
                                         : std::max(0.f, r.lambda + r.mass * (speed - r.spring.GetBias(r.lambda)));
        if (lambda != r.lambda) {
            apply(r, r.normal * (lambda - r.lambda));
            r.lambda = lambda;
            active = true;
        }
        if (!r.friction || (!lambda && !r.slipU && !r.slipV))
            continue;
        // Project the accumulated tangential impulse onto the Coulomb disk.
        const auto slip = closing(r);
        auto u = r.slipU + r.massU * slip.Dot(r.u);
        auto v = r.slipV + r.massV * slip.Dot(r.v);
        const auto limit = r.friction * lambda;
        if (float len2 = u * u + v * v; len2 > limit * limit) {
            const auto scale = limit / std::sqrt(len2);
            u *= scale;
            v *= scale;
        }
        if (u != r.slipU || v != r.slipV) {
            apply(r, r.u * (u - r.slipU) + r.v * (v - r.slipV));
            r.slipU = u;
            r.slipV = v;
            active = true;
        }
    }
    return active;
}

void SkinConstraint::finish(SpringReport3D& report) {
    for (const auto& row : rows)
        if (row.lambda > 0) {
            if (row.paired)
                ++report.supportImpulses;
            else
                ++report.surfaceImpulses;
            report.trackedImpulses += row.reacted;
        }
    if (boundary)
        boundary->finish(report);
    boundary = nullptr;
    terms.clear();
    rows.clear();
}
} // namespace ifscape::articulation

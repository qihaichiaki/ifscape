#include "skin_constraint.hpp"
#include <Jolt/Physics/PhysicsSystem.h>
#include <algorithm>
#include <numbers>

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
    const auto first = terms.front().body->GetIndexInActiveBodiesInternal();
    for (const auto& term : terms) {
        JPH_ASSERT(term.body->IsDynamic() && term.body->IsActive());
        const auto next = term.body->GetIndexInActiveBodiesInternal();
        if (next != first)
            islands.LinkBodies(first, next);
    }
    islands.LinkConstraint(index, first);
}

JPH::uint SkinConstraint::BuildIslandSplits(JPH::LargeIslandSplitter& splitter) const {
    JPH::uint split = 0;
    for (const auto& term : terms)
        split = splitter.AssignToNonParallelSplit(term.body);
    return split;
}

float SkinConstraint::inverse(const Row& row, V axis) const {
    float value = row.tracked != untracked ? boundary->inverseMass(row.tracked, fromJolt(axis)) : 0;
    for (const auto& t : span(row)) {
        const auto spin = t.lever.Cross(axis);
        const auto* p = t.body->GetMotionProperties();
        const auto angular = p->MultiplyWorldSpaceInverseInertiaByVector(t.body->GetRotation(), spin);
        value += t.weight * t.weight * (p->GetInverseMass() + spin.Dot(angular));
    }
    return value;
}

JPH::Vec3 SkinConstraint::closing(const Row& row) const {
    auto result = row.velocity;
    if (row.tracked != untracked)
        result += toJolt(boundary->velocityChange(row.tracked));
    for (const auto& t : span(row))
        result -= t.body->GetPointVelocityCOM(t.lever) * t.weight;
    return result;
}

void SkinConstraint::apply(Row& row, V impulse) {
    // Jolt clamps at the end of the velocity solve. Clamping individual
    // increments here would lose the momentum of a later counter-impulse.
    for (const auto& t : span(row)) {
        auto* p = t.body->GetMotionProperties();
        const auto force = impulse * t.weight;
        p->AddLinearVelocityStep(force * p->GetInverseMass());
        p->AddAngularVelocityStep(
            p->MultiplyWorldSpaceInverseInertiaByVector(t.body->GetRotation(), t.lever.Cross(force)));
    }
    if (row.tracked != untracked)
        row.reacted |= boundary->apply(row.tracked, -fromJolt(impulse));
}

void SkinConstraint::prepare(Surface& surface, std::span<JPH::Body* const> bodies, float h) {
    terms.clear();
    rows.clear();
    boundary = surface.boundary;
    const auto omega = 2 * std::numbers::pi_v<float> * surface.frequency;
    const auto commit = [&](Row& r, float depth, float share) {
        const auto inv = inverse(r, r.normal);
        if (inv <= 1.e-10f || share <= 0 || omega <= 0) {
            terms.resize(r.start);
            rows.pop_back();
            return;
        }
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
        terms.push_back({body, 1, toJolt(p.point) - body->GetCenterOfMassPosition()});
        commit(row, depth, p.share);
    }
    for (const auto& p : surface.pairs) {
        auto& row = rows.emplace_back();
        row.start = terms.size();
        row.count = p.count;
        row.tracked = untracked;
        row.paired = true;
        row.normal = toJolt(p.normal);
        row.velocity = toJolt(p.closing);
        row.friction = p.friction;
        // Remove the velocity of the simulated components of the two
        // surfaces. The remaining term is the animated part of the motion.
        for (const auto [i, weight] : std::span(surface.shares).subspan(p.first, p.count)) {
            auto* body = bodies[i];
            const auto lever = toJolt(p.point) - body->GetCenterOfMassPosition();
            terms.push_back({body, weight, lever});
            row.velocity += body->GetPointVelocityCOM(lever) * weight;
        }
        commit(row, p.depth, 1);
    }
}

bool SkinConstraint::SolveVelocityConstraint(float) {
    bool active = false;
    for (auto& r : rows) {
        const auto delta = r.mass * (closing(r).Dot(r.normal) - r.spring.GetBias(r.lambda));
        const float lambda = std::max(0.f, r.lambda + delta);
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

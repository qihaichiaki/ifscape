#pragma once
#include "articulation.hpp"
#include "jolt.hpp"
#include <Jolt/Physics/Body/Body.h>
#include <Jolt/Physics/Constraints/Constraint.h>
#include <Jolt/Physics/Constraints/ConstraintPart/SpringPart.h>

namespace ifscape::articulation {
// A runtime-only multi-body velocity constraint, rebuilt from the current
// skin in each substep. All other joints and contacts are ordinary Jolt rows.
class SkinConstraint final : public JPH::Constraint {
    using V = JPH::Vec3;
    struct Settings final : JPH::ConstraintSettings {};
    struct Term {
        JPH::Body* body;
        float weight;
        V lever;
        std::optional<JPH::Mat44> torque;

        V motion() const {
            if (torque)
                return body->GetLinearVelocity() * weight + torque->Multiply3x3Transposed(body->GetAngularVelocity());
            return body->GetPointVelocityCOM(lever) * weight;
        }
    };
    struct Row {
        V velocity, normal, u, v;
        size_t start{}, count{}, tracked{};
        float friction{}, mass{}, massU{}, massV{}, lambda{}, slipU{}, slipV{};
        JPH::SpringPart spring;
        float depth{}, stiffness{}, dissipation{}, inverseMass{};
        bool reacted{}, paired{};
    };
    std::vector<Term> terms;
    std::vector<Row> rows;
    Boundary* boundary{};
    JPH::Body* owner{};
    static constexpr auto untracked = size_t(-1);

    std::span<const Term> span(const Row& row) const { return std::span(terms).subspan(row.start, row.count); }
    float inverse(const Row& row, V axis) const;
    V closing(const Row& row) const;
    void apply(Row& row, V impulse);

  public:
    SkinConstraint();
    void prepare(Surface& surface, std::span<JPH::Body* const> bodies, float step);
    void finish(SpringReport3D& report);
    JPH::EConstraintSubType GetSubType() const override { return JPH::EConstraintSubType::User1; }
    JPH::Ref<JPH::ConstraintSettings> GetConstraintSettings() const override;
    bool IsActive() const override { return !rows.empty(); }
    void BuildIslands(JPH::uint32 index, JPH::IslandBuilder& islands, JPH::BodyManager& manager) override;
    JPH::uint BuildIslandSplits(JPH::LargeIslandSplitter& splitter) const override;
    void NotifyShapeChanged(const JPH::BodyID&, JPH::Vec3Arg) override {}
    // The interpolated nearest triangle can change every sample. Never
    // carry a previous multiplier over to a different material point.
    void ResetWarmStart() override {}
    void WarmStartVelocityConstraint(float) override {}
    void SetupVelocityConstraint(float) override {}
    bool SolveVelocityConstraint(float) override;
    bool SolvePositionConstraint(float, float) override { return false; }
};
} // namespace ifscape::articulation

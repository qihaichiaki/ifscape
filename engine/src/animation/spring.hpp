#pragma once

#include "rig.hpp"
#include "physics/part_filter.hpp"
#include <ifscape/spring3d.hpp>

namespace ifscape::articulation { class SkinShape; }

namespace ifscape::animation {
struct SoftFabric;
struct SoftPose;
struct RigidRig;
struct RigidPose;
struct SpringProfile {
    // A compliant attachment has a free pivot and an independent orientation.
    // Axis limits live in the animated joint frame, never in world axes.
    struct Mount {
        size_t node{};
        Vec3 anchor{0}, center{0}, travel{0}, angle{0}, omega{0}, spinOmega{0};
        glm::quat frame{1, 0, 0, 0};
        float radius{}, damping{}, inertia{}, angularInertia{}, velocityHalfLife{};
    };
    struct Coupling {
        size_t a{}, b{};
        float omega{}, damping{};
    };
    struct Reaction {
        struct Pair { size_t collider{}, group{}; };
        struct Probe { size_t node{}; Vec3 offset{0}; float radius{}, resistance{1}; };
        size_t node{};
        int parent = -1;
        Vec3 axis{0};
        float limit{}, share{}, impactShare{}, lead{}, omega{}, release{};
        std::vector<Pair> pairs;
    };
    std::vector<std::vector<Reaction::Probe>> probeSets;
    struct Capsule {
        size_t first{}, last{};
        Vec3 a{0}, b{0};
        std::optional<size_t> inside;
        Vec3 insideOffset{0};
        float radius{}, contactHalfLife{}, friction{}, wrap{}, support{}, fitMargin{};
        bool continuous{};
    };
    struct Group {
        float omega{}, damping{}, inertia{}, velocityHalfLife{}, drag{}, gravity{}, wind{}, flutter{};
        float limitCos{}, limitSin{};
        float stopAngle{}, stopCos{}, stopOmega{}, stopDamping{};
        float mass{}, pressure{}, viscosity{}, lead{}, prediction{};
        std::optional<float> surfaceRadius;
        uint64_t surfaceMask{}, sweepMask{};
        float footprint{};
        bool edgeContact{};
        bool fabric{};
        bool soft{};
        std::vector<size_t> colliders, surfaces, supports;
    };
    struct Link {
        size_t node{}, group{}, root{};
        std::optional<size_t> child, parent;
        std::optional<size_t> left, right;
        Vec3 tip{0};
        float response = 1, radius{}, bend{};
    };
    struct Stitch {
        size_t a{}, b{};
        float stiffness{};
        float compliance{}; // distance compliance times the common point mass
        bool anchored{};
    };
    struct Panel {
        size_t a{}, b{}; // lower edge. Upper edge is the parent row or the fixed roots.
        bool anchored{};
    };
    struct Separation {
        size_t a{}, b{};
        float fraction{}, share{}, compliance{};
        bool slide{};
    };
    struct Influence {
        size_t node{};
        std::optional<size_t> link;
        Vec3 offset{};
        float weight{}; // signed, negative on the inner skin
    };
    struct Support {
        struct Point {
            size_t first{}, count{};
            articulation::PartFilter filter;
        };
        std::shared_ptr<const articulation::SkinShape> shape;
        std::vector<Point> vertices, samples, outerFit;
        float outerRadius{}, outerThickness{};
        std::optional<size_t> inside;
        Vec3 insideOffset{0};
        float radius{}, thickness{}, compliance{}, friction{}, stiffness{}, dissipation{};
        bool reverse{}, fitSamples{}, continuous{}, sweepOuter{};
        articulation::PartFilter filter;
    };
    struct SkinContact {
        size_t first{}, count{};
        float fraction{}, compliance{};
        uint64_t mask{}; // a virtual particle against one or more animated bodies
        float radius{};
        bool anchorA{}; // sample the moving support, only load side B
        size_t patch{};
        float maxStretch{}; // optional upper bound relative to the posed edge, rigidRig only
        articulation::PartFilter filter;
    };
    struct Binding {
        size_t node{}, link{};
    };
    std::string model;
    int substeps{}, iterations{};
    float teleport{};
    std::vector<Mount> mounts;
    std::vector<Coupling> couplings;
    std::vector<Binding> mounted;
    std::vector<Reaction> reactions;
    std::vector<Binding> reacting;
    std::vector<Capsule> capsules;
    std::vector<Group> groups;
    std::vector<Link> links;
    std::vector<Stitch> stitches;
    std::vector<Panel> panels;
    std::vector<size_t> supported;
    uint64_t surfaceMask{}, sweepMask{};
    float lead{}, prediction{};
    std::vector<Separation> separations;
    std::vector<size_t> layerNormals;
    struct Samples {
        // The two neighbours in material order, excluding fixed pins.
        struct Warp {
            std::optional<size_t> prev, next;
            float length{}, spread{};
        };
        std::vector<Influence> influences;
        std::vector<Support> supports;
        std::vector<SkinContact> contacts;
        std::vector<Warp> warp;
        uint64_t mask{};
    } samples;
    std::vector<Binding> bindings; // nearest driver for each affected node including unkeyed tips
    std::shared_ptr<const SoftFabric> soft;
    std::shared_ptr<const RigidRig> rigid;
    SpringProfile(const Rig& rig, const std::string& model, const Json& source);
};

struct SpringPose {
    struct Attachment {
        Vec3 pivot{0}, linear{0}, angular{0};
        glm::quat frame{1, 0, 0, 0};
        Vec3 shift{0}, velocity{0}, angle{0}, spin{0};
        Mat4 correction{1};
    };
    struct Joint {
        // World axes, relative to the actor's origin to retain precision.
        Vec3 pivot{0}, target{0}, targetVelocity{0}, offset{0}, velocity{0};
        glm::quat swing{1, 0, 0, 0};
    };
    std::shared_ptr<const SpringProfile> profile;
    std::shared_ptr<const SoftPose> soft;
    std::shared_ptr<const RigidPose> rigid;
    std::vector<Attachment> mounts;
    struct Hinge {
        Mat4 correction{1};
        float angle{}, speed{};
    };
    std::vector<Hinge> hinges;
    std::vector<Joint> joints;
    struct Segment { Vec3 a, b, inside; };
    std::vector<Segment> colliders;
    std::vector<Segment> animated;
    std::vector<Vec3> probes;
    std::vector<Vec3> skin;
    glm::mat3 toModel{1};
    Vec3 origin{0};
    double time{};
    SpringReport3D report;
};

void advanceMounts(Pose& source, SpringPose& next, const SpringPose* prior, const glm::quat& rotation,
                   float scale, float seconds);
void applyMounts(const SpringPose& state, Pose& pose);
SpringReport3D advanceSprings(const Rig& rig, Mesh& mesh, const Mat4& actor,
                              const std::shared_ptr<const SpringProfile>& profile, const SpringTick3D& tick);
void applyDrives(const Mesh& mesh, Pose& pose, const Hierarchy& tree);
void applySprings(const Mesh& mesh, Pose& pose);
} // namespace ifscape::animation

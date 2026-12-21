#pragma once
#include <glm/gtc/quaternion.hpp>
#include <functional>
#include <memory>
#include <span>
#include <vector>

namespace ifscape::fabric {
// Tightly packed sheets share an animated frame. Row zero is kinematic.
// Collision shapes and material points are in the same unscaled frame.
struct Sheet {
    int columns{};
    bool closed{}, flip{};
    float reach{}, backstop{}, backRadius{}, tether{}, twist{-1};
    float mass{}, gravity{}, inertia{}, halfLife{}, frequency{}, viscosity{}, drag{}, pressure{}, wind{};
    struct Row {
        float stretch{}, shear{}, bend{}, response{};
    };
    std::vector<Row> rows;
    std::vector<glm::vec3> rest;
};
struct Capsule {
    float length{}, radius{}, friction{}, margin{};
};
struct Seam {
    unsigned a, b;
    float compliance, length;
};
struct Settings {
    int substeps{}, iterations{};
    float damping{}, radius{}, friction{}, feedback{}, maxImpulse{}, animation{}, maxTravel{};
    std::vector<Sheet> sheets;
    std::vector<Capsule> capsules;
    std::vector<Seam> seams;
};
struct Segment {
    glm::vec3 a, b;
};
struct Frame {
    glm::vec3 origin; // world location of the actor
    glm::vec3 pivot;  // moving frame relative to the actor, world axes
    glm::quat rotation;
    float scale;
    std::vector<Segment> capsules;
    std::vector<glm::vec3> target;
};
struct History;
using Snapshot = std::shared_ptr<const History>;
struct Contact {
    size_t index;
    glm::vec3 point, normal;
};
using Projection = std::function<void(std::span<glm::vec3>, std::span<const glm::vec3>,
                                      std::span<const Contact>, int)>;

class Solver {
  public:
    virtual ~Solver() = default;
    // Correct residual contacts on the actual character between soft-body
    // integration and velocity feedback. No world or mutable body escapes.
    virtual Snapshot step(const Snapshot& prior, Frame frame, glm::vec3 wind, float seconds,
                          const Projection& project) = 0;
    static std::unique_ptr<Solver> create(Settings settings);
};
} // namespace ifscape::fabric

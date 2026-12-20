#pragma once
#include <ifscape/character3d.hpp>
#include <memory>
#include <span>

namespace ifscape {
// World metres, +Y up. Match the controller that will actually follow the route.
struct NavSettings3D {
    float radius = .35f, height = 1.8f, stepHeight = .32f, slope = 48.f;
    uint16_t mask = 0xffff;
    float cell = .125f, cellHeight = .04f;
};
struct NavTriangles3D {
    std::span<const Vec3> vertices;
    std::span<const uint32_t> indices; // triplets, upward winding for walkable ground
};
struct NavLink3D {
    std::string id;
    Vec3 from{0}, to{0}; // waiting spots on static ground
    bool bidirectional = true, enabled = true;
    float cost = 0; // zero uses straight distance, positive overrides in equivalent metres
};

enum class NavStatus3D { ready, partial, offMesh, limit, arrived, link };
const char* navStatus(NavStatus3D status);
struct NavPoint3D {
    Vec3 position{0};
    std::string link; // nonempty at both ends of an explicit crossing
    bool exit{};
};
struct NavPath3D {
    NavStatus3D status = NavStatus3D::offMesh;
    std::vector<NavPoint3D> points;
    float length{}, cost{};
    uint64_t revision{};
    Json toJson() const;
};

class Navigation3D {
  public:
    Navigation3D();
    ~Navigation3D();
    Navigation3D(Navigation3D&&) noexcept;
    Navigation3D& operator=(Navigation3D&&) noexcept;
    // Compile static, solid bodies and optional additional world-space geometry.
    // Building and loading replace the current map only on success.
    void bake(const World&, const NavSettings3D& settings = {}, std::span<const NavLink3D> links = {},
              NavTriangles3D extra = {});
    void load(const Json& baked);
    void loadBytes(std::span<const uint8_t> json); // finite file, nesting and value budgets
    Json save() const;                             // portable static layers and initial links
    // Bounded page of current polygons, plus total costs, blockers and link states.
    Json inspect(int first = 0, int limit = 1024) const;

    void block(const std::string& id, Vec3 center, Vec3 size, float yawDegrees = 0);
    bool unblock(const std::string& id);
    void enable(const std::string& link, bool enabled);
    uint64_t revision() const;
    const NavSettings3D& settings() const;
    std::optional<Vec3> nearest(Vec3 position, float horizontal = .7f, float vertical = .65f) const;
    NavPath3D path(Vec3 start, Vec3 goal) const;

  private:
    friend class NavAgent3D;
    struct Impl;
    std::unique_ptr<Impl> impl_;
    const Impl& map() const;
};

struct NavNeighbor3D {
    Vec3 feet{0}, velocity{0};
    float radius = .35f, height = 1.8f;
};
struct NavOptions3D {
    float speed = 6.f, stopDistance = .15f, repathDistance = .5f, horizon = 1.25f;
};
struct NavStep3D {
    Vec2 move{0};   // normalized control in world XZ, suitable for Controls3D::move
    Vec3 target{0}; // next corner, or the landing point during a link
    NavStatus3D status = NavStatus3D::offMesh;
    std::string link;
    bool replanned{};
    Json toJson() const;
};

class NavAgent3D;
struct NavRequest3D {
    NavAgent3D* agent{};
    Vec3 feet{0}, velocity{0}, goal{0};
    NavOptions3D options;
};

// Keep one navigator per character. A link pauses steering at the boarding
// point. Let gameplay ride the platform, then call reset() at the destination.
class NavAgent3D {
  public:
    NavStep3D steer(const Navigation3D&, const Character3D& actor, Vec3 goal, const NavOptions3D& options = {},
                    std::span<const NavNeighbor3D> neighbors = {});
    // Take a snapshot before moving anyone. Each navigator occurs at most once.
    static std::vector<NavStep3D> steerGroup(const Navigation3D&, std::span<const NavRequest3D> requests);
    const NavPath3D& route() const { return route_; }
    void reset();

  private:
    NavPath3D route_;
    Vec3 goal_{0}, anchor_{0};
    size_t next_{};
    int age_{};
    Vec2 passage_{};
    int queued_{};
    const Navigation3D::Impl* owner_{};
};
} // namespace ifscape

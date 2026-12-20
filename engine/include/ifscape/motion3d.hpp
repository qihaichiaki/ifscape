#pragma once
#include <ifscape/ifscape.hpp>
#include <cmath>
#include <span>

namespace ifscape {

// Right-handed local basis. Forward is -Z. Point offsets use the same
// convention as child transforms, positive z places them behind the frame.
struct Frame3D {
    Vec3 position{0}, forward{0,0,-1}, up{0,1,0}, right{1,0,0};
    static Frame3D look(Vec3 position, Vec3 direction, Vec3 up = {0,1,0});
    Vec3 point(Vec3 offset) const;
    Mat4 matrix(float bank = 0) const;
    Vec3 rotation(float bank = 0) const; // Euler degrees for Entity::rotation
};

// A centripetal Catmull-Rom curve. Distances use world units, never normalized
// knot indices. Transported axes remain continuous through vertical segments.
class Path3D {
public:
    explicit Path3D(std::span<const Vec3> points, bool closed = false, Vec3 up = {0,1,0});
    // Either [[x,y,z],...] or {points: [...], closed: bool, up: [x,y,z]}.
    static Path3D fromJson(const Json& path);
    bool closed() const { return loop_; }
    double length() const { return knots_.back(); }
    double knot(size_t index) const { return knots_.at(index); }
    size_t size() const { return knots_.size() - size_t(loop_); }
    // Closed curves wrap. Open curves clamp, or continue along the end tangents.
    Frame3D at(double distance, bool extend = false) const;
    double closest(Vec3 point) const { return closest(point, 0, length()); }
    double closest(Vec3 point, double from, double to) const;
private:
    struct Arc {
        glm::dvec3 a,b,c,d;
        glm::dvec3 value(double t) const;
        glm::dvec3 velocity(double t) const;
        double distance(double lo, double hi) const;
    };
    struct Sample { double distance; Vec3 up; };
    std::vector<Arc> arcs_;
    std::vector<Sample> samples_;
    std::vector<double> knots_;
    bool loop_;
    double twist_{};
};

// Exponential response, parameterized in seconds to halve the error.
inline float response(float halfLife, float seconds = dt) {
    return seconds<=0 ? 0.f : halfLife<=0 ? 1.f : 1.f-std::exp2(-seconds/halfLife);
}

// Analytic critical damping at a fixed target. 'settle' is time to 99% from
// rest. Works for float and glm vectors. Preserve velocity across updates.
template<class T> struct Spring {
    T value{0}, velocity{0};
    void snap(T target) { value=target; velocity=T(0); }
    T step(T target, float settle, float seconds = dt) {
        if (seconds<=0) return value;
        if (!(settle>seconds/20)) { snap(target); return value; }
        const float w=6.638352f/settle, e=std::exp(-w*seconds);
        const auto offset=value-target, delta=(velocity+offset*w)*seconds;
        value=target+(offset+delta)*e;
        velocity=(velocity-delta*w)*e;
        return value;
    }
};

// A perspective or orthographic camera ray through a logical screen pixel.
struct Ray3D { Vec3 origin, direction; };
Ray3D cameraRay(const Camera3D& camera, Vec2 pixel, Vec2 viewport);

// A pointer ray spans the visible segment from the near plane to the far
// plane. Pass origin, direction and distance directly to Context::raycast.
struct PointerRay3D : Ray3D {
    float distance;
    // First contact with a solid world-space sphere, zero if starting inside.
    std::optional<float> hitSphere(Vec3 center, float radius) const;
};
// Logical pixels outside the game canvas (including letterboxing) give no ray.
std::optional<PointerRay3D> pointerRay3D(const Context& context, Vec2 pixel);

// Pull an orbit/chase camera in immediately on obstruction and ease back when
// clear. Sweep a sphere for near-plane clearance, or a ray if radius is zero.
// Call afterPhysics, from a pivot outside solid geometry.
struct CameraBoom {
    float length = -1, radius = .18f, recovery = .10f;
    uint16_t mask = 0xffff;
    Vec3 resolve(const Context& c, Vec3 pivot, Vec3 desired, const std::string& ignore = {},
                 float seconds = dt);
};
} // namespace ifscape

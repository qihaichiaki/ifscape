#include <ifscape/buoyancy3d.hpp>
#include <glm/gtc/quaternion.hpp>
#include <algorithm>
#include <cmath>
#include <stdexcept>

namespace ifscape {
namespace {
constexpr double g = 9.81;
bool finite(auto v) {
    return std::isfinite(glm::dot(v, v));
}

void validate(const Hull3D& h) {
    if (!finite(h.size) || h.size.x <= 0 || h.size.y <= 0 || !(h.mass > 0 && std::isfinite(h.mass)) ||
        !(h.draft > 0 && std::isfinite(h.draft)) || !(h.radius >= 0 && std::isfinite(h.radius)) ||
        !(h.limit > 0 && h.limit <= 45) || !finite(h.stability) || h.stability.x <= 0 || h.stability.y <= 0)
        throw std::invalid_argument("invalid buoyancy hull dimensions or stability");
    for (int i = 0; i < 3; ++i)
        if (!(h.damping[i] >= 0 && h.damping[i] <= 1))
            throw std::invalid_argument("buoyancy damping ratios must be in 0..1");
}

// Exact damped oscillator relative to a water plane translating at constant
// speed for the tick. The critical case is the continuous limit as w -> 0.
void advance(double& q, double& velocity, double target, double speed, double omega, double damping) {
    const double drag = damping * omega, w = omega * std::sqrt(1 - damping * damping);
    const double fall = std::exp(-drag * dt);
    const double c = fall * std::cos(w * dt), s = fall * (w > 1.e-6 ? std::sin(w * dt) / w : dt);
    const double x = q - target + speed * dt, v = velocity - speed;
    q = target + c * x + s * (v + drag * x);
    velocity = speed + c * v - s * (omega * omega * x + drag * v);
}

void bound(double& q, double& speed, double center, double limit) {
    const auto value = std::clamp(q, center - limit, center + limit);
    if ((q - value) * speed > 0)
        speed = 0;
    q = value;
}
} // namespace

void Buoyancy3D::step(const Ocean& water, double time, Vec2 center, float yaw, const Hull3D& h,
                      std::span<const DeckLoad3D> loads) {
    validate(h);
    if (!finite(center) || !std::isfinite(yaw) || !finite(pose) || !finite(rate) || loads.size() > 16)
        throw std::invalid_argument("invalid buoyancy state or more than 16 loads");
    const auto angle = glm::radians(yaw);
    const Vec2 x{std::cos(angle), -std::sin(angle)}, z{-x.y, x.x};
    const double length = h.size.y, width = h.size.x;
    const auto mid = water.sample(center, time, h.radius);
    // Least-squares plane over three transverse pairs. The local basis
    // (1,x,z) is orthogonal at these points. Do not mix adjacent pools.
    glm::dvec3 mean(0), speed(0);
    const double dx = width * .34, dz = length * .34;
    for (int side : {-1, 1}) {
        for (int row : {-1, 0, 1}) {
            const auto p = center + x * float(side * dx) + z * float(row * dz);
            auto sample = water.sample(p, time, h.radius);
            if (sample.pool != mid.pool)
                sample = mid;
            const glm::dvec3 weights(-row / (4 * dz), 1. / 6, side / (6 * dx));
            mean += weights * double(sample.height);
            speed += weights * double(sample.verticalSpeed);
        }
    }
    for (int i : {0, 2}) {
        speed[i] /= 1 + mean[i] * mean[i];
        mean[i] = std::atan(mean[i]);
    }
    // Linear hydrostatic restoring forces and the moments of each load
    // about the waterplane centre. Shape and added mass are effective
    // parameters of this model; no submerged collision mesh is required.
    const glm::dvec3 stiffness = g * double(h.mass) * glm::dvec3(h.stability.x, 1. / h.draft, h.stability.y);
    const glm::dvec3 inertia = double(h.mass) * glm::dvec3(length * length / 12, 1, width * width / 12);
    glm::dvec3 force(0), impulse(0);
    for (const auto& load : loads) {
        if (!finite(load.at) || !std::isfinite(load.mass) || load.mass < 0 || !std::isfinite(load.impulse))
            throw std::invalid_argument("invalid buoyancy load");
        const auto arm = load.at - center;
        const glm::dvec3 moment(glm::dot(arm, z), -1, -glm::dot(arm, x));
        force += (g * load.mass) * moment;
        impulse += double(load.impulse) * moment;
    }
    const auto target = mean + force / stiffness;
    const glm::dvec3 units(glm::radians(1.), 1, glm::radians(1.));
    const bool reset = !ready || pool != mid.pool;
    auto q = reset ? target : glm::dvec3(pose) * units;
    auto v = reset ? speed : glm::dvec3(rate) * units;
    v += impulse / inertia;
    const auto omega = glm::sqrt(stiffness / inertia);
    for (int i = 0; i < 3; ++i)
        if (!reset || impulse[i] != 0)
            advance(q[i], v[i], target[i], speed[i], omega[i], h.damping[i]);
    bound(q.x, v.x, 0, glm::radians(double(h.limit)));
    bound(q.y, v.y, mean.y, h.draft);
    bound(q.z, v.z, 0, glm::radians(double(h.limit)));
    const Vec3 next(q / units), velocity(v / units);
    if (!finite(next) || !finite(velocity))
        throw std::invalid_argument("non-finite buoyancy response");
    pose = next;
    rate = velocity;
    pool = mid.pool;
    ready = true;
}

Vec3 Buoyancy3D::rotation(float yaw) const {
    if (!finite(pose) || !std::isfinite(yaw))
        throw std::invalid_argument("invalid buoyancy rotation");
    const auto heading = glm::angleAxis(glm::radians(double(yaw)), glm::dvec3(0, 1, 0));
    const auto pitch = glm::angleAxis(glm::radians(double(pose.x)), glm::dvec3(1, 0, 0));
    const auto roll = glm::angleAxis(glm::radians(double(pose.z)), glm::dvec3(0, 0, 1));
    return Vec3(glm::degrees(glm::eulerAngles(heading * pitch * roll)));
}
} // namespace ifscape

#pragma once
#include <ifscape/ifscape.hpp>
#include <cmath>

namespace ifscape::scene {
struct Wave {
    // phase = dot(p.xz, field.xy) + field.z; field.w is the vertical amplitude
    Vec4 field;
    float phaseRate;
};
inline std::array<Wave, 4> spectrum(const Ocean& ocean, double worldTime, const WaterPool* pool = nullptr) {
    const auto scale = pool ? pool->waveScale : ocean.waveScale;
    const auto height = pool ? pool->waveHeight : ocean.waveHeight;
    const auto wave = [&](Vec2 direction, float length, float amplitude, float offset) {
        constexpr double tau = 6.283185307179586;
        const double k = tau / length;
        const double rate = -std::sqrt(9.81 * k) * ocean.speed;
        const auto phase = float(std::remainder(offset + worldTime * rate, tau));
        return Wave{Vec4(direction * float(k / scale), phase, amplitude * height), float(rate)};
    };
    return {wave({.28f, -.96f}, 21, .50f, 0), wave({.8f, .6f}, 13, .29f, 2.2f), wave({-.62f, -.78f}, 8.3f, .17f, 4.2f),
            wave({-.2f, -.98f}, 4.1f, .10f, 1.2f)};
}
// A travelling packet, regularized at the impact centre. Keep the phase
// and envelope in step with dx12/shaders/water.hlsl. Differentiate both
// so a buoy can follow the same slope and vertical speed as the mesh.
inline void rippleSample(const WaterRipple& r, Vec2 xz, double time, float radius, WaterSample& water, Vec2& slope) {
    const float age = float(time - r.start);
    if (age <= 0 || age >= WaterRipple::lifetime)
        return;
    const Vec2 delta = xz - r.center;
    const float distance = std::sqrt(glm::dot(delta, delta) + .0009f);
    const float x = distance - r.speed * age;
    if (std::abs(x) > .85f)
        return;
    constexpr float k = 29.f;
    const float envelope = std::exp(-18 * x * x - 1.58f * age - .5f * k * k * radius * radius) * r.amplitude;
    const float a = glm::clamp(age / .06f, 0.f, 1.f), b = glm::clamp((1.6f - age) / .42f, 0.f, 1.f);
    const float fade = a * a * (3 - 2 * a) * b * b * (3 - 2 * b);
    const float rate = 6 * a * (1 - a) / .06f - 6 * b * (1 - b) / .42f;
    const float h = envelope * std::cos(k * x);
    const float d = -fade * (36 * x * h + k * envelope * std::sin(k * x));
    water.height += h * fade;
    slope += d * delta / distance;
    water.verticalSpeed += (rate - 1.58f * fade) * h - r.speed * d;
}
} // namespace ifscape::scene

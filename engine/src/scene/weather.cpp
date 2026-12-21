#include "swell.hpp"
#include <algorithm>
#include <stdexcept>

namespace ifscape {
namespace {
template <int N> bool finiteVector(const glm::vec<N, float>& v) {
    for (int i = 0; i < N; ++i)
        if (!std::isfinite(v[i]))
            return false;
    return true;
}
void require(bool condition, const char* message) {
    if (!condition)
        throw std::invalid_argument(message);
}
} // namespace

// Keep the horizontal field in step with airflow() in dx12/shaders/vertex.hlsli.
Vec3 Environment::windAt(Vec2 xz, double time) const {
    require(finiteVector(xz) && std::isfinite(time), "invalid wind query");
    const float t = float(time);
    const float s = t - glm::dot(xz, wind) * .132f;
    const float crest =
        glm::smoothstep(.38f, 1.f, .71f * std::sin(.47f * s + .36f) + .29f * std::sin(1.13f * s - .54f));
    const float gust = .67f + .22f * std::sin(1.57f * s) + .13f * std::sin(3.21f * s - .41f) + 1.47f * crest;
    const float cross = .21f * std::sin(1.07f * s) + .11f * std::cos(.51f * s);
    const Vec2 flow = wind * glm::mix(1.f, gust, windGust) + Vec2(-wind.y, wind.x) * cross * windGust;
    return {flow.x, windGust * glm::length(wind) * (.095f * std::sin(2.4f * s) + .12f * crest), flow.y};
}
void FoliageTrail::brush(Vec3 feet, Vec3 velocity, double time, float radius, float push) {
    require(finiteVector(feet) && finiteVector(velocity) && std::isfinite(time) && radius > 0 && radius <= 32 &&
                push >= 0 && push <= 1,
            "invalid foliage contact");
    // Keep a stationary body as a single persistent contact. Retain older
    // samples behind a moving one, independent of the number of render calls.
    size_t slot = count;
    for (size_t i = 0; i < count; ++i) {
        const auto& old = touches[i];
        const double age = time - old.start;
        if (age >= 0 && age < .22 && glm::distance(old.origin, feet) < std::min(old.radius, radius) * .21f) {
            slot = i;
            break;
        }
    }
    const Vec3 origin = slot < count ? touches[slot].origin : feet;
    if (slot == capacity)
        slot = size_t(std::min_element(touches.begin(), touches.end(),
                                       [](const Touch& a, const Touch& b) { return a.start < b.start; }) -
                      touches.begin());
    if (count < capacity && slot == count)
        ++count;
    touches[slot] = {feet, origin, {velocity.x, velocity.z}, radius, push, time};
}
size_t FoliageTrail::sample(double time, std::array<Vec4, capacity * 2>& output) const {
    size_t used = 0;
    for (size_t i = 0; i < count; ++i) {
        const auto& q = touches[i];
        const float age = float(time - q.start);
        if (age < 0 || age >= .84f)
            continue;
        const float weight =
            q.push * std::exp(-age * 4.7f) * std::cos(age * 7.6f) * (1 - glm::smoothstep(.6f, .84f, age));
        output[used * 2] = Vec4(q.feet, q.radius);
        output[used * 2 + 1] = Vec4(glm::clamp(q.velocity * .029f, Vec2(-.21f), Vec2(.21f)), weight, 0);
        ++used;
    }
    return used;
}
// Match bendPlant and windOffset in dx12/shaders/vertex.hlsli. Gameplay
// can reach a moving blossom without retaining the full placement stream.
Vec3 FoliageTrail::point(const Environment& env, Vec3 root, Vec3 p, double time, float sway) const {
    require(finiteVector(root) && finiteVector(p) && std::isfinite(time) && std::isfinite(sway) && sway >= 0,
            "invalid plant point query");
    const Vec3 flow = env.windAt({p.x, p.z}, time);
    const Vec2 wind{flow.x, flow.z};
    const float h = p.y - root.y;
    if (h > 0 && count) {
        std::array<Vec4, capacity * 2> rows;
        const size_t n = sample(time, rows);
        Vec2 sum(0);
        float total = 0, bend = 0;
        for (size_t i = 0; i < n; ++i) {
            const auto at = rows[2 * i], contact = rows[2 * i + 1];
            const Vec2 d{root.x - at.x, root.z - at.z};
            const float r = glm::length(d), dy = std::abs(root.y - at.y);
            if (r >= at.w || dy > .88f)
                continue;
            const float k = (1 - glm::smoothstep(std::min(.04f, .1f * at.w), at.w, r)) *
                            (1 - glm::smoothstep(.18f, .88f, dy));
            const Vec2 out = d + Vec2(contact);
            const float strength = k * contact.z, w = strength * strength;
            sum += out * glm::inversesqrt(.009f + glm::dot(out, out)) * strength * w;
            total += w;
            bend = std::max(bend, std::abs(strength));
        }
        const float tip = glm::smoothstep(0.f, .57f, h);
        const Vec2 push = sum / std::max(.000001f, total) * tip;
        p += Vec3(push.x, -bend * tip * (.17f + .22f * tip), push.y);
    }
    const float big = glm::dot(Vec2(p.x, p.z), Vec2(.31f, .19f)) + float(time) * 1.62f;
    const float small = glm::dot(p, Vec3(1.12f, 1.45f, .82f)) + float(time) * 4.42f;
    const Vec2 offset = wind * sway * (.55f * std::sin(big) + .21f * std::sin(small) +
                                      .17f * std::cos(big * 1.97f) + .45f * env.windGust);
    const float lift = glm::length(wind) * sway * (.19f * std::cos(small) + .11f * std::sin(small * 2.18f));
    return p + Vec3(offset.x, lift, offset.y);
}
unsigned Ocean::poolAt(Vec2 xz) const {
    float top = height;
    unsigned index = 0;
    for (size_t i = 0; i < pools.size(); ++i) {
        const auto& p = pools[i];
        const Vec2 local = (xz - Vec2(p.center.x, p.center.z)) / p.radii;
        if (glm::dot(local, local) <= 1 && p.center.y > top) {
            index = unsigned(i + 1);
            top = p.center.y;
        }
    }
    return index;
}
void Ocean::ripple(Vec2 xz, double time, float amplitude, float speed) {
    require(finiteVector(xz) && std::isfinite(time) && amplitude > 0 && amplitude <= .1f && speed > 0 && speed <= 6,
            "invalid water ripple");
    std::erase_if(ripples, [time](const auto& r) { return r.start > time || time - r.start >= WaterRipple::lifetime; });
    if (ripples.size() >= maxRipples)
        ripples.erase(ripples.begin());
    ripples.push_back({xz, time, amplitude, speed, poolAt(xz)});
}
WaterSample Ocean::sample(Vec2 xz, double worldTime, float radius) const {
    require(std::isfinite(worldTime) && finiteVector(xz) && std::isfinite(radius) && radius >= 0 && waveScale > 0,
            "invalid wave query");
    WaterSample water;
    water.pool = poolAt(xz);
    const auto* basin = water.pool ? &pools[water.pool - 1] : nullptr;
    water.height = basin ? basin->center.y : height;
    Vec2 slope(0);
    for (const auto& [wave, rate] : scene::spectrum(*this, worldTime, basin)) {
        const auto k = Vec2(wave);
        const auto phase = glm::dot(k, xz) + wave.z;
        const float amplitude = wave.w * std::exp(-.5f * glm::dot(k, k) * radius * radius);
        water.height += amplitude * std::sin(phase);
        const float derivative = amplitude * std::cos(phase);
        water.verticalSpeed += derivative * rate;
        slope += derivative * k;
    }
    for (const auto& ripple : ripples) {
        if (ripple.pool != water.pool)
            continue;
        scene::rippleSample(ripple, xz, worldTime, radius, water, slope);
    }
    water.normal = glm::normalize(Vec3(-slope.x, 1, -slope.y));
    return water;
}
} // namespace ifscape

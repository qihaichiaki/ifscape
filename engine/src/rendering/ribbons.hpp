#pragma once
#include "frame_data.hpp"
#include <algorithm>
#include <cmath>

namespace ifscape::render::ribbons {
struct Vertex {
    Vec3 position;
    Vec2 uv;
    Vec4 color;
    float mode;
};
// Limit both tangents by the shorter neighbouring step. The edge can
// pause and reverse in a single tick without looping past its extremum.
inline Vec3 tangent(Vec3 entering, Vec3 leaving) {
    float a = glm::length(entering), b = glm::length(leaving);
    if (a < 1.e-6f || b < 1.e-6f)
        return Vec3(0);
    return (entering / a + leaving / b) * (.5f * std::min(a, b));
}
inline Vec3 curve(Vec3 a, Vec3 b, Vec3 c, Vec3 d, float t) {
    auto ab = b - a, bc = c - b, cd = d - c;
    Vec3 p = tangent(ab, bc), q = tangent(bc, cd);
    return b + bc * (t * t * (3 - 2 * t)) + t * (1 - t) * ((1 - t) * p - t * q);
}

template <class Submit> void build(const Context& c, const Vec3& forward, const Vec3& right, Submit&& submit) {
    const auto& camera = c.world.camera3d;
    for (const auto& [name, strip] : c.trails) {
        if (strip.size() < 2)
            continue;
        Vertex a{}, b{};
        Vec3 last = right;
        for (size_t i = 0; i < strip.size(); ++i) {
            const auto& s = strip[i];
            const auto prev = i ? i - 1 : 0;
            const auto next = std::min(i + 1, strip.size() - 1);
            const float t = 1 - std::clamp(s.age / s.life, 0.f, 1.f);
            const Vec4 tint(radiance(Vec3(s.color)) * s.glow, s.color.a * t * t);
            if (s.base) {
                const Vec4 inner(radiance(Vec3(s.baseColor)) * s.glow, s.baseColor.a * t * t);
                const Vertex u{*s.base, {0, 0}, inner, 3}, v{s.point, {1, 0}, tint, 3};
                if (i && strip[prev].base && strip[prev].age - s.age < 3 * dt) {
                    const auto& from = strip[prev];
                    const auto& lead = strip[prev ? prev - 1 : prev];
                    const auto& tail = strip[next];
                    const bool before = lead.base && i > 1 && lead.age - from.age < 3 * dt;
                    const bool after = tail.base && next > i && s.age - tail.age < 3 * dt;
                    // Subdivide only the moving head of long-lived strips, bounding
                    // the extra vertex work per ribbon. Never smooth across a break.
                    Vertex x = a, y = b;
                    if (i + 24 >= strip.size() && (before || after)) {
                        const auto low = before ? *lead.base : 2.f * a.position - u.position;
                        const auto high = after ? *tail.base : 2.f * u.position - a.position;
                        const auto left = before ? lead.point : 2.f * b.position - v.position;
                        const auto rightEdge = after ? tail.point : 2.f * v.position - b.position;
                        for (int k = 1; k < 4; ++k) {
                            const float f = .25f * k;
                            Vertex l{curve(low, a.position, u.position, high, f), u.uv, glm::mix(a.color, u.color, f),
                                     3};
                            Vertex r{curve(left, b.position, v.position, rightEdge, f), v.uv,
                                     glm::mix(b.color, v.color, f), 3};
                            submit(x, y, l, r);
                            x = l;
                            y = r;
                        }
                    }
                    submit(x, y, u, v);
                }
                a = u;
                b = v;
                continue;
            }
            auto side =
                glm::cross(strip[next].point - strip[prev].point, camera.ortho ? forward : s.point - camera.eye);
            side = glm::length(side) > 1e-6f ? glm::normalize(side) : last;
            if (glm::dot(side, last) < 0)
                side = -side;
            last = side;
            const auto offset = side * (s.width * .5f * std::sqrt(t));
            const Vertex u{s.point - offset, {0, 0}, tint, 2}, v{s.point + offset, {1, 0}, tint, 2};
            if (i && !strip[prev].base && strip[prev].age - s.age < 3 * dt)
                submit(a, b, u, v);
            a = u;
            b = v;
        }
    }
}
} // namespace ifscape::render::ribbons

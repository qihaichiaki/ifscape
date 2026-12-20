#include "quad_list.hpp"
#include <algorithm>
#include <array>
#include <cmath>
#include <cstddef>
#include <glm/gtc/matrix_transform.hpp>

namespace ifscape::render {
namespace {
// Keep image effects in the flat style attribute. No new vertex data,
// texture switches, or blend-state changes for flashing characters.
float imageStyle(float flash) {
    return flash > 0 ? -3.f - std::min(1.f, flash) : 0.f;
}
uint32_t codepoint(std::string_view s, size_t& i) {
    const auto lead = uint8_t(s[i++]);
    if (lead < 0x80)
        return lead;
    const int count = lead >= 0xf0 ? 3 : lead >= 0xe0 ? 2 : lead >= 0xc0 ? 1 : 0;
    if (!count || i + count > s.size())
        return 0xfffd;
    uint32_t value = lead & (0x3f >> count);
    for (int k = 0; k < count; ++k) {
        const auto next = uint8_t(s[i]);
        if ((next & 0xc0) != 0x80)
            return 0xfffd;
        value = (value << 6) | (next & 0x3f);
        ++i;
    }
    return value;
}
} // namespace

QuadList::QuadList(Assets& store, Lookup lookup) : lookup_(std::move(lookup)), white_(lookup_("")) {
    const auto loadFont = [&](const std::string& base) {
        const auto& sheet = lookup_(base + ".png");
        const Json data = store.json(base + ".json");
        fontSize_ = data.at("size");
        baseline_ = data.at("baseline");
        for (const auto& [key, entry] : data.at("glyphs").items()) {
            const auto v = entry.get<std::array<float, 7>>();
            font_.try_emplace(uint32_t(std::stoul(key)),
                              Glyph{{v[0] / sheet.width, v[1] / sheet.height, v[2] / sheet.width, v[3] / sheet.height},
                                    {v[4], v[5]},
                                    {v[2], v[3]},
                                    v[6],
                                    sheet});
        }
    };
    loadFont("engine/font");
#ifdef IFSCAPE_DEV
    loadFont("engine/playtest/font");
#endif
    vertices_.reserve(4096);
    runs_.reserve(128);
}
void QuadList::quad(const QuadSheet& texture, Vec2 corner, Vec2 down, Vec2 across, Rect uv, Color tint, float mode,
                    float depth, const UI::Command* gradient) {
    if (tint.a <= 0 && (!gradient || gradient->endTint.a <= 0))
        return;
    const Vec2 lo = corner + glm::min(down, Vec2(0)) + glm::min(across, Vec2(0));
    const Vec2 hi = corner + glm::max(down, Vec2(0)) + glm::max(across, Vec2(0));
    if (hi.x < 0 || hi.y < 0 || lo.x > resolution_.x || lo.y > resolution_.y)
        return;
    if (runs_.empty() || runs_.back().sheet.id != texture.id || runs_.back().lighting != light_ ||
        runs_.back().depth != depth_)
        runs_.push_back({texture, int(vertices_.size()), 0, depth_, light_});
    const Vec2 size(glm::length(across), glm::length(down));
    auto push = [&](float u, float v) {
        const Color color = gradient ? glm::mix(tint, gradient->endTint, gradient->horizontal ? u : v) : tint;
        vertices_.push_back({Vec3(corner + across * u + down * v, depth),
                             {uv.x + uv.w * u, uv.y + uv.h * v},
                             color,
                             {u, v},
                             size,
                             mode});
    };
    // Clip unrotated quads before triangulation. Letting the device clip a
    // large offscreen quad can leave a faint seam when its diagonal overlaps
    // the next translucent quad in a multisampled framebuffer. Crop both UV
    // and local coordinates, keeping the full extent for glows and corners.
    float u0 = 0, v0 = 0, u1 = 1, v1 = 1;
    if (across.y == 0 && down.x == 0 && across.x > 0 && down.y > 0) {
        if (lo.x < 0)
            u0 = -corner.x / across.x;
        if (lo.y < 0)
            v0 = -corner.y / down.y;
        if (hi.x > resolution_.x)
            u1 = (resolution_.x - corner.x) / across.x;
        if (hi.y > resolution_.y)
            v1 = (resolution_.y - corner.y) / down.y;
    }
    push(u0, v0);
    push(u1, v0);
    push(u1, v1);
    push(u0, v0);
    push(u1, v1);
    push(u0, v1);
    runs_.back().count += 6;
}
void QuadList::image(const QuadSheet& texture, Rect r, Color tint, float angle, Rect uv, float mode, float z) {
    const float a = glm::radians(angle);
    const Vec2 x(std::cos(a), std::sin(a));
    const Vec2 across = r.w * x, down = r.h * Vec2(-x.y, x.x);
    const Vec2 corner = Vec2(r.x, r.y) + (Vec2(r.w, r.h) - across - down) * .5f;
    quad(texture, corner, down, across, uv, tint, mode, z);
}
void QuadList::text(const UI::Command& command) {
    const float scale = command.value / fontSize_;
    float y = command.bounds.y + baseline_ * scale;
    std::string_view remaining(command.content);
    while (!remaining.empty()) {
        const auto newline = remaining.find('\n');
        const auto line = remaining.substr(0, newline);
        auto glyph = [&](uint32_t ch) -> const Glyph& {
            const auto it = font_.find(ch);
            return it != font_.end() ? it->second : font_.at('?');
        };
        float width = 0;
        for (size_t i = 0; i < line.size();) {
            if (i)
                width += command.tracking;
            width += glyph(codepoint(line, i)).advance * scale;
        }
        float x = command.bounds.x;
        if (command.align == Align::Center)
            x -= width * .5f;
        if (command.align == Align::Right)
            x -= width;
        for (size_t i = 0; i < line.size();) {
            const auto& g = glyph(codepoint(line, i));
            if (g.size.x > 0 && g.size.y > 0)
                quad(g.texture, Vec2(x, y) + g.offset * scale, {0, g.size.y * scale}, {g.size.x * scale, 0}, g.uv,
                     command.tint, -1, .5f);
            x += g.advance * scale + command.tracking;
        }
        if (newline == std::string_view::npos)
            break;
        remaining.remove_prefix(newline + 1);
        y += command.value * 1.25f;
    }
}
#ifdef IFSCAPE_DEV
void QuadList::sprites(const Context& c, const std::map<const Sprite*, Vec3>* ids) {
#else
void QuadList::sprites(const Context& c) {
#endif
    std::vector<const Entity*> layers;
    for (const auto& [id, e] : c.world.entities())
        if (e.visible && e.sprite)
            layers.push_back(&e);
    std::stable_sort(layers.begin(), layers.end(),
                     [](const Entity* a, const Entity* b) { return a->sprite->layer < b->sprite->layer; });
    for (const Entity* e : layers) {
        const auto& s = *e->sprite;
        const auto m = c.world.matrix(e->id);
        const Vec2 across = Vec2(m[0]) * s.size.x * c.world.camera2d.zoom;
        const Vec2 down = Vec2(m[1]) * s.size.y * c.world.camera2d.zoom;
        const Vec2 corner = c.worldToScreen(Vec2(m[3])) - across * s.anchor.x - down * s.anchor.y;
        const auto& texture = lookup_(s.texture);
        const int tile = s.first + s.frame;
        const float col = 1.f / s.columns, row = 1.f / s.rows;
        const float dx = s.columns > 1 && !texture.nearest ? .5f / texture.width : 0;
        const float dy = s.rows > 1 && !texture.nearest ? .5f / texture.height : 0;
        Rect uv{float(tile % s.columns) * col + dx, float(tile / s.columns) * row + dy, col - 2 * dx, row - 2 * dy};
        if (s.flipX) {
            uv.x += uv.w;
            uv.w = -uv.w;
        }
        if (s.flipY) {
            uv.y += uv.h;
            uv.h = -uv.h;
        }
#ifdef IFSCAPE_DEV
        if (ids) {
            quad(texture, corner, down, across, uv, Color(ids->at(&s), s.color.a), 0, .5f);
            continue;
        }
#endif
        quad(texture, corner, down, across, uv, s.color, imageStyle(s.flash), .5f);
    }
}
void QuadList::particles(const Context& c, bool three) {
    const auto& camera = c.world.camera3d;
    const Mat4 vp = camera.matrix(float(c.width) / c.height);
    const float projection =
        camera.ortho ? c.height / camera.height : c.height * .5f / std::tan(glm::radians(camera.fov) * .5f);
    struct Billboard {
        const Particle* particle;
        Vec3 pixel;
        float scale;
    };
    std::vector<Billboard> list;
    for (const auto& p : c.particles) {
        if (p.in3D != three || (three && p.glow > 0) || !p.model.empty())
            continue;
        if (three) {
            const Vec4 clip = vp * Vec4(p.position, 1);
            if (clip.w <= 0 || std::abs(clip.z) > clip.w)
                continue;
            const Vec3 ndc = Vec3(clip) / clip.w;
            list.push_back({&p,
                            {(ndc.x + 1) * .5f * c.width, (1 - ndc.y) * .5f * c.height, (ndc.z + 1) * .5f},
                            projection / clip.w});
        } else
            list.push_back({&p, Vec3(c.worldToScreen(Vec2(p.position)), .5f), c.world.camera2d.zoom});
    }
    if (three)
        std::stable_sort(list.begin(), list.end(),
                         [](const Billboard& a, const Billboard& b) { return a.pixel.z > b.pixel.z; });
    for (const auto& item : list) {
        const auto& p = *item.particle;
        const float t = std::clamp(p.age / p.life, 0.f, 1.f);
        const float size = glm::mix(p.size, p.endSize, t) * item.scale;
        const Rect r{item.pixel.x - size * .5f, item.pixel.y - size * .5f, size, size};
        image(lookup_(p.texture), r, glm::mix(p.color, p.endColor, t), p.rotation, {0, 0, 1, 1},
              p.texture.empty() ? -2.f : 0.f, item.pixel.z);
    }
}
void QuadList::reset(const Context& c) {
    runs_.clear();
    vertices_.clear();
    resolution_ = {c.width, c.height};
    light_ = nullptr;
    depth_ = false;
}
#ifdef IFSCAPE_DEV
void QuadList::pick(const Context& c, const std::map<const Sprite*, Vec3>& ids) {
    reset(c);
    sprites(c, &ids);
}
#endif
void QuadList::build(const Context& c, bool worldParticles) {
    reset(c);
    if (worldParticles) {
        depth_ = true;
        particles(c, true);
        depth_ = false;
    }
    sprites(c);
    particles(c, false);
    for (const auto& cmd : c.ui.commands()) {
        switch (cmd.kind) {
        case UI::Command::Image: {
            const auto& texture = lookup_(cmd.content);
            auto uv = cmd.uv;
            if (!texture.nearest && (cmd.columns > 1 || cmd.rows > 1)) {
                const float dx = cmd.columns > 1 ? std::copysign(.5f / texture.width, uv.w) : 0;
                const float dy = cmd.rows > 1 ? std::copysign(.5f / texture.height, uv.h) : 0;
                uv = {uv.x + dx, uv.y + dy, uv.w - 2 * dx, uv.h - 2 * dy};
            }
            image(texture, cmd.bounds, cmd.tint, cmd.value, uv, imageStyle(cmd.flash));
            break;
        }
        case UI::Command::Text:
            text(cmd);
            break;
        case UI::Command::Lighting:
            if (cmd.tint.a > 0) {
                light_ = &cmd;
                image(white_, {0, 0, resolution_.x, resolution_.y}, cmd.tint);
                light_ = nullptr;
            }
            break;
        case UI::Command::Box:
            image(white_, cmd.bounds, cmd.tint, 0, {0, 0, 1, 1}, cmd.value);
            break;
        case UI::Command::Stroke:
            image(white_, cmd.bounds, cmd.tint, cmd.rotation, cmd.uv, cmd.value);
            break;
        case UI::Command::Gradient:
            quad(white_, {cmd.bounds.x, cmd.bounds.y}, {0, cmd.bounds.h}, {cmd.bounds.w, 0}, {0, 0, 1, 1}, cmd.tint,
                 cmd.value, .5f, &cmd);
            break;
        }
    }
}
} // namespace ifscape::render

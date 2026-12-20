#include "horizon.hpp"
#include "native_device.hpp"
#include <glm/gtc/matrix_transform.hpp>
#include <cmath>

namespace ifscape::render {
Horizon::Horizon(Assets& assets)
    : surface(assets, "world.vert", "surface.frag"), integrate_(assets, "sky.vert", "horizon.frag"),
      filter_(assets, "sky.vert", "horizon_filter.frag") {
}

bool Horizon::enabled(const Environment& env) {
#ifdef __EMSCRIPTEN__
    (void)env;
    return false;
#else
    return device().compute && env.horizonOcclusion && env.ambientOcclusion > 0;
#endif
}
void Horizon::begin(Viewport viewport, const Camera3D& camera) {
    geometry_.resize(viewport.width, viewport.height, false, true);
    raw_.resize(viewport.width, viewport.height, false, false, true);
    filtered_.resize(viewport.width, viewport.height, false, false, true);
    geometry_.bind();
    glDepthMask(GL_TRUE);
    glClear(GL_DEPTH_BUFFER_BIT);
    surface.use();
    surface.set("eye", camera.eye);
    surface.set("toView", glm::lookAt(camera.eye, camera.target, camera.up));
}
void Horizon::resolve(const Context& c, Vec2 offset, int phase) {
    const auto& camera = c.world.camera3d;
    const float radius = c.world.environment.occlusionRadius;
    const float half = camera.ortho ? camera.height * .5f : std::tan(glm::radians(camera.fov) * .5f);
    const auto scale = Vec2(float(c.width) / c.height, 1) * half;
    glDisable(GL_BLEND);
    glDisable(GL_DEPTH_TEST);
    glBindVertexArray(screen_.id());
    geometry_.color(0);
    geometry_.depth(1);
    auto configure = [&](Program& shader) {
        shader.use();
        shader.set("normalMap", 0);
        shader.set("depthMap", 1);
        shader.set("ortho", int(camera.ortho));
        shader.set("viewScale", scale);
        shader.set("planes", Vec2(camera.nearPlane, camera.farPlane));
        shader.set("offset", offset);
        shader.set("radius", radius);
    };
    raw_.bind();
    configure(integrate_);
    integrate_.set("phase", float(phase));
    glDrawArrays(GL_TRIANGLES, 0, 3);
    filtered_.bind();
    raw_.color(2);
    configure(filter_);
    filter_.set("ambient", 2);
    glDrawArrays(GL_TRIANGLES, 0, 3);
    glActiveTexture(GL_TEXTURE0);
    checkGL("horizon visibility");
}
void Horizon::bind(Program& shader, const Horizon* horizon, float strength) {
#ifndef __EMSCRIPTEN__
    if (device().compute) {
        // Binding 6 backs the portable light atlas. The clustered native
        // path reads light lists from storage buffers instead.
        shader.set("horizonMap", 6);
        shader.set("horizonStrength", horizon ? strength : 0.f);
        if (horizon)
            horizon->filtered_.color(6);
    }
#else
    (void)shader;
    (void)horizon;
    (void)strength;
#endif
}
size_t Horizon::bytes() const {
    return geometry_.bytes() + raw_.bytes() + filtered_.bytes();
}
} // namespace ifscape::render

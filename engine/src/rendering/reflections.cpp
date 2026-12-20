#include "reflections.hpp"
#include "native_device.hpp"
#include <glm/gtc/matrix_transform.hpp>
#include <cmath>
#include <stdexcept>

namespace ifscape::render {
#ifndef __EMSCRIPTEN__
namespace {
constexpr GLenum format[] = {GL_RG16, GL_RGBA8, GL_R11F_G11F_B10F};
constexpr GLenum layout[] = {GL_RG, GL_RGBA, GL_RGB};
constexpr GLenum slot(int i) {
    return GL_COLOR_ATTACHMENT2 + i;
}
constexpr int padded(int size) {
    return ((size + 63) / 64) * 64;
}
size_t pyramidBytes(int w, int h) {
    const auto pixels = size_t(padded(w)) * padded(h);
    return (pixels - pixels / 4096) / 3 * sizeof(Vec2);
}
void bind(GLuint id, int unit) {
    glActiveTexture(GL_TEXTURE0 + unit);
    glBindTexture(GL_TEXTURE_2D, id);
}
void checkTarget(GLenum target) {
    if (glCheckFramebufferStatus(target) != GL_FRAMEBUFFER_COMPLETE)
        throw std::runtime_error("incomplete reflection attachments");
}
} // namespace
bool Reflections::supported() {
    return device().compute;
}
bool Reflections::fits(Viewport v) {
    return supported() && pyramidBytes(v.width, v.height) <= size_t(device().storageBytes);
}
Reflections::Reflections(Assets& assets)
    : reduce_(assets, "reflection_grid.comp"), trace_(assets, "sky.vert", "reflections.frag"),
      filter_(assets, "sky.vert", "reflection_filter.frag") {
}
Program& Reflections::material(Assets& assets) {
    if (!material_)
        material_.emplace(assets, "world.vert", "world.frag", Program::Variant::Reflective);
    return *material_;
}
void Reflections::prepare(Viewport v, int samples) {
    if (width_ == v.width && height_ == v.height && samples == samples_)
        return;
    width_ = v.width;
    height_ = v.height;
    samples_ = samples;
    storage_ = pyramidBytes(width_, height_);
    glBindBuffer(NativeDevice::storage, hierarchy_.id());
    glBufferData(NativeDevice::storage, GLsizeiptr(storage_), nullptr, GL_DYNAMIC_COPY);
    if (samples == 1) {
        if (!scratch_)
            scratch_.emplace();
        scratch_->resize(width_, height_, true, false);
    } else
        scratch_.reset();
    rays_.resize(width_, height_, true, false);
    radii_.resize(width_, height_, false, false, true);
    if (samples > 1)
        multisample_.emplace();
    else
        multisample_.reset();
    for (int i = 0; i < 3; ++i) {
        bind(layers_[i].id(), 0);
        glTexImage2D(GL_TEXTURE_2D, 0, format[i], width_, height_, 0, layout[i], GL_FLOAT, nullptr);
        glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MIN_FILTER, GL_NEAREST);
        glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MAG_FILTER, GL_NEAREST);
        if (multisample_) {
            glBindRenderbuffer(GL_RENDERBUFFER, (*multisample_)[i].id());
            glRenderbufferStorageMultisample(GL_RENDERBUFFER, samples, format[i], width_, height_);
        }
    }
    glBindRenderbuffer(GL_RENDERBUFFER, 0);
    checkGL("reflection storage");
}
void Reflections::begin(bool motion) const {
    for (int i = 0; i < 3; ++i) {
        if (multisample_)
            glFramebufferRenderbuffer(GL_FRAMEBUFFER, slot(i), GL_RENDERBUFFER, (*multisample_)[i].id());
        else
            glFramebufferTexture2D(GL_FRAMEBUFFER, slot(i), GL_TEXTURE_2D, layers_[i].id(), 0);
    }
    const GLenum draw[] = {GL_COLOR_ATTACHMENT0, GLenum(motion ? GL_COLOR_ATTACHMENT1 : GL_NONE), slot(0), slot(1),
                           slot(2)};
    glDrawBuffers(5, draw);
    checkTarget(GL_FRAMEBUFFER);
    constexpr float zero[4] = {};
    for (int i = 0; i < 3; ++i)
        glClearBufferfv(GL_COLOR, i + 2, zero);
}
void Reflections::end(bool motion) const {
    constexpr GLenum draw[] = {GL_COLOR_ATTACHMENT0, GL_COLOR_ATTACHMENT1};
    glDrawBuffers(motion ? 2 : 1, draw);
    if (multisample_) {
        GLint source = 0;
        glGetIntegerv(GL_DRAW_FRAMEBUFFER_BINDING, &source);
        glBindFramebuffer(GL_DRAW_FRAMEBUFFER, resolve_.id());
        for (int i = 0; i < 3; ++i) {
            glFramebufferTexture2D(GL_DRAW_FRAMEBUFFER, GL_COLOR_ATTACHMENT0, GL_TEXTURE_2D, layers_[i].id(), 0);
            checkTarget(GL_DRAW_FRAMEBUFFER);
            glReadBuffer(slot(i));
            glBlitFramebuffer(0, 0, width_, height_, 0, 0, width_, height_, GL_COLOR_BUFFER_BIT, GL_NEAREST);
        }
        glReadBuffer(GL_COLOR_ATTACHMENT0);
        glBindFramebuffer(GL_FRAMEBUFFER, GLuint(source));
    }
    for (int i = 0; i < 3; ++i)
        glFramebufferRenderbuffer(GL_FRAMEBUFFER, slot(i), GL_RENDERBUFFER, 0);
    checkGL("reflection layers");
}
void Reflections::apply(const Context& c, const Pipeline& pipeline, Vec2 jitter, FrameTimer& timer) {
    // When multisampling, the authoritative samples stay in coverage.
    // The regular resolve target is available again after ray traversal.
    pipeline.coverage.resolve(pipeline.scene);
    rays_.pairWith(radii_);
    pipeline.scene.color(0);
    pipeline.scene.depth(1);
    const auto& native = device();
    glBindBufferBase(NativeDevice::storage, 3, hierarchy_.id());
    reduce_.use();
    reduce_.set("depthMap", 1);
    for (int level = 1; level <= levels; ++level) {
        reduce_.set("level", level);
        const int w = padded(width_) >> level, h = padded(height_) >> level;
        native.dispatch((w + 7) / 8, (h + 7) / 8, 1);
        native.barrier(NativeDevice::shaderStorageBarrier);
    }
    timer.mark("reflectionGrid");
    glDisable(GL_DEPTH_TEST);
    glDepthMask(GL_FALSE);
    glDisable(GL_BLEND);
    glBindVertexArray(screen_.id());
    trace_.use();
    bind(layers_[0].id(), 2);
    bind(layers_[1].id(), 4);
    bind(layers_[2].id(), 5);
    trace_.set("radianceMap", 0);
    trace_.set("depthMap", 1);
    trace_.set("normalMap", 2);
    trace_.set("weightMap", 4);
    const auto& camera = c.world.camera3d;
    const auto& env = c.world.environment;
    const float half = camera.ortho ? camera.height * .5f : std::tan(glm::radians(camera.fov) * .5f);
    trace_.set("toView", glm::lookAt(camera.eye, camera.target, camera.up));
    trace_.set("viewScale", Vec2(float(c.width) / c.height, 1) * half);
    trace_.set("planes", Vec2(camera.nearPlane, camera.farPlane));
    trace_.set("ortho", int(camera.ortho));
    trace_.set("offset", jitter);
    trace_.set("options",
               Vec4(env.screenReflections, env.reflectionDistance, env.reflectionThickness, env.reflectionRoughness));
    glDrawArrays(GL_TRIANGLES, 0, 3);
    glBindBufferBase(NativeDevice::storage, 3, 0);
    rays_.unpair();
    timer.mark("reflectionTrace");
    // Blur in the receiver's image, where contact, roughness and normal
    // folds are known. Reuse the opaque copy once the sweep has ended.
    radii_.color(1);
    rays_.color(0);
    const auto& intermediate = scratch_ ? *scratch_ : pipeline.scene;
    intermediate.bind();
    filter_.use();
    filter_.set("signalMap", 0);
    filter_.set("radiiMap", 1);
    filter_.set("normalMap", 2);
    filter_.set("weightMap", 4);
    filter_.set("fallbackMap", 5);
    filter_.set("stepAxis", Vec2(1, 0));
    glDrawArrays(GL_TRIANGLES, 0, 3);
    if (multisample_)
        pipeline.coverage.bind();
    else
        pipeline.scene.bind();
    intermediate.color(0);
    filter_.set("stepAxis", Vec2(0, 1));
    glEnable(GL_BLEND);
    glBlendFuncSeparate(GL_ONE, GL_ONE, GL_ZERO, GL_ONE);
    glDrawArrays(GL_TRIANGLES, 0, 3);
    glDisable(GL_BLEND);
    glDepthMask(GL_TRUE);
    glActiveTexture(GL_TEXTURE0);
    checkGL("screen reflection resolve");
}
size_t Reflections::bytes() const {
    return (scratch_ ? scratch_->bytes() : 0) + rays_.bytes() + radii_.bytes() + storage_ +
           size_t(width_) * height_ * 12 * (multisample_ ? 1 + samples_ : 1);
}
#else
Reflections::Reflections(Assets&) {
}
bool Reflections::supported() {
    return false;
}
bool Reflections::fits(Viewport) {
    return false;
}
Program& Reflections::material(Assets&) {
    throw std::logic_error("native reflections unavailable");
}
void Reflections::prepare(Viewport, int) {
}
void Reflections::begin(bool) const {
}
void Reflections::end(bool) const {
}
void Reflections::apply(const Context&, const Pipeline&, Vec2, FrameTimer&) {
}
size_t Reflections::bytes() const {
    return 0;
}
#endif
} // namespace ifscape::render

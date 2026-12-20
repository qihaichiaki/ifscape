#include "temporal.hpp"
#include "animation/rig.hpp"
#include "native_device.hpp"
#include <algorithm>
#include <cmath>

namespace ifscape::render {
namespace {
// Stratified along both axes. Keep adjacent taps dispersed even at a
// half-pixel pan, where an alternating +/- quarter pixel would phase lock.
constexpr Vec2 sequence[] = {{5, 9},    {13, 15}, {-5, -1}, {-1, -7},  {-9, 5},  {-13, 13}, {9, -9}, {3, -3},
                             {-7, -13}, {-3, 11}, {15, 7},  {-11, -5}, {7, -15}, {11, 1},   {1, 3},  {-15, -11}};
bool cut(const Camera3D& before, const Camera3D& now) {
    if (now.ortho != before.ortho || now.nearPlane != before.nearPlane || now.farPlane != before.farPlane)
        return true;
    const Vec3 oldRay = before.target - before.eye, newRay = now.target - now.eye;
    const float zoom = now.ortho ? now.height / before.height : now.fov / before.fov;
    return zoom < .8f || zoom > 1.25f || glm::dot(glm::normalize(oldRay), glm::normalize(newRay)) < .85f ||
           glm::dot(glm::normalize(before.up), glm::normalize(now.up)) < .85f ||
           glm::distance(before.eye, now.eye) > std::max(1.5f, .5f * glm::length(oldRay));
}
} // namespace

bool Temporal::supported() {
#ifdef __EMSCRIPTEN__
    return false;
#else
    return device().compute;
#endif
}

Temporal::Temporal(Assets& assets, bool specular)
    : reflections(specular), material(assets, "world.vert", "world.frag",
                                      specular ? Program::Variant::ReflectiveMotion : Program::Variant::Motion),
      filter_(assets, "sky.vert", "temporal.frag") {
    glBindBuffer(GL_UNIFORM_BUFFER, priorBones_.id());
    glBufferData(GL_UNIFORM_BUFFER, animation::maxSkinJoints * sizeof(Mat4), nullptr, GL_STREAM_DRAW);
    checkGL("temporal initialization");
}
void Temporal::begin(const Context& c, Viewport v, const Mat4& vp, int coverage) {
    const auto& camera = c.world.camera3d;
    const char* reason = nullptr;
    if (!serial_ || &c != context_)
        reason = "scene";
    else if (v.width != history_[0].width() || v.height != history_[0].height())
        reason = "resize";
    else if (coverage_ != coverage)
        reason = "coverage";
    else if (c.frame < frame_ || c.frame - frame_ > 3)
        reason = "gap";
    else if (cut(views_[write_].camera, camera) || (frame_ == c.frame && views_[write_].vp != vp))
        reason = "camera";
    // Repeating a capture at the same tick must repeat the very same resolve,
    // reading the last distinct tick rather than feeding the capture back.
    if (reason || c.frame != frame_) {
        if (reason) {
            surfaces_.clear();
            paletteLookup_.clear();
            for (auto& view : views_)
                view.palettes.clear();
            samples_ = 0;
        } else if (!(serial_ % 32)) {
            const auto stamp = views_[write_].stamp;
            std::erase_if(surfaces_, [&](const auto& entry) { return entry.second[write_].stamp != stamp; });
            std::erase_if(paletteLookup_, [&](const auto& entry) { return entry.second.stamp != stamp; });
        }
        reset_ = reason;
        ++serial_;
        ++samples_;
        write_ ^= 1;
        context_ = &c;
        frame_ = c.frame;
        coverage_ = coverage;
        if (coverage_ > 1)
            motion_.reset();
        else {
            if (!motion_)
                motion_.emplace();
            motion_->resize(v.width, v.height, true, false);
        }
        for (auto& output : history_)
            output.resize(v.width, v.height, true, false);
    }
    auto& view = views_[write_];
    view.vp = vp;
    view.wind = Vec3(c.world.environment.wind, float(c.worldTime));
    view.camera = camera;
    // Repeated captures share a temporal sample, but may visit palettes
    // in a different order. Only keep references from the latest draw.
    view.stamp = ++draw_;
    jitter_ = samples_ == 1 ? Vec2(0) : sequence[(samples_ - 2) % std::size(sequence)] / (coverage_ > 1 ? 128.f : 32.f);
    const Vec2 ndc = 2.f * jitter_ / Vec2(v.width, v.height);
    jittered_ = vp;
    for (int i = 0; i < 4; ++i) {
        jittered_[i].x += vp[i].w * ndc.x;
        jittered_[i].y += vp[i].w * ndc.y;
    }
    tracked_ = invalid_ = skins_ = moving_ = morphChanges_ = 0;
    paletteSplits_ = paletteUploads_ = paletteCount_ = paletteBytes_ = 0;
}
void Temporal::attach(const Target& scene, const Multisample& coverage) {
    if (motion_)
        scene.pairWith(*motion_);
    else
        coverage.drawMotion(true);
    constexpr float sky[4] = {};
    glClearBufferfv(GL_COLOR, 1, sky);
    glBindBufferBase(GL_UNIFORM_BUFFER, 1, priorBones_.id());
    const auto& prior = views_[write_ ^ 1];
    const auto& camera = views_[write_].camera;
    material.set("priorVP", prior.vp);
    material.set("priorWind", prior.wind);
    material.set("orthographic", camera.ortho ? Vec2(camera.nearPlane, camera.farPlane) : Vec2(0));
    material.set("jitter", jitter_);
    material.set("writeMotion", 1);
}
void Temporal::batch() {
    batch_.clear();
    previous_ = nullptr;
}
size_t Temporal::snapshot(const std::vector<Mat4>& bones) {
    // A single submitted palette may feed many actors and materials. Its
    // address is only an identity within this draw. History owns the copy.
    auto& key = paletteLookup_[reinterpret_cast<uintptr_t>(&bones)];
    auto& view = views_[write_];
    if (key.stamp != view.stamp) {
        if (view.palettes.size() == paletteCount_)
            view.palettes.emplace_back();
        view.palettes[paletteCount_] = bones;
        paletteBytes_ += bones.size() * sizeof(Mat4);
        key = {view.stamp, ++paletteCount_};
    }
    return key.index;
}
const std::vector<Mat4>& Temporal::historyBones(const Surface& surface) const {
    return views_[write_ ^ 1].palettes.at(surface.palette - 1);
}
bool Temporal::compatibleSkin(uint64_t owner, unsigned primitive) {
    // Skinning uses a single prior palette per draw but an independent
    // transform (or no history) per instance. A synchronized crowd can
    // diverge for a tick and rejoin with different previous poses.
    if (!previous_ || !owner)
        return true;
    const auto found = surfaces_.find({owner, primitive, 0});
    if (found == surfaces_.end())
        return true;
    const auto& prior = found->second[write_ ^ 1];
    if (prior.stamp != views_[write_ ^ 1].stamp || prior.palette == previous_->palette ||
        (prior.palette && previous_->palette && historyBones(prior) == historyBones(*previous_)))
        return true;
    ++paletteSplits_;
    return false;
}
void Temporal::append(uint64_t owner, unsigned primitive, const Mat4& model, const std::vector<Mat4>* bones,
                      std::span<const float> morph, float sway, uint64_t stream, float terrainWeight) {
    // Instances may reorder, change draw groups and disappear behind the
    // camera. Draw order alone or an entity name reused after destruction
    // would transfer the previous pose to a different object.
    const Surface* valid = nullptr;
    if (owner) {
        auto& pair = surfaces_[{owner, primitive, stream}];
        auto& now = pair[write_];
        const auto& old = pair[write_ ^ 1];
        const bool consecutive = samples_ > 1 && old.stamp == views_[write_ ^ 1].stamp;
        const bool sameShape = std::ranges::equal(old.morph, morph);
        if (consecutive && !sameShape)
            ++morphChanges_;
        if (consecutive && sameShape && old.sway == sway &&
            (!bones || (old.palette && bones->size() == historyBones(old).size()))) {
            valid = &old;
            if (bones)
                ++skins_;
            if (old.model != model || old.terrainWeight != terrainWeight)
                ++moving_;
        }
        now.stamp = views_[write_].stamp;
        now.model = model;
        now.sway = sway;
        now.terrainWeight = terrainWeight;
        now.morph.assign(morph.begin(), morph.end());
        now.palette = bones ? snapshot(*bones) : 0;
    }
    if (valid)
        ++tracked_;
    else
        ++invalid_;
    const auto rows = valid ? glm::transpose(valid->model) : Mat4(0);
    batch_.push_back({rows[0], rows[1], rows[2]});
    if (valid)
        previous_ = valid;
}
void Temporal::bind(GLuint currentBones) {
    if (previous_ && previous_->palette) {
        const auto& bones = historyBones(*previous_);
        glBindBuffer(GL_UNIFORM_BUFFER, priorBones_.id());
        glBufferSubData(GL_UNIFORM_BUFFER, 0, GLsizeiptr(bones.size() * sizeof(Mat4)), bones.data());
        glBindBuffer(GL_UNIFORM_BUFFER, currentBones);
        ++paletteUploads_;
    }
    if (batch_.size() == 1) {
        material.set("priorModel", previous_ ? previous_->model : Mat4(0));
        return;
    }
    // Affine transform needs only three rows, leaving the existing material
    // attributes and instanced draws intact on devices with 16 attributes.
    glBindBuffer(GL_ARRAY_BUFFER, instances_.id());
    glBufferData(GL_ARRAY_BUFFER, GLsizeiptr(batch_.size() * sizeof(Rows)), batch_.data(), GL_STREAM_DRAW);
    for (GLuint i = 0; i < 3; ++i) {
        glVertexAttribPointer(13 + i, 4, GL_FLOAT, GL_FALSE, sizeof(Rows), reinterpret_cast<void*>(i * sizeof(Vec4)));
        glEnableVertexAttribArray(13 + i);
        glVertexAttribDivisor(13 + i, 1);
    }
}
void Temporal::resolve(const Target& scene, const Multisample& coverage) {
    auto& palettes = views_[write_].palettes;
    if (palettes.size() > paletteCount_ * 2 + 8)
        palettes.resize(paletteCount_);
    // Keep glass, water, particles, lens effects and UI out of history.
    // Preserve the original depth attachment for all subsequent passes.
    material.use();
    material.set("writeMotion", 0);
    coverage.resolve(scene);
    auto& output = history_[write_];
    output.bind();
    glDisable(GL_DEPTH_TEST);
    glDepthMask(GL_FALSE);
    glBindVertexArray(screen_.id());
    filter_.use();
    scene.color(0);
    history_[write_ ^ 1].color(1);
    if (motion_)
        motion_->color(2);
    else {
        scene.color(2);
        coverage.sampleMotion(3);
    }
    filter_.set("source", 0);
    filter_.set("history", 1);
    filter_.set("motion", 2);
    filter_.set("motionSamples", 3);
    filter_.set("coverage", coverage_);
    filter_.set("age", int(std::min<uint64_t>(samples_, 16)));
    filter_.set("jitter", jitter_);
    glDrawArrays(GL_TRIANGLES, 0, 3);
    output.copyTo(scene, false);
    scene.bind();
    glDepthMask(GL_TRUE);
    glActiveTexture(GL_TEXTURE0);
    checkGL("temporal resolve");
}
size_t Temporal::bytes() const {
    return (motion_ ? motion_->bytes() : 0) + history_[0].bytes() + history_[1].bytes();
}
Json Temporal::describe() const {
    return {{"requested", true},
            {"enabled", true},
            {"supported", true},
            {"samples", samples_},
            {"coverage", coverage_},
            {"jitter", {jitter_.x, jitter_.y}},
            {"reset", reset_ ? Json(reset_) : Json(nullptr)},
            {"targetBytes", bytes()},
            {"tracked", tracked_},
            {"invalid", invalid_},
            {"skinned", skins_},
            {"paletteSplits", paletteSplits_},
            {"paletteUploads", paletteUploads_},
            {"paletteSnapshots", paletteCount_},
            {"paletteBytes", paletteBytes_},
            {"moving", moving_},
            {"morphChanges", morphChanges_}};
}
} // namespace ifscape::render

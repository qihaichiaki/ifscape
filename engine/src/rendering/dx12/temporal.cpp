#include "temporal.hpp"
#include "coverage.hpp"
#include "pipeline.hpp"
#include "rendering/camera_history.hpp"
#include "ScreenVS.dxil.hpp"
#include "TemporalPS.dxil.hpp"
#include "UpscalePS.dxil.hpp"

namespace ifscape::render::dx12 {
void Temporal::track(Scene& scene, Snapshot& next, const Snapshot& last) {
    const uint boneBase = uint(scene.bones.size()), shapeBase = uint(scene.shapes.size());
    next.bones = scene.bones;
    next.shapes = scene.shapes;
    next.items.clear();
    next.items.reserve(scene.opaque);
    motion_.clear();
    motion_.reserve(scene.opaque);
    tracked_ = moving_ = skins_ = shapes_ = 0;
    // A compacted draw number and an indirect placement number are both
    // transient. Match the source entity/primitive, then gather a placement
    // by its persistent stream index in the vertex shader.
    for (uint i = 0; i < scene.opaque; ++i) {
        const auto& item = scene.draws[i];
        const Key key{scene.owners[i], (uint64_t(item.indexView.y) << 32) | item.indexView.x, item.flags.w};
        MotionData stamp{item.object, Vec4(item.properties.y, item.detail.z, 1, 0), item.morph,
                         uint4(item.flags.z, 0, 0, 0)};
        if (key.owner)
            next.items.emplace(key, stamp);
        auto& prior = motion_.emplace_back(stamp);
        prior.surface.z = 0;
        if (age_ <= 1 || !key.owner)
            continue;
        auto old = last.items.find(key);
        if (old == last.items.end())
            continue;
        prior = old->second;
        // A refracted ray can skip the previous vertex fetch on rigid,
        // stationary geometry, including the bed below a shallow surface.
        prior.surface.w = prior.object != item.object || prior.skin.x != NoOffset || prior.morph.w || prior.surface.x ||
                                  item.properties.y || prior.surface.y != item.detail.z
                              ? 1.f
                              : 0.f;
        ++tracked_;
        if (prior.object != item.object)
            ++moving_;
        if (prior.skin.x != NoOffset) {
            ++skins_;
            prior.skin.x += boneBase;
        }
        if (prior.morph.w) {
            ++shapes_;
            for (int j = 0; j < 3; ++j)
                if (prior.morph[j] != NoOffset)
                    prior.morph[j] += shapeBase;
        }
    }
    if (skins_)
        scene.bones.insert(scene.bones.end(), last.bones.begin(), last.bones.end());
    if (shapes_)
        scene.shapes.insert(scene.shapes.end(), last.shapes.begin(), last.shapes.end());
}
bool Temporal::begin(const Context& c, Scene& scene, Viewport rect, Viewport display, int w, int h, bool continuous) {
    const auto& env = c.world.environment;
    const auto& camera = scene.display.camera;
    scaled_ = rect.width != display.width || rect.height != display.height;
    requested_ = env.temporalAA || scaled_;
    active_ = ((requested_ || camera.shutter > 0) && continuous) || scaled_;
    if (!active_) {
        shutter_.plan(camera.shutter, 0, w, h, false);
        rect_ = rect;
        age_ = 0;
        if (buffers_) {
            d_.retire(std::move(buffers_));
            for (auto& snap : snapshots_)
                snap = Snapshot{};
        }
        return false;
    }
    auto& pipeline = scaled_ ? upscale_ : filter_;
    if (requested_ && !pipeline) {
        Pass filter{shader(dxil_ScreenVS), scaled_ ? shader(dxil_UpscalePS) : shader(dxil_TemporalPS), hdrFormat};
        filter.second = Accumulation::signalFormat;
        pipeline = filter.build(d_);
    }
    const int outW = scaled_ ? display.width : w, outH = scaled_ ? display.height : h;
    const bool resize =
        !buffers_ || buffers_->velocity.width != w || buffers_->velocity.height != h ||
        bool(buffers_->aa) != requested_ ||
        (requested_ && (buffers_->aa->history[0].width != outW || buffers_->aa->history[0].height != outH));
    const auto& current = snapshots_[slot_];
    const bool repeated = tick_ == c.frame && current.delay == scene.display.delay;
    auto& frame = scene.state;
    const char* reason = nullptr;
    if (!continuous || !age_ || context_ != &c)
        reason = "scene";
    else if (coverage_ != env.samples)
        reason = "coverage";
    else if (resize || rect.width != rect_.width || rect.height != rect_.height || rect.x != rect_.x ||
             rect.y != rect_.y)
        reason = "resize";
    else if (c.frame < tick_ || c.frame - tick_ > 3 || (tick_ == c.frame && scene.display.delay > current.delay))
        reason = "gap";
    else if (cameraHistory::cut(current.camera, camera) || (repeated && current.vp != frame.vp))
        reason = "camera";
    if (resize) {
        auto buffers = std::make_shared<Surfaces>(d_, w, h, outW, outH, requested_);
        d_.retire(std::move(buffers_));
        buffers_ = std::move(buffers);
    }
    // Capturing a display instant twice must read the same history and
    // jitter. Distinct subframes within a tick advance independently.
    if (reason || !repeated) {
        reset_ = reason;
        age_ = reason ? 1 : age_ + 1;
        tick_ = c.frame;
        context_ = continuous ? &c : nullptr;
        rect_ = rect;
        slot_ ^= 1;
    }
    auto& next = snapshots_[slot_];
    coverage_ = env.samples;
    const auto& last = snapshots_[slot_ ^ 1];
    next.tick = c.frame;
    next.delay = scene.display.delay;
    const float interval = age_ > 1 ? float(c.frame - last.tick) + last.delay - next.delay : 0.f;
    shutter_.plan(camera.shutter, interval, outW, outH, scaled_ || !requested_);
    next.camera = camera;
    next.vp = frame.vp;
    next.wind = Vec3(env.wind, frame.eyeTime.w);
    next.breeze = {frame.breeze.x, frame.breeze.z};
    next.brushExtent = frame.brushExtent;
    frame.oldBrushExtent = last.brushExtent;
    std::copy(std::begin(frame.brushes), std::end(frame.brushes), next.brushes.begin());
    frame.breeze.y = last.breeze.x;
    frame.breeze.w = last.breeze.y;
    std::copy(last.brushes.begin(), last.brushes.end(), frame.oldBrushes);
    track(scene, next, last);
    frame.previousVP = last.vp;
    // Shadows, AO and the display filter can reduce samples only if the
    // radiance will actually be accumulated. Velocity alone is not enough.
    frame.previousWind = Vec4(last.wind, requested_ ? float(age_) : 0.f);
    jitter_ = !requested_ || age_ == 1
                  ? Vec2(0)
                  : cameraHistory::sequence[(age_ - 2) % std::size(cameraHistory::sequence)] / 32.f;
    if (coverage_ > 1 && !scaled_)
        jitter_ *= coverage_ == 4 ? .5f : .67f;
    frame.raster.z = jitter_.x;
    frame.raster.w = jitter_.y;
    frame.lens.z = requested_ ? env.temporalSharpness : 0.f;
    d_.cmd->SetGraphicsRootShaderResourceView(9, d_.put(motion_));
    return true;
}
void Temporal::resolve(Targets& targetsIn, uint raster, uint samples, GpuAddress frame) {
    auto* color = targetsIn.color.Get();
    const auto hdr = targetsIn.hdr.id();
    auto* cmd = d_.cmd.Get();
    auto& motion = buffers_->velocity;
    motion.read(d_);
    if (!requested_) {
        if (shutter_.active()) {
            d_.barrier(color, D3D12_RESOURCE_STATE_RENDER_TARGET, shaderRead);
            shutter_.render(frame, hdr, motion.view.id(), false);
            shutter_.copyBack(color);
        }
        return;
    }
    auto& aa = *buffers_->aa;
    auto& output = aa.history[slot_];
    const auto& previous = aa.history[slot_ ^ 1];
    d_.barrier(color, D3D12_RESOURCE_STATE_RENDER_TARGET, shaderRead);
    auto& signal = aa.signal[slot_];
    const CpuView target[] = {output.write(d_), signal.write(d_)};
    cmd->OMSetRenderTargets(2, target, false, nullptr);
    const uint args[] = {hdr, motion.view.id(), previous.view.id(), aa.signal[slot_ ^ 1].view.id(), raster, samples};
    cmd->SetGraphicsRoot32BitConstants(1, 6, args, 0);
    if (scaled_)
        d_.viewport({0, 0, output.width, output.height});
    cmd->SetPipelineState(scaled_ ? upscale_.Get() : filter_.Get());
    cmd->DrawInstanced(3, 1, 0, 0);
    signal.read(d_);
    d_.mark("temporal");
    if (scaled_) {
        // Keep the high-resolution opaque image intact for the next
        // render. Reuse the low-resolution target for premultiplied
        // translucency and particles, which have no motion vectors.
        output.read(d_);
        if (shutter_.active())
            shutter_.render(frame, output.view.id(), motion.view.id(), true);
        d_.barrier(color, shaderRead, D3D12_RESOURCE_STATE_RENDER_TARGET);
        d_.viewport(rect_);
        return;
    }
    if (shutter_.active()) {
        output.read(d_);
        d_.barrier(color, shaderRead, D3D12_RESOURCE_STATE_RENDER_TARGET);
        shutter_.render(frame, output.view.id(), motion.view.id(), false, targetsIn.rtv.cpu(0));
        return;
    }
    // Continue into a separate color image so glass and transient effects
    // cannot feed back into the next frame.
    d_.barrier(output.image.Get(), D3D12_RESOURCE_STATE_RENDER_TARGET, D3D12_RESOURCE_STATE_COPY_SOURCE);
    d_.barrier(color, shaderRead, D3D12_RESOURCE_STATE_COPY_DEST);
    cmd->CopyResource(color, output.image.Get());
    d_.barrier(color, D3D12_RESOURCE_STATE_COPY_DEST, D3D12_RESOURCE_STATE_RENDER_TARGET);
    d_.barrier(output.image.Get(), D3D12_RESOURCE_STATE_COPY_SOURCE, shaderRead);
}
size_t Temporal::bytes() const {
    if (!buffers_)
        return 0;
    return size_t(buffers_->velocity.width) * buffers_->velocity.height * 8 +
           (buffers_->aa ? size_t(buffers_->aa->history[0].width) * buffers_->aa->history[0].height * 20 : 0);
}
Json Temporal::stats() const {
    Json info = {{"supported", true},
                 {"requested", requested_},
                 {"enabled", active_ && requested_},
                 {"upscaling", scaled_},
                 {"inputSize", {rect_.width, rect_.height}},
                 {"outputSize",
                  {scaled_ ? buffers_->aa->history[0].width : rect_.width,
                   scaled_ ? buffers_->aa->history[0].height : rect_.height}}};
    if (active_) {
        info.update({{"samples", age_},
                     {"coverage", coverage_},
                     {"jitter", {jitter_.x, jitter_.y}},
                     {"tracked", tracked_},
                     {"moving", moving_},
                     {"skins", skins_},
                     {"morphs", shapes_},
                     {"invalid", motion_.size() - tracked_},
                     {"targetBytes", bytes()}});
        if (reset_)
            info["reset"] = reset_;
    }
    return info;
}
} // namespace ifscape::render::dx12

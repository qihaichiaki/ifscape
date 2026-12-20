#include "temporal.hpp"
#include "pipeline.hpp"
#include "rendering/camera_history.hpp"
#include "ScreenVS.dxil.hpp"
#include "TemporalPS.dxil.hpp"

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
bool Temporal::begin(const Context& c, Scene& scene, Viewport rect, int w, int h, bool continuous) {
    const auto& env = c.world.environment;
    const auto& camera = c.world.camera3d;
    requested_ = env.temporalAA;
    active_ = requested_ && continuous;
    if (!active_) {
        age_ = 0;
        if (buffers_) {
            d_.retire(std::move(buffers_));
            for (auto& snap : snapshots_)
                snap = Snapshot{};
        }
        return false;
    }
    if (!filter_) {
        Pass filter{shader(dxil_ScreenVS), shader(dxil_TemporalPS), hdrFormat};
        filter.second = Surfaces::signalFormat;
        filter_ = filter.build(d_);
    }
    const bool resize = !buffers_ || buffers_->velocity.width != w || buffers_->velocity.height != h;
    const auto& current = snapshots_[slot_];
    auto& frame = scene.state;
    const char* reason = nullptr;
    if (!age_ || context_ != &c)
        reason = "scene";
    else if (coverage_ != env.samples)
        reason = "coverage";
    else if (resize || rect.width != rect_.width || rect.height != rect_.height || rect.x != rect_.x ||
             rect.y != rect_.y)
        reason = "resize";
    else if (c.frame < tick_ || c.frame - tick_ > 3)
        reason = "gap";
    else if (cameraHistory::cut(current.camera, camera) || (tick_ == c.frame && current.vp != frame.vp))
        reason = "camera";
    if (resize) {
        auto buffers = std::make_shared<Surfaces>(d_, w, h);
        d_.retire(std::move(buffers_));
        buffers_ = std::move(buffers);
    }
    // Capturing a tick twice must read the same previous frame and jitter.
    if (reason || tick_ != c.frame) {
        reset_ = reason;
        age_ = reason ? 1 : age_ + 1;
        tick_ = c.frame;
        context_ = &c;
        rect_ = rect;
        slot_ ^= 1;
    }
    auto& next = snapshots_[slot_];
    coverage_ = env.samples;
    const auto& last = snapshots_[slot_ ^ 1];
    next.camera = camera;
    next.vp = frame.vp;
    next.wind = Vec3(env.wind, float(c.worldTime));
    track(scene, next, last);
    frame.previousVP = last.vp;
    frame.previousWind = Vec4(last.wind, float(age_));
    jitter_ = age_ == 1 ? Vec2(0) : cameraHistory::sequence[(age_ - 2) % std::size(cameraHistory::sequence)] / 32.f;
    if (coverage_ > 1)
        jitter_ *= coverage_ == 4 ? .5f : .67f;
    frame.raster.z = jitter_.x;
    frame.raster.w = jitter_.y;
    frame.lens.z = env.temporalSharpness;
    d_.cmd->SetGraphicsRootShaderResourceView(9, d_.put(motion_));
    return true;
}
void Temporal::resolve(ID3D12Resource* color, uint hdr) {
    auto* cmd = d_.cmd.Get();
    auto& motion = buffers_->velocity;
    auto& output = buffers_->history[slot_];
    const auto& previous = buffers_->history[slot_ ^ 1];
    motion.read(d_);
    d_.barrier(color, D3D12_RESOURCE_STATE_RENDER_TARGET, shaderRead);
    auto& signal = buffers_->signal[slot_];
    const CpuView target[] = {output.write(d_), signal.write(d_)};
    cmd->OMSetRenderTargets(2, target, false, nullptr);
    const uint args[] = {hdr, motion.view.id(), previous.view.id(), buffers_->signal[slot_ ^ 1].view.id()};
    cmd->SetGraphicsRoot32BitConstants(1, 4, args, 0);
    cmd->SetPipelineState(filter_.Get());
    cmd->DrawInstanced(3, 1, 0, 0);
    signal.read(d_);
    // Continue into a separate color image so glass and transient effects
    // cannot feed back into the next frame.
    d_.barrier(output.image.Get(), D3D12_RESOURCE_STATE_RENDER_TARGET, D3D12_RESOURCE_STATE_COPY_SOURCE);
    d_.barrier(color, shaderRead, D3D12_RESOURCE_STATE_COPY_DEST);
    cmd->CopyResource(color, output.image.Get());
    d_.barrier(color, D3D12_RESOURCE_STATE_COPY_DEST, D3D12_RESOURCE_STATE_RENDER_TARGET);
    d_.barrier(output.image.Get(), D3D12_RESOURCE_STATE_COPY_SOURCE, shaderRead);
}
size_t Temporal::bytes() const {
    return buffers_ ? size_t(buffers_->velocity.width) * buffers_->velocity.height * 28 : 0;
}
Json Temporal::stats() const {
    Json info = {{"supported", true}, {"requested", requested_}, {"enabled", active_}};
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

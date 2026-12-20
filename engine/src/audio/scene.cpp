#include "scene.hpp"
#include <algorithm>
#include <cmath>

namespace ifscape::audio {
namespace {
constexpr float fadeTime=.1f;
constexpr unsigned scanPeriod=3, rayPeriod=6, samplesPerStep=2;
float quantize(float v) { return std::round(v*1024)/1024; }
float unit(float v) { return std::clamp(quantize(v),0.f,1.f); }

// A box follows its full transform. Zero-scale animated parents temporarily
// collapse a volume rather than invalidating the listener or the whole scene.
float weight(const World& world,const std::string& id,const AcousticZone& zone) {
    const Vec3 p=glm::inverse(world.matrix(id))*Vec4(world.camera3d.eye,1);
    if (!(std::isfinite(p.x) && std::isfinite(p.y) && std::isfinite(p.z))) return 0;
    const Vec3 d=.5f*zone.size-glm::abs(p);
    const float depth=std::min({d.x,d.y,d.z});
    if (depth<0) return 0;
    if (!zone.fade) return 1;
    const float t=std::min(1.f,depth/zone.fade);
    return t*t*(3-2*t);
}
} // namespace

void AcousticScene::room(const World& world,Sound& sound) {
    const auto& zones=world.acousticZones();
    weights_.clear();
    for (const auto& [id,z]:zones) if (z.enabled) {
        const float w=weight(world,id,z);
        if (w>0) weights_.push_back({id,w,z.priority});
    }
    std::sort(weights_.begin(),weights_.end(),[](const Weight& a,const Weight& b) {
        return a.priority!=b.priority ? a.priority>b.priority : a.id<b.id;
    });
    float remaining=1, dry=1, wet=0, best=0;
    const Weight* winner=nullptr;
    // A priority group consumes up to the remaining coverage. Intersecting
    // peers share their contribution instead of relying on declaration order.
    for (size_t i=0;i<weights_.size();) {
        size_t end=i;
        float total=0;
        while (end<weights_.size() && weights_[end].priority==weights_[i].priority)
            total+=weights_[end++].weight;
        const float scale=remaining/std::max(1.f,total);
        remaining*=1-std::min(1.f,total);
        for (;i<end;++i) {
            auto& w=weights_[i];
            w.weight*=scale;
            const auto& z=zones.at(w.id);
            dry+=w.weight*(z.dry-1);
            wet+=w.weight*z.reverb.gain;
            const float rank=w.weight*(dominant_==w.id ? 1.15f : 1);
            if (rank>best) { best=rank; winner=&w; }
        }
    }
    dry_=unit(dry);
    // Blend the return continuously. Switch only the dominant decay profile
    // so a moving listener does not regenerate a convolution every update.
    Reverb next=winner ? zones.at(winner->id).reverb : room_;
    if (winner) dominant_=winner->id; else dominant_.clear();
    next.gain=unit(wet);
    if (next!=room_) {
        room_=next;
        if (!sound.manualRoom_) sound.setRoom(room_,.18f,dominant_);
    }
}

void AcousticScene::failed(Context& c,const std::string& file,const std::exception& e) {
    ++failures_;
    if (retry_.size()>=World::maxEmitters3D) retry_.erase(retry_.begin());
    retry_[file]=c.frame+60;
    lastError_=file+": "+e.what();
    c.warn("emitter3d: "+lastError_);
}

void AcousticScene::select(Context& c,Sound& sound) {
    struct Candidate {
        const Entity* entity;
        const Emitter3D* emitter;
        Vec3 point;
        float gain,pan,distance,rank;
    };
    std::array<Candidate,World::maxEmitters3D> candidates;
    const auto& world=c.world;
    inRange_=overBudget_=0;
    size_t bytes=0;
    loads_=deferred_=0;
    for (const auto& [id,e]:world.emitters3D()) {
        if (!e.enabled || !e.gain) continue;
        const auto& entity=world.get(id);
        const Vec3 p=entity.parent.empty()?entity.position:world.worldPoint(id,{});
        const float d=glm::distance(world.camera3d.eye,p);
        if (d>=e.range) continue;
        const auto [gain, direction] = cameraBalance(p, world.camera3d, e.gain, e.range);
        if (gain<1.f/1024) continue;
        const bool held=std::any_of(channels_.begin(),channels_.end(),
                                    [&](const auto& v){return v.instance==entity.instance && v.id==id;});
        candidates[inRange_++] = {&entity, &e, p, gain, direction.x, d, gain * (held ? 1.12f : 1.f)};
    }
    std::sort(candidates.begin(),candidates.begin()+inRange_,[](const Candidate& a,const Candidate& b) {
        if (a.emitter->priority!=b.emitter->priority) return a.emitter->priority>b.emitter->priority;
        if (a.rank!=b.rank) return a.rank>b.rank;
        return a.entity->id<b.entity->id;
    });

    std::array<const Candidate*,slots> selected{};
    unsigned count=0;
    float sum=0;
    for (unsigned i=0;i<inRange_ && count<slots;++i) {
        const auto& voice=candidates[i];
        const auto& file=voice.emitter->file;
        const auto retry=retry_.find(file);
        if (retry!=retry_.end()) {
            if (retry->second>c.frame) continue;
            retry_.erase(retry);
        }
        const bool shared=std::any_of(selected.begin(),selected.begin()+count,
                                       [&](const auto* s){return s->emitter->file==file;});
        if (!shared) {
            // Script-spawned media may require synchronous I/O. Let prepared,
            // lower-ranked voices keep playing while new files enter in batches.
            if (!sound.clips_.contains(file)) {
                if (loads_>=loadLimit) { ++deferred_; continue; }
                ++loads_;
                try { sound.preload(file); }
                catch (const std::exception& e) { failed(c,file,e); continue; }
            }
            const size_t cost=sound.clips_.at(file).frames*8;
            if (cost>byteLimit-bytes) { ++overBudget_; continue; }
            bytes+=cost;
        }
        selected[count++]=&voice;
        sum+=voice.gain;
    }
    level_=sum>.75f ? .75f/sum : 1.f;
    const auto matches=[](const Channel& v,const Candidate& s){
        return v.instance==s.entity->instance && v.id==s.entity->id && v.emitter.file==s.emitter->file;
    };
    // Keep phase and filter history for retained sources. A replacement
    // retires its own slot only. Manual loops never enter this slot range.
    for (unsigned i=0;i<slots;++i) {
        auto& v=channels_[i];
        if (v.id.empty()) continue;
        if (std::none_of(selected.begin(),selected.begin()+count,[&](const auto* s){return matches(v,*s);})) {
            sound.clearLoop(Audio::maxLoops+i,fadeTime,v.id);
            v={};
        }
    }
    for (unsigned i=0;i<count;++i) {
        const auto& s=*selected[i];
        auto it=std::find_if(channels_.begin(),channels_.end(),[&](const auto& v){return matches(v,s);});
        if (it==channels_.end()) {
            it=std::find_if(channels_.begin(),channels_.end(),[](const auto& v){return v.id.empty();});
            it->id=s.entity->id;
            it->instance=s.entity->instance;
        }
        auto& v=*it;
        const auto* root=s.entity;
        while (!root->parent.empty()) root=&world.get(root->parent);
        if (!v.sampled || v.ignore!=root->id || v.emitter.mask!=s.emitter->mask ||
            v.emitter.radius!=s.emitter->radius) {
            v.sampled=false;
            v.nextRay=0;
            v.blocked=s.emitter->mask ? 1.f : 0.f;
        }
        v.ignore=root->id;
        v.emitter=*s.emitter;
        v.point=s.point;
        v.gain=unit(s.gain*level_);
        v.pan=std::clamp(quantize(s.pan),-1.f,1.f);
        v.distance=s.distance;
        v.changed=true;
    }
}

void AcousticScene::step(Context& c,Sound& sound,bool startup) {
    const bool hasComponents=!c.world.emitters3D().empty() || !c.world.acousticZones().empty();
    if (!running_ && !hasComponents) return;
    // Reject bad media as part of scene startup, including distant voices.
    if (startup) for (const auto& [id,e]:c.world.emitters3D()) {
        sound.preload(e.file);
        if (sound.clips_.at(e.file).frames*8>byteLimit)
            throw std::invalid_argument(id+": emitter clip exceeds 48 MiB decoded, shorten the loop");
    }
    if (!running_ || !hasComponents || c.frame-scanned_>=scanPeriod) {
        scanned_=c.frame;
        used_=true;
        running_=hasComponents;
        room(c.world,sound);
        select(c,sound);
    }
    queries_=rays_=0;
    for (unsigned visited=0;visited<slots && queries_<samplesPerStep;++visited) {
        auto& v=channels_[cursor_];
        cursor_=(cursor_+1)%slots;
        if (v.id.empty() || !v.emitter.mask || v.nextRay>c.frame) continue;
        const float blocked=c.soundOcclusion(v.point,v.emitter.radius,v.ignore,v.emitter.mask);
        v.changed|=v.blocked!=blocked;
        v.blocked=blocked;
        v.sampled=true;
        v.nextRay=c.frame+rayPeriod;
        ++queries_;
        if (glm::distance(c.world.camera3d.eye,v.point)>.002f) rays_+=v.emitter.radius?3:1;
    }
    for (unsigned i=0;i<slots;++i) {
        auto& v=channels_[i];
        if (!v.changed) continue;
        v.changed=false;
        try {
            AudioMix mix{AudioBus::Effects, v.emitter.send, v.blocked, dry_};
            mix.direction = cameraBalance(v.point, c.world.camera3d, 1, v.emitter.range).direction;
            sound.setLoop(Audio::maxLoops + i, v.emitter.file, v.gain, v.pan, v.emitter.rate, fadeTime, mix, v.id);
        } catch (const std::runtime_error& e) {
            if (startup) throw;
            failed(c,v.emitter.file,e);
            v={};
        }
    }
}

Json AcousticScene::inspect(const Context& c,const Sound& sound) const {
    Json result={{"emitters",c.world.emitters3D().size()},{"zones",c.world.acousticZones().size()},
        {"scanned",scanned_},{"inRange",inRange_},{"queries",queries_},{"rays",rays_},
        {"voiceLimit",slots},{"rayLimit",samplesPerStep*3},{"bufferLimit",byteLimit},
        {"overBudget",overBudget_},{"gainScale",level_},{"loadLimit",loadLimit},
        {"loads",loads_},{"deferred",deferred_},
        {"dry",dry_},{"wet",sound.mixer_.room.gain},{"dominant",dominant_},
        {"roomOwner",sound.manualRoom_?"manual":dominant_.empty()?"outside":"zone"},{"failures",failures_}};
    if (failures_) result["lastError"]=lastError_;
    auto& weights=result["weights"]=Json::array();
    for (const auto& w:weights_) if (w.weight>0)
        weights.push_back({{"id",w.id},{"weight",w.weight},{"priority",w.priority}});
    auto& voices=result["voices"]=Json::array();
    size_t bytes=0;
    for (unsigned i=0;i<slots;++i) {
        const auto& v=channels_[i];
        if (v.id.empty()) continue;
        const auto same=[&](const auto& other){return other.emitter.file==v.emitter.file;};
        if (std::none_of(channels_.begin(),channels_.begin()+i,same))
            bytes+=sound.clips_.at(v.emitter.file).frames*8;
        voices.push_back({{"id",v.id},{"slot",Audio::maxLoops+i},{"file",v.emitter.file},
            {"position",{v.point.x,v.point.y,v.point.z}},{"distance",v.distance},{"priority",v.emitter.priority},
            {"gain",v.gain},{"pan",v.pan},{"send",v.emitter.send},{"rate",v.emitter.rate},
            {"occlusion",v.blocked},{"pending",v.emitter.mask && !v.sampled}});
    }
    result["bufferBytes"]=bytes;
    result["culled"]=inRange_-voices.size();
    return result;
}
} // namespace ifscape::audio

#include <ifscape/soundbank.hpp>
#include "soundbank.hpp"
#include "audio.hpp"
#include "runtime/runtime.hpp"

#include <algorithm>
#include <cmath>
#include <numeric>
#include <stdexcept>

namespace ifscape {
namespace {
using View = std::string_view;
template<class T> using Named = std::map<std::string,T,std::less<>>;
constexpr size_t maxManifest = 1024*1024, maxRefs = 4096, maxCooldowns = 1024;

void require(bool condition,const std::string& path,const std::string& reason) {
    if (!condition) throw std::invalid_argument(path+": "+reason);
}

void validPath(View file,const std::string& path,bool bank) {
    require(file.starts_with("assets/") && file.size()<=240 && file.find_first_of(":\\<>\"|?*")==View::npos &&
            std::none_of(file.begin(),file.end(),[](unsigned char ch){ return ch<32; }),
            path,"expected a project-relative path under assets/ (up to 240 UTF-8 bytes)");
    const auto suffix=assetExtension(file);
    require(bank ? file.ends_with(".sound.json") : suffix==".wav" || suffix==".ogg",
            path,bank?"expected a .sound.json bank":"expected a .wav or .ogg file");
    for (;;) {
        const auto part=file.substr(0,file.find('/'));
        require(!part.empty() && !part.starts_with('.') && !part.ends_with('.') && !part.ends_with(' ') &&
                part!="__pycache__",path,"invalid asset path component");
        if (part.size()==file.size()) return;
        file.remove_prefix(part.size()+1);
    }
}

void resolve(const Assets& data,const std::string& file,const std::string& path) {
    try {
        if (fs::is_regular_file(data.paths().resolve(file,true))) return;
    } catch (const std::exception& e) {
        throw std::invalid_argument(path+": "+e.what());
    }
    throw std::invalid_argument(path+": missing asset "+file);
}

Json readBank(Assets& data,const std::string& file) {
    validPath(file,file,true);
    resolve(data,file,file);
    const auto& bytes=data.bytes(file,maxManifest);
    // Reject duplicates before JSON object construction can hide a conflicting
    // layer, property or cue. Limit the parser as well as the resulting model.
    using Event = Json::parse_event_t;
    std::vector<std::set<std::string>> objects;
    size_t nodes=0;
    try {
        return Json::parse(bytes.begin(),bytes.end(),[&](int depth,Event kind,Json& value) {
            if (depth>16 || ++nodes>65536) throw std::invalid_argument("excessive sound bank nesting or size");
            if (kind==Event::object_start) objects.emplace_back();
            if (kind==Event::object_end) objects.pop_back();
            if (kind==Event::key && !objects.back().insert(value.get<std::string>()).second)
                throw std::invalid_argument("duplicate key "+value.dump());
            return true;
        });
    } catch (const std::exception& e) {
        throw std::invalid_argument(file+": "+e.what());
    }
}

void object(const Json& j,const std::string& path,size_t limit) {
    require(j.is_object() && j.size()<=limit,path,"expected an object with at most "+std::to_string(limit)+" entries");
}

void fields(const Json& j,const std::string& path,std::initializer_list<View> keys) {
    require(j.is_object(),path,"expected an object");
    for (const auto& [key,value]:j.items())
        require(std::find(keys.begin(),keys.end(),key)!=keys.end(),path+"/"+key,"unknown sound bank property");
}

void label(const std::string& key,const std::string& path) {
    require(!key.empty() && key.size()<=96 && key.find_first_of("/\\")==std::string::npos &&
            std::none_of(key.begin(),key.end(),[](unsigned char ch){ return ch<32; }),
            path,"expected a name of 1..96 UTF-8 bytes without slashes or control characters");
}

const Json& required(const Json& j,const char* key,const std::string& path) {
    require(j.contains(key),path+"/"+key,"required sound bank property");
    return j.at(key);
}

float number(const Json& j,const std::string& path,double low,double high) {
    const auto v=j.is_number()?j.get<double>():low-1;
    require(v>=low && v<=high,path,"expected a number in ["+std::to_string(low)+","+std::to_string(high)+"]");
    return float(v);
}

unsigned integer(const Json& j,const std::string& path,unsigned limit) {
    require(j.is_number_integer() && j.get<double>()>=0 && j.get<double>()<=limit,
            path,"expected an integer in [0,"+std::to_string(limit)+"]");
    return j.get<unsigned>();
}

struct Span {
    float a=1,b=1;
    float at(float t) const { return a+(b-a)*t; }
};

Span span(const Json& j,const std::string& path,double low,double high,bool ascending=true) {
    if (!j.is_array()) {
        const float v=number(j,path,low,high);
        return {v,v};
    }
    require(j.size()==2,path,"expected a number or a pair");
    Span result{number(j[0],path+"/0",low,high),number(j[1],path+"/1",low,high)};
    require(!ascending || j[0].get<double>()<=j[1].get<double>(),path,"expected an ascending range");
    return result;
}

AudioMix route(const Json& j,const std::string& path,AudioMix current) {
    if (j.contains("bus")) {
        const auto& bus=j.at("bus");
        if (bus=="music") current.bus=AudioBus::Music;
        else if (bus=="ui") current.bus=AudioBus::UI;
        else if (bus=="dialogue") current.bus=AudioBus::Dialogue;
        else if (bus=="effects") current.bus=AudioBus::Effects;
        else require(false,path+"/bus","expected effects, music, dialogue or ui");
    }
    if (j.contains("send")) current.send=number(j.at("send"),path+"/send",0,1);
    return current;
}

// File order and timbre use separate streams. A new surface, an intervening
// unrelated cue or a gain edit cannot change the order of another pool.
struct Random {
    uint32_t state;
    void mix(View name) {
        for (unsigned char c:name) state=(state^c)*16777619u;
        state*=16777619u;
    }
    uint32_t next() {
        auto v=(state+=0x9e3779b9u);
        v=(v^(v>>16))*0x21f0aaadu;
        v=(v^(v>>15))*0x735a2d97u;
        return v^(v>>15);
    }
    size_t index(size_t n) { return size_t((uint64_t(next())*n)>>32); }
    float sample(Span s) { return s.a==s.b?s.a:s.at(float(next()>>8)*(1.f/16777216)); }
};

struct Settings {
    Span gain,rate;
    AudioMix mix;
    float range=18,panScale=1;
    unsigned cooldown{};
    bool sequence{};
};

struct Pool : Settings {
    Random order{},tone{};
    std::vector<std::string> files;
    std::vector<size_t> bag;
    size_t cursor{},last=SIZE_MAX;
    size_t draw() {
        if (sequence) {
            last=cursor;
            cursor=(cursor+1)%files.size();
            return last;
        }
        if (!cursor) {
            for (size_t i=bag.size();i>1;--i) std::swap(bag[i-1],bag[order.index(i)]);
            if (bag.size()>1 && bag.front()==last) std::swap(bag.front(),bag[1+order.index(bag.size()-1)]);
        }
        last=bag[cursor];
        cursor=(cursor+1)%bag.size();
        return last;
    }
};

struct Cue {
    Pool base;
    Named<Pool> surfaces;
};
struct Layer {
    std::string file;
    unsigned slot{};
    Span gain;
    float rate=1;
    AudioMix mix{AudioBus::Music};
    bool restart{};
};
struct Arrangement {
    float fade=.4f;
    Named<Layer> layers;
};
struct Library {
    Named<Cue> cues;
    Named<Arrangement> scenes;
    Named<std::string> dependencies;
    size_t refs{};

    std::string media(const Json& j,const std::string& path) {
        require(j.is_string(),path,"expected an audio file path");
        const auto file=j.get<std::string>();
        validPath(file,path,false);
        require(++refs<=maxRefs,path,"sound bank exceeds 4096 media references");
        dependencies.emplace(file,path);
        return file;
    }

    Pool pool(const Json& j,const std::string& path,Random seed,const Settings* parent=nullptr) {
        if (parent) fields(j,path,{"files","mode","gain","rate","range","panScale","bus","send","cooldown"});
        else fields(j,path,{"files","mode","gain","rate","range","panScale","bus","send","cooldown","surfaces"});
        Pool result;
        if (parent) static_cast<Settings&>(result)=*parent;
        result.order=seed;
        result.tone={seed.state^0x4d8e3e23u};
        result.mix=route(j,path,result.mix);
        if (j.contains("gain")) result.gain=span(j.at("gain"),path+"/gain",0,1);
        if (j.contains("rate")) result.rate=span(j.at("rate"),path+"/rate",.25,4);
        if (j.contains("range")) result.range=number(j.at("range"),path+"/range",.001,1e6);
        if (j.contains("panScale")) result.panScale=number(j.at("panScale"),path+"/panScale",0,1);
        if (j.contains("cooldown")) result.cooldown=integer(j.at("cooldown"),path+"/cooldown",36000);
        if (j.contains("mode")) {
            const auto& mode=j.at("mode");
            require(mode=="sequence" || mode=="shuffle",path+"/mode","expected shuffle or sequence");
            result.sequence=mode=="sequence";
        }
        const auto& files=required(j,"files",path);
        if (files.is_array()) {
            require(!files.empty() && files.size()<=64,path+"/files","expected 1..64 audio files");
            std::set<std::string> unique;
            for (size_t i=0;i<files.size();++i) {
                const auto at=path+"/files/"+std::to_string(i);
                auto file=media(files[i],at);
                require(unique.insert(file).second,at,"duplicate variant "+file);
                result.files.push_back(std::move(file));
            }
        } else result.files.push_back(media(files,path+"/files"));
        result.bag.resize(result.files.size());
        std::iota(result.bag.begin(),result.bag.end(),size_t{0});
        return result;
    }

    Library(const Json& j,const std::string& source,uint32_t seed) {
        fields(j,source,{"version","events","scenes"});
        if (j.contains("version")) require(j.at("version").is_number_integer() && j.at("version")==1,
                                           source+"/version","expected sound bank version 1");
        if (j.contains("events")) {
            const auto& events=j.at("events");
            object(events,source+"/events",512);
            for (const auto& [id,item]:events.items()) {
                const auto path=source+"/events/"+id;
                label(id,path);
                Random random{seed^2166136261u};
                random.mix(id);
                auto& cue=cues[id];
                cue.base=pool(item,path,random);
                if (!item.contains("surfaces")) continue;
                const auto& surfaces=item.at("surfaces");
                object(surfaces,path+"/surfaces",64);
                for (const auto& [name,branch]:surfaces.items()) {
                    const auto where=path+"/surfaces/"+name;
                    label(name,where);
                    auto other=random;
                    other.mix(name);
                    cue.surfaces.emplace(name,pool(branch,where,other,&cue.base));
                }
            }
        }
        if (j.contains("scenes")) {
            const auto& list=j.at("scenes");
            object(list,source+"/scenes",128);
            for (const auto& [id,item]:list.items()) {
                const auto path=source+"/scenes/"+id;
                label(id,path);
                fields(item,path,{"fade","layers"});
                auto& scene=scenes[id];
                if (item.contains("fade")) scene.fade=number(item.at("fade"),path+"/fade",0,60);
                const auto& layers=required(item,"layers",path);
                object(layers,path+"/layers",Audio::maxLoops);
                require(!layers.empty(),path+"/layers","expected at least one layer");
                std::array<std::string,Audio::maxLoops> used{};
                for (const auto& [name,values]:layers.items()) {
                    const auto where=path+"/layers/"+name;
                    label(name,where);
                    fields(values,where,{"file","slot","gain","rate","restart","bus","send"});
                    auto& layer=scene.layers[name];
                    layer.file=media(required(values,"file",where),where+"/file");
                    layer.slot=integer(required(values,"slot",where),where+"/slot",Audio::maxLoops-1);
                    require(used[layer.slot].empty(),where+"/slot","loop slot already assigned to "+used[layer.slot]);
                    used[layer.slot]=name;
                    layer.mix=route(values,where,layer.mix);
                    if (values.contains("gain")) layer.gain=span(values.at("gain"),where+"/gain",0,1,false);
                    if (values.contains("rate")) layer.rate=number(values.at("rate"),where+"/rate",.25,4);
                    if (values.contains("restart")) {
                        require(values.at("restart").is_boolean(),where+"/restart","expected a boolean");
                        layer.restart=values.at("restart").get<bool>();
                    }
                }
            }
        }
        require(!cues.empty() || !scenes.empty(),source,"expected at least one event or scene");
    }
};

template<class T>
auto& lookup(T& names,View id,View kind,const std::string& file) {
    auto it=names.find(id);
    if (it==names.end()) throw std::invalid_argument(file+": unknown "+std::string(kind)+" '"+std::string(id)+"'");
    return *it;
}

void bounded(float v,float low,float high,const char* field) {
    if (!(v>=low && v<=high)) throw std::invalid_argument(std::string("invalid sound ")+field);
}

// Legacy playback remains unchanged. Label only a new trace entry created by
// this call, never a previous cue when loop deduplication or the trace cap hit.
class Tags {
#ifndef IFSCAPE_RELEASE
    Sound::Trace* trace{};
    size_t count{};
#endif
public:
    explicit Tags([[maybe_unused]] Audio& audio) {
#ifndef IFSCAPE_RELEASE
        if (auto* backend=dynamic_cast<Sound*>(&audio)) trace=backend->trace;
        if (trace) count=trace->events.size();
#endif
    }
    Json* event([[maybe_unused]] const std::string& file) const {
#ifndef IFSCAPE_RELEASE
        if (trace && trace->events.size()>count) {
            auto& result=trace->events.back();
            result["soundBank"]=file;
            return &result;
        }
#endif
        return nullptr;
    }
    void layer(const std::string& file,const std::string& scene,const std::string& name) const {
        if (auto* item=event(file)) {
            (*item)["soundScene"]=scene;
            (*item)["soundLayer"]=name;
        }
    }
};
} // namespace

void audio::validateClipPath(std::string_view file) { validPath(file,"file",false); }

void audio::expandSoundBanks(Assets& documents,Json& preload) {
    std::set<std::string> banks;
    for (const auto& entry:preload) if (entry.is_string()) {
        const auto& name=entry.get_ref<const std::string&>();
        if (name.ends_with(".sound.json")) banks.insert(name);
    }
    if (banks.empty()) return;
    std::set<std::string> media;
    for (const auto& file:banks) {
        Library model(readBank(documents,file),file,0);
        for (const auto& [name,where]:model.dependencies)
            if (media.insert(name).second) resolve(documents,name,where);
    }
    for (const auto& entry:preload) if (entry.is_string()) media.erase(entry.get_ref<const std::string&>());
    for (const auto& name:media) preload.push_back(name);
}

struct SoundBank::Impl : Library {
    const std::string file;
    std::string active;
    float intensity{};
    std::array<float,Audio::maxLoops> levels{};
    using Key = std::pair<std::string,std::string>;
    std::map<Key,uint64_t> until;
    uint64_t played{},cooling{},distant{},muted{},limited{},fallbacks{};
    struct {
        const std::string *cue{},*media{};
        std::string surface,emitter;
        bool fallback{};
        const char* reason{};
        size_t variant{};
        uint64_t frame{};
        float gain{},pan{},rate{};
    } last;

    Impl(const Json& j,const std::string& name,uint32_t seed) : Library(j,name,seed),file(name) {}

    void stopLayer(Context& c,const std::string& name,unsigned slot,float fade) const {
        Tags tags(c.audio);
        c.audio.stopLoop(slot,fade);
        tags.layer(file,active,name);
    }
    void target(Context& c,const std::string& name,const Layer& layer,float gain,float fade,bool entering) {
        if (!entering && levels[layer.slot]==gain) return;
        Tags tags(c.audio);
        c.audio.loop(layer.slot,layer.file,gain,0,layer.rate,fade,layer.mix);
        levels[layer.slot]=gain;
        tags.layer(file,active,name);
    }

    bool emit(Context& c,View event,const SoundOptions& opts) {
        auto& [id,cue]=lookup(cues,event,"sound event",file);
        bounded(opts.gain,0,4,"gain multiplier (0..4)");
        bounded(opts.rate,.25f,4,"rate multiplier (0.25..4)");
        bounded(opts.pan,-1,1,"pan (-1..1)");
        bounded(opts.occlusion,0,1,"occlusion (0..1)");
        if (opts.emitter.size()>128 || opts.floor.size()>256 || opts.surface.size()>96)
            throw std::invalid_argument("oversized sound emitter, floor or surface");

        View surface=opts.surface;
        if (surface.empty() && !opts.floor.empty()) {
            if (const auto* floor=c.world.find(opts.floor); floor && floor->properties.contains("surface")) {
                const auto& value=floor->properties.at("surface");
                if (!value.is_string() || value.get_ref<const std::string&>().size()>96)
                    throw std::invalid_argument(opts.floor+"/properties/surface: expected a short surface name");
                surface=value.get_ref<const std::string&>();
            }
        }
        const auto branch=cue.surfaces.find(surface);
        auto& pool=branch==cue.surfaces.end()?cue.base:branch->second;
        float level=opts.gain,pan=opts.pan;
        auto mix = pool.mix;
        if (opts.position) {
            const auto [gain, direction] = audio::cameraBalance(*opts.position, c.world.camera3d, level, pool.range);
            level=gain;
            pan = std::clamp(pan + pool.panScale * direction.x, -1.f, 1.f);
            if (pool.panScale > 0) {
                const Vec3 aim{pan, direction.y, direction.z};
                mix.direction = aim / std::max(1.f, glm::length(aim));
            }
        }
        last.cue=&id;
        last.frame=c.frame;
        last.surface=surface;
        last.fallback=!surface.empty() && branch==cue.surfaces.end();
        last.emitter=opts.emitter;
        last.media=nullptr;
        last.gain=0;
        if (last.fallback) ++fallbacks;
        if (!opts.gain || !pool.gain.b) { ++muted; last.reason="muted"; return false; }
        if (level<=0) { ++distant; last.reason="distance"; return false; }

        if (pool.cooldown || !until.empty()) {
            Key key{id,opts.emitter};
            const auto found=until.find(key);
            if (found!=until.end() && c.frame<found->second) {
                ++cooling; last.reason="cooldown"; return false;
            }
            if (pool.cooldown) {
                if (until.size()>=maxCooldowns)
                    std::erase_if(until,[&](const auto& item){ return item.second<=c.frame; });
                if (until.size()>=maxCooldowns) { ++limited; last.reason="capacity"; return false; }
                until[std::move(key)]=c.frame+pool.cooldown;
            }
        }
        const auto variant=pool.draw();
        const auto& media=pool.files[variant];
        const float gain=std::min(1.f,level*pool.tone.sample(pool.gain));
        const float rate=std::clamp(opts.rate*pool.tone.sample(pool.rate),.25f,4.f);
        mix.occlusion=opts.occlusion;
        Tags tags(c.audio);
        c.audio.play(media,gain,pan,rate,mix);
        ++played;
        last.reason="played";
        last.media=&media;
        last.variant=variant+1;
        last.gain=gain;
        last.pan=pan;
        last.rate=rate;
        if (auto* entry=tags.event(file)) {
            (*entry)["cue"]=id;
            (*entry)["variant"]=variant+1;
            if (!last.surface.empty()) (*entry)["surface"]=last.surface;
            if (last.fallback) (*entry)["fallback"]=true;
            if (!last.emitter.empty()) (*entry)["emitter"]=last.emitter;
        }
        return true;
    }
};

SoundBank::SoundBank()=default;
SoundBank::~SoundBank()=default;
SoundBank::SoundBank(SoundBank&&) noexcept=default;
SoundBank& SoundBank::operator=(SoundBank&&) noexcept=default;

void SoundBank::replace(Context& c,const Json& manifest,const std::string& file) {
    auto next=std::make_unique<Impl>(manifest,file,c.seed);
    if (auto* backend=dynamic_cast<Sound*>(&c.audio)) {
        for (const auto& [name,where]:next->dependencies) {
            if (c.session_) resolve(*c.session_->assets,name,where);
            try { backend->preload(name); }
            catch (const std::exception& e) { throw std::invalid_argument(where+": "+e.what()); }
        }
    }
    stop(c);
    impl_=std::move(next);
}

void SoundBank::load(Context& c,const std::string& file) {
    if (!c.session_) throw std::logic_error("sound bank file loading requires an active runtime");
    replace(c,readBank(*c.session_->data,file),file);
}

void SoundBank::define(Context& c,const Json& manifest) {
    replace(c,manifest,"<memory>");
}

bool SoundBank::play(Context& c,std::string_view event,const SoundOptions& opts) {
    if (!impl_) throw std::logic_error("load a sound bank before playing cues");
    return impl_->emit(c,event,opts);
}

float SoundBank::lastGain() const {
    return impl_?impl_->last.gain:0;
}

void SoundBank::prepare(Context& c,std::string_view name) const {
    if (!impl_) throw std::logic_error("load a sound bank before preparing a scene");
    const auto& [id,scene]=lookup(impl_->scenes,name,"sound scene",impl_->file);
    std::set<std::string> seen;
    for (const auto& [key,layer]:scene.layers) {
        if (!seen.insert(layer.file).second) continue;
        Tags tags(c.audio);
        c.audio.prepare(layer.file);
        tags.layer(impl_->file,id,key);
    }
}

void SoundBank::scene(Context& c,std::string_view name,float intensity,float fade) {
    if (!impl_) throw std::logic_error("load a sound bank before starting a scene");
    auto& bank=*impl_;
    const auto& [id,scene]=lookup(bank.scenes,name,"sound scene",bank.file);
    const bool entering=id!=bank.active;
    bounded(intensity,0,1,"scene intensity (0..1)");
    if (fade==-1) fade=entering?scene.fade:.08f;
    bounded(fade,0,60,"scene fade (0..60)");
    if (entering && !bank.active.empty()) {
        std::array<const Layer*,Audio::maxLoops> targets{};
        for (const auto& [key,layer]:scene.layers) targets[layer.slot]=&layer;
        for (const auto& [key,old]:bank.scenes.at(bank.active).layers) {
            const auto* next=targets[old.slot];
            // Different files cross-fade automatically. Explicitly stop only
            // absent layers and same-file layers requesting a new downbeat.
            if (!next || (next->restart && next->file==old.file))
                bank.stopLayer(c,key,old.slot,fade);
        }
    }
    bank.active=id;
    bank.intensity=intensity;
    for (const auto& [key,layer]:scene.layers)
        bank.target(c,key,layer,layer.gain.at(intensity),fade,entering);
}

void SoundBank::layer(Context& c,std::string_view name,float gain,float fade) {
    if (!impl_ || impl_->active.empty()) throw std::logic_error("start a sound scene before adjusting its layers");
    auto& bank=*impl_;
    bounded(gain,0,1,"layer gain (0..1)");
    bounded(fade,0,60,"layer fade (0..60)");
    const auto& [key,layer]=lookup(bank.scenes.at(bank.active).layers,name,"sound layer",bank.file);
    bank.target(c,key,layer,gain,fade,false);
}

void SoundBank::stop(Context& c,float fade) {
    bounded(fade,0,60,"scene fade (0..60)");
    if (!impl_ || impl_->active.empty()) return;
    auto& bank=*impl_;
    for (const auto& [key,layer]:bank.scenes.at(bank.active).layers)
        bank.stopLayer(c,key,layer.slot,fade);
    bank.active.clear();
    bank.intensity=0;
}

Json SoundBank::inspect() const {
    if (!impl_) return Json::object();
    const auto& bank=*impl_;
    Json events=Json::array(),scenes=Json::array(),layers=Json::object();
    for (const auto& [id,cue]:bank.cues) events.push_back(id);
    for (const auto& [id,scene]:bank.scenes) scenes.push_back(id);
    if (!bank.active.empty()) {
        for (const auto& [name,layer]:bank.scenes.at(bank.active).layers)
            layers[name]={{"file",layer.file},{"slot",layer.slot},{"gain",bank.levels[layer.slot]}};
    }
    Json result={{"file",bank.file},{"events",std::move(events)},{"scenes",std::move(scenes)},
                 {"scene",bank.active},{"intensity",bank.intensity},{"layers",std::move(layers)},
                 {"files",bank.dependencies.size()},{"played",bank.played},{"fallbacks",bank.fallbacks},
                 {"skipped",{{"cooldown",bank.cooling},{"muted",bank.muted},
                             {"distance",bank.distant},{"capacity",bank.limited}}}};
    const auto& last=bank.last;
    if (last.cue) {
        auto& info=result["last"];
        info={{"cue",*last.cue},{"frame",last.frame},{"reason",last.reason}};
        if (!last.surface.empty()) info["surface"]=last.surface;
        if (last.fallback) info["fallback"]=true;
        if (!last.emitter.empty()) info["emitter"]=last.emitter;
        if (last.media) {
            info["file"]=*last.media;
            info["variant"]=last.variant;
            info["gain"]=last.gain;
            info["pan"]=last.pan;
            info["rate"]=last.rate;
        }
    }
    return result;
}
} // namespace ifscape

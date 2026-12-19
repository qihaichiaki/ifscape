#include "gamepads.hpp"
#ifndef IFSCAPE_RELEASE
#include "replay/recording.hpp"
#endif
#include <algorithm>
#include <cmath>
#include <stdexcept>

namespace ifscape {
namespace {
// W3C Standard Gamepad button indices. The trigger bits come from the two
// analog values, giving digital controls identical thresholds on both hosts.
constexpr std::array<std::string_view,17> names{
    "A","B","X","Y","LB","RB","LT","RT","BACK","START","LS","RS","UP","DOWN","LEFT","RIGHT","GUIDE"};
constexpr uint32_t ltBit=1u<<6,rtBit=1u<<7,stickL=1u<<17,stickR=1u<<18;
constexpr uint32_t digital=((1u<<names.size())-1)&~(ltBit|rtBit);

Json buttons(uint32_t mask) {
    auto result=Json::array();
    for (size_t i=0;i<names.size();++i) if (mask&(1u<<i)) result.push_back(names[i]);
    return result;
}
float clean(float x) { return std::isfinite(x)?std::clamp(x,-1.f,1.f):0.f; }
float quantize(float x) { return std::round(x*1024.f)/1024.f; }
Vec2 stick(float x,float y) {
    const Vec2 v(clean(x),clean(y));
    const float length=glm::length(v);
    constexpr float dead=.2f;
    if (length<=dead) return Vec2(0);
    const Vec2 p=v*((std::min(1.f,length)-dead)/((1.f-dead)*length));
    Vec2 result(quantize(p.x),quantize(p.y));
    // Stay inside the disk even at the corners of the quantization grid.
    if (glm::dot(result,result)>1.f) {
        auto& peak=std::abs(result.x)>std::abs(result.y)?result.x:result.y;
        peak-=std::copysign(1.f/1024.f,peak);
    }
    return result;
}
float trigger(float x) {
    constexpr float dead=.08f;
    return quantize(std::max(0.f,clean(x)-dead)/(1.f-dead));
}

#ifndef IFSCAPE_RELEASE
Json event(unsigned player,const Gamepad& pad,uint32_t mask) {
    Json step={{"op","pad"}};
    if (player!=1) step["player"]=player;
    if (!pad.connected) step["connected"]=false;
    if (mask&digital) step["buttons"]=buttons(mask&digital);
    if (pad.left!=Vec2(0)) step["left"]={pad.left.x,pad.left.y};
    if (pad.right!=Vec2(0)) step["right"]={pad.right.x,pad.right.y};
    if (pad.lt) step["lt"]=pad.lt;
    if (pad.rt) step["rt"]=pad.rt;
    return step;
}
float axis(const Json& value,float low) {
    if (!value.is_number() || !(value>=low && value<=1))
        throw std::invalid_argument("pad stick components require [-1,1] and triggers [0,1]");
    return value.get<float>();
}
Vec2 pair(const Json& value) {
    if (!value.is_array() || value.size()!=2) throw std::invalid_argument("pad stick needs [x,y]");
    Vec2 p(axis(value[0],-1),axis(value[1],-1));
    const float length=glm::length(p);
    return length>1.000001f?p/length:p;
}
struct Step {
    Gamepad pad;
    uint32_t mask{};
    unsigned player=1;
    explicit Step(const Json& step) {
        if (!step.is_object() || step.value("op","")!="pad") throw std::invalid_argument("expected pad step");
        pad.connected=step.value("connected",true);
        for (const auto& [key,value]:step.items()) {
            if (key=="op" || key=="connected") continue;
            if (key=="player") {
                if (!value.is_number_integer() || value<1 || value>Input::maxGamepads)
                    throw std::invalid_argument("pad player must be an integer in 1..4");
                player=value.get<unsigned>();
            } else if (!pad.connected) throw std::invalid_argument("disconnected pad cannot have controls");
            else if (key=="lt") pad.lt=axis(value,0);
            else if (key=="rt") pad.rt=axis(value,0);
            else if (key=="left") pad.left=pair(value);
            else if (key=="right") pad.right=pair(value);
            else if (key=="buttons") {
                if (!value.is_array() || value.size()>names.size())
                    throw std::invalid_argument("expected an array of pad buttons");
                for (const auto& name:value) {
                    const auto it=std::find(names.begin(),names.end(),name.get_ref<const std::string&>());
                    if (it==names.end()) throw std::invalid_argument("unknown pad button");
                    const uint32_t bit=1u<<(it-names.begin());
                    if (mask&bit) throw std::invalid_argument("duplicate pad button");
                    mask|=bit;
                }
            } else throw std::invalid_argument("unknown pad field: "+key);
        }
        if (((mask & ltBit) && step.contains("lt")) || ((mask & rtBit) && step.contains("rt")))
            throw std::invalid_argument("specify each pad trigger only once");
        if (mask & ltBit) pad.lt=1;
        if (mask & rtBit) pad.rt=1;
    }
};
#endif
} // namespace

const Gamepad& Input::gamepad(unsigned player) const {
    if (!player || player>maxGamepads) throw std::invalid_argument("gamepad player out of range (1..4)");
    return pads_[player-1];
}
Json Gamepad::toJson() const {
    return {{"connected",connected},{"left",{left.x,left.y}},{"right",{right.x,right.y}},
            {"lt",lt},{"rt",rt},{"buttons",buttons(buttons_)}};
}

Gamepad Gamepads::sample(const Raw& raw,Seat& seat,bool resuming) {
    Gamepad pad;
    pad.connected=true;
    pad.left=stick(raw.lx,raw.ly);
    pad.right=stick(raw.rx,raw.ry);
    pad.lt=trigger(raw.lt);
    pad.rt=trigger(raw.rt);
    // On focus return, individually re-arm controls as they come to rest.
    uint32_t active=raw.buttons&digital;
    if (pad.left!=Vec2(0)) active|=stickL;
    if (pad.right!=Vec2(0)) active|=stickR;
    if (pad.lt) active|=ltBit;
    if (pad.rt) active|=rtBit;
    seat.blocked=resuming?active:seat.blocked&active;
    if (seat.blocked&stickL) pad.left=Vec2(0);
    if (seat.blocked&stickR) pad.right=Vec2(0);
    if (seat.blocked & ltBit) pad.lt=0;
    if (seat.blocked & rtBit) pad.rt=0;
    pad.buttons_=raw.buttons&digital&~seat.blocked;
    return pad;
}
void Gamepads::apply(Input& input,unsigned player,Gamepad value,Json* changes) {
    auto& old=input.pads_[player-1];
    if (value.lt>=((old.buttons_ & ltBit)?.45f:.55f)) value.buttons_|=ltBit;
    if (value.rt>=((old.buttons_ & rtBit)?.45f:.55f)) value.buttons_|=rtBit;
    if (value==old) return;
#ifndef IFSCAPE_RELEASE
    if (changes) {
        changes->push_back(event(player,value,value.buttons_));
        return;
    }
    if (input.recording_) input.recording_->push(event(player,value,value.buttons_));
#else
    (void)changes;
#endif
    const auto diff=old.buttons_^value.buttons_;
    if (diff) {
        const std::string prefix=player==1?"PAD:":"PAD"+std::to_string(player)+":";
        // A device sample is atomic. If two buttons share an action, changing
        // hand from one to the other must not create a release/press pair.
        for (const bool down:{true,false}) for (size_t i=0;i<names.size();++i) {
            const uint32_t bit=1u<<i;
            if ((diff&bit) && bool(value.buttons_&bit)==down)
                input.changeKey(prefix+std::string(names[i]),keySource,down,false);
        }
    }
    old=value;
}
void Gamepads::poll(Input& input,const Devices& devices,Json* changes) {
    std::array<bool,std::tuple_size_v<Devices>> taken{};
    for (const auto& seat:seats_)
        if (seat.device>=0 && devices[seat.device].connected) taken[seat.device]=true;
    for (unsigned i=0;i<seats_.size();++i) {
        auto& seat=seats_[i];
        const bool assigned=seat.device>=0;
        // The simulation may have consumed clear() during an extended blur,
        // or changed scenes while an old button was still physically held.
        const bool reset=assigned && !input.gamepad(i+1).connected;
        if (assigned && !devices[seat.device].connected) seat={};
        if (seat.device<0) {
            for (size_t j=0;j<devices.size();++j) if (devices[j].connected && !taken[j]) {
                seat.device=int(j);
                taken[j]=true;
                break;
            }
        }
        if (seat.device>=0)
            apply(input,i+1,sample(devices[seat.device],seat,resuming_ || reset || input.cancelled()),changes);
        else if (assigned) apply(input,i+1,{},changes);
    }
    resuming_=false;
}
#ifndef IFSCAPE_RELEASE
void Gamepads::replay(Input& input,const Json& step) {
    // Captured controls are already filtered. Preserve even a tiny deliberate
    // movement near the inner edge of a physical stick's dead zone.
    Step parsed(step);
    parsed.pad.buttons_=parsed.mask&digital;
    apply(input,parsed.player,parsed.pad,nullptr);
}
void Gamepads::validate(const Json& step) { (void)Step(step); }
#endif
} // namespace ifscape

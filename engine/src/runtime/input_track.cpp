#include <ifscape/input_track.hpp>
#include "gamepads.hpp"
#include <algorithm>
#include <cmath>
#include <stdexcept>

namespace ifscape {
namespace {
void fields(const Json& value,std::initializer_list<std::string_view> allowed) {
    for (const auto& [name,v]:value.items())
        if (name!="op" && std::find(allowed.begin(),allowed.end(),name)==allowed.end())
            throw std::invalid_argument("unexpected field "+name);
}
const std::string& button(const Json& value) {
    const auto& key=value.get_ref<const std::string&>();
    if (key.empty() || key.size()>96 || key.find('\0')!=key.npos)
        throw std::invalid_argument("expected key or button of 1..96 bytes");
    return key;
}
void applyChange(Input& input,const Json& step) {
    const auto& op=step.at("op");
    if (op=="key") input.key(step.at("key").get_ref<const std::string&>(),step.at("down").get<bool>());
    else if (op=="clear") input.clear();
    else if (op=="pad") Gamepads::replay(input,step);
    else {
        input.move({step.at("x").get<float>(),step.at("y").get<float>()});
        if (step.contains("button")) input.button(step.at("button").get_ref<const std::string&>(),step.at("down").get<bool>());
        input.scroll(step.value("wheel",0.f));
    }
}
} // namespace

size_t InputTrack::commandCount(const Json& recording) {
    const auto& steps=recording.is_object()?recording.at("steps"):recording;
    const auto* initial=recording.contains("initial")?&recording.at("initial"):nullptr;
    if (!steps.is_array() || steps.empty() || (initial && !initial->is_array()))
        throw std::invalid_argument("expected non-empty steps and optional initial controls");
    return steps.size()+(initial?initial->size():0);
}

InputTrack::InputTrack(const Json& recording) {
    if (commandCount(recording)>120000)
        throw std::invalid_argument("expected 1..120000 input steps");
    auto wait=[&](uint32_t n) {
        if (n>10000000-duration_) throw std::invalid_argument("input exceeds 10000000 frames");
        duration_+=n;
    };
    auto parse=[&](const Json& step,bool initial) {
        try {
            const auto& op=step.at("op").get_ref<const std::string&>();
            if (initial && (op=="advance" || op=="step" || op=="tap"))
                throw std::invalid_argument("initial controls cannot advance time");
            if (op=="advance" || op=="step") {
                fields(step,{"frames"});
                const auto& n=step.at("frames");
                if (!n.is_number_integer() || n<0 || n>10000000)
                    throw std::invalid_argument("expected non-negative frame count");
                wait(n.get<uint32_t>());
            } else if (op=="tap") {
                fields(step,{"key"});
                const auto& key=button(step.at("key"));
                for (bool down:{true,false}) {
                    changes_.push_back({duration_+1,{{"op","key"},{"key",key},{"down",down}}});
                    wait(1);
                }
            } else {
                if (op=="key") {
                    fields(step,{"key","down"});
                    button(step.at("key"));
                    if (!step.at("down").is_boolean()) throw std::invalid_argument("expected a key state");
                } else if (op=="pad") Gamepads::validate(step);
                else if (op=="clear") fields(step,{});
                else if (op=="mouse") {
                    fields(step,{"x","y","button","down","wheel"});
                    for (auto name:{"x","y","wheel"}) {
                        if (!step.contains(name) && std::string_view(name)=="wheel") continue;
                        const auto& n=step.at(name);
                        if (!n.is_number() || !(std::abs(n.get<double>())<=1.e7))
                            throw std::invalid_argument("invalid pointer coordinate or wheel");
                    }
                    if (step.contains("button") || step.contains("down")) {
                        button(step.at("button"));
                        if (!step.at("down").is_boolean()) throw std::invalid_argument("expected a button state");
                    }
                } else throw std::invalid_argument("not a controller action: "+op);
                changes_.push_back({initial?0u:duration_+1,step});
            }
            ++count_;
        } catch (const std::exception& e) {
            throw std::invalid_argument("input step "+std::to_string(count_)+": "+e.what());
        }
    };
    if (recording.contains("initial"))
        for (const auto& step:recording.at("initial")) parse(step,true);
    for (const auto& step:(recording.is_object()?recording.at("steps"):recording)) parse(step,false);
    if (!duration_) throw std::invalid_argument("input has no ticks");
    seek(0);
}

void InputTrack::seek(uint32_t target) {
    if (target>duration_) throw std::out_of_range("input frame exceeds duration");
    if (ended_ || frame_>target) {
        input_=Input{};
        index_=frame_=0;
        ended_=false;
    }
    // Jump over constant spans. Preserve simultaneous presses and releases.
    while (index_<changes_.size() && changes_[index_].frame<=target) {
        const auto& change=changes_[index_++];
        if (change.frame!=frame_) input_.endFrame();
        frame_=change.frame;
        applyChange(input_,change.event);
    }
    if (!target || target>frame_) input_.endFrame();
    frame_=target;
}
bool InputTrack::step() {
    if (frame_==duration_) {
        if (!ended_) input_=Input{};
        ended_=true;
        return false;
    }
    seek(frame_+1);
    return true;
}
Json InputTrack::snapshot() const {
    auto output=input_.toJson();
    output["frame"]=frame_;
    output["duration"]=duration_;
    output["ended"]=ended_;
    output["cancelled"]=input_.cancelled();
    auto& pressed=output["pressed"]=Json::object();
    auto& released=output["released"]=Json::object();
    auto& held=output["held"]=Json::object();
    for (const auto& name:output["keys"]) held[name.get_ref<const std::string&>()]=true;
    for (const auto& name:output["buttons"]) held["MOUSE:"+name.get<std::string>()]=true;
    for (const auto& edge:input_.edges_) (edge.down?pressed:released)[edge.name]=true;
    return output;
}

Json InputTrack::slice(uint32_t begin,uint32_t end) const {
    if (begin>=end || end>duration_) throw std::out_of_range("expected a non-empty interval within the input track");
    Input state;
    Json initial=Json::array(),steps=Json::array();
    uint32_t tick=begin;
    auto advance=[&](uint32_t until) {
        if (until>tick) steps.push_back({{"op","advance"},{"frames",until-tick}});
        tick=until;
    };
    for (const auto& change:changes_) {
        if (change.frame<=begin) {
            // No edge or pointer delta at or before the cut is part of
            // this clip. Keep physical sources and trigger hysteresis.
            applyChange(state,change.event);
        } else if (change.frame<=end) {
            advance(change.frame-1);
            steps.push_back(change.event);
            if (steps.size()>120000) throw std::invalid_argument("input slice exceeds 120000 commands");
        } else break;
    }
    advance(end);
    for (const auto& [key,sources]:state.sources_)
        if (sources.contains(0)) initial.push_back({{"op","key"},{"key",key},{"down",true}});
    const auto mouse=state.mouse;
    bool positioned=false;
    for (const auto& [button,status]:state.buttons_) if (status.held) {
        initial.push_back({{"op","mouse"},{"x",mouse.x},{"y",mouse.y},{"button",button},{"down",true}});
        positioned=true;
    }
    if (!positioned && mouse!=Vec2(0)) initial.push_back({{"op","mouse"},{"x",mouse.x},{"y",mouse.y}});
    for (unsigned player=1;player<=Input::maxGamepads;++player) {
        const auto& pad=state.gamepad(player);
        if (!pad.connected) continue;
        Json value=pad.toJson(),prime={{"op","pad"},{"player",player}};
        auto& buttons=value.at("buttons");
        // The same analogue trigger position can be either held or up.
        // Ramp held triggers down to their recorded values from 1.
        for (auto it=buttons.begin();it!=buttons.end();) {
            if (*it=="LT" || *it=="RT") {
                prime[*it=="LT"?"lt":"rt"]=1;
                it=buttons.erase(it);
            } else ++it;
        }
        if (prime.size()>2) initial.push_back(std::move(prime));
        value["op"]="pad";
        value["player"]=player;
        initial.push_back(std::move(value));
    }
    if (initial.size()+steps.size()>120000) throw std::invalid_argument("input slice exceeds 120000 commands");
    Json output={{"steps",std::move(steps)}};
    if (!initial.empty()) output["initial"]=std::move(initial);
    return output;
}

} // namespace ifscape

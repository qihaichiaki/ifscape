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

InputTrack::InputTrack(const Json& recording) {
    const auto& steps=recording.is_object()?recording.at("steps"):recording;
    if (!steps.is_array() || steps.empty() || steps.size()>120000)
        throw std::invalid_argument("expected 1..120000 input steps");
    auto wait=[&](uint32_t n) {
        if (n>10000000-duration_) throw std::invalid_argument("input exceeds 10000000 frames");
        duration_+=n;
    };
    for (const auto& step:steps) {
        try {
            const auto& op=step.at("op").get_ref<const std::string&>();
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
                changes_.push_back({duration_+1,step});
            }
            ++count_;
        } catch (const std::exception& e) {
            throw std::invalid_argument("input step "+std::to_string(count_)+": "+e.what());
        }
    }
    if (!duration_) throw std::invalid_argument("input has no ticks");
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
    if (target>frame_) input_.endFrame();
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

} // namespace ifscape

#include "script_audio.hpp"
#include <cmath>
#include <stdexcept>

namespace ifscape::script_audio {
namespace {
float number(const Json& value,const std::string& key) {
    if (!value.is_number() || !std::isfinite(value.get<float>()))
        throw std::invalid_argument("cue."+key+": expected a finite number");
    return value.get<float>();
}
Vec3 point(const Json& v) {
    if (v.is_array() && v.size()==3)
        return {number(v.at(0),"position[1]"),number(v.at(1),"position[2]"),number(v.at(2),"position[3]")};
    if (v.is_object() && v.size()==3 && v.contains("x") && v.contains("y") && v.contains("z"))
        return {number(v.at("x"),"position.x"),number(v.at("y"),"position.y"),number(v.at("z"),"position.z")};
    throw std::invalid_argument("cue.position: expected a 3D point");
}
} // namespace

SoundOptions options(const Json& table) {
    if (!table.is_object() && !(table.is_array() && table.empty()))
        throw std::invalid_argument("expected a cue options table");
    SoundOptions result;
    for (const auto& [key,value]:table.items()) {
        if (key=="position") result.position=point(value);
        else if (key=="gain") result.gain=number(value,key);
        else if (key=="pan") result.pan=number(value,key);
        else if (key=="rate") result.rate=number(value,key);
        else if (key=="occlusion") result.occlusion=number(value,key);
        else if (key=="emitter" || key=="floor" || key=="surface") {
            if (!value.is_string()) throw std::invalid_argument("cue."+key+": expected a string");
            (key=="emitter"?result.emitter:key=="floor"?result.floor:result.surface)=value.get<std::string>();
        } else throw std::invalid_argument("unknown cue option: "+key);
    }
    return result;
}
} // namespace ifscape::script_audio

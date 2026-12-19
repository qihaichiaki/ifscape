#include "script3d.hpp"
#include "scene/components.hpp"
#include <stdexcept>

namespace ifscape::script3d {
namespace {
Json vec(Vec3 v) { return {v.x,v.y,v.z}; }
template<class T> Json component(T& value,const Json& patch) {
    if (!patch.is_null()) scene::patch(value,patch);
    return scene::snapshot(value);
}
template<class T> Json optional(std::optional<T>& value,const Json& patch) {
    if (patch.is_boolean() && !patch.get<bool>()) value.reset();
    else if (!patch.is_null()) {
        auto copy=value.value_or(T{});
        scene::patch(copy,patch);
        value=std::move(copy);
    }
    return value?scene::snapshot(*value):Json(nullptr);
}
} // namespace
Json camera(World& w,const Json& patch) { return component(w.camera3d,patch); }
Json environment(World& w,const Json& patch) { return component(w.environment,patch); }
Json ocean(World& w,const Json& patch) { return optional(w.ocean,patch); }
Json light(Entity& e,const Json& patch) { return optional(e.light,patch); }
Json socket(const Mat4& m) {
    return {{"position",vec(m[3])},{"x",vec(m[0])},{"y",vec(m[1])},{"z",vec(m[2])}};
}
Json ray(const Context& c,Vec2 pixel) {
    auto r=cameraRay(c.world.camera3d,pixel,Vec2(c.width,c.height));
    return {{"origin",vec(r.origin)},{"direction",vec(r.direction)}};
}
Json raycast(const Context& c,Vec3 origin,Vec3 direction,float range,const std::string& ignore) {
    const auto hit=c.raycast(origin,direction,range,ignore);
    if (!hit) return nullptr;
    return {{"id",hit->id},{"point",vec(hit->point)},{"normal",vec(hit->normal)},{"distance",hit->distance}};
}
Json frame(const Frame3D& f,float bank) {
    const auto axes=f.matrix(bank);
    return {{"position",vec(f.position)},{"forward",vec(f.forward)},{"right",vec(axes[0])},{"up",vec(axes[1])},
            {"rotation",vec(f.rotation(bank))}};
}
void animate(Entity& e,const std::string& clip,const Json& options) {
    if (!e.mesh) throw std::invalid_argument(e.id+": animate requires a mesh");
    if (!options.is_object()) throw std::invalid_argument("expected animation options");
    for (const auto& [key,v]:options.items())
        if (key!="fade" && key!="loop" && key!="speed" && key!="time" && key!="weight")
            throw std::invalid_argument("unknown animation option: "+key);
    auto& m=*e.mesh;
    const auto speed=options.value("speed",1.f), fade=options.value("fade",0.f);
    const bool loop=options.value("loop",true);
    const float time=options.value("time",0.f);
    if (options.contains("weight")) {
        const float weight=options.at("weight").get<float>();
        if (!(weight>=0 && weight<=1) || clip.empty() || fade!=0)
            throw std::invalid_argument("manual blend requires a clip, weight 0..1 and no fade");
        if (m.blendAnimation!=clip || options.contains("time")) m.blendTime=time;
        m.blendAnimation=clip; m.blendSpeed=speed; m.blendLoop=loop;
        m.fadeSeconds=0; m.blendWeight=weight;
    } else {
        m.crossFade(clip,fade,loop,speed);
        if (options.contains("time")) (m.blendAnimation.empty()?m.time:m.blendTime)=time;
    }
}
Particle particle(const Json& options) {
    Particle p;
    scene::patch(p,options);
    return p;
}
double Paths::define(const std::string& id,const Json& description) {
    if (id.empty() || id.size()>256) throw std::invalid_argument("expected a path name of 1..256 bytes");
    auto old=paths_.find(id);
    const auto used=knots_-(old==paths_.end()?0:old->second.size());
    const auto count=description.is_array()?description.size():description.at("points").size();
    if (count+used>8192) throw std::invalid_argument("Lua paths exceed 8192 knots");
    auto result=paths_.insert_or_assign(id,Path3D::fromJson(description));
    knots_=used+count;
    return result.first->second.length();
}
const Path3D& Paths::get(const std::string& id) const {
    const auto found=paths_.find(id);
    if (found==paths_.end()) throw std::invalid_argument("unknown path: "+id);
    return found->second;
}
} // namespace ifscape::script3d

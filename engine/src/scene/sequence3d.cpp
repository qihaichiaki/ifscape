#include <ifscape/sequence3d.hpp>
#include <ifscape/motion3d.hpp>
#include "components.hpp"
#include <glm/gtc/quaternion.hpp>
#include <algorithm>
#include <cmath>
#include <stdexcept>

namespace ifscape {
namespace {
Vec3 direction(Vec3 a,Vec3 b,float t) {
    a=glm::normalize(a); b=glm::normalize(b);
    const float d=glm::clamp(glm::dot(a,b),-1.f,1.f);
    if (d>.99999f) return glm::normalize(glm::mix(a,b,t));
    const auto side=b-d*a;
    const auto ortho=glm::length(side)>1.e-5f?glm::normalize(side):Frame3D::look({},a).up;
    const float angle=std::acos(d)*t;
    return std::cos(angle)*a+std::sin(angle)*ortho;
}
Camera3D blend(const Camera3D& a,const Camera3D& b,float t) {
    auto r=a;
    r.eye=glm::mix(a.eye,b.eye,t);
    // Interpolate orientation as a frame instead of crossing eye and target
    // at the midpoint of a camera turn.
    auto orientation=[](const Camera3D& c){
        return glm::quat_cast(Frame3D::look({},c.target-c.eye,c.up).matrix());
    };
    auto q=glm::normalize(glm::slerp(orientation(a),orientation(b),t));
    r.up=q*Vec3(0,1,0);
    const float focus=glm::mix(glm::distance(a.target,a.eye),glm::distance(b.target,b.eye),t);
    r.target=r.eye+q*Vec3(0,0,-focus);
    r.fov=glm::mix(a.fov,b.fov,t);
    r.height=glm::mix(a.height,b.height,t);
    r.nearPlane=glm::mix(a.nearPlane,b.nearPlane,t);
    r.farPlane=glm::mix(a.farPlane,b.farPlane,t);
    return r;
}
template<class T,class M> void fields(T& result,const T& a,const T& b,float t,std::initializer_list<M T::*> keys) {
    for (auto member:keys) result.*member=glm::mix(a.*member,b.*member,t);
}
Environment blend(const Environment& a,const Environment& b,float t) {
    auto r=a;
    using E=Environment;
    fields(r,a,b,t,{&E::sky,&E::horizon,&E::ground,&E::sun,&E::ambient,&E::mistColor});
    fields(r,a,b,t,{&E::intensity,&E::fogStart,&E::fogEnd,&E::shadowSize,&E::shadowSoftness,
                    &E::exposure,&E::bloom,&E::bloomThreshold,&E::vignette,&E::saturation,&E::ambientOcclusion,
                    &E::occlusionRadius,&E::clouds,&E::cloudScale,&E::cloudSpeed,&E::stars,&E::shafts,
                    &E::haze,&E::sunSize,&E::moon,&E::nebula,&E::aurora,
                    &E::mistDensity,&E::mistHeight,&E::mistHalfHeight,&E::mistSun,
                    &E::iblRotation,&E::iblIntensity,&E::iblBackground});
    r.direction=direction(a.direction,b.direction,t);
    r.mirrorPoint=glm::mix(a.mirrorPoint,b.mirrorPoint,t);
    r.mirrorNormal=direction(a.mirrorNormal,b.mirrorNormal,t);
    r.wind=glm::mix(a.wind,b.wind,t);
    return r;
}
Ocean blend(const Ocean& a,const Ocean& b,float t) {
    auto r=a;
    using O=Ocean;
    fields(r,a,b,t,{&O::deep,&O::shallow,&O::foam});
    fields(r,a,b,t,{&O::height,&O::waveHeight,&O::waveScale,&O::speed,&O::clarity,
                    &O::foamWidth,&O::reflection});
    return r;
}
} // namespace
Sequence3D::Sequence3D(const World& initial,const Json& keys) {
    if (!keys.is_array() || keys.empty() || keys.size()>65536)
        throw std::invalid_argument("sequence expects 1..65536 keys");
    auto env=initial.environment;
    auto camera=initial.camera3d;
    auto sea=initial.ocean.value_or(Ocean{});
    for (const auto& key:keys) {
        try {
            if (!key.is_object()) throw std::invalid_argument("expected an object");
            const float at=key.at("at").get<float>();
            if (!std::isfinite(at) || (size_ && at<=end_))
                throw std::invalid_argument("key positions must be finite and increasing");
            if (!size_) start_=at;
            end_=at;
            const auto style=key.value("ease","smooth");
            const auto ease=style=="smooth"?Ease::Smooth:style=="linear"?Ease::Linear:style=="hold"?Ease::Hold:
                throw std::invalid_argument("ease must be smooth, linear or hold");
            auto append=[&](const Json& patch,auto& value,auto& track) {
                scene::patch(value,patch);
                track.push_back({at,ease,value});
            };
            bool any=false;
            for (const auto& [channel,value]:key.items()) {
                if (channel=="at" || channel=="ease") continue;
                if (channel=="environment") append(value,env,light_);
                else if (channel=="camera3d") append(value,camera,camera_);
                else if (channel=="ocean") append(value,sea,sea_);
                else throw std::invalid_argument("unknown channel "+channel);
                any=true;
            }
            if (!any) throw std::invalid_argument("expected at least one channel");
        } catch (const std::exception& e) {
            throw std::invalid_argument("sequence key "+std::to_string(size_)+": "+e.what());
        }
        ++size_;
    }
}
template<class T> T Sequence3D::evaluate(const std::vector<Key<T>>& keys,float at) {
    if (at<=keys.front().at) return keys.front().value;
    if (at>=keys.back().at) return keys.back().value;
    auto end=std::upper_bound(keys.begin(),keys.end(),at,[](float t,const auto& k){return t<k.at;});
    const auto& b=*end;
    const auto& a=*(end-1);
    if (a.ease==Ease::Hold || a.at==at) return a.value;
    const float u=(at-a.at)/(b.at-a.at);
    return blend(a.value,b.value,a.ease==Ease::Smooth?u*u*(3-2*u):u);
}
void Sequence3D::sample(World& world,float at) const {
    if (!std::isfinite(at)) throw std::invalid_argument("expected finite sequence position");
    if (!camera_.empty()) world.camera3d=evaluate(camera_,at);
    if (!light_.empty()) world.environment=evaluate(light_,at);
    if (!sea_.empty()) world.ocean=evaluate(sea_,at);
}
} // namespace ifscape

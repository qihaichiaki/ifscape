#include <ifscape/sequence3d.hpp>
#include <ifscape/motion3d.hpp>
#include "components.hpp"
#include <glm/gtc/quaternion.hpp>
#include <algorithm>
#include <cmath>
#include <stdexcept>
#include <type_traits>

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
glm::quat orientation(const Camera3D& c) {
    return glm::normalize(glm::quat_cast(Frame3D::look({},c.target-c.eye,c.up).matrix()));
}
Camera3D blend(const Camera3D& a,const Camera3D& b,float t) {
    auto r=a;
    r.eye=glm::mix(a.eye,b.eye,t);
    // Interpolate orientation as a frame instead of crossing eye and target
    // at the midpoint of a camera turn.
    auto q=glm::normalize(glm::slerp(orientation(a),orientation(b),t));
    r.up=q*Vec3(0,1,0);
    const float focus=glm::mix(glm::distance(a.target,a.eye),glm::distance(b.target,b.eye),t);
    r.target=r.eye+q*Vec3(0,0,-focus);
    r.fov=glm::mix(a.fov,b.fov,t);
    r.height=glm::mix(a.height,b.height,t);
    r.nearPlane=glm::mix(a.nearPlane,b.nearPlane,t);
    r.farPlane=glm::mix(a.farPlane,b.farPlane,t);
    r.focus=a.focus==0 && b.focus==0?0.f:glm::mix(a.focusDistance(),b.focusDistance(),t);
    r.aperture=glm::mix(a.aperture,b.aperture,t);
    r.focusRadius = glm::mix(a.focusRadius, b.focusRadius, t);
    r.shutter = glm::mix(a.shutter, b.shutter, t);
    return r;
}

// The bisector of adjacent velocities, with harmonic speed. Keys with
// identical poses or a reversal stop naturally. Scale the tangent by
// this segment's duration, not by the animation's key index.
template<class T> T velocity(T a,T b,double before,double after,double duration) {
    const double x=glm::length(a),y=glm::length(b);
    if (!(x>0 && y>0 && before>0 && after>0)) return T(0);
    const double scale=duration/(before*y+after*x);
    return a*float(y*scale)+b*float(x*scale);
}
Vec3 twist(glm::quat from,glm::quat to) {
    auto q=glm::normalize(glm::conjugate(from)*to);
    if (q.w<0) q=-q;
    Vec3 axis(q.x,q.y,q.z);
    const float s=glm::length(axis);
    return s<1.e-6f?axis:axis*(std::atan2(s,q.w)/s);
}
glm::quat turn(Vec3 axis) {
    const float s=glm::length(axis);
    return glm::normalize(glm::quat(std::cos(s),axis*(s<1.e-6f?1.f:std::sin(s)/s)));
}
template<class Key>
Camera3D rail(const Key& prev,const Key& start,const Key& end,const Key& next,float t) {
    const double span=double(end.at)-start.at;
    const double left=double(start.at)-prev.at,right=double(next.at)-end.at;
    const auto& p=prev.value;
    const auto& a=start.value;
    const auto& b=end.value;
    const auto& n=next.value;
    const auto curve=[&](auto read) {
        const auto first=read(a),second=read(b),delta=second-first;
        const auto u=velocity(first-read(p),delta,left,span,span);
        const auto v=velocity(delta,read(n)-second,span,right,span);
        return glm::mix(first,second,t*t*(3-2*t))+(u*(1-t)-v*t)*(t*(1-t));
    };
    Camera3D out=a;
    out.eye=curve([](auto& c){return c.eye;});
    out.height=curve([](auto& c){return c.height;});
    out.fov=curve([](auto& c){return c.fov;});
    out.nearPlane=curve([](auto& c){return c.nearPlane;});
    out.farPlane=out.nearPlane+curve([](auto& c){return c.farPlane-c.nearPlane;});
    out.focus=a.focus==0 && b.focus==0?0.f:curve([](auto& c){return c.focusDistance();});
    out.aperture=curve([](auto& c){return c.aperture;});
    out.focusRadius = std::clamp(curve([](auto& c) { return c.focusRadius; }), 0.f, 1.e6f);
    out.shutter = std::clamp(curve([](auto& c) { return c.shutter; }), 0.f, 360.f);
    const auto focus=curve([](auto& c){return glm::distance(c.eye,c.target);});
    // Spherical cubic Bezier. Control rotations are a third of the body
    // angular displacement. Interpolating Euler angles would unwind a roll.
    auto qa=orientation(a),qb=orientation(b);
    const auto delta=twist(qa,qb);
    const auto u=velocity(twist(orientation(p),qa),delta,left,span,span);
    const auto v=velocity(delta,twist(qb,orientation(n)),span,right,span);
    const auto x=qa*turn(u/3.f),y=qb*turn(-v/3.f);
    const auto m=glm::slerp(x,y,t);
    const auto first=glm::slerp(glm::slerp(qa,x,t),m,t);
    const auto second=glm::slerp(m,glm::slerp(y,qb,t),t);
    const auto q=glm::normalize(glm::slerp(first,second,t));
    out.up=q*Vec3(0,1,0);
    out.target=out.eye+q*Vec3(0,0,-focus);
    return out;
}
template<class T,class M> void fields(T& result,const T& a,const T& b,float t,std::initializer_list<M T::*> keys) {
    for (auto member:keys) result.*member=glm::mix(a.*member,b.*member,t);
}
Environment blend(const Environment& a,const Environment& b,float t) {
    auto r=a;
    using E=Environment;
    fields(r,a,b,t,{&E::sky,&E::horizon,&E::ground,&E::sun,&E::ambient,&E::mistColor,&E::cloudShade});
    fields(r, a, b, t,
           {&E::intensity,
            &E::fogStart,
            &E::fogEnd,
            &E::shadowSize,
            &E::shadowSoftness,
            &E::exposure,
            &E::bloom,
            &E::bloomThreshold,
            &E::vignette,
            &E::saturation,
            &E::warmth,
            &E::tint,
            &E::contrast,
            &E::lookStrength,
            &E::ambientOcclusion,
            &E::temporalSharpness,
            &E::reflections,
            &E::reflectionDistance,
            &E::reflectionThickness,
            &E::reflectionRoughness,
            &E::occlusionRadius,
            &E::clouds,
            &E::cloudScale,
            &E::cloudSpeed,
            &E::cloudBands,
            &E::rampPhase,
            &E::stars,
            &E::shafts,
            &E::haze,
            &E::sunSize,
            &E::moon,
            &E::nebula,
            &E::aurora,
            &E::mistDensity,
            &E::mistHeight,
            &E::mistHalfHeight,
            &E::mistSun,
            &E::iblRotation,
            &E::iblIntensity,
            &E::irradianceIntensity,
            &E::irradianceBlend,
            &E::irradianceBias,
            &E::iblBackground});
    if (a.atmosphere && b.atmosphere) {
        using A = Atmosphere3D;
        fields(*r.atmosphere, *a.atmosphere, *b.atmosphere, t,
               {&A::seaLevel, &A::scale, &A::rayleigh, &A::mie, &A::ozone, &A::anisotropy, &A::multipleScattering,
                &A::skyLight});
    }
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
                    &O::foamWidth,&O::reflection,&O::waveBands});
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
                style=="spline"?Ease::Spline:
                throw std::invalid_argument("ease must be smooth, linear, spline or hold");
            auto append=[&](const Json& patch,auto& value,auto& track) {
                scene::patch(value,patch);
                track.push_back({at,ease,value});
            };
            if (key.contains("cutFrom")) {
                if (camera_.empty() || !key.contains("camera3d") || !key.at("cutFrom").is_object())
                    throw std::invalid_argument("cutFrom requires a camera patch, camera3d and an earlier camera key");
                // Coincident endpoints isolate spline tangents. upper_bound
                // picks the new shot exactly at the cut, including in reverse.
                scene::patch(camera, key.at("cutFrom"));
                camera_.push_back({at, Ease::Hold, camera});
                ++camera.shot;
            }
            bool any=false;
            for (const auto& [channel,value]:key.items()) {
                if (channel == "at" || channel == "ease" || channel == "cutFrom")
                    continue;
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
    if constexpr (std::is_same_v<T,Camera3D>) {
        if (a.ease==Ease::Spline) {
            const auto& p=end-1!=keys.begin() && (end-2)->ease==Ease::Spline?*(end-2):a;
            const auto& n=end+1!=keys.end() && b.ease==Ease::Spline?*(end+1):b;
            return rail(p,a,b,n,u);
        }
    }
    return blend(a.value,b.value,a.ease==Ease::Linear?u:u*u*(3-2*u));
}
std::optional<Camera3D> Sequence3D::cutFrom(float at) const {
    if (!std::isfinite(at))
        throw std::invalid_argument("expected finite sequence position");
    const auto first =
        std::lower_bound(camera_.begin(), camera_.end(), at, [](const auto& k, float t) { return k.at < t; });
    if (first != camera_.end() && first->at == at && first + 1 != camera_.end() && (first + 1)->at == at)
        return first->value;
    return std::nullopt;
}
void Sequence3D::sample(World& world,float at) const {
    if (!std::isfinite(at)) throw std::invalid_argument("expected finite sequence position");
    if (!camera_.empty()) world.camera3d=evaluate(camera_,at);
    if (!light_.empty()) world.environment=evaluate(light_,at);
    if (!sea_.empty()) world.ocean=evaluate(sea_,at);
}
} // namespace ifscape

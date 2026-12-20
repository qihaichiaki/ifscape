#include <ifscape/motion3d.hpp>
#include <ifscape/collision3d.hpp>
#include <glm/gtc/quaternion.hpp>
#include <algorithm>
#include <stdexcept>

namespace ifscape {
namespace {
using D3=glm::dvec3;
constexpr size_t slices=16;
void require(bool ok,const char* message) {
    if (!ok) throw std::invalid_argument(message);
}
bool finite(Vec3 v) { return std::isfinite(glm::dot(v,v)); }
Vec3 parsePoint(const Json& p) {
    require(p.is_array() && p.size()==3,"expected a 3D point");
    return {p.at(0).get<float>(),p.at(1).get<float>(),p.at(2).get<float>()};
}
D3 reflectAcross(D3 v,D3 normal) {
    const auto squared=glm::dot(normal,normal);
    return squared<1.e-24?v:v-(2*glm::dot(normal,v)/squared)*normal;
}
// Double reflection (Wang et al.). The two reflections map the previous
// tangent onto the next with little accumulated spin about the path.
D3 transport(D3 up,D3 chord,D3 before,D3 after) {
    if (glm::dot(chord,chord)<1.e-24) return up;
    const D3 r=reflectAcross(up,chord);
    return glm::normalize(reflectAcross(r,after-reflectAcross(before,chord)));
}
} // namespace

Frame3D Frame3D::look(Vec3 origin,Vec3 direction,Vec3 vertical) {
    require(finite(origin) && finite(direction) && finite(vertical) &&
            glm::length(direction)>1.e-7f && glm::length(vertical)>1.e-7f,
            "look requires finite position, nonzero direction and up");
    const auto forward=glm::normalize(direction);
    Vec3 right=glm::cross(forward,glm::normalize(vertical));
    if (glm::dot(right,right)<1.e-10f)
        right=glm::cross(forward,std::abs(forward.z)<.9f?Vec3(0,0,1):Vec3(0,1,0));
    right=glm::normalize(right);
    return {origin,forward,glm::cross(right,forward),right};
}
Vec3 Frame3D::point(Vec3 offset) const {
    return position+right*offset.x+up*offset.y-forward*offset.z;
}
Mat4 Frame3D::matrix(float bank) const {
    const auto s=std::sin(glm::radians(bank)), c=std::cos(glm::radians(bank));
    return Mat4(Vec4(right*c+up*s,0),Vec4(up*c-right*s,0),Vec4(-forward,0),Vec4(position,1));
}
Vec3 Frame3D::rotation(float bank) const {
    return glm::degrees(glm::eulerAngles(glm::quat_cast(matrix(bank))));
}

D3 Path3D::Arc::value(double t) const { return ((a*t+b)*t+c)*t+d; }
D3 Path3D::Arc::velocity(double t) const { return (a*(3*t)+2.0*b)*t+c; }
double Path3D::Arc::distance(double lo,double hi) const {
    // Three-point Gauss-Legendre quadrature on a short interval.
    const auto mid=(lo+hi)*.5, span=(hi-lo)*.5, u=.7745966692414834*span;
    return (5*(glm::length(velocity(mid-u))+glm::length(velocity(mid+u)))+
            8*glm::length(velocity(mid)))*(span/9);
}
Path3D Path3D::fromJson(const Json& path) {
    const auto& points=path.is_array()?path:path.at("points");
    require(points.is_array() && points.size()<=65536,"expected up to 65536 path points");
    std::vector<Vec3> source;
    source.reserve(points.size());
    for (const auto& v:points) source.push_back(parsePoint(v));
    return Path3D(source,path.is_object() && path.value("closed",false),
                  path.contains("up")?parsePoint(path.at("up")):Vec3(0,1,0));
}
Path3D::Path3D(std::span<const Vec3> points,bool closed,Vec3 up) : loop_(closed) {
    require(points.size()>=(closed?3u:2u) && points.size()<=65536,
            "an open path needs 2..65536 points, a closed path 3..65536");
    const int n=int(points.size()), count=n-int(!closed);
    auto point=[&](int i)->D3 {
        if (closed) return points[(i+n)%n];
        if (i<0) return 2.0*D3(points[0])-D3(points[1]);
        if (i>=n) return 2.0*D3(points[n-1])-D3(points[n-2]);
        return points[i];
    };
    arcs_.reserve(count);
    for (int i=0;i<count;++i) {
        const D3 p=point(i), x=p-point(i-1), y=point(i+1)-p, z=point(i+2)-point(i+1);
        const auto h=std::sqrt(glm::length(x)), k=std::sqrt(glm::length(y)), l=std::sqrt(glm::length(z));
        require(finite(Vec3(p)) && h>.001 && k>.001 && l>.001,"consecutive path points must be distinct and finite");
        // Hermite tangents with knot intervals proportional to sqrt(chord).
        const D3 first=(x/h-(x+y)/(h+k)+y/k)*k;
        const D3 last=(y/k-(y+z)/(k+l)+z/l)*k;
        require(glm::length(first)>1.e-9 && glm::length(last)>1.e-9,"path doubles back at a knot");
        arcs_.push_back({first+last-2.0*y,3.0*y-2.0*first-last,first,p});
    }
    samples_.reserve(slices*count+1);
    knots_.reserve(count+1);
    D3 tangent=glm::normalize(arcs_[0].c);
    D3 vertical=Frame3D::look(points[0],Vec3(tangent),up).up;
    samples_.push_back({0,Vec3(vertical)});
    double total=0;
    for (const auto& arc:arcs_) {
        knots_.push_back(total);
        for (size_t j=0;j<slices;++j) {
            const auto a=double(j)/slices, b=double(j+1)/slices;
            const auto next=glm::normalize(arc.velocity(b));
            vertical=transport(vertical,arc.value(b)-arc.value(a),tangent,next);
            tangent=next;
            total+=arc.distance(a,b);
            samples_.push_back({total,Vec3(vertical)});
        }
    }
    knots_.push_back(total);
    if (closed) {
        const D3 first=samples_.front().up;
        twist_=std::atan2(glm::dot(tangent,glm::cross(vertical,first)),glm::dot(vertical,first));
    }
}
Frame3D Path3D::at(double distance,bool extend) const {
    require(std::isfinite(distance),"path distance must be finite");
    const double raw=distance;
    if (loop_) {
        distance=std::fmod(distance,length());
        if (distance<0) distance+=length();
    } else distance=std::clamp(distance,0.,length());
    const auto it=std::upper_bound(samples_.begin(),samples_.end(),distance,
                                    [](double d,const Sample& s){ return d<s.distance; });
    const auto i=std::min(samples_.size()-2,size_t(it-samples_.begin()-1));
    const auto& arc=arcs_[i/slices];
    const auto& left=samples_[i];
    const double a=double(i%slices)/slices, b=a+1./slices;
    double t=a+(distance-left.distance)/((samples_[i+1].distance-left.distance)*slices);
    for (int j=0;j<3;++j) {
        const double error=arc.distance(a,t)-(distance-left.distance);
        if (std::abs(error)<1.e-9) break;
        t=std::clamp(t-error/glm::length(arc.velocity(t)),a,b);
    }
    const auto pos=arc.value(t), dir=glm::normalize(arc.velocity(t));
    auto up=transport(left.up,pos-arc.value(a),glm::normalize(arc.velocity(a)),dir);
    if (loop_) up=glm::angleAxis(twist_*(distance/length()),dir)*up;
    return Frame3D::look(Vec3(pos+dir*(!loop_ && extend?raw-distance:0.)),Vec3(dir),Vec3(up));
}
double Path3D::closest(Vec3 point,double from,double to) const {
    require(finite(point) && from>=0 && to>=from && to<=length(),"expected point and ordered distances within path");
    if (to==from) return from;
    const D3 p(point);
    const auto squared=[&](D3 d){ return glm::dot(d,d); };
    double best=from, cost=squared(p-D3(at(from).position));
    const auto end=squared(p-D3(at(to).position));
    if (end<cost) { cost=end; best=to; }
    const auto start=std::upper_bound(samples_.begin(),samples_.end(),from,
                                      [](double d,const Sample& s){return d<s.distance;});
    for (size_t i=size_t(start-samples_.begin()-1);i+1<samples_.size() && samples_[i].distance<to;++i) {
        const auto& arc=arcs_[i/slices];
        const double a=double(i%slices)/slices, b=a+1./slices;
        const auto offset=p-arc.value(a);
        const auto extent=samples_[i+1].distance-samples_[i].distance;
        // An arc lies within its own length of either endpoint.
        const auto bound=std::sqrt(cost)+extent;
        if (squared(offset)>bound*bound) continue;
        const auto chord=arc.value(b)-arc.value(a);
        double t=a+(b-a)*std::clamp(glm::dot(offset,chord)/squared(chord),0.,1.);
        for (int j=0;j<4;++j) {
            const D3 tangent=arc.velocity(t), delta=arc.value(t)-p;
            const double slope=squared(tangent)+glm::dot(delta,6.*t*arc.a+2.*arc.b);
            if (slope<=0) break;
            t=std::clamp(t-glm::dot(delta,tangent)/slope,a,b);
        }
        const double candidate=squared(p-arc.value(t));
        if (candidate>=cost) continue;
        const double d=samples_[i].distance+arc.distance(a,t);
        if (d>=from && d<=to) { cost=candidate; best=d; }
    }
    return best;
}

Ray3D cameraRay(const Camera3D& camera,Vec2 pixel,Vec2 viewport) {
    require(viewport.x>0 && viewport.y>0,"camera ray requires a positive viewport");
    // Unproject relative to the eye. Subtracting two world points only a
    // near-plane distance apart loses the aim at kilometre-scale offsets.
    Camera3D local = camera;
    local.target -= local.eye;
    local.eye = Vec3(0);
    const auto inverse = glm::inverse(local.matrix(viewport.x / viewport.y));
    const auto clip=Vec2(2,-2)*pixel/viewport+Vec2(-1,1);
    const auto p=inverse*Vec4(clip,-1,1);
    const auto nearPoint=Vec3(p)/p.w;
    if (camera.ortho)
        return {camera.eye + nearPoint, glm::normalize(local.target)};
    return {camera.eye, glm::normalize(nearPoint)};
}
std::optional<PointerRay3D> pointerRay3D(const Context& c, Vec2 pixel) {
    if (!c.screen().contains(pixel))
        return {};
    const auto& camera = c.world.camera3d;
    auto ray = cameraRay(camera, pixel, Vec2(c.width, c.height));
    const auto forward = glm::normalize(camera.target - camera.eye);
    const float axial = camera.ortho ? 1.f : glm::dot(ray.direction, forward);
    require(axial > 0 && camera.farPlane > camera.nearPlane, "invalid pointer camera");
    if (!camera.ortho)
        ray.origin += ray.direction * (camera.nearPlane / axial);
    return PointerRay3D{ray, (camera.farPlane - camera.nearPlane) / axial};
}
std::optional<float> PointerRay3D::hitSphere(Vec3 center, float radius) const {
    require(finite(center) && std::isfinite(radius) && radius > 0,
            "expected a finite centre and positive sphere radius");
    require(finite(origin) && finite(direction) && glm::dot(direction, direction) > 0 && std::isfinite(distance) &&
                distance >= 0,
            "invalid pointer ray");
    const D3 axis = glm::normalize(D3(direction));
    const D3 offset = D3(center) - D3(origin);
    const double along = glm::dot(offset, axis);
    const D3 lateral = offset - along * axis;
    const double halfSquared = double(radius) * radius - glm::dot(lateral, lateral);
    if (halfSquared < 0)
        return {};
    const double half = std::sqrt(halfSquared);
    if (along + half < 0 || along - half > distance)
        return {};
    return float(std::max(0., along - half));
}
Vec3 CameraBoom::resolve(const Context& c,Vec3 pivot,Vec3 desired,const std::string& ignore,float seconds) {
    require(radius>=0 && std::isfinite(radius) && finite(pivot) && finite(desired) &&
            std::isfinite(length) && recovery>=0 && std::isfinite(recovery) &&
            seconds>=0 && std::isfinite(seconds),"invalid camera boom");
    const auto distance=glm::length(desired-pivot);
    if (distance<1.e-5f) { length=0; return pivot; }
    const Vec3 direction=(desired-pivot)/distance;
    const float minimum=std::min(.001f,distance); // keep eye and pivot distinct when almost flush
    float berth=distance;
    if (radius>0) {
        const auto hit=c.collision3D().sweep(Capsule3D::sphere(pivot,radius),desired-pivot,{ignore,mask});
        if (hit) berth=std::max(minimum,hit->distance-.001f);
    } else if (const auto hit=c.raycast(pivot,direction,distance,ignore,mask)) {
        berth=std::max(minimum,hit->distance-.001f);
    }
    length=length<0 || length>berth?berth:glm::mix(length,berth,response(recovery,seconds));
    return pivot+direction*length;
}
} // namespace ifscape

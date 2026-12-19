#include <ifscape/collision3d.hpp>
#include "space.hpp"
#include <glm/gtc/quaternion.hpp>
#include <algorithm>
#include <cmath>
#include <stdexcept>
#include <tuple>

namespace ifscape {
namespace {
using D = glm::dvec3;
constexpr double tolerance=1.e-7;
constexpr std::array<D,3> axes{D(1,0,0),D(0,1,0),D(0,0,1)};
double length2(D v) { return glm::dot(v,v); }
bool finite(Vec3 v) { return std::isfinite(v.x) && std::isfinite(v.y) && std::isfinite(v.z); }
rp::Vector3 rpPoint(Vec3 v) { return {v.x,v.y,v.z}; }
glm::dmat3 rotation(const rp::Transform& t) {
    const auto& q=t.getOrientation();
    return glm::mat3_cast(glm::normalize(glm::dquat(q.w,q.x,q.y,q.z)));
}
D center(const rp::Transform& t) {
    const auto& v=t.getPosition();
    return {v.x,v.y,v.z};
}
struct Gap {
    D point,normal;
    double separation;
};

// Closest pair of points between two segments. Check both endpoints of
// each segment and the unconstrained solution if it lies inside both.
Gap roundGap(D a,D b,D c,D d,double radius) {
    const D u=b-a,v=d-c,w=a-c;
    const double uu=length2(u),vv=length2(v);
    D nearA=a,nearB=c;
    double best=length2(w);
    auto consider=[&](D p,D q) {
        const double distance=length2(p-q);
        if (distance<best) { best=distance; nearA=p; nearB=q; }
    };
    if (uu>0) for (const D p:{c,d})
        consider(a+u*std::clamp(glm::dot(p-a,u)/uu,0.,1.),p);
    if (vv>0) for (const D p:{a,b})
        consider(p,c+v*std::clamp(glm::dot(p-c,v)/vv,0.,1.));
    const D cross=glm::cross(u,v);
    const double det=length2(cross);
    if (det>1.e-24*uu*vv) {
        const double s=glm::dot(glm::cross(v,w),cross)/det,t=glm::dot(glm::cross(u,w),cross)/det;
        if (s>0 && s<1 && t>0 && t<1) consider(a+s*u,c+t*v);
    }
    const double distance=std::sqrt(best);
    D n;
    if (distance>1.e-12) n=(nearA-nearB)/distance;
    else if (det>1.e-24*uu*vv) n=cross/std::sqrt(det);
    else if (std::max(uu,vv)>0) {
        const D along=glm::normalize(uu>vv?u:v);
        n=glm::normalize(glm::cross(along,axes[std::abs(along.y)<.8?1:2]));
    } else n=axes[0];
    return {nearB+radius*n,n,distance-radius};
}

// In box space squared distance is piecewise quadratic. Split the segment
// where a coordinate enters/leaves a slab; solve each interval analytically.
struct Pair { D segment,box; };
Pair boxPair(D a,D dir,D half) {
    std::array<double,8> cuts{0.,1.};
    size_t count=2;
    for (int i=0;i<3;++i) if (dir[i]!=0) {
        for (double plane:{-half[i],half[i]}) {
            const double t=(plane-a[i])/dir[i];
            if (t>0 && t<1) cuts[count++]=t;
        }
    }
    std::sort(cuts.begin(),cuts.begin()+count);
    Pair result{a,glm::clamp(a,-half,half)};
    double best=length2(result.segment-result.box);
    for (size_t k=1;k<count && best>0;++k) {
        const double lo=cuts[k-1],hi=cuts[k];
        const D mid=a+dir*((lo+hi)*.5);
        double numerator=0,denominator=0;
        for (int i=0;i<3;++i) if (std::abs(mid[i])>half[i]) {
            numerator+=dir[i]*(std::copysign(half[i],mid[i])-a[i]);
            denominator+=dir[i]*dir[i];
        }
        const D p=a+dir*(denominator>0?std::clamp(numerator/denominator,lo,hi):lo);
        const D q=glm::clamp(p,-half,half);
        const double d=length2(p-q);
        if (d<best) { result={p,q}; best=d; }
    }
    return result;
}
Gap boxGap(D a,D b,D half) {
    const D dir=b-a;
    const auto [p,q]=boxPair(a,dir,half);
    const double distance=glm::length(p-q);
    if (distance>1.e-12) return {q,(p-q)/distance,distance};
    // The inner segment intersects the box. The faces of box + segment
    // have normals along box axes and the edge/segment cross products.
    double best=std::numeric_limits<double>::max();
    D outward(0);
    const D midpoint=(a+b)*.5;
    for (const D axis:axes) for (const D normal:{axis,glm::cross(dir,axis)}) {
        const double size=glm::length(normal);
        if (size<1.e-12) continue;
        const D n=normal/size;
        const double offset=glm::dot(midpoint,n);
        const double depth=glm::dot(half,glm::abs(n))+.5*std::abs(glm::dot(dir,n))-std::abs(offset);
        if (depth<best) { best=depth; outward=offset>=0?n:-n; }
    }
    return {boxPair(a+outward*(best+tolerance),dir,half).box,outward,-best};
}

// For a convex target the current separating plane bounds travel from
// below. Re-evaluating it at that bound catches thin and rounded features
// without subdividing the displacement into speed-dependent time steps.
std::optional<ShapeHit3D> cast(const Capsule3D& shape,D direction,double length,const Body3D& target,
                               const rp::Transform& pose,const std::string& name) {
    const D origin=center(pose),half=D(target.size)*.5;
    const auto basis=rotation(pose);
    const auto inverse=glm::transpose(basis);
    const D a=inverse*(D(shape.a)-origin),b=inverse*(D(shape.b)-origin),travel=inverse*direction;
    const bool box=target.shape=="box";
    const D tip(0,target.shape=="capsule"?half.y-half.x:0,0);
    double distance=0;
    for (int step=0;step<32;++step) {
        const D u=a+travel*distance,v=b+travel*distance;
        const auto gap=box?boxGap(u,v,half):roundGap(u,v,-tip,tip,half.x);
        const double remaining=gap.separation-shape.radius;
        const double approach=-glm::dot(travel,gap.normal);
        if (remaining<=tolerance) {
            // Resting on a surface must not block tangential or outward motion.
            if (!step && length>0 && remaining>=-tolerance && approach<=1.e-9 && !target.sensor) return {};
            return ShapeHit3D{name,Vec3(origin+basis*gap.point),Vec3(basis*gap.normal),float(distance),
                              float(step?0:std::max(0.,-remaining)),target.sensor};
        }
        if (approach<=1.e-12) return {};
        distance+=remaining/approach;
        if (distance>length+tolerance) return {};
        distance=std::min(length,distance);
    }
    return {};
}
bool earlier(const ShapeHit3D& a,const ShapeHit3D& b) {
    return std::tie(a.distance,a.id)<std::tie(b.distance,b.id);
}
} // namespace

Capsule3D Capsule3D::standing(Vec3 feet,float radius,float height) {
    if (!(radius>0 && height>=2*radius && std::isfinite(height)))
        throw std::invalid_argument("standing capsule needs positive radius and height >= diameter");
    return {feet+Vec3(0,radius,0),feet+Vec3(0,height-radius,0),radius};
}
std::optional<ShapeHit3D> Collision3D::collect(const Capsule3D& shape,Vec3 delta,Filter3D filter,
                                             std::vector<ShapeHit3D>* hits,std::string_view skip) const {
    const Vec3 extent(shape.radius+1.e-5f);
    const Vec3 lo=glm::min(shape.a,shape.b)+glm::min(delta,Vec3(0))-extent;
    const Vec3 hi=glm::max(shape.a,shape.b)+glm::max(delta,Vec3(0))+extent;
    const double length=glm::length(D(delta));
    if (!(shape.radius>0 && finite(shape.a) && finite(shape.b) && finite(lo) && finite(hi) &&
          length<=std::numeric_limits<float>::max()))
        throw std::invalid_argument("cast needs finite coordinates, displacement and positive radius");
    auto* space=physics_.space_.get();
    if (!space || space->items.empty() || !filter.mask) return {};
    if (filter.mode==QueryMode::sensors && !space->sensorCount) return {};
    const D direction=length>0?D(delta)/length:D(0);
    auto& probes=space->probeIndex();
    rp::Array<int> nodes(probes.allocator);
    probes.tree.reportAllShapesOverlappingWithAABB({rpPoint(lo),rpPoint(hi)},nodes);
    std::optional<ShapeHit3D> first;
    for (const int index:nodes) {
        const auto& item=*static_cast<Physics::Space::Item*>(probes.tree.getNodeDataPointer(index));
        const auto& body=item.definition;
        if (!(body.category & filter.mask) || (body.sensor && filter.mode==QueryMode::solids) ||
            (!body.sensor && filter.mode==QueryMode::sensors)) continue;
        const auto& id=*static_cast<const std::string*>(item.handle->getUserData());
        if (id==filter.ignore || id==skip) continue;
        auto hit=cast(shape,direction,length,body,item.handle->getTransform(),id);
        if (!hit) continue;
        if (hits) hits->push_back(std::move(*hit));
        else if (!first || earlier(*hit,*first)) first=std::move(hit);
    }
    if (hits) std::sort(hits->begin(),hits->end(),earlier);
    return first;
}
std::optional<ShapeHit3D> Collision3D::sweep(const Capsule3D& shape,Vec3 delta,Filter3D filter) const {
    return collect(shape,delta,filter,nullptr);
}
std::vector<ShapeHit3D> Collision3D::sweepAll(const Capsule3D& shape,Vec3 delta,Filter3D filter) const {
    std::vector<ShapeHit3D> hits;
    collect(shape,delta,filter,&hits);
    return hits;
}
std::optional<Collision3D::Support> Collision3D::support(const std::string& id) const {
    const auto* space=physics_.space_.get();
    if (!space) return {};
    const auto it=space->items.find(id);
    if (it==space->items.end() || it->second.definition.sensor) return {};
    const auto& t=it->second.handle->getTransform();
    return Support{Vec3(center(t)),glm::mat3(rotation(t)),it->second.instance};
}
} // namespace ifscape

#include <ifscape/collision3d.hpp>
#include "space.hpp"
#include "contact_roots.hpp"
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

struct Triangle {
    D p[3], normal;
    Triangle(D a, D b, D c) : p{a, b, c}, normal(glm::normalize(glm::cross(b - a, c - a))) {}
    double height(D v) const { return glm::dot(v - p[0], normal); }
    bool inside(D point) const {
        for (int i = 0; i < 3; ++i) {
            const auto edge = p[(i + 1) % 3] - p[i];
            if (glm::dot(glm::cross(edge, point - p[i]), normal) < -1.e-12)
                return false;
        }
        return true;
    }
};
// Test the closest projection onto the face, then the three finite edges.
// If the axis pierces the face, the extrusion of the triangle along the
// segment has two triangular caps and three sides. The nearest of these
// planes gives the shortest separation even near the lip of a ledge.
Gap triangleGap(D a, D b, const Triangle& f) {
    const double h = f.height(a), k = f.height(b);
    if ((h < 0 && k > 0) || (h > 0 && k < 0)) {
        const auto p = a + (b - a) * (h / (h - k));
        if (f.inside(p)) {
            const auto n = h + k >= 0 ? f.normal : -f.normal;
            const auto low = glm::dot(a - b, n) < 0 ? a : b;
            double depth = std::min(std::abs(h), std::abs(k));
            Gap best{low + depth * n, n, -depth};
            for (int i = 0; i < 3; ++i) {
                const D x = f.p[i], y = f.p[(i + 1) % 3], z = f.p[(i + 2) % 3];
                D axis = glm::cross(y - x, b - a);
                const double magnitude = glm::length(axis);
                if (magnitude < 1.e-15)
                    continue;
                axis /= magnitude;
                if (glm::dot(z - x, axis) > 0)
                    axis = -axis;
                const double d = std::max(0., glm::dot(x - a, axis));
                if (d >= depth)
                    continue;
                depth = d;
                best = {roundGap(a + d * axis, b + d * axis, x, y, 0).point, axis, -d};
            }
            return best;
        }
    } else {
        const bool first = std::abs(h) <= std::abs(k);
        const auto v = first ? a : b;
        const double d = first ? h : k;
        const auto p = v - d * f.normal;
        if (f.inside(p))
            return {p, h + k >= 0 ? f.normal : -f.normal, std::abs(d)};
    }
    auto gap = roundGap(a, b, f.p[0], f.p[1], 0);
    for (int i = 1; i < 3; ++i) {
        auto next = roundGap(a, b, f.p[i], f.p[(i + 1) % 3], 0);
        if (next.separation < gap.separation)
            gap = next;
    }
    if (gap.separation < 1.e-12)
        gap.normal = h + k >= 0 ? f.normal : -f.normal;
    return gap;
}

struct Motion {
    D a,b,va,vb;
    double r,dr;
    Motion(const Capsule3D& from,const Capsule3D& to)
        :a(from.a),b(from.b),va(D(to.a)-a),vb(D(to.b)-b),r(from.radius),dr(double(to.radius)-r) {}
    Motion(D a,D b,double radius):a(a),b(b),va(0),vb(0),r(radius),dr(0) {}
    void local(const glm::dmat3& inverse,D origin) {
        a=inverse*(a-origin); b=inverse*(b-origin);
        va=inverse*va; vb=inverse*vb;
    }
};
void valid(const Capsule3D& shape) {
    if (!finite(shape.a) || !finite(shape.b) || !(shape.radius>0 && std::isfinite(shape.radius)))
        throw std::invalid_argument("trace needs finite coordinates and positive radius");
}

// On the remaining interval, solve for contact with endpoints, edge
// interiors, and (for boxes) flat faces. Reject roots outside the finite
// features by measuring the true separation at each candidate time.
std::optional<Impact3D> featureContact(const Motion& m, const Motion& n, const D* half, const Triangle* face,
                                       double start) {
    using namespace contact_roots;
    const double span=1-start;
    const auto a=line(m.a+start*m.va,span*m.va),b=line(m.b+start*m.vb,span*m.vb);
    const double dr=m.dr+n.dr;
    const Polynomial r{{m.r+n.r+start*dr,dr*span}};
    const auto rr=r*r;
    double best=2;
    std::optional<Impact3D> hit;
    const auto test=[&](const Polynomial& p) {
        Cuts roots;
        roots.insert(p);
        for (int i=1;i<roots.size && roots.value[i]<best;++i) {
            const double t=start+roots.value[i]*span;
            const auto x=m.a+m.va*t,y=m.b+m.vb*t;
            const auto gap = face   ? triangleGap(x, y, *face)
                             : half ? boxGap(x, y, *half)
                                    : roundGap(x, y, n.a + n.va * t, n.b + n.vb * t, n.r + n.dr * t);
            if (gap.separation-(m.r+m.dr*t)>tolerance) continue;
            hit=Impact3D{Vec3(gap.point),Vec3(gap.normal),float(t),0};
            best=roots.value[i];
            break;
        }
    };
    if (face) {
        for (const auto* endpoint : {&a, &b}) {
            const auto height = dot(*endpoint - line(face->p[0]), line(face->normal));
            test(height - r);
            test(height + r);
        }
        for (int i = 0; i < 3; ++i)
            pair(a, b, line(face->p[i]), line(face->p[(i + 1) % 3]), rr, test);
    } else if (half) {
        for (int i=0;i<3;++i) {
            const auto width=Polynomial{{(*half)[i]}}+r;
            for (const auto* endpoint:{&a,&b}) {
                test((*endpoint)[i]-width);
                test((*endpoint)[i]+width);
            }
            const int j=(i+1)%3,k=(i+2)%3;
            for (double s:{-1.,1.}) for (double t:{-1.,1.}) {
                const D middle=(*half)[j]*s*axes[j]+(*half)[k]*t*axes[k];
                const D side=(*half)[i]*axes[i];
                pair(a,b,line(middle-side),line(middle+side),rr,test);
            }
        }
    } else {
        pair(a,b,line(n.a+start*n.va,span*n.va),line(n.b+start*n.vb,span*n.vb),rr,test);
    }
    return hit;
}

// Each supporting point moves linearly on the current separating axis.
// A contact needs at least one endpoint pair to close its projected gap.
// Jump directly to the earliest possible time, then find the new axis.
std::optional<Impact3D> advanceMotion(const Motion& moving, const Motion& other, const D* half = nullptr,
                                      const Triangle* face = nullptr) {
    double time=0;
    for (int k=0;k<24;++k) {
        const D a=moving.a+time*moving.va,b=moving.b+time*moving.vb;
        const D c=other.a+time*other.va,d=other.b+time*other.vb;
        const double radius=moving.r+time*moving.dr,second=other.r+time*other.dr;
        const auto gap = face ? triangleGap(a, b, *face) : half ? boxGap(a, b, *half) : roundGap(a, b, c, d, second);
        const double remaining=gap.separation-radius;
        if (remaining<=tolerance)
            return Impact3D{Vec3(gap.point),Vec3(gap.normal),float(time),float(!k?std::max(0.,-remaining):0.)};
        if (time>=1) return {};
        double next=2;
        const auto check=[&](D delta,D velocity) {
            const double closing=moving.dr+other.dr-glm::dot(velocity,gap.normal);
            if (closing<=0) return;
            const double space=glm::dot(delta,gap.normal)-radius-second;
            next=std::min(next,time+std::max(remaining,space)/closing);
        };
        if (half || face) {
            check(a-gap.point,moving.va); check(b-gap.point,moving.vb);
        } else {
            check(a-c,moving.va-other.va); check(a-d,moving.va-other.vb);
            check(b-c,moving.vb-other.va); check(b-d,moving.vb-other.vb);
        }
        if (next>1.+1.e-12 || next<=time) return {};
        time=std::min(next,1.);
    }
    return featureContact(moving, other, half, face, time);
}
std::optional<ShapeHit3D> traceBody(Motion motion,const Body3D& target,const rp::Transform& pose,
                                    const std::string& name) {
    const D origin=center(pose),half=D(target.size)*.5;
    const auto basis=rotation(pose);
    motion.local(glm::transpose(basis),origin);
    const bool box=target.shape=="box";
    const D tip(0,target.shape=="capsule"?half.y-half.x:0,0);
    const auto hit=advanceMotion(motion,Motion(-tip,tip,box?0:half.x),box?&half:nullptr);
    if (!hit) return {};
    return ShapeHit3D{name,Vec3(origin+basis*D(hit->point)),Vec3(basis*D(hit->normal)),
                      float(glm::length(motion.va+motion.vb)*.5*hit->fraction),hit->depth,target.sensor,hit->fraction};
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
                              float(step?0:std::max(0.,-remaining)),target.sensor,float(length>0?distance/length:0.)};
        }
        if (approach<=1.e-12) return {};
        distance+=remaining/approach;
        if (distance>length+tolerance) return {};
        distance=std::min(length,distance);
    }
    return {};
}
std::optional<ShapeHit3D> castSurface(const Capsule3D& shape, Vec3 delta, const Capsule3D* end,
                                      const rp::Transform& pose, const std::string& name, bool sensor,
                                      const rp::ConcaveMeshShape& surface, const CollisionMesh3D& mesh,
                                      rp::MemoryAllocator& allocator) {
    const auto basis = rotation(pose);
    const auto origin = center(pose);
    Motion motion(shape, end ? *end : shape);
    if (!end)
        motion.va = motion.vb = D(delta);
    motion.local(glm::transpose(basis), origin);
    const auto a = motion.a, b = motion.b, c = a + motion.va, d = b + motion.vb;
    const auto lo = glm::min(glm::min(a, b), glm::min(c, d)), hi = glm::max(glm::max(a, b), glm::max(c, d));
    const D pad = motion.r + std::max(motion.dr, 0.) + 1.e-5 +
                  glm::max(glm::abs(lo), glm::abs(hi)) * double(3 * std::numeric_limits<float>::epsilon());
    rp::Array<rp::Vector3> points(allocator), normals(allocator);
    rp::Array<uint32_t> ids(allocator);
    const rp::ConcaveShape& index = surface;
    index.computeOverlappingTriangles({rpPoint(Vec3(lo - pad)), rpPoint(Vec3(hi + pad))}, points, normals, ids,
                                      allocator);
    const auto point = [&](size_t i) {
        const auto& v = points[i];
        return D(v.x, v.y, v.z);
    };
    const auto length = glm::length((motion.va + motion.vb) * .5);
    const bool sliding = !end && !sensor && length > 0;
    const Motion fixed(D(0), D(0), 0);
    std::optional<Impact3D> best;
    int triangle = -1;
    double approach = 0;
    for (size_t i = 0; i < ids.size(); ++i) {
        const Triangle f(point(3 * i), point(3 * i + 1), point(3 * i + 2));
        if (sliding) {
            // A parallel move on a flat tiled floor can graze a different
            // triangle's edge. The plane already bounds every such edge.
            const double h = f.height(a), k = f.height(b), v = glm::dot(f.normal, motion.va);
            if ((std::min(h, k) >= motion.r - tolerance && v >= -1.e-9 * length) ||
                (std::max(h, k) <= tolerance - motion.r && v <= 1.e-9 * length))
                continue;
        }
        const auto hit = advanceMotion(motion, fixed, nullptr, &f);
        if (!hit)
            continue;
        const double speed = -glm::dot(motion.va, D(hit->normal));
        if (sliding && !hit->fraction && hit->depth <= tolerance && speed <= 1.e-9 * length)
            continue;
        // RP3D 0.10.2 ConcaveMeshShape::computeTriangleShapeId offsets the
        // dense triangle index by the face count. RaycastInfo has no offset.
        const int face = int(ids[i] - surface.getNbTriangles());
        if (best && std::tuple{best->fraction, -best->depth, -approach, triangle} <=
                        std::tuple{hit->fraction, -hit->depth, -speed, face})
            continue;
        approach = speed;
        triangle = face;
        best = hit;
    }
    if (!best)
        return {};
    return ShapeHit3D{name,
                      Vec3(origin + basis * D(best->point)),
                      Vec3(basis * D(best->normal)),
                      float(length * best->fraction),
                      best->depth,
                      sensor,
                      best->fraction,
                      triangle,
                      std::string(mesh.material(triangle))};
}
bool earlier(const ShapeHit3D& a,const ShapeHit3D& b) {
    return std::tie(a.fraction,a.distance,a.id)<std::tie(b.fraction,b.distance,b.id);
}
} // namespace

std::optional<Impact3D> contact3D(const Capsule3D& a0,const Capsule3D& a1,
                                  const Capsule3D& b0,const Capsule3D& b1) {
    valid(a0); valid(a1); valid(b0); valid(b1);
    return advanceMotion(Motion(a0,a1),Motion(b0,b1));
}
Capsule3D Capsule3D::standing(Vec3 feet,float radius,float height) {
    if (!(radius>0 && height>=2*radius && std::isfinite(height)))
        throw std::invalid_argument("standing capsule needs positive radius and height >= diameter");
    return {feet+Vec3(0,radius,0),feet+Vec3(0,height-radius,0),radius};
}
std::optional<ShapeHit3D> Collision3D::collect(const Capsule3D& shape,Vec3 delta,Filter3D filter,
                                             std::vector<ShapeHit3D>* hits,std::string_view skip,const Capsule3D* end) const {
    valid(shape);
    if (end) valid(*end);
    const Vec3 extent(std::max(shape.radius,end?end->radius:0.f)+1.e-5f);
    const Vec3 a=glm::min(shape.a,shape.b),b=glm::max(shape.a,shape.b);
    const Vec3 lo=glm::min(a,end?glm::min(end->a,end->b):a+delta)-extent;
    const Vec3 hi=glm::max(b,end?glm::max(end->a,end->b):b+delta)+extent;
    const double length=end?glm::length((D(end->a)-D(shape.a)+D(end->b)-D(shape.b))*.5):glm::length(D(delta));
    if (!(finite(delta) && finite(lo) && finite(hi) && length<=std::numeric_limits<float>::max()))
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
        const auto& pose = item.handle->getTransform();
        auto hit = item.surface ? castSurface(shape, delta, end, pose, id, body.sensor, *item.surface->shape,
                                              *item.surface->geometry->source, probes.allocator)
                   : end        ? traceBody(Motion(shape, *end), body, pose, id)
                                : cast(shape, direction, length, body, pose, id);
        if (!hit) continue;
        if (item.surface && item.surface->geometry->source->terrain) {
            const auto local =
                Vec3(glm::transpose(rotation(pose)) * (D(hit->point) - center(pose))) / item.surface->scale;
            hit->surface = item.surface->geometry->source->sample(hit->triangle, local);
        }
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
std::optional<ShapeHit3D> Collision3D::trace(const Capsule3D& from,const Capsule3D& to,Filter3D filter) const {
    return collect(from,Vec3(0),filter,nullptr,{},&to);
}
std::vector<ShapeHit3D> Collision3D::traceAll(const Capsule3D& from,const Capsule3D& to,Filter3D filter) const {
    std::vector<ShapeHit3D> hits;
    collect(from,Vec3(0),filter,&hits,{},&to);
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

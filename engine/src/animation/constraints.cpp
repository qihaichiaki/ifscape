#include "rig.hpp"
#include <algorithm>
#include <cmath>
#include <stdexcept>

namespace ifscape {
void PoseConstraint3D::validate() const {
    const auto finite=[](Vec3 v){ return std::isfinite(v.x) && std::isfinite(v.y) && std::isfinite(v.z); };
    if ((type!="aim" && type!="reach") || node.empty())
        throw std::invalid_argument("pose constraint requires type aim or reach and a glTF node");
    if (!(weight>=0 && weight<=1 && finite(target) && finite(axis) && finite(offset) && (!pole || finite(*pole))))
        throw std::invalid_argument("invalid pose weight or coordinates");
    if (!(limit>=0 && limit<=180 && glm::dot(axis,axis)>1.e-12f))
        throw std::invalid_argument("aim requires a non-zero axis and limit in 0..180 degrees");
    if (!(softness>=0 && std::isfinite(softness)) || (offset!=Vec3(0) && !preserveRotation))
        throw std::invalid_argument("reach needs non-negative softness and preserveRotation for a contact offset");
}
namespace animation {
namespace {
// Solve in model space. Use double precision in the triangle computation to
// avoid jitter near a straight limb. Only rigid rotations reach the palette.
using V=glm::dvec3;
using Q=glm::dquat;
constexpr Q identity(1,0,0,0);
constexpr double eps=1.e-9;

V perpendicular(V v) {
    const V axis=std::abs(v.x)<.75?V(1,0,0):V(0,1,0);
    return glm::normalize(glm::cross(v,axis));
}
Q turn(V from,V to,double weight=1.,double limit=180.) {
    const double a=glm::length(from),b=glm::length(to);
    if (a<eps || b<eps || weight==0) return identity;
    from/=a; to/=b;
    auto axis=glm::cross(from,to);
    const double length=glm::length(axis);
    const double dot=glm::clamp(glm::dot(from,to),-1.,1.);
    if (length<eps && dot>0) return identity;
    axis=length<eps?perpendicular(from):axis/length;
    const double angle=std::min(std::atan2(length,dot),glm::radians(limit));
    return glm::angleAxis(angle*weight,axis);
}
void rotate(Pose& pose,const Hierarchy& tree,size_t root,Q delta) {
    if (delta==identity) return;
    const auto p=Vec3(pose.matrices[root][3]);
    auto transform=glm::mat4_cast(glm::normalize(glm::quat(delta)));
    transform[3]=Vec4(p-glm::mat3(transform)*p,1);
    for (auto i:tree.branch(root)) pose.matrices[i]=transform*pose.matrices[i];
}

void reach(Pose& pose,const Hierarchy& tree,const PoseConstraint3D& control,size_t root,size_t mid,size_t tip) {
    const V a(pose.matrices[root][3]),b(pose.matrices[mid][3]),c(pose.matrices[tip][3]);
    const V target=V(control.target)-V(pose.matrices[tip]*Vec4(control.offset,0));
    const double upper=glm::length(b-a),lower=glm::length(c-b);
    if (!(upper>eps && lower>eps)) throw std::invalid_argument(control.node+": zero-length IK bone");
    const double dist=glm::length(target-a);
    const V line=dist>eps?(target-a)/dist:glm::length(c-a)>eps?glm::normalize(c-a):perpendicular(glm::normalize(b-a));
    // Transport the current elbow when no explicit pole is supplied. A
    // collinear pole falls back to the same choice instead of snapping.
    const auto project=[&](V v){return v-line*glm::dot(line,v);};
    auto bend=control.pole?project(V(*control.pole)-a):V(0);
    if (glm::length(bend)<eps) bend=project(turn(c-a,line)*(b-a));
    if (glm::length(bend)<eps) bend=project(b-a);
    bend=glm::length(bend)<eps?perpendicular(line):glm::normalize(bend);

    const double nearLimit=std::abs(upper-lower),farLimit=upper+lower;
    const double width=std::min(double(control.softness),farLimit-nearLimit);
    double d=std::clamp(dist,nearLimit,farLimit);
    if (width>eps && dist>farLimit-width)
        d=farLimit-width*std::exp(-(dist-(farLimit-width))/width);
    const double along=d>eps?(upper*upper-lower*lower+d*d)/(2*d):0;
    const double high=std::sqrt(std::max(0.,upper*upper-along*along));
    const auto elbow=line*along+bend*high;
    const auto first=turn(b-a,elbow);
    const auto second=turn(c-b,glm::conjugate(first)*(line*d-elbow));
    const Q base=glm::slerp(identity,first,double(control.weight));
    const Q joint=glm::slerp(identity,second,double(control.weight));
    rotate(pose,tree,root,base);
    rotate(pose,tree,mid,base*joint*glm::conjugate(base));
    if (control.preserveRotation) rotate(pose,tree,tip,glm::conjugate(base*joint));
}
} // namespace

void Rig::constrain(const Mesh& mesh,Pose& pose,const Hierarchy& tree) const {
    if (mesh.constraints.size()>16) throw std::invalid_argument("expected up to 16 pose constraints");
    for (const auto& control:mesh.constraints) {
        control.validate();
        const auto found=nodeNames.find(control.node);
        if (found==nodeNames.end()) throw std::invalid_argument(mesh.model+": missing constraint node "+control.node);
        const auto i=found->second;
        if (control.type=="aim") {
            const auto& m=pose.matrices[i];
            const V axis=glm::dmat3(m)*V(control.axis);
            rotate(pose,tree,i,turn(axis,V(control.target)-V(m[3]),control.weight,control.limit));
        } else {
            const auto mid=nodes[i].parent;
            if (mid<0 || nodes[mid].parent<0) throw std::invalid_argument(control.node+": reach needs two ancestors");
            if (control.weight>0) reach(pose,tree,control,size_t(nodes[mid].parent),size_t(mid),i);
        }
    }
}
} // namespace animation
} // namespace ifscape

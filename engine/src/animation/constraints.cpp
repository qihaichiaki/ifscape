#include "rig.hpp"
#include "graph_state.hpp"
#include "motion_contacts.hpp"
#include <algorithm>
#include <cmath>
#include <stdexcept>

namespace ifscape {
void PoseConstraint3D::validate() const {
    const auto finite=[](Vec3 v){ return std::isfinite(v.x) && std::isfinite(v.y) && std::isfinite(v.z); };
    if ((type != "aim" && type != "reach" && type != "rotate") || node.empty())
        throw std::invalid_argument("pose constraint requires type aim, reach or rotate and a glTF node");
    if (!(weight>=0 && weight<=1 && finite(target) && finite(axis) && finite(offset) && (!pole || finite(*pole))))
        throw std::invalid_argument("invalid pose weight or coordinates");
    if (!(limit >= 0 && limit <= 180))
        throw std::invalid_argument("pose constraint limit must be in 0..180 degrees");
    if (type == "aim" && glm::dot(axis, axis) <= 1.e-12f)
        throw std::invalid_argument("aim requires a non-zero axis");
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
void correctContacts(const Rig& rig, Pose& pose, const Hierarchy& tree, const MotionCorrection& plan) {
    for (size_t side = 0; side < 2; ++side) {
        const auto& path = plan.legs[side];
        if (!plan.transition && glm::dot(path.shift, path.shift) < 1.e-8f)
            continue;
        const auto& leg = plan.profile->legs[side];
        const auto foot = rig.nodeNames.find(leg.ankle), point = rig.nodeNames.find(leg.point);
        // A simplified animated LOD may omit toe joints. The primary rig's
        // bindings were validated when the index was loaded.
        if (foot == rig.nodeNames.end() || point == rig.nodeNames.end() ||
            rig.nodes[point->second].parent != int(foot->second))
            continue;
        const auto ankle = foot->second;
        const auto knee = rig.nodes[ankle].parent;
        if (knee < 0 || rig.nodes[knee].parent < 0)
            continue;
        const auto hip = rig.nodes[knee].parent;
        const auto p = [&](size_t i) { return Vec3(pose.matrices[i][3]); };
        const auto ball = p(point->second), joint = p(ankle), origin = p(hip);
        const auto upper = glm::distance(origin, p(knee)), lower = glm::distance(p(knee), joint);
        if (!(upper > 1.e-6f && lower > 1.e-6f))
            continue;
        // Follow the exact sampled pose outside a fade. Only an actual
        // transition needs the reconstructed trajectory of both feet.
        auto target = plan.transition ? path.target - (ball - joint) : joint + Vec3(path.shift.x, 0, path.shift.y);
        const auto reachLimit = upper + lower;
        const auto dy = target.y - origin.y;
        const auto radius = std::sqrt(std::max(0.f, reachLimit * reachLimit - dy * dy));
        const auto planar = Vec2(target.x - origin.x, target.z - origin.z);
        const auto distance = glm::length(planar);
        if (distance > radius) {
            // Prioritize preserving contact height. Let the final IK solve
            // absorb part of the overflow to soften straight-knee limits.
            const auto slide = planar * (.75f * (1 - radius / distance));
            target.x -= slide.x;
            target.z -= slide.y;
        }
        PoseConstraint3D control;
        control.target = target;
        control.weight = plan.weight;
        control.softness = .008f;
        reach(pose, tree, control, size_t(hip), size_t(knee), ankle);
    }
}
} // namespace

void Rig::constrain(const Mesh& mesh,Pose& pose,const Hierarchy& tree) const {
    if (mesh.constraints.size()>16) throw std::invalid_argument("expected up to 16 pose constraints");
    if (mesh.graph && mesh.graph->correction)
        correctContacts(*this, pose, tree, *mesh.graph->correction);
    for (const auto& control:mesh.constraints) {
        control.validate();
        size_t i;
        if (control.node.starts_with("#"))
            i = resolve(control.node, mesh.model);
        else {
            const auto found = nodeNames.find(control.node);
            if (found == nodeNames.end())
                throw std::invalid_argument(mesh.model + ": missing constraint node " + control.node);
            i = found->second;
        }
        if (control.type == "rotate") {
            const V vector(control.target);
            const auto degrees = glm::length(vector);
            if (degrees > eps && control.weight > 0 && control.limit > 0) {
                const auto angle = glm::radians(std::min(degrees, double(control.limit)) * control.weight);
                rotate(pose, tree, i, glm::angleAxis(angle, vector / degrees));
            }
        } else if (control.type == "aim") {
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

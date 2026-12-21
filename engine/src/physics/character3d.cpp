#include <ifscape/character3d.hpp>
#include <algorithm>
#include <cmath>
#include <stdexcept>

namespace ifscape {
namespace {
constexpr Vec3 up(0,1,0);
constexpr float epsilon=1.e-5f;
Vec3 flat(Vec3 v) { return {v.x,0,v.z}; }
Vec3 slide(Vec3 v,Vec3 n) { return v-n*std::min(0.f,glm::dot(v,n)); }
Vec3 approach(Vec3 v,Vec3 target,float step) {
    const float distance=glm::length(target-v);
    return distance<=step?target:v+(target-v)*(step/distance);
}
bool finite(Vec3 v) { return std::isfinite(glm::dot(v,v)); }
float yawDelta(const std::optional<glm::quat>& previous, const glm::quat& current) {
    if (!previous || *previous == current)
        return 0;
    // Twist about world up of the relative rotation. A tilting bridge need
    // not turn its rider. A half-turn about a horizontal axis has no unique
    // upright heading, so preserve the previous facing in that case.
    const auto delta = current * glm::conjugate(*previous);
    if (std::abs(delta.y) + std::abs(delta.w) < epsilon)
        return 0;
    return glm::degrees(2.f * std::atan2(delta.w < 0 ? -delta.y : delta.y, std::abs(delta.w)));
}
void validate(const Character3D& actor,const Controls3D& input,const CharacterTuning3D& t) {
    for (const float v:{t.radius,t.height,t.skin,t.speed,t.accel,t.brake,t.airAccel,t.airBrake,t.gravity,
                        t.jump,t.fall,t.cut,t.slope,t.stepHeight,t.snap,t.inherit})
        if (!(v>=0 && std::isfinite(v))) throw std::invalid_argument("expected nonnegative character tuning");
    if (!(t.skin>=epsilon && t.skin<t.radius && t.height>=2*t.radius && t.cut<=1 && t.slope<90 &&
          t.coyote>=0 && t.coyote<=3600 && t.buffer>=0 && t.buffer<=3600))
        throw std::invalid_argument("invalid character dimensions, slope, jump cut or grace period");
    if (actor.supportRotation && !(std::abs(glm::length(*actor.supportRotation) - 1) < .001f))
        throw std::invalid_argument("expected a unit supportRotation quaternion");
    if (!finite(actor.feet) || !finite(actor.velocity) || !finite(actor.supportWorld) ||
        !finite(actor.supportLocal) || !finite(Vec3(input.move,0)) || actor.grace<0 || actor.queued<0)
        throw std::invalid_argument("invalid character pose, timers or movement");
}

// A move probes several alternative paths. Only the accepted segments may
// trigger pickups, e.g. trying a stair under a low roof must not collect one.
struct Move {
    Character3D& actor;
    Collision3D scene;
    const CharacterTuning3D& t;
    const Filter3D solid;
    const float minY;
    bool traced{};
    Capsule3D shape(Vec3 feet) const { return Capsule3D::standing(feet,t.radius,t.height); }
    std::optional<ShapeHit3D> cast(Vec3 feet,Vec3 delta) const { return scene.sweep(shape(feet),delta,solid); }
    void move(Vec3 delta) {
        if (traced && delta==Vec3(0)) return;
        traced=true;
        const Filter3D sensors{solid.ignore,t.mask,QueryMode::sensors};
        for (auto& h:scene.sweepAll(shape(actor.feet),delta,sensors)) actor.sensors.push_back(std::move(h.id));
        actor.feet+=delta;
    }
    bool separate() {
        const Vec3 original=actor.feet;
        for (int i=0;i<8;++i) {
            const auto hits=scene.overlap(shape(actor.feet),solid);
            const auto deepest=std::max_element(hits.begin(),hits.end(),[](const auto& a,const auto& b) {
                return a.depth<b.depth;
            });
            if (deepest==hits.end() || deepest->depth<epsilon) return true;
            actor.feet+=deepest->normal*(deepest->depth+t.skin);
        }
        // A gap narrower than the character may have no valid pose.
        actor.feet=original;
        return false;
    }
    bool walkable(Vec3 normal) const { return normal.y+1.e-6f>=minY; }

    // At the outer edge of a stair the rounded foot initially touches the
    // top along an almost horizontal normal. Check the actual surface just
    // inside that edge before allowing slow movement to step up.
    std::optional<ShapeHit3D> rim(const ShapeHit3D& hit) const {
        const float width=std::min(.01f,t.radius*.1f);
        const Vec3 test=hit.point+width*(up*4.f-glm::normalize(flat(hit.normal))*2.f);
        const auto top=scene.sweep(Capsule3D::sphere(test,width),-up*(8.f*width),solid);
        if (!top || top->id!=hit.id || !walkable(top->normal)) return {};
        return top;
    }
    bool ledge(ShapeHit3D& hit) const {
        if (walkable(hit.normal)) return true;
        if (hit.normal.y<=0) return false;
        const auto top=rim(hit);
        if (!top) return false;
        hit.normal=top->normal;
        return true;
    }
    std::optional<ShapeHit3D> floor(float reach,bool allowEdge) const {
        auto hit=cast(actor.feet,-up*reach);
        // On a convex lip the rounded bottom finds an increasingly
        // steep normal even though the supporting face is still flat.
        // Keep following that plane until the downward sweep misses.
        // Never project the actor upwards onto a new obstacle.
        if (hit && allowEdge && t.flatBase && hit->normal.y>0 && hit->normal.y<.9999f) {
            if (const auto top=rim(*hit)) {
                const auto n=top->normal;
                const float drop=(glm::dot(actor.feet-top->point,n)-t.radius*(1-n.y))/n.y;
                if (drop>=0 && drop<=hit->distance && glm::dot(hit->normal,n)<.9999f) {
                    hit->distance=drop;
                    hit->normal=n;
                    return hit;
                }
            }
        }
        if (hit && (walkable(hit->normal) || (allowEdge && ledge(*hit)))) return hit;
        return {};
    }
    bool stair(Vec3 remaining) {
        const Vec3 forward=flat(remaining);
        if (t.stepHeight<=0 || glm::length(forward)<epsilon) return false;
        const Vec3 start=actor.feet;
        float lift=t.stepHeight+t.skin;
        if (const auto roof=cast(start,up*lift)) lift=roof->distance-t.skin;
        if (lift<=t.skin || cast(start+up*lift,forward)) return false;
        auto top=cast(start+up*lift+forward,-up*(lift+2*t.skin));
        if (!top || top->point.y>start.y+lift || !ledge(*top)) return false;
        const float rise=lift-top->distance+t.skin;
        if (rise<=t.skin || rise>lift+t.skin) return false;
        // The elevated cast checked clearance over the tread. Only visit
        // the headroom actually needed by this partial step.
        if (cast(start+up*rise,forward)) return false;
        move(up*rise);
        move(forward);
        actor.stepped=true;
        return true;
    }
    void travel(Vec3 delta,bool planar,bool supported) {
        for (int i=0;i<6;++i) {
            const float distance=glm::length(delta);
            if (distance<epsilon) return;
            const auto hit=cast(actor.feet,delta);
            if (!hit) { move(delta); return; }
            const Vec3 n=hit->normal;
            const Vec3 advance=delta*(std::max(0.f,hit->distance-t.skin)/distance);
            if (advance!=Vec3(0)) move(advance);
            delta-=advance;
            if (walkable(n)) {
                if (!planar && delta.y<=0) { actor.velocity.y=0; return; }
                delta=slide(delta,n);
            } else if (n.y<-.01f && !planar && delta.y>0) {
                actor.ceilingId=hit->id;
                actor.velocity.y=0;
                actor.cutting=false;
                return;
            } else {
                if (planar && supported && n.y>=-.001f && !actor.stepped && stair(delta)) return;
                actor.wallId=hit->id;
                actor.wallNormal=n;
                // Project input against a vertical wall on unwalkable slopes.
                // Gravity still slides along their true contact plane.
                const Vec3 wall=planar && n.y>0?glm::normalize(flat(n)):n;
                delta=slide(delta,wall);
                actor.velocity=slide(actor.velocity,wall);
            }
        }
    }
};
} // namespace

void Character3D::step(Collision3D scene,const Controls3D& input,const CharacterTuning3D& t,
                       std::string_view ignore) {
    validate(*this,input,t);
    const bool wasGrounded=grounded();
    jumped=landed=stepped=stuck=false;
    wallId.clear(); wallNormal={}; ceilingId.clear(); sensors.clear();
    const Filter3D solid{ignore,t.mask};
    Move move{*this,scene,t,solid,std::cos(glm::radians(t.slope))};

    // Carry the same point, including yaw of the supporting body. Entity
    // replacement and explicit teleports both invalidate the old anchor.
    carried=Vec3(0);
    carriedYaw = 0;
    if (wasGrounded && supportInstance && feet==supportWorld) {
        const auto pose=scene.support(floorId);
        if (pose && pose->instance==supportInstance) {
            carriedYaw = yawDelta(supportRotation, glm::quat_cast(pose->rotation));
            Vec3 carry=pose->center+pose->rotation*supportLocal-supportWorld;
            if (glm::length(carry)>epsilon) {
                if (const auto hit=scene.collect(move.shape(feet),carry,solid,nullptr,floorId))
                    carry=glm::normalize(carry)*std::max(0.f,hit->distance-t.skin);
                move.move(carry);
                carried=carry;
            }
        }
    }
    floorId.clear(); floorNormal=up;
    floorMaterial.clear();
    floorSurface = {};
    supportInstance=0; supportLocal=supportWorld={};
    supportRotation.reset();
    if (!move.separate()) {
        stuck=true; velocity={}; grace=queued=0; cutting=false;
        return;
    }
    const float nearGround=3*t.skin;
    const auto ground=velocity.y<=0?move.floor(nearGround+(wasGrounded?t.snap:0),wasGrounded):std::nullopt;
    if (input.cancelled) { grace=queued=0; cutting=false; }
    if (ground) { velocity.y=0; grace=t.coyote; cutting=false; }
    const bool wantsJump=!input.cancelled && (input.jump || queued>0);
    if (input.jump && !input.cancelled) queued=t.buffer;
    else if (queued>0) --queued;
    const auto wish=input.cancelled?Vec2(0):input.move/std::max(1.f,glm::length(input.move));
    const bool driving=wish!=Vec2(0);
    const float accel=ground?(driving?t.accel:t.brake):(driving?t.airAccel:t.airBrake);
    if (ground && t.turnWithSupport && carriedYaw != 0) {
        // Turn the previous ground velocity before steering in world axes.
        // Departure then adds the support's linear momentum once.
        const float angle = glm::radians(carriedYaw), co = std::cos(angle), sn = std::sin(angle);
        velocity = {co * velocity.x + sn * velocity.z, velocity.y, co * velocity.z - sn * velocity.x};
    }
    velocity=approach(flat(velocity),Vec3(wish.x,0,wish.y)*t.speed,accel*dt)+up*velocity.y;
    Vec3 inherited(0);
    if (wantsJump && (ground || grace>0) && t.jump>0) {
        jumped=true; cutting=true; queued=grace=0;
        velocity.y=t.jump;
        inherited = t.inherit * (carried / dt);
        inherited.y = std::max(0.f, inherited.y);
    } else if (!ground && grace>0) --grace;
    if (cutting && !input.jumpHeld && velocity.y > 0) {
        velocity.y *= t.cut;
        inherited.y *= t.cut;
        cutting = false;
    }
    const bool anchored=ground && !jumped;
    if (!anchored) velocity.y=std::max(-t.fall,velocity.y-t.gravity*dt);
    if (velocity.y<=0) cutting=false;
    Vec3 planar=flat(velocity)*dt;
    if (anchored && planar!=Vec3(0)) {
        const float distance=glm::length(planar);
        planar.y=-glm::dot(ground->normal,planar)/ground->normal.y;
        planar=glm::normalize(planar)*distance;
    }
    // Carry already swept this tick's support displacement. Integrate only
    // the relative launch, but let contacts clip the outgoing world velocity.
    const auto rise = velocity.y;
    velocity += inherited;
    if (rise > 0)
        move.travel(up * (rise * dt), false, false);
    move.travel(planar,true,anchored);
    if (velocity.y<0) move.travel(up*(velocity.y*dt),false,false);
    if (velocity.y<=0 && !jumped) {
        const auto floor=move.floor(nearGround+(anchored?t.snap:0),anchored);
        if (floor) {
            move.move(up*(t.skin-floor->distance));
            velocity.y=0;
            landed=!wasGrounded;
            grace=t.coyote;
            floorId=floor->id; floorNormal=floor->normal;
            floorMaterial = floor->material;
            floorSurface = floor->surface;
            if (const auto pose=scene.support(floorId)) {
                supportInstance=pose->instance;
                supportWorld=feet;
                supportLocal=glm::transpose(pose->rotation)*(feet-pose->center);
                supportRotation = glm::quat_cast(pose->rotation);
            }
        }
    }
    if (!move.traced) move.move(Vec3(0));
    std::sort(sensors.begin(),sensors.end());
    sensors.erase(std::unique(sensors.begin(),sensors.end()),sensors.end());
}
} // namespace ifscape

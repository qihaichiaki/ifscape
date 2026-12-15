#include <ifscape/platform2d.hpp>
#include <algorithm>
#include <cmath>
#include <limits>
#include <stdexcept>

namespace ifscape {
namespace {
using Solids = std::span<const Platform2D>;
constexpr double eps = 1e-7;
constexpr double hz = 60;

void require(bool ok, const char* error) {
    if (!ok) throw std::invalid_argument(error);
}
bool bounded(double x) { return std::abs(x) <= 1e9; }
void validate(Bounds2D r) {
    require(bounded(r.x) && bounded(r.y) && bounded(r.w) && bounded(r.h)
            && r.w > eps && r.h > eps, "invalid 2D bounds (expected finite x,y and positive w,h)");
}
void validate(Bounds2D box, Solids solids) {
    validate(box);
    std::set<std::string_view> ids;
    for (const auto& s : solids) {
        validate(s.box);
        require(bounded(s.dx) && bounded(s.dy), "invalid platform displacement");
        require(!s.id.empty() && ids.insert(s.id).second, "platform id must be nonempty and unique");
    }
}
Bounds2D at(const Platform2D& s, double time) {
    auto r = s.box;
    r.x -= (1-time)*s.dx;
    r.y -= (1-time)*s.dy;
    return r;
}
bool overlap(double x, double w, double other, double size) {
    return x+w > other+eps && x < other+size-eps;
}
struct Support {
    Contacts2D touch;
    const Platform2D* floor = nullptr;
    bool stuck{};
};
// Classify the final surfaces separately from impacts. Touching one corner
// never grounds a character. Stable IDs settle ties at a platform seam.
using Passing = std::span<const std::string>;
bool crossed(Passing tops,const std::string& id) {
    return std::find(tops.begin(),tops.end(),id)!=tops.end();
}
Support probe(Bounds2D b, Solids solids, double time, std::optional<double> approachY = {}, Passing passing = {}) {
    Support p;
    bool solidFloor=false;
    for (const auto& s : solids) {
        const auto r = at(s,time);
        const bool alongX = overlap(b.x,b.w,r.x,r.w);
        const bool alongY = overlap(b.y,b.h,r.y,r.h);
        auto face = [&](std::string& id, double gap) {
            if (std::abs(gap)>eps || (!id.empty() && id<=s.id)) return false;
            id = s.id;
            return true;
        };
        if (alongX && std::abs(b.y+b.h-r.y)<=eps) {
            // Remember the crossed top only at this exact boundary. The
            // next sweep may still land on it, e.g. when a lift reverses.
            if (s.oneWay && approachY && *approachY < s.dy-eps) {
                p.touch.passing.push_back(s.id);
                continue;
            }
            if (s.oneWay && crossed(passing,s.id)) continue;
            if (!s.oneWay) solidFloor=true;
            if (face(p.touch.floorId, b.y+b.h-r.y)) p.floor = &s;
        }
        if (s.oneWay) continue;
        if (alongX) face(p.touch.ceilingId, b.y-r.y-r.h);
        if (alongY) {
            face(p.touch.leftId,b.x-r.x-r.w);
            face(p.touch.rightId,b.x+b.w-r.x);
        }
        if (alongX && alongY) p.stuck = true;
    }
    if (p.touch.passing.size()>1) std::sort(p.touch.passing.begin(),p.touch.passing.end());
    p.touch.oneWayFloor=p.floor && !solidFloor;
    return p;
}

struct Interval { double enter, exit; };
// Times on this axis relative to the remaining part of the current step.
// A stationary coordinate exactly on an edge is free to slide along it.
Interval sweepAxis(double a, double size, double b, double length, double delta) {
    constexpr double inf = std::numeric_limits<double>::infinity();
    if (std::abs(delta)<eps)
        return overlap(a,size,b,length) ? Interval{-inf,inf} : Interval{inf,-inf};
    double near = b-a-size, far = b+length-a;
    if (delta<0) std::swap(near,far);
    return {std::abs(near)<=eps ? 0 : near/delta, far/delta};
}
struct Impact {
    const Platform2D* solid{};
    double time{};
    bool horizontal{};
};
Impact earliest(Bounds2D b, double dx, double dy, double time, Solids solids) {
    Impact best{nullptr,1-time};
    for (const auto& s : solids) {
        const auto r = at(s,time);
        const double vx = dx-s.dx, vy = dy-s.dy;
        const Interval x = sweepAxis(b.x,b.w,r.x,r.w,vx);
        const Interval y = sweepAxis(b.y,b.h,r.y,r.h,vy);
        const double t = std::max(x.enter,y.enter);
        if (t<0 || t>best.time || t>=std::min(x.exit,y.exit)) continue;
        const bool horizontal = x.enter>y.enter;
        if (s.oneWay && (horizontal || vy<=0 || b.y+b.h>r.y+eps)) continue;
        if (best.solid && t==best.time && best.solid->id<=s.id) continue;
        best = {&s,t,horizontal};
    }
    return best;
}
Motion2D sweep(Bounds2D box, double dx, double dy, Solids solids) {
    Motion2D m;
    double time = 0, approachY = dy;
    // A single static corner needs at most two constraints. Keep extra
    // iterations for successive moving contacts and stop on a crush.
    for (int pass=0; pass<8 && time<1; ++pass) {
        const auto hit = earliest(box,dx,dy,time,solids);
        if (hit.time>0) approachY=dy;
        box.x += dx*hit.time;
        box.y += dy*hit.time;
        time += hit.time;
        if (!hit.solid) { time = 1; break; }
        const auto& s = *hit.solid;
        const auto r = at(s,time);
        if (hit.horizontal) {
            auto& id=dx>s.dx?m.hits.rightId:m.hits.leftId;
            if (id.empty()) id=s.id;
            box.x = dx>s.dx ? r.x-box.w : r.x+r.w;
            dx = s.dx;
            m.blockedX = true;
        } else {
            auto& id=dy>s.dy?m.hits.floorId:m.hits.ceilingId;
            if (id.empty()) id=s.id;
            box.y = dy>s.dy ? r.y-box.h : r.y+r.h;
            dy = s.dy;
            m.blockedY = true;
        }
    }
    auto p = probe(box,solids,1,approachY);
    m.box = box;
    m.contacts = std::move(p.touch);
    m.stuck = p.stuck || time<1;
    return m;
}

// Only search when a rising character hit a ceiling. Check the sideways
// path at the START of the step too, so correction cannot skip a thin wall.
Motion2D corrected(Bounds2D box, double dx, double dy, Solids solids, int pixels) {
    const auto direct = sweep(box,dx,dy,solids);
    if (!pixels || dy>=0 || direct.hits.ceilingId.empty() || direct.stuck) return direct;
    for (int k=1; k<=pixels; ++k) {
        const int preferred = dx<0 ? -k : k;
        for (int offset : {preferred,-preferred}) {
            auto start = box;
            start.x += offset;
            const double left = std::min(box.x,start.x);
            bool clear = true;
            for (const auto& s : solids) {
                const auto r = at(s,0);
                if (!s.oneWay && overlap(left,box.w+k,r.x,r.w) && overlap(box.y,box.h,r.y,r.h)) {
                    clear = false;
                    break;
                }
            }
            if (!clear) continue;
            auto candidate = sweep(start,dx,dy,solids);
            if (!candidate.blockedY && !candidate.blockedX && !candidate.stuck) {
                candidate.correction = offset;
                return candidate;
            }
        }
    }
    return direct;
}

double approach(double from, double to, double change) {
    return from + std::clamp(to-from,-change,change);
}
int side(const Contacts2D& contacts) {
    return !contacts.leftId.empty() ? -1 : !contacts.rightId.empty() ? 1 : 0;
}
// A grace period is permission to use a recent wall, not a wider collider.
// The actual side must still be present, in reach, and unobstructed.
bool reachable(Bounds2D actor, int direction, std::string_view id, Solids solids, double time, double reach) {
    if (!direction || id.empty()) return false;
    for (const auto& target:solids) if (target.id==id && !target.oneWay) {
        const auto r=at(target,time);
        if (!overlap(actor.y,actor.h,r.y,r.h)) return false;
        const double gap=direction<0 ? actor.x-r.x-r.w : r.x-actor.x-actor.w;
        if (gap < -eps || gap>reach+eps) return false;
        const double left=direction<0 ? r.x+r.w : actor.x+actor.w;
        for (const auto& s:solids) if (&s!=&target && !s.oneWay) {
            const auto other=at(s,time);
            if (overlap(left,gap,other.x,other.w) && overlap(actor.y,actor.h,other.y,other.h))
                return false;
        }
        return true;
    }
    return false;
}
void validate(const PlatformTuning& t) {
    for (double n : {t.speed,t.accel,t.brake,t.airAccel,t.airBrake,t.gravity,t.fall,t.jump,
                     t.wallSlide,t.wallJump,t.dashSpeed,t.inherit,t.dropSpeed})
        require(n>=0 && bounded(n), "expected nonnegative platformer speeds, rates and inheritance");
    require(t.cut>=0 && t.cut<=1 && t.dashEnd>=0 && t.dashEnd<=1, "cut and dashEnd must be in [0,1]");
    require(t.corner>=0 && t.corner<=16, "corner must be 0..16 pixels");
    require(t.wallGrace>=0 && t.wallReach>=0 && t.wallReach<=16,
            "expected nonnegative wallGrace and wallReach in [0,16]");
    require(t.coyote>=0 && t.buffer>=0 && t.dashSteps>0 && t.dashBuffer>=0 && t.wallLock>=0,
            "invalid platformer tick count");
}
} // namespace

Motion2D move2D(Bounds2D box, double dx, double dy, Solids solids) {
    validate(box,solids);
    require(bounded(dx) && bounded(dy), "invalid 2D displacement");
    return sweep(box,dx,dy,solids);
}

void Platformer::step(const Controls2D& controls, Solids solids, const PlatformTuning& t) {
    validate(t);
    validate(box,solids);
    require(bounded(vx) && bounded(vy) && (face==1 || face==-1), "invalid velocity or facing");
    require(grace>=0 && queued>=0 && dashLeft>=0 && lockLeft>=0, "invalid platformer countdown");
    require(wallLeft>=0 && wallSide>=-1 && wallSide<=1, "invalid wall grace state");
    require(dashQueued>=0 && queuedDashX>=-1 && queuedDashX<=1 && queuedDashY>=-1 && queuedDashY<=1 &&
            (!dashQueued || queuedDashX || queuedDashY), "invalid buffered dash state");
    jumped = landed = dashed = wallAssisted = dashBuffered = dropped = false;
    dropId.clear();
    canceled = controls.cancelled;
    const auto in = canceled ? Controls2D{} : controls;
    const int x = int(in.right)-int(in.left), y = int(in.down)-int(in.up);
    const auto start = probe(box,solids,0,{},contacts.passing);
    const auto* floor = vy>=0 ? start.floor : nullptr;
    const int wall=side(start.touch);
    const bool allowGrace=t.wallGrace>0 && t.wallReach>0 && t.wallJump>0;
    reason = "none";
    if (canceled) {
        queued = grace = lockLeft = 0;
        if (dashLeft) { dashLeft = 0; vx *= t.dashEnd; vy *= t.dashEnd; }
        reason = "canceled";
    }
    if (floor && !dashLeft) dashReady = true;
    if (!dashLeft && !lockLeft && x) face = x;
    const bool charged=dashReady && t.dashSpeed>0;
    const auto clearDash=[&] { dashQueued=queuedDashX=queuedDashY=0; };
    if (canceled || !charged || !t.dashBuffer) clearDash();
    if ((in.dash || dashQueued) && !dashLeft && charged) {
        dashBuffered=!in.dash;
        const int ax=dashBuffered ? queuedDashX : (x || y ? x : face);
        const int ay=dashBuffered ? queuedDashY : y;
        const double scale=t.dashSpeed*(ax && ay ? .7071067811865476 : 1.0);
        vx=ax*scale;
        vy=ay*scale;
        if (ax) face=ax;
        clearDash();
        dashLeft = t.dashSteps;
        dashed = true;
        dashReady = cutting = false;
        grace = queued = lockLeft = 0;
        reason = "dash";
    } else if (in.dash && charged && dashLeft && t.dashBuffer) {
        // The pickup has already restored charge. Preserve the direction of
        // the press, even if the player releases it before the lock ends.
        dashQueued=t.dashBuffer;
        queuedDashX=x || y ? x : face;
        queuedDashY=y;
        reason="dash_queued";
    } else if (in.dash) reason="dash_locked";
    else if (dashQueued && --dashQueued==0) {
        clearDash();
        reason="dash_expired";
    }

    // At a seam, skip only the one-way tops actually touching our feet.
    // A lower surface, however close, must still see the full sweep. Pass
    // the descending support in relative space so no ignore timer is needed.
    std::vector<Platform2D> retained;
    double descent=0;
    if (in.drop && floor && start.touch.oneWayFloor && !start.stuck && !dashLeft &&
        t.dropSpeed>0 && t.fall>0) {
        retained.reserve(solids.size());
        for (const auto& s:solids) {
            const auto r=at(s,0);
            if (s.oneWay && std::abs(box.y+box.h-r.y)<=eps && overlap(box.x,box.w,r.x,r.w) &&
                !crossed(contacts.passing,s.id))
                descent=std::max(descent,s.dy);
            else retained.push_back(s);
        }
        dropId=floor->id;
        dropped=true;
        floor=nullptr;
        solids=retained;
        grace=queued=0;
        cutting=false;
        vy=t.dropSpeed;
        reason="drop";
    }
    const bool wantsJump = !dropped && (in.jump || queued>0);
    auto launch = [&](const Platform2D* platform, const char* why) {
        jumped = true;
        vy = -t.jump;
        if (platform) {
            vx += t.inherit*hz*platform->dx;
            vy += t.inherit*hz*std::min(0.,platform->dy);
        }
        queued = grace = 0;
        cutting = true;
        reason = why;
    };
    auto shorten = [&] {
        if (cutting && !in.jumpHeld) {
            if (vy<0) vy *= t.cut;
            cutting = false;
        }
    };
    const bool dashing = dashLeft>0;
    if (!dashing) {
        if (lockLeft) --lockLeft;
        else {
            const double rate = floor ? (x ? t.accel : t.brake) : (x ? t.airAccel : t.airBrake);
            vx = approach(vx,x*t.speed,rate/hz);
        }
        if (wantsJump && t.jump>0 && (floor || grace)) launch(floor, floor ? "ground" : "grace");
        else if (wantsJump && t.jump>0 && t.wallJump>0) {
            wallAssisted=!wall && allowGrace && wallLeft>0 && !start.stuck &&
                         reachable(box,wallSide,wallId,solids,0,t.wallReach);
            if (wall || wallAssisted) {
                launch(nullptr,"wall");
                face=-(wall ? wall : wallSide);
                vx=face*t.wallJump;
                lockLeft=t.wallLock;
            }
        }
        shorten();
        if (!jumped) {
            vy = std::min(t.fall,vy+t.gravity/hz);
            if (t.wallSlide>0 && wall && wall==x) vy = std::min(vy,t.wallSlide);
        }
        if (vy>=0) cutting = false;
    }
    const bool carry = floor && !jumped && !dashing;
    const double dx = vx/hz + (carry ? floor->dx : 0);
    const double dy = vy/hz + (carry ? floor->dy : descent);
    auto m = corrected(box,dx,dy,solids,t.corner);
    box = m.box;
    contacts = std::move(m.contacts);
    hits = std::move(m.hits);
    correction = m.correction;
    stuck = m.stuck;
    if (m.blockedX) vx = 0;
    if (m.blockedY) { vy = 0; cutting = false; }
    if (dashing && --dashLeft==0) { vx *= t.dashEnd; vy *= t.dashEnd; }
    landed = contacts.grounded() && !floor && !jumped;
    if (contacts.grounded() && !dashLeft) {
        dashReady = true;
        if (wantsJump && !jumped && !dashing && t.jump>0) {
            // A buffered launch consumes the landing tick. Movement starts
            // next tick, with no second opportunity to jump at this surface.
            const auto support=std::find_if(solids.begin(),solids.end(),
                                            [&](const auto& s){ return s.id==contacts.floorId; });
            launch(&*support,"buffer");
            shorten();
            contacts.floorId.clear();
            contacts.oneWayFloor=false;
        }
    }
    if (!jumped && !dashing && !canceled) {
        if (contacts.grounded() || floor) grace = t.coyote;
        else if (grace) --grace;
    }
    if (!allowGrace || jumped || dashing || canceled || stuck || contacts.grounded()) wallLeft=0;
    else {
        const int endWall=side(contacts);
        if (endWall || wall) {
            const auto& touch=endWall ? contacts : start.touch;
            wallSide=endWall ? endWall : wall;
            wallId=wallSide<0 ? touch.leftId : touch.rightId;
            wallLeft=t.wallGrace;
        } else if (wallLeft) --wallLeft;
        if (!endWall && wallLeft && !reachable(box,wallSide,wallId,solids,1,t.wallReach)) wallLeft=0;
    }
    if (!wallLeft) { wallSide=0; wallId.clear(); }
    if (!jumped && !canceled && !dropped) {
        if (in.jump && !dashed) {
            queued = t.buffer;
            reason = queued ? "queued" : "no_support";
        } else if (queued && --queued==0) reason = "expired";
    }
}
} // namespace ifscape

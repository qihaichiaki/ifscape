#include <ifscape/footing3d.hpp>
#include "foot_contact.hpp"
#include <glm/gtc/quaternion.hpp>
#include <algorithm>
#include <array>
#include <cmath>
#include <numbers>
#include <stdexcept>

namespace ifscape {
namespace {
constexpr Vec3 up{0,1,0};
constexpr float epsilon=.00001f;
constexpr float releaseHeight = .032f;
constexpr size_t capacity=16; // Mesh::constraints limit
Vec2 flat(Vec3 v) { return {v.x,v.z}; }
Vec3 level(Vec2 v) { return {v.x,0,v.y}; }
Vec3 point(Mat4 m,Vec3 p) { return Vec3(m*Vec4(p,1)); }
bool finite(auto v) { return std::isfinite(glm::dot(v,v)); }

void validate(const FootingTuning3D& t) {
    if (!finite(t.velocity))
        throw std::invalid_argument("footing velocity must be finite");
    if (!finite(t.treadAxis))
        throw std::invalid_argument("footing tread axis must be finite");
    if (!(t.minStance >= 0 && std::isfinite(t.minStance)))
        throw std::invalid_argument("footing minStance must be finite and non-negative");
    if (!(t.nearPlant >= 0 && t.nearPlant <= 1))
        throw std::invalid_argument("footing nearPlant must be in 0..1");
    if (!(t.toeRoll >= 0 && t.toeRoll <= 1))
        throw std::invalid_argument("footing toeRoll must be in 0..1");
    if (!(t.releaseTime >= 0 && t.releaseTime <= 1))
        throw std::invalid_argument("footing releaseTime must be in 0..1 seconds");
    if (t.arc) {
        const auto& a = *t.arc;
        if (!std::isfinite(a.curvature) || !(std::abs(a.heading) <= 180 && a.maxYaw >= 0 && a.maxYaw <= 90) ||
            !(a.maxOffset >= 0 && std::isfinite(a.maxOffset)))
            throw std::invalid_argument("invalid footing arc curvature, heading, yaw limit or offset");
    }
    if (!std::isfinite(t.floorOffset) || !(t.slope>=0 && t.slope<90))
        throw std::invalid_argument("invalid footing reference or slope");
    for (const float n : {t.above, t.below, t.maxLift, t.maxDrop, t.dropSpeed, t.maxShift, t.softness, t.lockSpeed})
        if (!(n>=0 && std::isfinite(n))) throw std::invalid_argument("invalid footing distance or speed");
    if (!(t.above+t.below>0 && std::isfinite(t.above+t.below)))
        throw std::invalid_argument("empty footing search interval");
}

float toeClearance(float height, float rise) {
    return .056f * glm::smoothstep(.034f, .120f, height) * glm::smoothstep(.010f, .080f, rise);
}

struct Surface {
    const Footing3D::Ground& query;
    const Footing3D::Ground& ahead;
    const FootingTuning3D& tuning;
    float floor;
    Vec2 origin;
    std::optional<float> sample(Vec2 xz,bool forecast=false) const {
        const auto y=(forecast?ahead:query)(xz);
        if (!y) return {};
        if (!std::isfinite(*y)) throw std::invalid_argument("non-finite footing height");
        if (!forecast && (*y>floor+tuning.above || *y<floor-tuning.below)) return {};
        return y;
    }

    // Locate a riser along the planned stride, without needing a stair mesh
    // or a table of step sizes. A continuous incline has no flat neighbour.
    float inset(Vec2 centre, Vec2 direction, float shoe, float margin) const {
        const float reach = shoe + std::min(margin, tuning.maxShift);
        const auto middle=sample(centre,true);
        if (!middle) return 0;
        const auto a=sample(centre-direction*reach,true), b=sample(centre+direction*reach,true);
        if (!a || !b) return 0;
        const float before=std::abs(*middle-*a), after=std::abs(*middle-*b);
        if (std::max(before,after)<.035f || std::min(before,after)>.012f) return 0;
        const float sign=after>before?1.f:-1.f;
        const float rise=(sign>0?*b:*a)-*middle;
        if (std::abs(rise)>tuning.maxLift) return 0;
        float lo=0,hi=reach;
        for (int i=0;i<6;++i) {
            const float mid=(lo+hi)*.5f;
            const auto y=sample(centre+direction*(mid*sign),true);
            if (!y) return 0;
            if (std::abs(*y-*middle)>.5f*std::abs(rise)) hi=mid;
            else lo=mid;
        }
        // Near an up-step, place the foot on top. Otherwise pull its
        // overhanging edge back so the sole rests on a single tread.
        const float shift = rise > 0 && hi < .46f * shoe ? hi + reach : lo - reach;
        return sign*std::clamp(shift,-tuning.maxShift,tuning.maxShift);
    }

    // Probe a short distance ahead of the swinging sole. Raise it smoothly
    // before a riser arrives and let it down after clearing a ledge.
    float clearance(Vec2 start, Vec2 direction, float reach, float height, bool discrete = false) const {
        const auto edge=sample(start+direction*reach,true);
        if (!edge || *edge < height + .035f)
            return height;
        // At speed the probe can span two or more treads. Bracket the
        // first rise instead of jumping between two edges as the end of
        // the ray moves across the more distant one.
        const float threshold = std::min(.035f, .5f * (*edge - height));
        float lo = 0, hi = 1, bottom = height, top = *edge;
        for (int i=0;i<5;++i) {
            const float mid=.5f*(lo+hi);
            const auto y=sample(start+direction*(mid*reach),true);
            if (!y) return height;
            if (*y > height + threshold) {
                hi = mid;
                top = *y;
            } else {
                lo = mid;
                bottom = *y;
            }
        }
        // A continuous incline has no jump across the final bracket.
        // If every midpoint was already high, bottom still refers to the
        // ball, which can sit far below the leading edge on a slope.
        if (discrete) {
            if (lo == 0) {
                const auto first = sample(start, true);
                if (!first)
                    return height;
                bottom = *first;
            }
            if (top - bottom < .035f)
                return height;
        }
        const float target = top - bottom >= .035f ? top : *edge;
        if (target > height + tuning.maxLift)
            return height;
        return glm::mix(target, height, glm::smoothstep(0.f, 1.f, hi));
    }

    // With only a velocity, inspect the immediate sweep of the shoe.
    // Forecasting an entire stride under acceleration can send the target
    // to a different tread on the next tick. Keep its XZ unchanged.
    float sweep(const FootPose3D& f, Vec3 shift, bool rim, float highest, float sole, float desired) const {
        const auto v = flat(tuning.velocity);
        const float speed = glm::length(v);
        const float reach =
            std::min(.54f, speed * .070f + .5f * glm::length(f.tip - f.heel)) * glm::smoothstep(.15f, .75f, speed);
        if (reach <= .025f)
            return desired;
        const auto dir = v / speed;
        Vec3 front = f.tip + shift, back = f.heel + shift;
        if (glm::dot(dir, flat(front - back)) < 0)
            std::swap(front, back);
        const float height = sole - floor;
        // A raised toe can have a low trailing heel. An explicit swing
        // gap still identifies the unweighted foot approaching a step.
        const float weight = glm::smoothstep(.008f, .045f, std::max(height, f.clearance)) * (1 - f.plant);
        const auto edge = clearance(flat(front), dir, reach, highest, true);
        if (edge > highest) {
            const auto forecast = edge - sole + toeClearance(height, edge - floor);
            // Avoid pulling a rolling toe down behind the edge it crosses.
            // Only a swinging foot can anticipate a positive lift.
            desired = std::max(std::min(forecast, 0.f), glm::mix(desired, std::max(desired, forecast), weight));
        }
        if (!rim && weight > 0 && glm::dot(dir, flat(f.ball) - origin) < 0) {
            // A trailing heel can scrape a downhill tread. An obstacle
            // behind the leading leg must not delay the next touchdown.
            const auto behind = clearance(flat(back), -dir, reach, highest, true);
            if (behind > highest)
                desired = glm::mix(desired, std::max(desired, behind - back.y), weight);
        }
        return desired;
    }

    Vec3 horizontal(const FootPose3D& f) const {
        if (!f.stride) return {};
        const auto& s=*f.stride;
        if (!(s.swing>=0 && s.swing<=1) || !(s.margin>=0 && std::isfinite(s.margin)) || !finite(s.from) || !finite(s.to))
            throw std::invalid_argument("invalid footing stride");
        const float length=glm::length(s.to-s.from);
        if (!std::isfinite(length)) throw std::invalid_argument("invalid footing stride length");
        if (length<epsilon || tuning.maxShift==0) return {};
        const auto direction=(s.to-s.from)/length;
        const float width=std::abs(glm::dot(direction,flat(f.side)));
        const float half=.5f*(glm::length(f.heel-f.ball)+glm::length(f.ball-f.tip));
        const float reach=std::max(half+.22f*width,width)+.01f;
        const float blend=glm::smoothstep(.02f,.947f,s.swing);
        const float current=blend<1?inset(s.from,direction,reach,s.margin):0;
        const float next=blend>0?inset(s.to,direction,reach,s.margin):0;
        return level(direction*glm::mix(current,next,blend));
    }
};

struct Fit {
    bool hit=false;
    float heelPenetration = -INFINITY;
    float tipPenetration = -INFINITY;
    bool planted = false, tracking = false;
    Vec3 shift{0}, base{0};
    Vec3 source{0}; // unwarped ankle for measuring shin length and the original bend
    Vec2 previous{0}, shiftVelocity{0};
    std::optional<float> lift{};
    Vec3 pivot{0}, aim{0}, pitch{0};
    float requested = 0, minimum = 0, influence = 0, radius = 0;
    // World lift to clear the actual floor and two upper limits from
    // the hip. Forecast clearance yields before the anti-scuff margin.
    float contactLift = 0, preferredLift = INFINITY, reserveLift = INFINITY;

    float swingLift(const FootPose3D& foot) const { return contactLift + std::min(.04f, foot.clearance); }
};

Vec2 limited(Vec2 v, float maximum) {
    const float length = glm::length(v);
    return length > maximum ? v * (maximum / length) : v;
}

// Integrate the tangent over the forefoot's signed distance along the
// straight clip. Inside footsteps describe a smaller circle. Reconstruct
// the ankle from the rotated ball so a long shoe need not skid sideways.
Vec3 bend(FootPose3D& f, const FootArc3D& arc, const Mat4& model, const Mat4& inverse, float stanceWidth,
          std::span<const FootLock3D> locks, float floor) {
    const auto origin = flat(Vec3(model[3]));
    auto forward = flat(Vec3(model[2]));
    if (glm::length(forward) < epsilon)
        return Vec3(0);
    forward = glm::normalize(forward);
    const Vec2 lateral{forward.y, -forward.x};
    double x = glm::dot(flat(f.ball) - origin, lateral);
    const double z = glm::dot(flat(f.ball) - origin, forward);
    const double k = arc.curvature;
    const auto lead = glm::radians(double(arc.heading));
    const auto hip = glm::dot(flat(f.hip) - origin, lateral);
    // In a turn the ankle, displaced behind the ball by h, traces a
    // larger circle than the contact. Put the inside foot on a track
    // whose nearest approach to the midline clears the stance width:
    // R cos(lead) - hypot(R - x_ankle, h) >= clearance.
    if (stanceWidth > 0 && hip * k > 0) {
        const double side = hip > 0 ? 1 : -1;
        const double ankle = side * glm::dot(flat(f.joint) - origin, lateral);
        const double bound = std::min(.5 * stanceWidth, ankle);
        const double arm = glm::dot(flat(f.ball - f.joint), forward);
        // Heading can be supplied independently of curvature. Never
        // extrapolate that lag through more than a leg's length of travel.
        const auto lag = std::min(std::abs(lead), std::abs(k) * glm::length(f.hip - f.joint));
        const auto halfLag = std::sin(.5 * lag);
        const double shift = 2 * halfLag * halfLag / std::abs(k);
        const double radius = 1 / std::abs(k) - bound - shift;
        const double sag = radius > std::abs(arm)
                               ? arm * arm / (radius + std::sqrt(radius * radius - arm * arm))
                               : std::abs(arm);
        x += side * std::max(0., bound + shift + sag - ankle);
    }
    // Beyond a quarter turn the projected foot would start travelling
    // backwards. Sharp pivots should transfer to a turn-in-place clip.
    const auto quarter = .5 * std::numbers::pi;
    const auto angle = std::clamp(k * z, -quarter, quarter);
    const double limit = glm::radians(double(arc.maxYaw));
    double yaw = std::clamp(angle + lead, -limit, limit);
    // At the steering limit the ball alone leaves the heel free to
    // sweep across the ground. Keep the heel-to-ball heading as long
    // as both contact points bear weight. A rolling foot can swivel.
    const auto prior = std::ranges::find(locks, f.ankle, &FootLock3D::ankle);
    if (prior != locks.end() && prior->heel && !prior->swing && f.plant > 0) {
        const auto to = prior->position - *prior->heel;
        const auto from = flat(f.ball - f.heel);
        const auto dot = glm::dot(from, to);
        if (dot > epsilon) {
            const double contact = std::max({f.heel.y - floor, f.ball.y - floor, f.clearance});
            const auto sweep = std::abs(k) * glm::length(f.hip - f.joint);
            const auto load = f.plant * glm::smoothstep(.0, 1., sweep) *
                              (1 - glm::smoothstep(.002, double(releaseHeight), contact));
            const double locked = std::atan2(from.y * to.x - from.x * to.y, dot);
            // Let the foot pivot once the heel correction would span
            // a contact patch. Excess twist released all at once at
            // toe-off is more visible than a gradual frictional slip.
            const auto patch = std::atan2(2. * glm::length(f.side), double(glm::length(from)));
            if (patch > epsilon)
                yaw += load * std::clamp(std::clamp(locked, -limit, limit) - yaw, -patch, patch);
        }
    }
    const auto axis = glm::normalize(glm::mat3(inverse) * up);
    const auto world = glm::mat3(model) * glm::mat3_cast(glm::angleAxis(float(yaw), axis)) * glm::mat3(inverse);
    // 2 sin²(a/2) avoids cancellation when the path straightens.
    const auto half = std::sin(.5 * angle);
    const auto across = k == 0 ? x : x + (1 / k - x) * (2 * half * half);
    const auto along = k == 0 ? z : (1 / k - x) * std::sin(angle);
    const auto ball = origin + lateral * float(across * std::cos(lead) + along * std::sin(lead)) +
                      forward * float(along * std::cos(lead) - across * std::sin(lead));
    const auto ankle = f.joint;
    auto delta = ball - flat(ankle + world * (f.ball - ankle));
    if (stanceWidth > 0 && std::abs(hip) > epsilon) {
        const auto side = hip < 0 ? -lateral : lateral;
        const auto minimum = std::min(0.f, stanceWidth * .5f - glm::dot(flat(ankle) - origin, side));
        delta += side * std::max(0.f, minimum - glm::dot(delta, side));
    }
    f.joint += level(limited(delta, arc.maxOffset));
    const auto move = [&](Vec3 p) { return f.joint + world * (p - ankle); };
    f.heel = move(f.heel);
    f.ball = move(f.ball);
    f.tip = move(f.tip);
    f.side = world * f.side;
    return axis * float(glm::degrees(yaw));
}

Vec2 approach(Vec2 from, Vec2 to, const FootingTuning3D& t) {
    return limited(from + limited(to - from, t.lockSpeed * dt), t.maxShift);
}

// Anchor the ball rather than the ankle so authored toe roll still works.
// Bound both the offset and its speed. When reach is exhausted, the anchor
// follows the corrected contact instead of storing up a large release snap.
void plant(Fit& fit, const FootPose3D& f, const Surface& surface, std::span<const FootLock3D> locks) {
    const auto& t = surface.tuning;
    if (!(f.plant >= 0 && f.plant <= 1))
        throw std::invalid_argument(f.ankle + ": plant must be in 0..1");
    if (t.maxShift == 0 || t.lockSpeed == 0)
        return;
    // A blended support marker can decay before the toe rolls off. Use
    // the uncorrected sole relative to the reference floor so traversing
    // a slope cannot itself trigger the lock. A missed cast drops it.
    const auto prior =
        std::find_if(locks.begin(), locks.end(), [&](const auto& lock) { return lock.ankle == f.ankle; });
    // A downhill swing can cover much of a stride in the last few
    // centimetres. Catch close to the surface, allow more travel on roll-off.
    const float proximityHeight = prior == locks.end() || prior->swing ? .008f : releaseHeight;
    const auto proximity = [&](float y) {
        const float height = std::max(f.clearance, y - surface.floor);
        return t.nearPlant * (1 - glm::smoothstep(.004f, proximityHeight, height));
    };
    // Backward steps often finish on the heel with the toe lifted high.
    // Transfer a stance that has already settled. Catching the heel on
    // its approach would pull the knee forward before the shoe lands.
    const float ball = t.airborne ? 0 : std::max(f.plant, proximity(f.ball.y));
    const float heel = prior != locks.end() && !prior->swing && prior->heel && !t.airborne ? proximity(f.heel.y) : 0;
    const float toe = t.toeRoll > 0 && prior != locks.end() && !prior->swing && prior->tip && !t.airborne
                          ? t.toeRoll * proximity(f.tip.y) : 0;
    const float weight = std::max({ball, heel, toe});
    fit.planted = weight > 0;
    fit.tracking = !fit.planted && (f.stride ? !t.airborne && f.stride->swing > 0 : t.treadAxis != Vec2(0));
    if (prior == locks.end())
        return;
    const auto base = flat(fit.shift);
    Vec2 target = prior->position - flat(f.ball);
    // Preserve explicit ball support. Only the weight that the forefoot
    // has released may follow the rear pivot, including short idle steps.
    if (heel > ball)
        target = glm::mix(*prior->heel - flat(f.heel), target, ball / heel);
    if (toe > 0 && toe >= heel) {
        // The contact patch moves toward the toe as the heel rises.
        // Keeping the ball fixed during yaw would sweep a loaded toe in
        // an arc. Roll about the same material point on consecutive soles.
        const float span = std::max(epsilon, glm::distance(f.ball, f.tip));
        const auto roll = glm::smoothstep(.02f, .14f, (f.ball.y - f.tip.y) / span);
        target = glm::mix(target, *prior->tip - flat(f.tip), roll * toe / weight);
    }
    // Ignore a discontinuous jump of the uncorrected foot, independently
    // of any outstanding correction which still needs a smooth release.
    if (glm::length(target - prior->shift) > std::max(.5f, 3 * t.maxShift))
        return;
    // Changing gait or direction can move a predicted touchdown to the
    // opposite side of a riser. Rate-limit that change, but never catch
    // the previous airborne ball position on the first frame of support.
    const float hold = prior->swing ? 0.f : weight;
    fit.previous = prior->shift;
    fit.lift = prior->lift;
    auto released = base;
    if (t.releaseTime > 0) {
        // Release the offset, not the world ankle. A swinging foot keeps
        // its recorded arc, and the new gait is free to change step length.
        // (1+x) exp(-x) = .1 at x = 3.88972. Carry the rate accumulated
        // during support so the last held sample need not start at rest.
        const auto u = fit.previous - base;
        const auto v = limited(prior->shiftVelocity, t.lockSpeed);
        const float w = 3.88972f / std::max(.001f, t.releaseTime);
        const auto j = v + w * u;
        const float decay = std::exp(-w * dt);
        released += (u + dt * j) * decay;
        fit.shiftVelocity = glm::mix((v - w * dt * j) * decay, (target - fit.previous) / dt, hold);
    }
    const auto desired = glm::mix(released, target, hold);
    const auto shift = approach(fit.previous, desired, t);
    if (!fit.planted && glm::length(shift - base) > epsilon) {
        fit.tracking = fit.tracking || prior->swing || t.releaseTime > 0;
        fit.planted = !fit.tracking;
    }
    fit.shift = level(shift);
}

// During a fast turn, a stationary world anchor may move to the opposite
// side of the character. Release only the medial part of that lock. An
// authored cross-step remains possible, and forward restraint is preserved.
void stance(Fit& fit, const FootPose3D& foot, const Mat4& model, float width) {
    const auto center = flat(Vec3(model[3]));
    auto side = flat(Vec3(model[0]));
    const auto length = glm::length(side);
    if (length < epsilon)
        return;
    side /= length;
    const float hip = glm::dot(flat(foot.hip) - center, side);
    if (std::abs(hip) < epsilon)
        return;
    if (hip < 0)
        side = -side;
    const float at = glm::dot(flat(foot.joint) - center, side);
    const float minimum = std::min(0.f, width * .5f - at);
    const float shift = glm::dot(flat(fit.shift), side);
    if (shift < minimum)
        fit.shift += level(side) * (minimum - shift);
}

// All six probes must agree on a walkable plane. A riser is not a ramp.
// Turn around the ball so alignment preserves the horizontal stance target.
void incline(Fit& fit, const FootPose3D& f, const FootingTuning3D& tuning, const std::array<Vec3, 6>& ground,
             const Mat4& model, const Mat4& inverse, float& penetration, float& support) {
    const Vec3 centre = .5f * (ground[2] + ground[3]);
    const Vec3 forward = .5f * ((ground[4] - ground[0]) + (ground[5] - ground[1]));
    auto normal = glm::cross(forward, ground[3] - ground[2]);
    if (glm::length(normal) < epsilon)
        return;
    normal = glm::normalize(normal);
    if (normal.y < 0)
        normal = -normal;
    if (normal.y < std::cos(glm::radians(tuning.slope)) || normal.y > .99999f)
        return;
    float error = 0;
    for (const auto& sample : ground)
        error = std::max(error, std::abs(glm::dot(normal, sample - centre)));
    const auto weight = f.align * (1 - glm::smoothstep(.002f, .008f, error));
    if (weight < epsilon)
        return;
    const auto inv = glm::mat3(inverse);
    const auto from = glm::normalize(inv * up), to = glm::normalize(inv * normal);
    const auto axis = glm::cross(from, to);
    const auto angle = std::atan2(glm::length(axis), glm::dot(from, to)) * weight;
    if (angle < epsilon || glm::length(axis) < epsilon)
        return;
    const auto rotation = glm::mat3_cast(glm::angleAxis(angle, glm::normalize(axis)));
    const auto world = glm::mat3(model) * rotation * inv;
    fit.aim = rotation * from;
    fit.pivot = world * (f.joint - f.ball) - (f.joint - f.ball);
    // Recompute clearance on the fitted plane under the rotated sole. The
    // surface under its ball, not the uphill edge, sets the new reference.
    const auto clearance = [&](Vec3 p, float width) {
        const auto a = f.ball + fit.shift + world * (p - f.ball) - centre;
        const auto side = world * f.side * width;
        return (std::abs(glm::dot(normal, side)) - glm::dot(normal, a)) / normal.y;
    };
    const auto heel = clearance(f.heel, .65f), tip = clearance(f.tip, .46f);
    fit.heelPenetration = heel + fit.pivot.y;
    fit.tipPenetration = tip + fit.pivot.y;
    penetration = std::max({heel, clearance(f.ball, 1), tip}) + error / normal.y;
    support = glm::mix(support, centre.y, weight);
}

// A descending step can leave the ball and toe over empty space while the
// heel still supports the body. Track the rim on both edges of the boot.
// Keep the conservative whole-sole bound on holes or uneven treads.
std::optional<float> heelSupport(const Surface& surface, const FootPose3D& f, const Vec3& shift,
                                 const std::array<Vec3, 6>& samples, float high, float low, float required) {
    if (high - low < .035f || f.heel.y <= f.ball.y)
        return {};
    for (size_t i = 0; i < samples.size(); ++i)
        if (std::abs(samples[i].y - (i < 2 ? high : low)) > .004f)
            return {};
    for (float side : {-1.f, 1.f}) {
        const auto heel = f.heel + shift + f.side * (.65f * side);
        const auto ball = f.ball + shift + f.side * side;
        float a = 0, b = 1;
        for (int i = 0; i < 5; ++i) {
            const float t = (a + b) * .5f;
            const auto height = surface.sample(flat(glm::mix(heel, ball, t)));
            if (!height)
                return {};
            if (std::abs(*height - high) < .004f)
                a = t;
            else if (std::abs(*height - low) < .004f)
                b = t;
            else
                return {};
        }
        // Use the far side of the last bracket to stay clear of the lip.
        required = std::max(required, high - glm::mix(heel.y, ball.y, b));
    }
    return required;
}

// With no known stride (braking, turning or standing), project the actual
// heel, ball and tip onto the axis across the steps. Find the shortest
// correction to put all six support points on one tread.
void settle(Fit& fit, const Surface& surface, const FootPose3D& f) {
    const auto& t = surface.tuning;
    const float length = glm::length(t.treadAxis);
    if (length < epsilon || f.stride || t.maxShift <= 0 || t.lockSpeed <= 0)
        return;
    const float speed = glm::length(flat(t.velocity));
    if (!t.airborne && speed > 1.75f && f.plant <= .12f)
        return;
    const auto dir = t.treadAxis / length;
    const auto center = flat(f.ball + fit.shift);
    const float width = std::abs(glm::dot(flat(f.side), dir));
    const float heel = glm::dot(flat(f.heel - f.ball), dir);
    const float tip = glm::dot(flat(f.tip - f.ball), dir);
    const float lo = std::min({heel - .65f * width, -width, tip - .46f * width}) - .015f;
    const float hi = std::max({heel + .65f * width, width, tip + .46f * width}) + .015f;
    const auto sample = [&](float d) { return surface.sample(center + dir * d); };
    const auto a = sample(lo), b = sample(hi);
    if (!a || !b || std::abs(*a - *b) < .035f || std::abs(*a - *b) > t.maxLift)
        return;
    if (t.airborne && std::min({f.heel.y, f.tip.y, f.ball.y}) - std::max(*a, *b) > .18f)
        return;
    float left = lo, right = hi;
    for (int k = 0; k < 6; ++k) {
        const float mid = .5f * (left + right);
        const auto y = sample(mid);
        if (!y)
            return;
        if (std::abs(*y - *a) < .004f)
            left = mid;
        else if (std::abs(*y - *b) < .004f)
            right = mid;
        else
            return;
    }
    const auto aShift = flat(fit.shift) + dir * (left - hi);
    const auto bShift = flat(fit.shift) + dir * (right - lo);
    // The nearer tread can lie beyond full extension of the leg even
    // after lowering the hips. Prefer the reachable side of that edge.
    const float span = glm::distance(f.hip, f.knee) + glm::distance(f.knee, fit.source);
    const float sole = std::min({f.heel.y, f.ball.y, f.tip.y});
    const auto cost = [&](Vec2 correction, float height) {
        const auto v = f.joint + level(correction) - f.hip + up * (height - sole + t.maxDrop);
        const float unreachable = std::max(0.f, glm::length(v) - span + .015f);
        const float excess = std::max(0.f, glm::length(correction) - t.maxShift);
        return glm::length(correction - flat(fit.shift)) + 3 * unreachable + 4 * excess;
    };
    const auto farA = sample(lo + left - hi), farB = sample(hi + right - lo);
    const bool fitsA = farA && std::abs(*farA - *a) < .004f;
    const bool fitsB = farB && std::abs(*farB - *b) < .004f;
    if (!fitsA && !fitsB)
        return;
    const auto goal = !fitsB || (fitsA && cost(aShift, *a) < cost(bShift, *b)) ? aShift : bShift;
    const auto adjustment = limited(goal - flat(fit.shift), .033f);
    fit.shift = level(approach(fit.previous, flat(fit.shift) + adjustment, t));
}

Fit anchoring(const Surface& surface, const FootPose3D& f, Vec3 source, const Mat4& model,
              std::span<const FootLock3D> locks) {
    if (f.ankle.empty() || !finite(f.hip) || !finite(f.knee) || !finite(f.joint) ||
        !finite(f.heel) || !finite(f.ball) || !finite(f.tip) || !finite(f.side))
        throw std::invalid_argument("invalid footing joint or sole point");
    if (!(f.clearance >= 0 && std::isfinite(f.clearance)))
        throw std::invalid_argument(f.ankle + ": clearance must be finite and nonnegative");
    Fit fit;
    fit.source = source;
    const auto& t=surface.tuning;
    if (!t.airborne)
        fit.shift = surface.horizontal(f);
    fit.base = fit.shift;
    plant(fit, f, surface, locks);
    settle(fit, surface, f);
    if (t.minStance > 0 && fit.planted)
        stance(fit, f, model, t.minStance);
    if (!(f.align >= 0 && f.align <= 1) ||
        (f.align > 0 && (!finite(f.upInAnkle) || glm::length(f.upInAnkle) < epsilon)))
        throw std::invalid_argument(f.ankle + ": expected align in 0..1 and a valid up axis");
    return fit;
}

// A releasing heel can brush the upper tread again with just one corner.
// Nudge it past that edge only if the heel centre is already clear.
// A held stance, a hole or a genuine two-height support keeps its height.
bool leaveRim(Fit& fit, const Surface& surface, const FootPose3D& foot, const std::array<Vec3, 6>& sample, float high,
              float low) {
    if (high - low < .035f || foot.plant >= .5f || foot.clearance <= 0 || foot.heel.y <= foot.ball.y ||
        std::abs(sample[0].y - sample[1].y) < .035f)
        return false;
    const auto lower = [low](float y) { return std::abs(y - low) < .004f; };
    if (!lower(sample[0].y) && !lower(sample[1].y))
        return false;
    for (size_t i = 2; i < sample.size(); ++i)
        if (!lower(sample[i].y))
            return false;
    const auto& t = surface.tuning;
    const auto dir = glm::normalize(flat(t.velocity));
    if (glm::dot(dir, flat(foot.ball - foot.heel)) <= 0)
        return false;
    const auto nudge = .002f * dir;
    const auto shift = flat(fit.shift) + nudge;
    if (glm::length(shift) > t.maxShift || glm::distance(shift, fit.previous) > t.lockSpeed * dt)
        return false;
    const auto mid = surface.sample(flat(foot.heel + fit.shift));
    if (!mid || !lower(*mid))
        return false;
    for (const auto& p : sample) {
        const auto y = surface.sample(flat(p) + nudge);
        if (!y || !lower(*y))
            return false;
    }
    fit.shift = level(shift);
    return true;
}

Fit placement(Fit fit, const Surface& surface, const FootPose3D& f, const Mat4& model, const Mat4& inverse) {
    const auto& t = surface.tuning;
    std::array<Vec3, 6> samples;
    const bool predict = !f.stride && !t.airborne && glm::length(flat(t.velocity)) > .15f;
    size_t count = 0;
    float penetration=-INFINITY, highest=-INFINITY, lowest=INFINITY, sole=INFINITY;
    Vec3 high(0), low(0);
    const auto probe=[&](Vec3 centre,float width) {
        float depth = -INFINITY;
        for (const float sign:{-1.f,1.f}) {
            const Vec3 p=centre+fit.shift+f.side*(sign*width);
            if (const auto height=surface.sample(flat(p))) {
                fit.hit=true;
                if (f.align > 0 || f.plant > 0 || predict)
                    samples[count++] = {p.x, *height, p.z};
                if (*height>highest || (*height==highest && p.y<high.y)) high=p;
                if (*height<lowest || (*height==lowest && p.y<low.y)) low=p;
                highest=std::max(highest,*height);
                lowest=std::min(lowest,*height);
                sole=std::min(sole,p.y);
                depth = std::max(depth, *height - p.y);
            }
        }
        penetration = std::max(penetration, depth);
        return depth;
    };
    const auto measure = [&] {
        fit.heelPenetration = probe(f.heel, .65f);
        probe(f.ball, 1);
        fit.tipPenetration = probe(f.tip, .46f);
    };
    measure();
    if (predict && count == samples.size() && leaveRim(fit, surface, f, samples, highest, lowest)) {
        fit.hit = false;
        count = 0;
        penetration = highest = -INFINITY;
        lowest = INFINITY;
        measure();
    }
    if (!fit.hit) return fit;
    std::optional<float> rim;
    if (highest-lowest>.015f) {
        // A pitched sole may meet a sharp stair edge anywhere under the shoe.
        // Continuous ramps keep the individual heel and toe clearances.
        const auto middle=surface.sample(flat(.5f*(high+low)));
        if (!middle)
            count = 0;
        else if (std::abs(*middle - .5f * (highest + lowest)) > .008f) {
            if (count == samples.size() && (f.plant > 0 || predict))
                rim = heelSupport(surface, f, fit.shift, samples, highest, lowest, penetration);
            penetration=std::max(penetration,highest-sole);
            if (predict && rim) {
                // Once the heel rolls off the lip, the lower tread sets
                // the reference for the ball and the independent toe.
                penetration = *rim;
                highest = lowest;
            }
            count = 0;
        }
    }
    if (!t.airborne && f.align > 0 && count == samples.size() && highest - lowest > .001f)
        incline(fit, f, t, samples, model, inverse, penetration, highest);
    fit.contactLift = penetration + fit.pivot.y;
    const float swing = f.stride && !t.airborne ? std::sin(std::numbers::pi_v<float> * f.stride->swing) : 0;
    if (swing>0) {
        const Vec2 travel=f.stride->to-f.stride->from;
        const float length=glm::length(travel);
        if (length>epsilon) {
            const Vec2 dir=travel/length;
            Vec2 front=flat(f.tip+fit.shift), back=flat(f.heel+fit.shift);
            if (glm::dot(dir,front-back)<0) std::swap(front,back);
            // Fade the height, not the distance. Growing the probe from
            // zero can reveal a whole riser within a single frame when
            // the toe starts its swing just behind a tread edge.
            const float reach = std::min(.40f, length * .295f);
            const float ahead=surface.clearance(front,dir,reach,highest);
            const float behind=surface.clearance(back,-dir,reach,highest);
            // A final riser needs full clearance right up to touchdown.
            // Fade only an edge beyond the planned tread during approach.
            const auto forecast = [&](float height, Vec2 landing, float phase, float span) {
                if (height <= highest)
                    return highest;
                float weight = glm::smoothstep(0.f, span, phase);
                if (phase > .62f) {
                    const auto y = surface.sample(landing + flat(fit.shift), true);
                    height = glm::mix(height, std::clamp(y.value_or(highest), highest, height),
                                      glm::smoothstep(.62f, .98f, phase));
                }
                return glm::mix(highest, height, weight);
            };
            const auto envelope = std::max(forecast(ahead, f.stride->to, f.stride->swing, .28f),
                                           forecast(behind, f.stride->from, 1 - f.stride->swing, .15f));
            if (envelope>highest) penetration=std::max(penetration,envelope-sole);
        }
    }
    const float height = sole - surface.floor;
    fit.influence = 1 - glm::smoothstep(.005f, .073f, height);
    fit.influence*=1-std::max(0.f,swing);
    // A lifted toe behind a downhill runner can be moving fast enough to
    // drag across the rising ground. Preserve some authored swing height
    // above that surface, fading out at stance and on nearly level ground.
    const float rise = highest - surface.floor;
    const float clearance = toeClearance(height, rise);
    float desired = std::max(penetration + clearance, rise * fit.influence);
    if (predict && (f.plant < 1 || desired < 0))
        desired = surface.sweep(f, fit.shift, rim.has_value(), highest, sole, desired);
    if (rim && !predict && !t.airborne)
        desired = glm::mix(desired, *rim, f.plant);
    // A long boot can skim the floor even with the ankle well above it.
    // Satisfy the requested gap at the lowest point without adding lift to
    // a swing or slope correction that already clears the surface.
    if (f.clearance > 0)
        desired = std::max(desired, penetration + f.clearance);
    fit.requested = std::min(t.maxLift, desired + fit.pivot.y);
    if (t.airborne)
        fit.requested = std::max(0.f, fit.requested);
    fit.pivot.y = 0;
    // Solve intersection with the straight leg's sphere in model space.
    // Clamping world Y, rather than total reach, keeps a planted foot's XZ.
    const Vec3 a=point(inverse,f.hip), b=point(inverse,f.knee), c=point(inverse,fit.source);
    const float upper=glm::length(a-b), lower=glm::length(b-c);
    if (!(upper>epsilon && lower>epsilon)) throw std::invalid_argument(f.ankle+": degenerate leg");
    const auto v = point(inverse, f.joint + fit.shift + fit.pivot) - a;
    const Vec3 axis(inverse[1]);
    const float scale=glm::length(axis);
    const float along=glm::dot(v,axis)/scale;
    const float radius=upper+lower-std::min(.5f*std::min(upper,lower),2*t.softness);
    fit.radius = radius;
    const float depth=std::sqrt(std::max(0.f,radius*radius-glm::dot(v,v)+along*along));
    fit.minimum=(-along-depth)/scale;
    // A stair forecast or swing margin can push an ankle up through the
    // hip on a short leg. Spend this extra lift before folding the knee.
    const auto limit = [&](float bend) {
        const auto inner = std::min(glm::dot(c - a, c - a),
                                    upper * upper + lower * lower + 2 * upper * lower * std::cos(glm::radians(bend)));
        const auto compressed = inner - glm::dot(v, v) + along * along;
        if (compressed > 0 && along < 0)
            return std::max(0.f, (-along - std::sqrt(compressed)) / scale);
        return INFINITY;
    };
    fit.preferredLift = limit(150.f);
    if (std::isfinite(fit.preferredLift))
        fit.reserveLift = limit(162.f);
    return fit;
}

// A turn can carry the locked forefoot beyond even a fully extended leg.
// At the actual pelvis height, shorten only the locking component along the
// line back to the animated step. The stair inset remains the reference.
void relax(Fit& fit, const Surface& surface, const FootPose3D& f, const Mat4& model, const Mat4& inverse, float drop) {
    const float height = fit.requested + drop;
    // A nearly straight leg is ill-conditioned: millimetres of additional
    // reach may cost centimetres of slip. Keep a small relative dead band.
    if (!fit.hit || !fit.planted || (fit.minimum - height) * glm::length(Vec3(inverse[1])) <= .015f * fit.radius)
        return;
    const auto local = glm::mat3(inverse);
    const Vec3 leg = local * (f.joint - f.hip + fit.shift + fit.pivot + height * up);
    const Vec3 delta = local * (fit.shift - fit.base);
    const float a = glm::dot(delta, delta), b = glm::dot(leg, delta);
    if (a <= epsilon * epsilon || b <= 0)
        return;
    const float c = glm::dot(leg, leg) - fit.radius * fit.radius;
    const float discriminant = b * b - a * c;
    if (discriminant <= 0)
        return;
    const float fraction = (b - std::sqrt(discriminant)) / a;
    if (fraction <= epsilon || fraction > 1)
        return;
    const auto& t = surface.tuning;
    Fit retry;
    retry.source = fit.source;
    retry.shift = level(approach(fit.previous, flat(glm::mix(fit.shift, fit.base, fraction)), t));
    if (t.minStance > 0)
        stance(retry, f, model, t.minStance);
    if (glm::distance(retry.shift, fit.shift) <= epsilon)
        return;
    retry.planted = true;
    // Crossing a ledge invalidates the old ground height and slope.
    retry = placement(retry, surface, f, model, inverse);
    if (retry.hit && retry.requested + drop <= t.maxLift &&
        retry.minimum - retry.requested < fit.minimum - fit.requested)
        fit = retry;
}

// The toe can already be on the next tread. Roll an unweighted boot to
// clear the lip if reducing the extra swing margin alone was insufficient.
void pitchBoot(Fit& fit, const FootPose3D& foot, const Surface& surface, const Mat4& model, const Mat4& inverse,
               float drop) {
    if (!fit.hit || fit.planted || foot.plant > 0 || fit.aim != Vec3(0) || foot.clearance <= 0 ||
        surface.tuning.airborne || !std::isfinite(fit.preferredLift))
        return;
    // Begin the roll during approach, before the advancing boot actually
    // touches the lip. Keep the forecast weaker than measured penetration.
    const float excess =
        std::max({fit.contactLift + drop - fit.preferredLift, fit.swingLift(foot) + drop - fit.reserveLift,
                  .32f * (fit.requested + drop - fit.preferredLift)});
    if (excess < epsilon)
        return;
    const auto local = glm::mat3(inverse);
    const auto axis = glm::cross(local * (foot.tip - foot.heel), local * up);
    const float length = glm::length(axis);
    if (length < epsilon)
        return;
    const float lever = std::max(glm::length(flat(foot.tip - foot.joint)), .5f * glm::length(foot.tip - foot.heel));
    const float angle = std::min(glm::radians(25.f), std::atan2(excess * 1.25f, lever));
    const auto turn = glm::mat3(model) * glm::mat3_cast(glm::angleAxis(angle, axis / length)) * local;
    const auto rotate = [&](Vec3 p) { return foot.joint + fit.shift + turn * (p - foot.joint); };
    const auto heel = rotate(foot.heel), ball = rotate(foot.ball), tip = rotate(foot.tip), side = turn * foot.side;
    float needed = -INFINITY;
    for (const float sign : {1.f, -1.f}) {
        const auto h = heel + side * (sign * .65f), b = ball + side * sign, t = tip + side * (sign * .46f);
        for (int i = -4; i <= 4; ++i) {
            const auto p = glm::mix(b, i < 0 ? h : t, std::abs(i) * .25f);
            const auto y = surface.sample(flat(p));
            if (!y)
                return;
            needed = std::max(needed, *y - p.y);
        }
    }
    if (needed >= std::max(fit.contactLift, fit.preferredLift - drop))
        return;
    fit.contactLift = needed;
    fit.pitch = glm::degrees(angle) * axis / length;
}

void solveFeet(Footing3D& state,Mat4 model,std::span<const FootPose3D> feet,
               const Footing3D::Ground& ground,const Footing3D::Ground& ahead,const FootingTuning3D& t) {
    auto& drop=state.drop;
    auto& constraints=state.constraints;
    validate(t);
    if (feet.size()>capacity || !ground || !std::isfinite(drop))
        throw std::invalid_argument("invalid footing state, foot count or ground sampler");
    if (state.locks.size() > capacity)
        throw std::invalid_argument("expected up to 16 foot locks");
    for (size_t i = 0; i < state.locks.size(); ++i) {
        const auto& lock = state.locks[i];
        if (lock.lift && !std::isfinite(*lock.lift))
            throw std::invalid_argument("invalid vertical foot correction");
        if (lock.ankle.empty() || !finite(lock.position) || !finite(lock.shift) || !finite(lock.shiftVelocity) ||
            (lock.heel && !finite(*lock.heel)) || (lock.tip && !finite(*lock.tip)))
            throw std::invalid_argument("invalid foot lock");
        for (size_t j = 0; j < i; ++j)
            if (state.locks[j].ankle == lock.ankle)
                throw std::invalid_argument("duplicate foot lock " + lock.ankle);
    }
    const Mat4 inverse=glm::inverse(model);
    for (int i=0;i<4;++i) if (!finite(inverse[i])) throw std::invalid_argument("invalid footing transform");
    const Surface surface{ground, ahead, t, model[3].y + t.floorOffset, flat(Vec3(model[3]))};
    std::array<Fit,capacity> fits;
    float need=0,room=t.maxDrop;
    bool supported = false, contact = false;
    size_t controls = feet.size();
    const auto input = feet;
    std::optional<std::array<FootPose3D, capacity>> bent;
    std::array<Vec3, capacity> turns;
    if (!t.airborne && t.arc && (t.arc->curvature != 0 || t.arc->heading != 0)) {
        auto& poses = bent.emplace();
        for (size_t i = 0; i < input.size(); ++i) {
            poses[i] = input[i];
            turns[i] = bend(poses[i], *t.arc, model, inverse, t.minStance, state.locks, surface.floor);
        }
        feet = std::span(poses).first(input.size());
    }
    for (size_t i=0;i<feet.size();++i) {
        const auto& f=feet[i];
        for (size_t j=0;j<i;++j)
            if (f.ankle==feet[j].ankle) throw std::invalid_argument("duplicate footing joint "+f.ankle);
        const auto anchor = anchoring(surface, f, input[i].joint, model, state.locks);
        const auto& fit = fits[i] = placement(anchor, surface, f, model, inverse);
        if (!fit.hit) continue;
        supported=true;
        contact = contact || fit.influence > 0;
        room=std::min(room,t.maxLift-fit.requested);
        need=std::max(need,(fit.minimum-fit.requested)*fit.influence);
    }
    // There is no previous visible pose at spawn. Start at the required
    // height once, without treating a landing or a probe miss as a reset.
    const bool history = state.placed || drop != 0 || !state.locks.empty() || t.airborne;
    const float speed=t.dropSpeed*dt;
    const auto target =
        !history && contact && speed > 0 ? need : drop + std::clamp(.71f * (need - drop), -speed, speed);
    const float next = supported && !t.airborne ? std::clamp(target, 0.f, room) : 0;
    for (size_t i = 0; i < feet.size(); ++i) {
        if (!t.airborne)
            relax(fits[i], surface, feet[i], model, inverse, next);
        if (bent && fits[i].hit && turns[i] != Vec3(0) && ++controls > capacity)
            throw std::invalid_argument("footing turn and reaches need more than 16 pose constraints");
        if (fits[i].aim != Vec3(0) && ++controls > capacity)
            throw std::invalid_argument("footing alignment and reaches need more than 16 pose constraints");
    }
    for (size_t i = 0; i < feet.size() && controls < capacity; ++i) {
        pitchBoot(fits[i], feet[i], surface, model, inverse, next);
        if (fits[i].pitch != Vec3(0))
            ++controls;
    }
    drop = next;
    state.placed = history || contact;
    constraints.clear();
    state.locks.clear();
    for (size_t i=0;i<feet.size();++i) {
        const auto& f=feet[i];
        const auto& fit=fits[i];
        // A lift-off can outlive the probe range. Finish removing the
        // horizontal correction without anchoring to empty space.
        if (!fit.hit && !(t.airborne && (fit.planted || fit.tracking)))
            continue;
        const float margin = std::min(fit.swingLift(f) + drop, fit.reserveLift);
        const float desired =
            std::min(fit.requested + drop, std::max({fit.preferredLift, fit.contactLift + drop, margin}));
        float y = std::min(t.maxLift, std::max(fit.minimum, desired));
        const bool steps = t.treadAxis != Vec2(0);
        if (steps && !t.airborne && fit.lift && !f.stride) {
            // A turn or stop can lose the upper edge in one frame. Ease
            // only a falling correction, never the actual contact height.
            const float last = *fit.lift + drop;
            const float delta = std::clamp(.55f * (last - y), .016f, .038f);
            y = std::max(y, std::min({last - delta, t.maxLift, fit.reserveLift}));
        }
        if (fit.planted || fit.tracking) {
            state.locks.push_back({f.ankle, flat(f.ball + fit.shift), flat(fit.shift)});
            state.locks.back().swing = fit.tracking;
            if (t.releaseTime > 0) {
                const auto actual = flat(fit.shift);
                auto rate = fit.shiftVelocity;
                if (glm::length(actual) >= t.maxShift - epsilon && glm::dot(rate, actual) > 0)
                    rate = (actual - fit.previous) / dt;
                state.locks.back().shiftVelocity = limited(rate, t.lockSpeed);
            }
            if (steps && (!t.airborne || y > epsilon))
                state.locks.back().lift = y - drop;
            // A slope, a tread edge or insufficient leg length can lift
            // the fitted heel or toe clear even with a low authored position.
            if (fit.planted && t.nearPlant > 0 && !t.airborne && y - drop - fit.heelPenetration < releaseHeight)
                state.locks.back().heel = flat(f.heel + fit.shift);
            if (fit.planted && t.toeRoll > 0 && t.nearPlant > 0 && !t.airborne &&
                y - drop - fit.tipPenetration < releaseHeight)
                state.locks.back().tip = flat(f.tip + fit.shift);
        }
        if (bent && turns[i] != Vec3(0)) {
            auto& rotate = constraints.emplace_back();
            rotate.type = "rotate";
            rotate.node = f.ankle;
            rotate.target = turns[i];
        }
        if (fit.aim != Vec3(0)) {
            auto& aim = constraints.emplace_back();
            aim.node = f.ankle;
            aim.axis = f.upInAnkle;
            aim.target = point(inverse, fit.source) + fit.aim;
        }
        if (fit.pitch != Vec3(0)) {
            auto& rotate = constraints.emplace_back();
            rotate.type = "rotate";
            rotate.node = f.ankle;
            rotate.target = fit.pitch;
        }
        const auto shift = fit.shift + fit.pivot;
        if (y > -.0021f && y < .0001f && glm::length(shift + (f.joint - fit.source)) < epsilon)
            continue;
        auto& reach=constraints.emplace_back();
        reach.type="reach";
        reach.node=f.ankle;
        reach.root = f.hipNode;
        reach.joint = f.kneeNode;
        reach.target = point(inverse, f.joint + shift + y * up);
        reach.softness=t.softness;
    }
}
} // namespace

FootPose3D Foot3D::sample(const Context& c,const std::string& id) const {
    if (hip.empty() || knee.empty() || ankle.empty() || hip==knee || knee==ankle || hip==ankle)
        throw std::invalid_argument("footing requires distinct hip, knee and ankle nodes");
    if (!(halfWidth>=0 && std::isfinite(halfWidth))) throw std::invalid_argument("invalid sole width");
    const Mat4 m=c.socket(id,ankle);
    const auto tipFrame=toe.empty()?m:c.socket(id,toe);
    return {ankle,
            Vec3(c.socket(id, hip)[3]),
            Vec3(c.socket(id, knee)[3]),
            Vec3(m[3]),
            point(m, heel),
            point(m, ball),
            point(tipFrame, tip),
            Vec3(m[0]) * halfWidth,
            stride,
            plant,
            align,
            align > 0 ? glm::inverse(glm::mat3(m)) * up : up,
            clearance,
            hip,
            knee};
}

std::optional<FootContact3D> Foot3D::contact(const Context& c, const std::string& id,
                                             const FootContactQuery3D& query) const {
    if (ankle.empty() || !finite(heel) || !finite(ball) || !finite(tip))
        throw std::invalid_argument("footContact3D requires an ankle and finite heel, ball and tip offsets");
    const float range = query.above + query.below;
    if (!(query.above > 0 && query.below >= 0 && std::isfinite(range)))
        throw std::invalid_argument("footContact3D requires positive above and non-negative below distances");
    if (!(query.slope >= 0 && query.slope < 90 && query.mask))
        throw std::invalid_argument("footContact3D requires a slope in [0,90) and nonzero ground mask");
    const auto m = c.socket(id, ankle);
    const auto front = toe.empty() ? m : c.socket(id, toe);
    std::optional<FootContact3D> best;
    const auto probe = [&](std::string_view name, Vec3 p) {
        auto hit = c.raycast(p + up * query.above, -up, range, id, query.mask);
        if (hit && c.world.entities().contains(hit->id))
            animation::considerContact(best, query, name, p, std::move(*hit));
    };
    probe("ball", point(m, ball));
    probe("heel", point(m, heel));
    probe("tip", point(front, tip));
    if (query.edges) {
        if (!(halfWidth >= 0 && std::isfinite(halfWidth)))
            throw std::invalid_argument("footContact3D requires a finite non-negative halfWidth");
        // At a banked landing the centre of the sole can remain above
        // ground even with the outer edge already bearing weight.
        for (float sign : {-1.f, 1.f}) {
            const auto side = Vec3(m[0]) * (sign * halfWidth);
            probe("ball", point(m, ball) + side);
            probe("heel", point(m, heel) + .65f * side);
            probe("tip", point(front, tip) + .46f * side);
        }
    }
    if (best)
        best->localPoint = c.world.localPoint(best->hit.id, best->hit.point);
    return best;
}

void Footing3D::carry(Vec3 from, Vec3 travel, float yaw) {
    if (!finite(from) || !finite(travel) || !std::isfinite(yaw))
        throw std::invalid_argument("footing3D support needs a finite origin, displacement and yaw");
    if (locks.empty())
        return;
    const auto offset = flat(travel);
    if (yaw == 0) {
        for (auto& lock : locks) {
            lock.position += offset;
            if (lock.heel)
                *lock.heel += offset;
            if (lock.tip)
                *lock.tip += offset;
        }
        return;
    }
    const float angle = glm::radians(yaw), c = std::cos(angle), s = std::sin(angle);
    const auto rotate = [&](Vec2 v) { return Vec2(c * v.x + s * v.y, c * v.y - s * v.x); };
    const auto origin = flat(from);
    for (auto& lock : locks) {
        lock.position = origin + offset + rotate(lock.position - origin);
        if (lock.heel)
            *lock.heel = origin + offset + rotate(*lock.heel - origin);
        if (lock.tip)
            *lock.tip = origin + offset + rotate(*lock.tip - origin);
        lock.shift = rotate(lock.shift);
        lock.shiftVelocity = rotate(lock.shiftVelocity);
    }
}

void Footing3D::step(const Context& c,const std::string& id,std::span<const Foot3D> feet,
                     const FootingTuning3D& t) {
    if (feet.size()>capacity) throw std::invalid_argument("expected up to 16 feet");
    std::array<FootPose3D,capacity> poses;
    for (size_t i=0;i<feet.size();++i) poses[i]=feet[i].sample(c,id);
    const Mat4 model=c.world.matrix(id);
    const float top=model[3].y+t.floorOffset+t.above;
    const Vec2 origin=flat(Vec3(model[3]));
    const float minY=std::cos(glm::radians(t.slope));
    const auto cast=[&](Vec2 p,float extra)->std::optional<float> {
        const auto hit=c.raycast({p.x,top+extra,p.y},-up,t.above+t.below+extra*2,id,t.mask);
        if (!hit || hit->normal.y<minY) return {};
        return hit->point.y;
    };
    // Only look-ahead probes need a longer ray across several steps. Keep
    // ordinary sole probes below any overhead geometry outside the band.
    solveFeet(*this,model,std::span(poses).first(feet.size()),
              [&](Vec2 p){return cast(p,0);},
              [&](Vec2 p){return cast(p,std::max(0.f,glm::length(p-origin)-.32f)*.62f);},t);
}

void Footing3D::solve(Mat4 model,std::span<const FootPose3D> feet,const Ground& ground,
                      const FootingTuning3D& t) {
    solveFeet(*this,model,feet,ground,ground,t);
}
} // namespace ifscape

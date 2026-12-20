#include "motion_contacts.hpp"
#include "graph_state.hpp"
#include "motion_database.hpp"
#include <algorithm>
#include <cmath>

namespace ifscape::animation {
namespace {
Vec2 flat(Vec3 v) {
    return {v.x, v.z};
}
Vec3 point(const MotionFeatures& frame, size_t side) {
    return {frame[3 * side], frame[3 * side + 1], frame[3 * side + 2]};
}
MotionFeatures pathSample(const MotionDatabase& db, size_t track, double time, double idleTime, float scale) {
    auto sample = db.sample(track, time);
    if (scale >= 1 || !db.clips[track].stance)
        return sample;
    const auto stance = *db.clips[track].stance;
    const auto idle = db.sample(stance, std::fmod(idleTime, db.clips[stance].duration));
    const auto lift = std::sqrt(scale);
    for (size_t i = 0; i < 6; ++i)
        sample[i] = std::lerp(idle[i], sample[i], i % 3 == 1 ? lift : scale);
    return sample;
}
Vec2 rotate(Vec2 v, float degrees) {
    const auto a = glm::radians(degrees);
    const auto c = std::cos(a), s = std::sin(a);
    return {c * v.x + s * v.y, c * v.y - s * v.x};
}
Vec2 limited(Vec2 v, float cap) {
    const float n = glm::length(v);
    return n > cap ? v * (cap / n) : v;
}

// The leading foot can be half a stride away from its namesake in the
// standing pose. Sliding both feet through each other in a short crossfade
// leaves no support. In a grounded stop, transfer weight one step at a time.
// Measure distances as fractions of the incoming hip-to-sole height.
void beginStop(MotionCorrection& plan, const MotionFeatures& sample) {
    const auto& feet = plan.profile->legs;
    const float size = sample[7] - .5f * (feet[0].sole + feet[1].sole);
    if (size < .001f)
        return;
    const auto middle = .5f * flat(point(sample, 0) + point(sample, 1));
    std::array<float, 2> span{}, height{}, reach{};
    for (size_t side = 0; side < 2; ++side) {
        const auto from = plan.legs[side].target;
        const auto to = point(sample, side);
        height[side] = (from.y - feet[side].sole) / size;
        span[side] = glm::length(flat(from - to)) / size;
        reach[side] = glm::distance(flat(from), middle) / size;
        if (height[side] > .22f || std::abs(to.y - feet[side].sole) > .03f * size)
            return;
    }
    if (std::min(height[0], height[1]) > .05f || std::max(span[0], span[1]) < .28f)
        return;

    // Finish a swing already under way unless that would plant the far
    // foot beyond the standing leg's reach. Let the other heel roll down
    // before the first foot lifts, then make the second transfer.
    const size_t far = reach[0] > reach[1] ? 0 : 1;
    const size_t high = height[0] > height[1] ? 0 : 1;
    const size_t swing = height[high] > .09f && reach[far] < .4f ? high : far;
    for (size_t side = 0; side < 2; ++side) {
        auto& leg = plan.legs[side];
        leg.start = leg.target;
        leg.lift = size * std::min(.07f, .22f * span[side]);
        leg.duration = std::clamp(.08f + .225f * span[side], .115f, .215f);
    }
    auto& first = plan.legs[swing];
    first.delay = .045f * glm::smoothstep(.04f, .09f, height[1 - swing]);
    plan.legs[1 - swing].delay = first.delay + first.duration;
}

void settleFoot(MotionCorrection& plan, MotionMatchFrame3D& frame, size_t side, Vec3 to, bool blending) {
    auto& foot = plan.legs[side];
    const auto t = std::clamp((float(frame.elapsed) - foot.delay) / foot.duration, 0.f, 1.f);
    const auto arc = 4 * t * (1 - t);
    auto path = glm::mix(foot.start, to, t * t * (3 - 2 * t));
    if (foot.delay > 0)
        path.y = glm::mix(foot.start.y, to.y, frame.fadeWeight);
    path.y += foot.lift * arc * arc;
    plan.transition = true;
    foot.target = foot.authored = path;
    foot.shift = Vec2(0);
    const auto height = path.y - plan.profile->legs[side].sole;
    const auto support = t == 0 ? 1.f : 1 - glm::smoothstep(.007f, .045f, height);
    frame.support[int(side)] = glm::mix(frame.support[int(side)], support, plan.weight);
    if (t == 1 && !blending)
        foot.duration = 0;
}

// This short forecast is in the current actor's coordinates. Unlike search
// features it keeps the pending body rotation to project a world touchdown.
Vec3 advance(const MotionQuery3D& query, const MotionDatabase& db, float lead) {
    if (query.trajectory) {
        Vec3 previous{0};
        float at = 0;
        for (size_t i = 0; i < db.horizons.size(); ++i) {
            const auto t = db.horizons[i];
            const auto end = (*query.trajectory)[i];
            if (lead <= t)
                return glm::mix(previous, end, (lead - at) / (t - at));
            previous = end;
            at = t;
        }
        return previous;
    }
    if (!query.goal)
        return Vec3(query.velocity, query.turnRate) * lead;
    const auto& goal = *query.goal;
    Vec2 travel{0}, velocity = query.velocity;
    const int count = std::max(1, int(std::ceil(lead * 60 - .0001f)));
    const auto step = lead / count;
    for (int i = 0; i < count; ++i) {
        velocity += limited(goal.velocity - velocity, step * goal.acceleration);
        travel += velocity * step;
    }
    const auto limit = lead * goal.turnSpeed;
    return Vec3(travel, std::clamp(goal.yaw, -limit, limit));
}
} // namespace

void planContacts(GraphState& state, const MotionQuery3D& query, double seconds) {
    auto& playback = *state.matching;
    const auto& db = *playback.owner;
    if (!db.feet || !query.contactWeight) {
        state.correction.reset();
        return;
    }
    auto& frame = playback.frame;
    const auto& config = *db.feet;
    const auto& clip = db.clips[playback.current];
    const auto& blend = state.transition;
    const auto step = float(seconds);
    const bool ready = bool(state.correction) && step <= .10f;
    if (!ready)
        state.correction = std::make_shared<MotionCorrection>();
    else if (state.correction.use_count() > 1)
        state.correction = std::make_shared<MotionCorrection>(*state.correction);
    auto& plan = *state.correction;
    plan.profile = db.feet;
    plan.transition = bool(blend) || frame.strideScale < 1;
    plan.weight = frame.contactWeight = query.contactWeight;
    // An airborne graph pose may extend below the reference floor. Ease
    // into its ground correction instead of popping to the sole at entry.
    const auto* incoming = blend && blend->capture && blend->capture->feet ? &*blend->capture->feet : nullptr;
    const auto* prior = incoming ? blend->capture->contact.get() : nullptr;
    if (incoming)
        plan.weight = frame.contactWeight =
            std::lerp(prior ? prior->weight : 0.f, query.contactWeight,
                      float(glm::smoothstep(0., std::min(.05, db.fade), frame.elapsed)));
    const auto sample = pathSample(db, playback.current, frame.time, frame.elapsed, frame.strideScale);
    const auto from = blend && !blend->capture
                          ? pathSample(db, playback.previous, blend->time, blend->blendTime, 1 - blend->blendWeight)
                          : sample;
    const auto next = frame.time + config.lead * frame.rate;
    const auto future =
        pathSample(db, playback.current, clip.clock(next), frame.elapsed + config.lead, frame.strideScale);
    const auto move = advance(query, db, config.lead);
    const auto speed = glm::length(query.velocity) + .4f * std::abs(glm::radians(query.turnRate));
    const auto radius = config.maxShift * glm::smoothstep(0.f, 1.f, speed);
    const float w = frame.fadeWeight;
    if (frame.changed) {
        for (auto& leg : plan.legs) {
            // A new command may interrupt a step after the torso has
            // finished its crossfade. Resume from the sampled leg path.
            leg.resume = leg.duration > 0;
            leg.duration = 0;
            leg.captured = leg.authored;
        }
        if (config.settle && ready && blend && speed < .001f && !clip.next && !clip.moves() &&
            std::abs(clip.travel.yaw) < 1 && db.clips[playback.previous].moves())
            beginStop(plan, sample);
    }
    for (size_t side = 0; side < 2; ++side) {
        auto& history = plan.legs[side];
        const auto b = point(sample, side);
        if (history.duration > 0) {
            settleFoot(plan, frame, side, b, bool(blend));
            continue;
        }
        if (!ready)
            history.captured = incoming ? (*incoming)[side] : point(from, side);
        auto a = blend && (blend->capture || history.resume) ? history.captured : point(from, side);
        if (prior && plan.weight > 0) {
            // Restoring the new plan's full weight must not amplify the
            // fading source correction interrupted by an immediate return.
            const auto& leg = prior->legs[side];
            const auto target = prior->transition ? leg.target : a + Vec3(leg.shift.x, 0, leg.shift.y);
            a = glm::mix(a, target, std::min(1.f, prior->weight / plan.weight));
        }
        // Blending rotations can sweep a lifted foot below the floor. Use
        // the two unblended contact paths, with XZ settling before touchdown
        // and leaving after lift-off. Interrupted fades retain the old path.
        history.authored = glm::mix(a, b, w);
        const float progress = w + .48f * w * (1 - w) * std::clamp((a.y - b.y) / .1f, -1.f, 1.f);
        const auto horizontal = flat(glm::mix(a, b, progress));
        history.authored.x = horizontal.x;
        history.authored.z = horizontal.y;
        const auto level = config.legs[side].sole;
        const auto height = history.authored.y - level;
        const auto low = 1 - glm::smoothstep(.007f, .045f, height);
        frame.support[int(side)] *= glm::mix(1.f, low, plan.weight);

        // Transport the last anchor by the inverse motion accepted by the
        // controller. A lead towards the next support distributes the reach
        // before actual contact, including during a moving turn.
        const auto anchor = rotate(flat(history.target), -query.turnRate * step) - query.velocity * step;
        auto shift = limited(anchor - horizontal, radius) * low;
        if (config.lead > 0) {
            const auto landing = rotate(flat(point(future, side)), move.z) + Vec2(move);
            const auto approach = .55f * std::max(0.f, future[33 + side] - low);
            shift += limited((landing - horizontal) * approach, radius);
        }
        if (ready) {
            // Limit the corrective offset while running. Near a stop limit
            // the planted point in world space instead: a shrinking reach
            // radius or a fast outgoing clip must not pull it across the floor.
            const auto swing = limited(history.shift + limited(shift - history.shift, step * 2.4f), config.maxShift);
            const auto holding = low * (1 - glm::smoothstep(.4f, 1.4f, speed));
            const auto pivot = anchor - horizontal;
            const auto release = .12f + .22f * glm::smoothstep(.075f, .2f, glm::length(pivot));
            const auto settle = pivot + limited(swing - pivot, step * release);
            history.shift = limited(glm::mix(swing, settle, holding), config.maxShift);
        }
        const auto target = horizontal + history.shift;
        history.target = {target.x, std::max(level - .01f, history.authored.y), target.y};
        frame.footOffsets[side] = history.shift * plan.weight;
    }
}
} // namespace ifscape::animation

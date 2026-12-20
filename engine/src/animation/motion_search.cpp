#include "motion_database.hpp"
#include <algorithm>
#include <cmath>
#include <limits>

namespace ifscape::animation {
namespace {
std::array<Vec3, 3> predict(const MotionQuery3D& query, const std::array<float, 3>& horizons) {
    if (query.trajectory)
        return *query.trajectory;
    std::array<Vec3, 3> path;
    if (!query.goal) {
        for (size_t i = 0; i < path.size(); ++i)
            path[i] = Vec3(query.velocity, query.turnRate) * horizons[i];
        return path;
    }
    const auto& goal = *query.goal;
    auto velocity = query.velocity;
    Vec2 travel{0};
    float previous = 0;
    for (size_t i = 0; i < path.size(); ++i) {
        const auto span = horizons[i] - previous;
        const auto steps = std::max(1, int(std::ceil(span * 60 - .0001f)));
        const auto step = span / steps;
        for (int j = 1; j <= steps; ++j) {
            const auto delta = goal.velocity - velocity;
            const auto length = glm::length(delta);
            const auto change = goal.acceleration * step;
            velocity = length > change ? velocity + delta * (change / length) : goal.velocity;
            const auto limit = goal.turnSpeed * (previous + j * step);
            const auto yaw = std::clamp(goal.yaw, -limit, limit);
            // The controller will already turn the actor. Integrate each
            // displacement in its future body basis to avoid rotating twice.
            const auto angle = glm::radians(yaw);
            const auto c = std::cos(angle), s = std::sin(angle);
            travel += Vec2(c * velocity.x - s * velocity.y, c * velocity.y + s * velocity.x) * step;
            if (j == steps)
                path[i] = Vec3(travel, yaw);
        }
        previous = horizons[i];
    }
    return path;
}

double squared(const MotionFeatures& a, const MotionFeatures& b, size_t first, size_t end) {
    double cost = 0;
    for (size_t i = first; i < end; ++i) {
        const double d = double(a[i]) - b[i];
        cost += d * d;
    }
    return cost;
}
MotionCost3D score(const MotionFeatures& row, const MotionFeatures& target, const std::array<double, 6>& weights,
                   bool pose) {
    MotionCost3D cost;
    cost.velocity = weights[2] * squared(row, target, 18, 20) + weights[3] * squared(row, target, 20, 21);
    cost.path = weights[4] * squared(row, target, 21, 27);
    cost.facing = weights[5] * squared(row, target, 27, 33);
    if (pose)
        cost.pose = weights[0] * squared(row, target, 0, 9) + weights[1] * squared(row, target, 9, 18);
    return cost;
}

// Keep posture and continuation bias from defeating a feasible change of
// locomotion. A stationary loop cannot take a step, and a translating loop
// freezes at speed zero. Only restrict the search when the library has a
// suitable alternative. Preserve ordinary scoring for unsupported directions.
enum class Travel { any, rest, moving, shortened };
Travel intent(const MotionDatabase& db, const MotionTrack* current, Vec2 velocity, Vec2 future, bool rest) {
    if (db.factors[2] == 0 && db.factors[4] == 0)
        return Travel::any;
    if (rest && current) {
        for (const auto& clip : db.clips)
            if (!clip.next && !clip.moves() && std::abs(clip.travel.yaw) < 1)
                return Travel::rest;
    }
    if (glm::dot(velocity, future) <= 0)
        return Travel::any;
    // Enter when the controller can play a cycle at its slowest rate.
    // Retain it down to the midpoint between that rate and standing still.
    const auto moving = current && current->moves();
    const auto rate = db.minRate * (moving ? .5 : 1.);
    bool shorten = false;
    for (const auto& clip : db.clips) {
        if (clip.next || !clip.moves())
            continue;
        const auto x = clip.travel.x, z = clip.travel.z;
        const auto scale = clip.duration / (x * x + z * z);
        const auto now = (x * velocity.x + z * velocity.y) * scale;
        const auto ahead = (x * future.x + z * future.y) * scale;
        const auto share = std::min(now, ahead) + 1.e-6;
        if (current && share >= rate)
            return Travel::moving;
        // A passing instant on the way to running speed is not a reason
        // to insert an intermediate walk in the middle of a start.
        if (clip.stance && share >= (moving ? .05 : .1) && ahead <= db.minRate + 1.e-6)
            shorten = true;
    }
    return shorten ? Travel::shortened : Travel::any;
}
} // namespace

MotionChoice MotionDatabase::choose(const MotionQuery3D& query, std::optional<size_t> active, double time,
                                    std::optional<size_t> finished, double seconds) const {
    MotionChoice choice;
    auto& info = choice.evidence;
    auto selected = active ? sample(*active, time) : MotionFeatures{};
    auto target = selected;
    info.observed = query.pose.has_value();
    if (query.pose) {
        for (size_t i = 0; i < 3; ++i) {
            const auto& joint = (*query.pose)[i];
            for (int k = 0; k < 3; ++k) {
                target[i * 3 + k] = joint.position[k];
                target[9 + i * 3 + k] = joint.velocity[k];
            }
        }
    }
    target[18] = query.velocity.x;
    target[19] = query.velocity.y;
    target[20] = query.turnRate;
    info.desired = predict(query, horizons);
    for (size_t i = 0; i < horizons.size(); ++i) {
        const auto next = info.desired[i];
        target[21 + 2 * i] = next.x;
        target[22 + 2 * i] = next.y;
        target[27 + 2 * i] = std::sin(glm::radians(next.z));
        target[28 + 2 * i] = std::cos(glm::radians(next.z));
    }
    // In-place turns cannot stand in for a moving change of direction. Give
    // heading its full weight at rest and let translation dominate at speed.
    auto weights = factors;
    const auto future = Vec2(info.desired.back()) / horizons.back();
    const auto heading = 1. / (1. + std::max(glm::dot(future, future), glm::dot(query.velocity, query.velocity)));
    weights[3] *= heading;
    weights[5] *= heading;
    // A blocked moving loop has zero playback rate. Neither pose bias nor
    // inertia can be allowed to hold that exact same pose indefinitely.
    const bool rest =
        glm::length(query.velocity) < .001f &&
        std::all_of(info.desired.begin(), info.desired.end(), [](Vec3 v) { return glm::length(Vec2(v)) < .001f; });
    const auto travel = intent(*this, active ? &clips[*active] : nullptr, query.velocity, future, rest);
    const bool turning = std::abs(query.turnRate) >= 1 || std::any_of(info.desired.begin(), info.desired.end(),
                                                                      [](Vec3 v) { return std::abs(v.z) >= 1; });
    const auto allowed = [&](size_t index) {
        const auto& clip = clips[index];
        if (travel == Travel::moving)
            return clip.moves();
        if (travel == Travel::shortened)
            return clip.stance && glm::dot(query.velocity, *clip.velocity) > 0 && glm::dot(future, *clip.velocity) > 0;
        if (travel == Travel::rest) {
            if (!clip.next)
                return !clip.moves();
            // Do not enter the stationary tail of a turn just to stand still.
            return turning || active == index || std::abs(clip.travel.yaw) < 1;
        }
        return true;
    };
    const bool usePose = active.has_value() || info.observed;
    bool repeatTurn = false;
    bool shortened = false;
    double best = std::numeric_limits<double>::infinity();
    if (active) {
        const auto& clip = clips[*active];
        shortened = clip.stance && glm::length(query.velocity) < minRate * glm::length(*clip.velocity);
        repeatTurn = clip.turnHold && time >= *clip.turnHold && rest && std::abs(query.turnRate) > 1 &&
                     clip.travel.yaw * query.turnRate > 0 && info.desired.front().z * query.turnRate > 0;
        choice.track = *active;
        choice.time = time;
        info.row = clip.first + std::min(clip.intervals, size_t(time / clip.duration * clip.intervals));
        info.selected = score(selected, target, weights, true);
        info.continuing = info.selected;
        const bool canContinue = allowed(*active);
        info.bias = canContinue ? bias : 0;
        info.reason = "continue";
        if (canContinue)
            best = info.selected.total() - info.bias;
    }

    for (const auto& block : blocks) {
        if (best <= 0)
            break;
        const auto& clip = clips[block.track];
        // A fresh observation can recover a loop phase. Only a completed
        // in-place turn can re-enter the same one-shot, never a moving step.
        const bool same = active == block.track;
        // The measured pose of a short step is closer to the near-neutral
        // crossing than the original row. Re-matching it rewinds each stride.
        if (!allowed(block.track) || finished == block.track ||
            (same && (clip.next ? !repeatTurn : !query.pose || shortened)))
            continue;
        // The nearest point of the trajectory box is a lower bound. Pose
        // terms are nonnegative so this culling cannot alter the winner.
        MotionFeatures nearest{};
        for (size_t d = 0; d < block.low.size(); ++d)
            nearest[18 + d] = std::clamp(target[18 + d], block.low[d], block.high[d]);
        if (score(nearest, target, weights, false).total() >= best)
            continue;
        for (size_t row = block.begin; row < block.end; ++row) {
            if (same && clip.next && rows[row][20] * query.turnRate <= 0)
                continue;
            const auto at = double(row - clip.first) * clip.duration / clip.intervals;
            if (clip.turnHold && at >= *clip.turnHold)
                break;
            // Do not choose a one-shot that would immediately transition out.
            if (clip.next && (at + seconds * maxRate > clip.duration || (at > 0 && at + fade > clip.duration)))
                continue;
            ++info.evaluated;
            const auto cost = score(rows[row], target, weights, usePose);
            if (cost.total() + 1.e-9 >= best)
                continue;
            best = cost.total();
            info.selected = cost;
            info.row = row;
            info.reason = same && clip.next ? "repeat" : active ? "match" : "initial";
            choice.track = block.track;
            choice.time = at;
            choice.change = true;
            selected = rows[row];
        }
    }
    info.pruned = rows.size() - clips.size() - info.evaluated;
    for (size_t i = 0; i < horizons.size(); ++i)
        info.matched[i] = {selected[21 + 2 * i], selected[22 + 2 * i],
                           glm::degrees(std::atan2(selected[27 + 2 * i], selected[28 + 2 * i]))};
    return choice;
}
} // namespace ifscape::animation

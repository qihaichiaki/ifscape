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

void reverseMotion(MotionFeatures& row) {
    // A constant-velocity loop has zero yaw. Reversing the clock keeps
    // the physical pose and support, negating local derivatives and paths.
    for (size_t i = 9; i < 20; ++i)
        row[i] = -row[i];
    for (size_t i = 21; i < 27; ++i)
        row[i] = -row[i];
}

// Rewinding a walk fills a missing direction. If a real loop already
// covers this speed within 30 degrees, let the original search handle it.
bool authoredTravel(const MotionDatabase& db, Vec2 velocity) {
    const auto speed2 = glm::dot(velocity, velocity);
    for (const auto& clip : db.clips) {
        if (clip.next || !clip.moves())
            continue;
        const auto x = clip.travel.x, z = clip.travel.z;
        const auto dot = x * velocity.x + z * velocity.y, norm = x * x + z * z;
        if (dot <= 0 || dot * dot < .75 * speed2 * norm)
            continue;
        const auto ratio = dot * clip.duration / norm;
        if (ratio + 1.e-6 >= db.minRate && ratio <= db.maxRate + 1.e-6)
            return true;
    }
    return false;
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
    // A graph handing off a landing has a pose but no active match.
    // Prefer a real idle even when the airborne feet resemble a stride.
    if (rest) {
        for (const auto& clip : db.clips)
            if (!clip.next && !clip.moves() && std::abs(clip.travel.yaw) < 1)
                return Travel::rest;
    }
    if (glm::dot(velocity, future) <= 0) {
        // At a committed reversal the controller may still be braking
        // forward while the next search horizon is already behind it.
        if (current && current->bidirectional) {
            const auto axis = *current->velocity;
            const auto length2 = glm::dot(axis, axis);
            const auto ahead = glm::dot(future, axis);
            if (glm::dot(velocity, axis) * ahead <= 0 && std::abs(ahead) >= .1f * length2 &&
                ahead * ahead >= .9f * length2 * glm::dot(future, future))
                return Travel::moving;
        }
        return Travel::any;
    }
    // Enter when the controller can play a cycle at its slowest rate.
    // Retain it down to the midpoint between that rate and standing still.
    const auto moving = current && current->moves();
    const auto rate = db.minRate * (moving ? .5 : 1.);
    bool shorten = false;
    for (const auto& clip : db.clips) {
        if (clip.next || !clip.moves())
            continue;
        const auto x = clip.travel.x, z = clip.travel.z;
        const auto scale = (clip.backwards(velocity) ? -1 : 1) * clip.duration / (x * x + z * z);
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
                                    std::optional<size_t> finished, double seconds, bool wasBackwards) const {
    MotionChoice choice;
    auto& info = choice.evidence;
    auto selected = active ? sample(*active, time) : MotionFeatures{};
    if (active && clips[*active].backwards(query.velocity))
        reverseMotion(selected);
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
    // Reflect the query instead of duplicating the poses and their search
    // bounds. A squared distance is unchanged if both signs are inverted.
    auto reverseTarget = target;
    reverseMotion(reverseTarget);
    // In-place turns cannot stand in for a moving change of direction. Give
    // heading its full weight at rest and let translation dominate at speed.
    auto weights = factors;
    const auto future = Vec2(info.desired.back()) / horizons.back();
    // Only the opposite loop should match the outgoing step in reverse.
    // Keep measured positions, but temper IK and short-stride derivatives
    // with the outgoing index sample at its original cadence.
    const bool reversal = active && !finished && clips[*active].hasOpposite && clips[*active].opposes(future) &&
                          glm::length(future) >= .1f * glm::length(*clips[*active].velocity);
    auto opposite = target;
    if (reversal) {
        const auto sign = clips[*active].backwards(query.velocity) ? 1.f : -1.f;
        // The observed pose belongs to the previous tick. A virtual reverse
        // already points in the authored direction when we accelerate into it.
        const auto observed = wasBackwards ? 1.f : -1.f;
        for (size_t i = 9; i < 18; ++i)
            opposite[i] = query.pose ? .5f * (sign * selected[i] + observed * target[i]) : sign * selected[i];
    }
    const auto heading = 1. / (1. + std::max(glm::dot(future, future), glm::dot(query.velocity, query.velocity)));
    weights[3] *= heading;
    weights[5] *= heading;
    // A blocked moving loop has zero playback rate. Neither pose bias nor
    // inertia can be allowed to hold that exact same pose indefinitely.
    const bool rest =
        glm::length(query.velocity) < .001f &&
        std::all_of(info.desired.begin(), info.desired.end(), [](Vec3 v) { return glm::length(Vec2(v)) < .001f; });
    auto travel = intent(*this, active ? &clips[*active] : nullptr, query.velocity, future, rest);
    // A pair of opposite physics steps can average to zero at a lower
    // animation cadence. Do not insert an idle if travel is committed.
    if (reversal && travel == Travel::any)
        travel = Travel::moving;
    const bool turning = std::abs(query.turnRate) >= 1 || std::any_of(info.desired.begin(), info.desired.end(),
                                                                      [](Vec3 v) { return std::abs(v.z) >= 1; });
    std::optional<bool> authored;
    const auto allowed = [&](size_t index) {
        const auto& clip = clips[index];
        if (travel != Travel::shortened && clip.backwards(query.velocity)) {
            if (!authored)
                authored = authoredTravel(*this, query.velocity);
            if (*authored)
                return false;
        }
        if (travel == Travel::moving)
            return clip.moves();
        if (travel == Travel::shortened) {
            if (!clip.stance)
                return false;
            const auto direction = clip.backwards(query.velocity) ? -*clip.velocity : *clip.velocity;
            return glm::dot(query.velocity, direction) > 0 && glm::dot(future, direction) > 0;
        }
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
    bool keepPhase = false;
    double best = std::numeric_limits<double>::infinity();
    if (active) {
        const auto& clip = clips[*active];
        keepPhase =
            clip.bidirectional || (clip.stance && glm::length(query.velocity) < minRate * glm::length(*clip.velocity));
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
        // Re-matching a short step rewinds it to the neutral crossing.
        // A reversible loop must keep the planted foot through a sign change.
        if (!allowed(block.track) || finished == block.track ||
            (same && (clip.next ? !repeatTurn : !query.pose || keepPhase)))
            continue;
        // The nearest point of the trajectory box is a lower bound. Pose
        // terms are nonnegative so this culling cannot alter the winner.
        MotionFeatures nearest{};
        const auto backwards = clip.backwards(query.velocity);
        const auto redirect = reversal && !backwards && clip.opposes(*clips[*active].velocity);
        const auto& search = backwards ? reverseTarget : (redirect ? opposite : target);
        for (size_t d = 0; d < block.low.size(); ++d)
            nearest[18 + d] = std::clamp(search[18 + d], block.low[d], block.high[d]);
        if (score(nearest, search, weights, false).total() >= best)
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
            const auto cost = score(rows[row], search, weights, usePose);
            if (cost.total() + 1.e-9 >= best)
                continue;
            best = cost.total();
            info.selected = cost;
            info.row = row;
            info.reason = same && clip.next ? "repeat" : active ? "match" : "initial";
            choice.track = block.track;
            choice.time = at;
            choice.change = true;
            choice.reverseSource = redirect;
            selected = rows[row];
            if (backwards)
                reverseMotion(selected);
        }
    }
    info.pruned = rows.size() - clips.size() - info.evaluated;
    for (size_t i = 0; i < horizons.size(); ++i)
        info.matched[i] = {selected[21 + 2 * i], selected[22 + 2 * i],
                           glm::degrees(std::atan2(selected[27 + 2 * i], selected[28 + 2 * i]))};
    return choice;
}
} // namespace ifscape::animation

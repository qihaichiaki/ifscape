#include <ifscape/motion_warp3d.hpp>
#include <ifscape/animation3d.hpp>
#include "rig.hpp"
#include "limb.hpp"
#include "root_motion.hpp"
#include <algorithm>
#include <iterator>
#include <cmath>
#include <stdexcept>

namespace ifscape {
namespace {
using animation::Planar;
using Point = glm::dvec3;

double number(const Json& value, const char* name) {
    if (!value.is_number() || !(std::abs(value.get<double>()) <= 1.e9))
        throw std::invalid_argument(std::string("motionWarp3D ") + name + " needs a finite number within +/-1e9");
    return value.get<double>();
}

std::string label(const Json& profile, const char* key) {
    const auto it = profile.find(key);
    if (it == profile.end() || !it->is_string() || it->get_ref<const std::string&>().empty())
        throw std::invalid_argument(std::string("motionWarp3D needs a nonempty ") + key);
    return it->get<std::string>();
}

Point transform(Planar root, Point anchor) {
    const auto point = root * Planar{anchor.x, anchor.z, 0};
    return {point.x, anchor.y, point.z};
}

Vec3 localOffset(const Json& profile, const char* key) {
    Vec3 offset(0);
    if (const auto found = profile.find(key); found != profile.end()) {
        if (!found->is_array() || found->size() != 3)
            throw std::invalid_argument(std::string("motionWarp3D ") + key + " needs a local [x,y,z]");
        for (int i = 0; i < 3; ++i)
            offset[i] = float(number((*found)[i], key));
    }
    return offset;
}

Point marker(const animation::Rig& rig, const std::string& model, const std::string& clip, float time,
             const Json& profile) {
    const auto offset = localOffset(profile, "offset");
    if (!profile.contains("node"))
        return offset;
    const auto joint = rig.resolve(label(profile, "node"), model);
    Mesh mesh;
    mesh.model = model;
    mesh.animation = clip;
    mesh.loop = false;
    mesh.time = time;
    animation::Pose pose;
    animation::PoseWorkspace work;
    rig.evaluate(mesh, false, pose, work, animation::PoseOutput::Sockets);
    rig.resolveJoint(pose, work, joint);
    const auto point = Vec3(pose.matrices.at(joint) * Vec4(offset, 1));
    if (!std::isfinite(glm::dot(point, point)))
        throw std::invalid_argument(model + ": non-finite motionWarp3D contact at " + clip);
    return point;
}
} // namespace

struct MotionWarp3D::Plan {
    struct Key {
        double phase, amount;
    };
    std::shared_ptr<const animation::RootCurve> root;
    std::vector<Key> progress;
    struct Support {
        glm::dvec2 arm;
        double radiusSquared, weight;
    };
    std::vector<Support> support;
    glm::dvec2 pivot{0};
    Point anchor{0};
    Planar end;
    double maxDistance = 0, maxTurn = 0;
    bool vertical = false;

    void plant(const animation::Rig&, const std::string& model, const std::string& clip, const Json& settings);
    double reachable(Planar goal) const;

    double weight(double phase) const {
        if (phase <= progress.front().phase)
            return 0;
        if (phase >= progress.back().phase)
            return 1;
        const auto next = std::upper_bound(progress.begin(), progress.end(), phase,
                                           [](double p, const Key& k) { return p < k.phase; });
        const auto& a = *std::prev(next);
        const auto t = (phase - a.phase) / (next->phase - a.phase);
        const auto f = std::lerp(a.amount, next->amount, t) / progress.back().amount;
        return f * f * (3 - 2 * f);
    }

    Planar warped(double phase, Planar goal, double w) const {
        const auto source = root->sample(phase);
        if (w == 0)
            return source;
        // Blend the transform AT the marker. Once there, the rest of the
        // authored path continues rigidly in its new position and heading.
        return end.mix(goal, w) * (end.inverse() * source);
    }
};

// Precompute the horizontal reach of a planted leg. Keep the authored
// ankle-to-ball lever so that toe roll remains part of the pose.
void MotionWarp3D::Plan::plant(const animation::Rig& rig, const std::string& model, const std::string& clip,
                               const Json& settings) {
    if (!settings.is_object())
        throw std::invalid_argument(clip + ": expected a motionWarp3D support object");
    for (const auto& [key, value] : settings.items())
        if (key != "hip" && key != "knee" && key != "ankle" && key != "ball" && key != "until" && key != "maxDrop")
            throw std::invalid_argument(clip + ": unknown motionWarp3D support field " + key);
    const auto begin = progress.front().phase, contact = progress.back().phase;
    const double until = settings.contains("until") ? number(settings.at("until"), "support.until") : contact;
    const double drop = settings.contains("maxDrop") ? number(settings.at("maxDrop"), "support.maxDrop") : 0;
    if (!(until > begin && until <= 1 && drop >= 0))
        throw std::invalid_argument(clip + ": support requires start < until <= 1 and maxDrop >= 0");
    const auto name = label(settings, "ankle");
    const auto ankle = rig.resolve(name, model);
    const auto leg =
        animation::findLimb(rig, rig.hierarchy, model, ankle, settings.contains("hip") ? label(settings, "hip") : "",
                            settings.contains("knee") ? label(settings, "knee") : "");
    if (!leg)
        throw std::invalid_argument(name + ": motionWarp3D support needs hip -> knee -> ankle on one limb");
    const auto [hip, knee] = *leg;
    const auto offset = localOffset(settings, "ball");
    const double duration = rig.clips().at(clip).duration;
    const int steps = int(std::clamp(std::ceil((until - begin) * duration * 60), 1., 120.));
    Mesh mesh;
    mesh.model = model;
    mesh.animation = clip;
    mesh.loop = false;
    animation::Pose pose;
    animation::PoseWorkspace work;
    Point fixed(0);
    const auto probe = [&](double phase) {
        const auto w = weight(phase);
        if (w == 0 && phase != begin)
            return;
        mesh.time = float(phase * duration);
        rig.evaluate(mesh, false, pose, work, animation::PoseOutput::Sockets);
        rig.resolveJoint(pose, work, ankle);
        const auto path = root->sample(phase);
        const Point ball = Vec3(pose.matrices[ankle] * Vec4(offset, 1));
        if (phase == begin) {
            fixed = transform(path, ball);
            pivot = {end.x - fixed.x, end.z - fixed.z};
            return;
        }
        const Point a(pose.matrices[ankle][3]), k(pose.matrices[knee][3]), h(pose.matrices[hip][3]);
        const double upper = glm::distance(h, k), lower = glm::distance(k, a);
        if (!(upper > 1.e-6 && lower > 1.e-6 && std::isfinite(upper + lower)))
            throw std::invalid_argument(name + ": motionWarp3D support needs nonzero bone lengths");
        const auto lever = transform(path, h + ball - a);
        const double rise = std::max(0., lever.y - fixed.y - drop);
        const double reach = upper + lower;
        const glm::dvec2 arm(lever.x - end.x, lever.z - end.z);
        const auto base = arm + pivot;
        // Preserve the source's own slip or pre-existing excess reach.
        // A zero correction must always reproduce the original animation.
        const double radius = std::max(glm::dot(base, base), reach * reach - rise * rise);
        if (!std::isfinite(radius))
            throw std::invalid_argument(clip + ": non-finite motionWarp3D support reach");
        support.push_back({arm, radius + 1.e-10, w});
    };
    probe(begin);
    // Check the exact authored marker and the follow-through independently.
    if (contact < until)
        probe(contact);
    for (int i = steps; i > 0; --i)
        probe(std::lerp(begin, until, double(i) / steps));
}

double MotionWarp3D::Plan::reachable(Planar goal) const {
    const glm::dvec2 shift(goal.x - end.x, goal.z - end.z);
    const auto turn = glm::radians(goal.yaw - end.yaw);
    const auto fits = [&](double scale) {
        double co = 1, sn = 0, last = 0;
        for (const auto& p : support) {
            const auto amount = scale * p.weight;
            const auto angle = turn * amount;
            if (angle != last) {
                co = std::cos(angle);
                sn = std::sin(angle);
                last = angle;
            }
            const glm::dvec2 offset(co * p.arm.x + sn * p.arm.y, co * p.arm.y - sn * p.arm.x);
            const auto target = pivot + offset + amount * shift;
            if (glm::dot(target, target) > p.radiusSquared)
                return false;
        }
        return true;
    };
    if (fits(1))
        return 1;
    double low = 0, high = 1;
    for (int i = 0; i < 14; ++i) {
        const auto mid = (low + high) * .5;
        if (fits(mid))
            low = mid;
        else
            high = mid;
    }
    return low;
}

MotionWarp3D::MotionWarp3D(const Context& c, const std::string& model, const Json& profile) {
    constexpr std::string_view keys[]{"clip",        "start",   "end",      "node",    "offset",
                                      "maxDistance", "maxTurn", "progress", "support", "vertical"};
    if (!profile.is_object())
        throw std::invalid_argument("expected a motionWarp3D object");
    for (const auto& [key, value] : profile.items())
        if (std::find(std::begin(keys), std::end(keys), key) == std::end(keys))
            throw std::invalid_argument("unknown motionWarp3D field " + key);
    const auto setting = [&](const char* name, double initial) {
        return profile.contains(name) ? number(profile.at(name), name) : initial;
    };
    const auto clip = label(profile, "clip");
    const auto begin = setting("start", 0), end = setting("end", 1);
    if (!(begin >= 0 && begin < end && end <= 1))
        throw std::invalid_argument(clip + ": motionWarp3D requires 0 <= start < end <= 1");
    auto plan = std::make_shared<Plan>();
    plan->maxDistance = setting("maxDistance", .35);
    plan->maxTurn = setting("maxTurn", 30);
    if (plan->maxDistance < 0 || plan->maxTurn < 0 || plan->maxTurn > 180)
        throw std::invalid_argument(clip + ": expected maxDistance >= 0 and maxTurn in 0..180 degrees");
    const auto progress = profile.contains("progress") ? label(profile, "progress") : "distance";
    if (progress != "distance" && progress != "turn" && progress != "time")
        throw std::invalid_argument(clip + ": progress must be distance, turn or time");
    const auto& rig = AnimationPlayer3D::source(c, model);
    const auto found = rig.clips().find(clip);
    if (found == rig.clips().end())
        throw std::invalid_argument(model + ": missing animation " + clip);
    const auto& action = found->second;
    if (!action.root)
        throw std::invalid_argument(model + ": " + clip + " has no extracted trajectory. Run asset root-motion first");
    plan->root = action.root;
    if (profile.contains("vertical") && !profile.at("vertical").is_boolean())
        throw std::invalid_argument(clip + ": motionWarp3D vertical must be a boolean");
    plan->vertical = profile.value("vertical", false);
    if (plan->vertical && plan->root->heights.empty())
        throw std::invalid_argument(clip + ": vertical calibration requires asset root-motion --vertical");
    if (profile.contains("support") && !plan->root->heights.empty())
        throw std::invalid_argument(clip + ": a planted support profile needs a planar clip without --vertical");
    plan->end = plan->root->sample(end);
    plan->anchor = marker(rig, model, clip, float(end * action.duration), profile);
    plan->anchor.y += plan->root->height(end);
    plan->progress.push_back({begin, 0});
    if (progress == "time")
        plan->progress.push_back({end, 1});
    else {
        auto previous = plan->root->sample(begin);
        double priorHeight = plan->root->height(begin);
        const auto add = [&](double phase, Planar pose, double height) {
            const auto travel = progress == "turn"
                                    ? std::abs(pose.yaw - previous.yaw)
                                    : std::hypot(pose.x - previous.x, pose.z - previous.z, height - priorHeight);
            plan->progress.push_back({phase, plan->progress.back().amount + travel});
            previous = pose;
            priorHeight = height;
        };
        for (size_t i = 0; i < plan->root->keys.size(); ++i) {
            const auto& key = plan->root->keys[i];
            if (key.phase > begin && key.phase < end)
                add(key.phase, key.pose, plan->root->heights.empty() ? 0. : plan->root->heights[i]);
        }
        add(end, plan->end, plan->root->height(end));
        if (plan->progress.back().amount <= 1.e-6)
            throw std::invalid_argument(clip + ": no root " + progress +
                                        " in this window. Check the clip or use progress=time");
    }
    if (profile.contains("support"))
        plan->plant(rig, model, clip, profile.at("support"));
    plan_ = std::move(plan);
}

size_t MotionWarp3D::size() const {
    return plan_->progress.size() + plan_->support.size();
}

MotionWarpFrame3D MotionWarp3D::sample(const MotionWarpQuery3D& q) const {
    if (!(q.from >= 0 && q.from <= 1 && q.to >= 0 && q.to <= 1))
        throw std::invalid_argument("motionWarp3D from and to must be normalized clip phases in 0..1");
    if (!std::isfinite(glm::dot(q.target, q.target)) || (q.yaw && !(std::abs(*q.yaw) <= 1.e9)))
        throw std::invalid_argument("motionWarp3D needs a finite target and optional yaw");
    const auto& plan = *plan_;
    MotionWarpFrame3D result;
    const double turn = std::remainder(q.yaw.value_or(plan.end.yaw) - plan.end.yaw, 360.);
    auto goal = plan.end;
    const auto applied = std::clamp(turn, -plan.maxTurn, plan.maxTurn);
    goal.yaw += applied;

    // Rotate the authored anchor before solving translation. A point on a
    // long weapon can move considerably even for a small heading change.
    auto shift = Point(q.target) - transform(goal, plan.anchor);
    if (!plan.vertical)
        shift.y = 0;
    const double distance = glm::length(shift);
    if (distance > plan.maxDistance)
        shift *= plan.maxDistance / distance;
    goal.x += shift.x;
    goal.z += shift.z;
    if (!plan.support.empty()) {
        result.supportScale = plan.reachable(goal);
        if (result.supportScale < 1)
            goal = plan.end.mix(goal, result.supportScale);
    }
    result.yawResidual = turn - applied * result.supportScale;
    result.limited = distance > plan.maxDistance || result.yawResidual != 0 || result.supportScale < 1;
    result.source = transform(plan.end, plan.anchor);
    result.contact = transform(goal, plan.anchor);
    result.contact.y += float(shift.y);
    result.residual = q.target - result.contact;
    const auto mark = plan.progress.back().phase;
    result.crossed = (q.from < mark && q.to >= mark) || (q.from > mark && q.to <= mark);
    result.weight = plan.weight(q.to);
    const auto next = plan.warped(q.to, goal, result.weight);
    const auto y = plan.root->height(q.to) + result.weight * shift.y;
    result.position = Vec3(float(next.x), float(y), float(next.z));
    result.yaw = next.yaw;
    if (q.from != q.to) {
        const auto previousWeight = plan.weight(q.from);
        const auto previous = plan.warped(q.from, goal, previousWeight);
        const auto delta = previous.inverse() * next;
        result.rootDelta =
            Vec3(float(delta.x), float(y - plan.root->height(q.from) - previousWeight * shift.y), float(delta.z));
        result.yawDelta = delta.yaw;
    }
    return result;
}
} // namespace ifscape

#include "root_motion.hpp"
#include <algorithm>
#include <cmath>
#include <numbers>
#include <stdexcept>

namespace ifscape::animation {
namespace {
Planar rotate(Planar p, double yaw) {
    const double angle = yaw * (std::numbers::pi / 180);
    const double s = std::sin(angle), c = std::cos(angle);
    return {c * p.x + s * p.z, c * p.z - s * p.x, p.yaw};
}
} // namespace

Planar Planar::operator*(Planar local) const {
    const auto offset = rotate(local, yaw);
    return {x + offset.x, z + offset.z, yaw + local.yaw};
}

Planar Planar::inverse() const {
    return rotate({-x, -z, -yaw}, -yaw);
}

Planar Planar::repeat(int cycles) const {
    Planar result, base = cycles < 0 ? inverse() : *this;
    for (int n = std::abs(cycles); n; n /= 2) {
        if (n % 2)
            result = result * base;
        if (n > 1)
            base = base * base;
    }
    return result;
}

Planar Planar::mix(Planar b, double t) const {
    // Store unwrapped yaw. A turn through 360 degrees must not become a standstill.
    return {std::lerp(x, b.x, t), std::lerp(z, b.z, t), std::lerp(yaw, b.yaw, t)};
}

Planar RootCurve::sample(double phase) const {
    if (phase == 0)
        return {};
    const auto end = keys.back().pose;
    if (phase == 1)
        return end;
    const auto whole = int(std::floor(phase));
    const auto u = phase - whole;
    const auto next =
        std::upper_bound(keys.begin(), keys.end(), u, [](double p, const Key& key) { return p < key.phase; });
    const auto& left = *std::prev(next);
    const auto point = left.pose.mix(next->pose, (u - left.phase) / (next->phase - left.phase));
    return whole ? end.repeat(whole) * point : point;
}

std::shared_ptr<const RootCurve> RootCurve::read(const char* extras, const std::string& clip) {
    if (!extras || *extras != '{')
        return {};
    const auto data = Json::parse(extras);
    if (!data.contains("ifscapeRootMotion"))
        return {};
    const auto error = [&] { throw std::invalid_argument(clip + ": invalid ifscapeRootMotion trajectory"); };
    const auto& value = data.at("ifscapeRootMotion");
    if (!value.is_object() || !value.contains("version") || !value.at("version").is_number_integer() ||
        value.at("version") != 1 || !value.contains("node") || !value.at("node").is_string() ||
        value.at("node").get_ref<const std::string&>().empty() || !value.contains("keys"))
        error();
    const auto& keys = value.at("keys");
    if (!keys.is_array() || keys.size() < 2 || keys.size() > 16384)
        error();
    auto curve = std::make_shared<RootCurve>();
    curve->keys.reserve(keys.size());
    double last = -1;
    for (const auto& row : keys) {
        if (!row.is_array() || row.size() != 4)
            error();
        for (const auto& n : row)
            if (!n.is_number() || !(std::abs(n.get<double>()) <= 1.e9))
                error();
        const auto phase = row[0].get<double>();
        if (phase <= last || phase > 1)
            error();
        if (last < 0 && (phase != 0 || row[1] != 0 || row[2] != 0 || row[3] != 0))
            error();
        curve->keys.push_back({phase, {row[1].get<double>(), row[2].get<double>(), row[3].get<double>()}});
        last = phase;
    }
    if (last != 1)
        error();
    return curve;
}
} // namespace ifscape::animation

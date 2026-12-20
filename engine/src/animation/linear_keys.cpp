#include "rig.hpp"
#include <algorithm>

namespace ifscape::animation {
namespace {
template <class T, class Convert>
void packRows(KeyRows<T>& rows, const std::vector<Track>& tracks, Track::Channel channel, Convert convert) {
    const size_t count = tracks.front().times.size();
    for (const auto& track : tracks)
        if (track.channel == channel)
            rows.nodes.push_back(track.node);
    const size_t width = rows.nodes.size();
    rows.values.resize(width * count);
    size_t column = 0;
    for (const auto& track : tracks) {
        if (track.channel != channel)
            continue;
        for (size_t row = 0; row < count; ++row)
            rows.values[row * width + column] = convert(track.values[row]);
        ++column;
    }
}

template <class T, class Interpolate>
void write(const KeyRows<T>& rows, std::vector<Joint>& local, T Joint::* field, size_t first, size_t last,
           Interpolate mix) {
    const size_t width = rows.nodes.size();
    const auto a = first * width, b = last * width;
    if (a == b) {
        for (size_t i = 0; i < width; ++i)
            local.at(rows.nodes[i]).*field = rows.values[a + i];
    } else {
        for (size_t i = 0; i < width; ++i)
            local.at(rows.nodes[i]).*field = mix(rows.values[a + i], rows.values[b + i]);
    }
}
} // namespace

void Clip::pack() {
    if (tracks.size() < 2 || tracks.front().times.empty())
        return;
    const auto& times = tracks.front().times;
    for (const auto& track : tracks)
        if (track.curve != Track::Linear || track.values.size() != times.size() || track.times != times)
            return;

    auto packed = std::make_shared<LinearKeys>();
    packed->times = times;
    const auto xyz = [](Vec4 value) { return Vec3(value); };
    packRows(packed->translations, tracks, Track::Translation, xyz);
    packRows(packed->scales, tracks, Track::Scale, xyz);
    // The sparse player normalizes both endpoints before each slerp.
    // Do it once at import while preserving signs and full precision.
    packRows(packed->rotations, tracks, Track::Rotation,
             [](Vec4 v) { return glm::normalize(glm::quat(v.w, v.x, v.y, v.z)); });
    linear = std::move(packed);
    std::vector<Track>().swap(tracks);
}

void LinearKeys::sample(float time, std::vector<Joint>& local) const {
    const auto next = std::upper_bound(times.begin(), times.end(), time);
    const size_t first = next == times.begin() ? 0 : size_t(next - times.begin()) - 1;
    const size_t last = next == times.begin() || next == times.end() ? first : first + 1;
    const float interval = times[last] - times[first];
    const float t = interval > 0 ? (time - times[first]) / interval : 0;
    const auto mix = [t](Vec3 a, Vec3 b) { return glm::mix(a, b, t); };
    write(translations, local, &Joint::translation, first, last, mix);
    write(scales, local, &Joint::scale, first, last, mix);
    write(rotations, local, &Joint::rotation, first, last,
          [t](const glm::quat& a, const glm::quat& b) { return glm::normalize(glm::slerp(a, b, t)); });
}
} // namespace ifscape::animation

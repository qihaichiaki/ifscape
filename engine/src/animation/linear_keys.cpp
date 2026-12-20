#include "rig.hpp"
#include <algorithm>
#include <cmath>

namespace ifscape::animation {
namespace {
using Group = std::vector<const Track*>;
struct TimeOrder {
    bool operator()(std::span<const float> a, std::span<const float> b) const {
        if (a.size() != b.size())
            return a.size() < b.size();
        return std::lexicographical_compare(a.begin(), a.end(), b.begin(), b.end());
    }
};

template <class T, class Convert>
void packRows(KeyRows<T>& rows, const Group& tracks, Track::Channel channel, Convert convert) {
    const size_t count = tracks.front()->times.size();
    for (const auto* track : tracks)
        if (track->channel == channel)
            rows.nodes.push_back(track->node);
    const size_t width = rows.nodes.size();
    rows.values.resize(width * count);
    size_t column = 0;
    for (const auto* track : tracks) {
        if (track->channel != channel)
            continue;
        for (size_t row = 0; row < count; ++row)
            rows.values[row * width + column] = convert(track->values[row]);
        ++column;
    }
}

// Do not let a sparse track targeting a high node id allocate an index
// proportional to the whole scene for each clock. The full sampler handles it.
bool indexColumns(LinearKeys& group) {
    size_t width = 0, count = 0;
    for (const auto* nodes : {&group.translations.nodes, &group.scales.nodes, &group.rotations.nodes}) {
        if (nodes->size() > UINT16_MAX)
            return false;
        count += nodes->size();
        for (const auto node : *nodes) {
            if (node >= UINT16_MAX)
                return false;
            width = std::max(width, node + 1);
        }
    }
    if (width > count * 4)
        return false;
    group.columns.resize(width);
    const auto index = [&](const auto& keys, auto field) {
        for (size_t i = 0; i < keys.nodes.size(); ++i)
            group.columns[keys.nodes[i]].*field = uint16_t(i + 1);
    };
    index(group.translations, &LinearKeys::Columns::translation);
    index(group.scales, &LinearKeys::Columns::scale);
    index(group.rotations, &LinearKeys::Columns::rotation);
    return true;
}

Vec3 interpolate(Vec3 a, Vec3 b, float weight) {
    return glm::mix(a, b, weight);
}
glm::quat interpolate(const glm::quat& a, const glm::quat& b, float weight) {
    return glm::normalize(glm::slerp(a, b, weight));
}
template <class T>
void write(const KeyRows<T>& rows, std::vector<Joint>& local, T Joint::* field, const LinearKeys::Cursor& cursor) {
    const size_t width = rows.nodes.size();
    const auto a = cursor.first * width, b = cursor.last * width;
    if (a == b) {
        for (size_t i = 0; i < width; ++i)
            local.at(rows.nodes[i]).*field = rows.values[a + i];
    } else {
        for (size_t i = 0; i < width; ++i)
            local.at(rows.nodes[i]).*field = interpolate(rows.values[a + i], rows.values[b + i], cursor.weight);
    }
}
} // namespace

void Clip::pack() {
    if (tracks.size() < 2 || !linear.empty())
        return;
    // Compare the decoded times, since distinct glTF accessors can carry
    // exactly the same keys. The views remain valid until packing is done.
    std::map<std::span<const float>, Group, TimeOrder> clocks;
    for (const auto& track : tracks)
        if (track.curve == Track::Linear && !track.times.empty() && track.times.size() == track.values.size() &&
            std::all_of(track.times.begin(), track.times.end(), [](float t) { return std::isfinite(t); }))
            clocks[track.times].push_back(&track);

    std::vector<bool> grouped(tracks.size());
    size_t count = 0;
    for (const auto& [times, members] : clocks) {
        if (members.size() < 2)
            continue;
        auto& packed = linear.emplace_back();
        packed.times.assign(times.begin(), times.end());
        const auto xyz = [](Vec4 value) { return Vec3(value); };
        packRows(packed.translations, members, Track::Translation, xyz);
        packRows(packed.scales, members, Track::Scale, xyz);
        // The sparse player normalizes both endpoints before each slerp.
        // Do it once at import while preserving signs and full precision.
        packRows(packed.rotations, members, Track::Rotation,
                 [](Vec4 v) { return glm::normalize(glm::quat(v.w, v.x, v.y, v.z)); });
        for (const auto* track : members)
            grouped[size_t(track - tracks.data())] = true;
        count += members.size();
    }
    if (count) {
        std::vector<Track> remainder;
        remainder.reserve(tracks.size() - count);
        for (size_t i = 0; i < tracks.size(); ++i)
            if (!grouped[i])
                remainder.push_back(std::move(tracks[i]));
        tracks.swap(remainder);
    }
    if (tracks.empty() && morphs.empty()) {
        for (auto& group : linear) {
            if (indexColumns(group))
                continue;
            for (auto& indexed : linear)
                indexed.columns = std::vector<LinearKeys::Columns>{};
            break;
        }
    }
}

LinearKeys::Cursor LinearKeys::locate(float time) const {
    const auto next = std::upper_bound(times.begin(), times.end(), time);
    const size_t first = next == times.begin() ? 0 : size_t(next - times.begin()) - 1;
    const size_t last = next == times.begin() || next == times.end() ? first : first + 1;
    const float interval = times[last] - times[first];
    const float t = interval > 0 ? (time - times[first]) / interval : 0;
    return {this, first, last, t};
}
void LinearKeys::sample(float time, std::vector<Joint>& local) const {
    const auto cursor = locate(time);
    write(translations, local, &Joint::translation, cursor);
    write(scales, local, &Joint::scale, cursor);
    write(rotations, local, &Joint::rotation, cursor);
}
void LinearKeys::Cursor::apply(size_t node, Joint& local) const {
    if (node >= keys->columns.size())
        return;
    const auto& address = keys->columns[node];
    const auto read = [&](const auto& rows, uint16_t column, auto& value) {
        if (!column)
            return;
        const size_t width = rows.nodes.size();
        const auto& a = rows.values[first * width + column - 1];
        value = first == last ? a : interpolate(a, rows.values[last * width + column - 1], weight);
    };
    read(keys->translations, address.translation, local.translation);
    read(keys->scales, address.scale, local.scale);
    read(keys->rotations, address.rotation, local.rotation);
}
} // namespace ifscape::animation

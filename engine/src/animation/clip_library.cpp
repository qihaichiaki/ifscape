#include "rig.hpp"
#include "root_motion.hpp"
#include <algorithm>
#include <cstring>

namespace ifscape::animation {
namespace {
// Compare the decoded values by representation, including the signs of
// zeros. Compare scalar metadata separately so struct padding is irrelevant.
static_assert(sizeof(Vec3) == 12 && sizeof(Vec4) == 16 && sizeof(glm::quat) == 16 &&
              sizeof(RootCurve::Key) == 4 * sizeof(double));
template <class T> uint64_t bytes(const std::vector<T>& rows) {
    return uint64_t(rows.size()) * sizeof(T);
}
template <class T> bool exact(const std::vector<T>& a, const std::vector<T>& b) {
    return a.size() == b.size() && (a.empty() || !std::memcmp(a.data(), b.data(), a.size() * sizeof(T)));
}
template <class T> bool same(const KeyRows<T>& a, const KeyRows<T>& b) {
    return a.nodes == b.nodes && exact(a.values, b.values);
}
bool same(const Clip& a, const Clip& b) {
    if (a.tracks.size() != b.tracks.size() || a.linear.size() != b.linear.size() ||
        a.morphs.size() != b.morphs.size() || bool(a.root) != bool(b.root) ||
        std::memcmp(&a.duration, &b.duration, sizeof(float)))
        return false;
    if (a.root && (!exact(a.root->keys, b.root->keys) || !exact(a.root->heights, b.root->heights)))
        return false;
    for (size_t i = 0; i < a.tracks.size(); ++i) {
        const auto& x = a.tracks[i];
        const auto& y = b.tracks[i];
        if (x.node != y.node || x.channel != y.channel || x.curve != y.curve || !exact(x.times, y.times) ||
            !exact(x.values, y.values))
            return false;
    }
    for (size_t i = 0; i < a.morphs.size(); ++i) {
        const auto& x = a.morphs[i];
        const auto& y = b.morphs[i];
        if (x.node != y.node || x.count != y.count || x.offset != y.offset || x.curve != y.curve ||
            !exact(x.times, y.times) || !exact(x.values, y.values))
            return false;
    }
    for (size_t i = 0; i < a.linear.size(); ++i) {
        const auto& x = a.linear[i];
        const auto& y = b.linear[i];
        if (!exact(x.times, y.times) || !same(x.translations, y.translations) || !same(x.rotations, y.rotations) ||
            !same(x.scales, y.scales))
            return false;
    }
    return true;
}
} // namespace

ClipLibrary::ClipLibrary(Entries clips) : entries(std::make_shared<const Entries>(std::move(clips))) {
    // Payload bytes only. Do not include allocator capacities, node IDs
    // or container types whose sizes vary between native and web builds.
    for (const auto& [name, clip] : *entries) {
        if (clip.root)
            keyBytes += bytes(clip.root->keys) + bytes(clip.root->heights);
        for (const auto& track : clip.tracks)
            keyBytes += bytes(track.times) + bytes(track.values);
        for (const auto& track : clip.morphs)
            keyBytes += bytes(track.times) + bytes(track.values);
        for (const auto& group : clip.linear)
            keyBytes += bytes(group.times) + bytes(group.translations.values) + bytes(group.rotations.values) +
                        bytes(group.scales.values);
    }
}

bool ClipLibrary::identical(const ClipLibrary& other) const {
    if (keyBytes != other.keyBytes || entries->size() != other.entries->size())
        return false;
    return std::equal(entries->begin(), entries->end(), other.entries->begin(),
                      [](const auto& a, const auto& b) { return a.first == b.first && same(a.second, b.second); });
}
} // namespace ifscape::animation

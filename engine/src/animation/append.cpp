#include "rig.hpp"
#include <cmath>
#include <stdexcept>

namespace ifscape::animation {
void Rig::addAppend(size_t node, const char* extras) {
    if (!extras || *extras != '{')
        return;
    const auto data = Json::parse(extras);
    const auto it = data.find("ifscapeAppend");
    if (it == data.end())
        return;
    const auto& spec = *it;
    const auto error = [&] {
        throw std::invalid_argument("invalid ifscapeAppend on node #" + std::to_string(node));
    };
    if (!spec.is_object() || !spec.contains("source") || !spec.at("source").is_string())
        error();
    for (const auto& [key, value] : spec.items())
        if (key != "source" && ((key != "turn" && key != "shift") || !value.is_number() ||
                                !(std::abs(value.get<double>()) <= 10)))
            error();
    const auto source = resolve(spec.at("source").get_ref<const std::string&>(), "ifscapeAppend");
    const float turn = spec.value("turn", 0.f), shift = spec.value("shift", 0.f);
    if (source == node || nodes[node].baked || nodes[source].baked || (!turn && !shift))
        error();
    appends.push_back({node, source, shift, turn});
}

void Rig::orderAppends() {
    if (appends.empty())
        return;
    // A child reads a local delta. Its parent may move without changing
    // that delta, so only a direct grant to the source is a dependency.
    std::vector<int> byNode(nodes.size(), -1);
    for (size_t i = 0; i < appends.size(); ++i)
        byNode.at(appends[i].node) = int(i);
    std::vector<Append> sorted;
    sorted.reserve(appends.size());
    std::vector<uint8_t> state(appends.size());
    std::vector<int> path;
    for (size_t i = 0; i < appends.size(); ++i) {
        int j = int(i);
        while (j >= 0 && !state[j]) {
            state[j] = 1;
            path.push_back(j);
            j = byNode[appends[j].source];
        }
        if (j >= 0 && state[j] == 1)
            throw std::invalid_argument("cyclic ifscapeAppend dependency");
        while (!path.empty()) {
            const int k = path.back();
            sorted.push_back(appends[k]);
            state[k] = 2;
            path.pop_back();
        }
    }
    appends.swap(sorted);
}

namespace {
// Reject shear, reflections and collapsed axes instead of feeding invalid
// rotations to a joint or an attached rigid body.
glm::quat orientation(const Mat4& m) {
    const auto scale = glm::length(Vec3(m[0]));
    if (!(scale > 1.e-7f))
        throw std::invalid_argument("ifscapeAppend needs a positive uniform scale");
    const glm::mat3 basis = glm::mat3(m) / scale;
    const auto q = glm::normalize(glm::quat_cast(basis));
    const auto expected = glm::mat3_cast(q);
    for (int k = 0; k < 3; ++k) {
        auto e = basis[k] - expected[k];
        if (!(glm::dot(e, e) < 1.e-5f))
            throw std::invalid_argument("ifscapeAppend needs orthogonal axes and uniform scale");
    }
    return q;
}
} // namespace

void Rig::appendPose(Pose& pose, const Hierarchy& tree) const {
    // Evaluate after layers, inertia and IK so that helpers follow the
    // current joint. Never write back to the driver or the animation clock.
    const auto parent = [&](size_t i) {
        const int p = nodes[i].parent;
        return p < 0 ? Mat4(1) : pose.matrices[p];
    };
    for (const auto& a : appends) {
        const auto& from = nodes[a.source];
        const auto& source = pose.matrices[a.source];
        const auto& dest = pose.matrices[a.node];
        const auto frame = parent(a.source);
        const auto base = orientation(frame);
        const auto local = glm::conjugate(base) * orientation(source);
        auto delta = glm::normalize(glm::conjugate(from.rotation) * local);
        if (delta.w < 0)
            delta = -delta;
        const auto amount = glm::normalize(glm::slerp(glm::quat(1, 0, 0, 0), delta, a.turn));
        const auto q = orientation(dest);
        auto transform = glm::mat4_cast(glm::normalize(q * amount * glm::conjugate(q)));
        Vec3 shift(0);
        if (a.shift) {
            const auto position = glm::conjugate(base) * Vec3(source[3] - frame[3]) / glm::length(Vec3(frame[0]));
            shift = glm::mat3(parent(a.node)) * ((position - from.translation) * a.shift);
        }
        Vec3 pivot(dest[3]);
        transform[3] = Vec4(pivot + shift - glm::mat3(transform) * pivot, 1);
        for (auto i : tree.branch(a.node))
            pose.matrices[i] = transform * pose.matrices[i];
    }
}
} // namespace ifscape::animation

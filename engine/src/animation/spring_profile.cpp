#include "spring.hpp"
#include "spring_fabric.hpp"
#include "spring_read.hpp"
#include "rigid_rig.hpp"
#include "physics/skin_shape.hpp"
#include <ifscape/animation3d.hpp>
#include <algorithm>
#include <cmath>
#include <limits>
#include <numbers>
#include <set>
#include <stdexcept>

namespace ifscape {
namespace animation {
namespace {
using namespace spring_read;
void readMounts(SpringProfile& profile, const Rig& rig, const Json& source,
                const std::vector<std::optional<size_t>>& drivers) {
    const auto node = [&](const Json& key) { return rig.resolve(key.get_ref<const std::string&>(), profile.model); };
    std::map<size_t, size_t> indices;
    constexpr float tau = 2 * std::numbers::pi_v<float>;
    if (const auto it = source.find("mounts"); it != source.end()) {
        if (!it->is_array() || it->size() > 256)
            throw std::invalid_argument("spring3D expected up to 256 mounts");
        for (const auto& item : *it) {
            fields(item, {"node", "anchor", "center", "frame", "radius", "travel", "angle", "frequency",
                          "rotationFrequency", "damping", "inertia", "angularInertia", "velocityHalfLife"});
            auto& m = profile.mounts.emplace_back();
            m.node = node(item.at("node"));
            if (!indices.emplace(m.node, indices.size()).second)
                throw std::invalid_argument("spring3D repeated mount");
            if (item.contains("anchor"))
                m.anchor = point(item.at("anchor"));
            if (item.contains("center"))
                m.center = point(item.at("center"));
            if (item.contains("frame")) {
                const auto r = glm::radians(point(item.at("frame")));
                m.frame = glm::angleAxis(r.y, Vec3(0, 1, 0)) * glm::angleAxis(r.x, Vec3(1, 0, 0)) *
                          glm::angleAxis(r.z, Vec3(0, 0, 1));
            }
            m.radius = number(item, "radius", .05f, .0001f, 100);
            m.travel = axes(item, "travel", Vec3(0), 0, 100);
            m.angle = glm::radians(axes(item, "angle", Vec3(0), 0, 90));
            if (m.travel == Vec3(0) && m.angle == Vec3(0))
                throw std::invalid_argument("spring3D mount needs positive travel or angle on at least one axis");
            const auto frequency = axes(item, "frequency", Vec3(5), .1f, 60);
            m.omega = tau * frequency;
            m.spinOmega = tau * axes(item, "rotationFrequency", frequency, .1f, 60);
            m.damping = number(item, "damping", .6f, 0, 4);
            m.inertia = number(item, "inertia", .5f, 0, 1);
            m.angularInertia = number(item, "angularInertia", m.inertia, 0, 1);
            m.velocityHalfLife = number(item, "velocityHalfLife", .018f, 0, .5f);
        }
    }
    if (const auto it = source.find("couplings"); it != source.end()) {
        if (!it->is_array() || it->size() > indices.size() * 4)
            throw std::invalid_argument("spring3D expected up to four couplings per mount on average");
        std::set<std::pair<size_t, size_t>> seen;
        for (const auto& pair : *it) {
            fields(pair, {"a", "b", "frequency", "damping"});
            const auto a = indices.find(node(pair.at("a"))), b = indices.find(node(pair.at("b")));
            if (a == indices.end() || b == indices.end() || a == b ||
                !seen.emplace(std::min(a->second, b->second), std::max(a->second, b->second)).second)
                throw std::invalid_argument("spring3D coupling needs two distinct, unrepeated mounts");
            profile.couplings.push_back({a->second, b->second, tau * number(pair, "frequency", 2, .1f, 60),
                                         number(pair, "damping", .5f, 0, 4)});
        }
    }
    if (indices.empty())
        return;
    std::vector<std::optional<size_t>> mounted(rig.nodes.size());
    std::vector<bool> onChain(rig.nodes.size());
    for (const auto i : rig.hierarchy.order) {
        const auto parent = rig.nodes[i].parent;
        if (parent >= 0)
            mounted[i] = mounted[parent];
        onChain[i] = drivers[i].has_value() || (parent >= 0 && onChain[parent]);
        if (const auto m = indices.find(i); m != indices.end()) {
            if (onChain[i] || mounted[i])
                throw std::invalid_argument("spring3D mounts must precede chains and cannot be nested");
            mounted[i] = m->second;
        }
        if (mounted[i])
            profile.mounted.push_back({i, *mounted[i]});
    }
}
void readReactions(SpringProfile& profile, const Rig& rig, const Json& items,
                   const std::map<std::string, size_t>& indices,
                   const std::vector<std::optional<size_t>>& drivers) {
    if (!items.is_array() || items.size() > 32)
        throw std::invalid_argument("spring3D expected up to 32 reactions");
    constexpr float tau = 2 * std::numbers::pi_v<float>;
    std::vector<std::optional<size_t>> owner(rig.nodes.size());
    for (const auto& item : items) {
        fields(item, {"node", "axis", "limit", "share", "impactShare", "lead", "frequency", "release", "colliders"});
        const auto node = rig.resolve(item.at("node").get_ref<const std::string&>(), profile.model);
        if (drivers[node] || owner[node])
            throw std::invalid_argument("spring3D invalid reaction joint");
        owner[node] = profile.reactions.size();
        auto& response = profile.reactions.emplace_back();
        response.node = node;
        response.parent = rig.nodes[node].parent;
        response.axis = point(item.at("axis"));
        if (glm::length(response.axis) < 1.e-6f)
            throw std::invalid_argument("spring3D reaction requires a nonzero parent-space axis");
        response.axis = glm::normalize(response.axis);
        response.limit = glm::radians(number(item, "limit", 8, .01f, 45));
        response.share = number(item, "share", .5f, 0, 1);
        response.impactShare = number(item, "impactShare", response.share, 0, 1);
        response.lead = number(item, "lead", .04f, 0, .15f);
        response.omega = tau * number(item, "frequency", 8, .1f, 60);
        response.release = tau * number(item, "release", 4, .1f, 60);
    }
    for (auto i : rig.hierarchy.order) {
        const int parent = rig.nodes[i].parent;
        if (parent >= 0 && owner[parent]) {
            if (owner[i])
                throw std::invalid_argument("spring3D nested reactions");
            owner[i] = owner[parent];
        }
        if (owner[i])
            profile.reacting.push_back({i, *owner[i]});
    }
    for (const auto& binding : profile.mounted)
        if (owner[binding.node])
            throw std::invalid_argument("spring3D reactions may not overlap mounts");
    std::set<size_t> assigned;
    for (size_t i = 0; i < items.size(); ++i) {
        auto& reaction = profile.reactions[i];
        const auto& list = items[i].at("colliders");
        if (!list.is_array() || list.empty() || list.size() > indices.size())
            throw std::invalid_argument("spring3D expected reaction colliders");
        for (const auto& key : list) {
            if (key.is_object())
                fields(key, {"name", "against"});
            const auto found = indices.find((key.is_object() ? key.at("name") : key).get<std::string>());
            if (found == indices.end() || !assigned.insert(found->second).second)
                throw std::invalid_argument("spring3D missing or repeated reaction collider");
            const auto index = found->second;
            const auto& c = profile.capsules[index];
            if (owner[c.first] != i || owner[c.last] != i || !c.inside || owner[*c.inside])
                throw std::invalid_argument("spring3D reaction needs a descendant capsule and independent inside node");
            if (key.is_object()) {
                const auto& points = key.at("against");
                if (!points.is_array() || points.empty() || points.size() > 128)
                    throw std::invalid_argument("spring3D expected one to 128 reaction probes per collider");
                reaction.pairs.push_back({index, profile.groups.size() + profile.probeSets.size()});
                auto& probes = profile.probeSets.emplace_back();
                for (const auto& probe : points) {
                    fields(probe, {"node", "offset", "radius", "resistance"});
                    const auto id = rig.resolve(probe.at("node").get_ref<const std::string&>(), profile.model);
                    if (owner[id])
                        throw std::invalid_argument("spring3D reaction probe cannot be on a reacting limb");
                    probes.push_back({id, point(probe.at("offset")), number(probe, "radius", 0, 0, 100),
                                     number(probe, "resistance", 1, 0, 1)});
                }
                continue;
            }
            const auto before = reaction.pairs.size();
            for (size_t j = 0; j < profile.groups.size(); ++j) {
                const auto& names = profile.groups[j].surfaces;
                if (std::find(names.begin(), names.end(), index) == names.end())
                    continue;
                for (const auto& link : profile.links)
                    if (link.group == j && owner[link.node])
                        throw std::invalid_argument("spring3D reaction cannot drive its contact surface");
                reaction.pairs.push_back({index, j});
            }
            if (before == reaction.pairs.size())
                throw std::invalid_argument("spring3D reaction collider needs a fabric contact");
        }
    }
}

// Keep one topology and one set of skin weights even when the probes
// touching this surface come from different, independently removable parts.
void readSampleParts(const Json& item, std::vector<SpringProfile::Support::Point>& samples) {
    const auto spans = item.find("sampleParts");
    if (spans == item.end())
        return;
    if (!spans->is_array())
        throw std::invalid_argument("rigidRig expected sampleParts array");
    size_t first = 0;
    for (const auto& span : *spans) {
        fields(span, {"count", "parts", "unlessParts", "anyParts"});
        const auto& count = span.at("count");
        if (!count.is_number_integer() || !count.get<uint64_t>() || count.get<uint64_t>() > samples.size() - first)
            throw std::invalid_argument("rigidRig invalid sampleParts count");
        const auto filter = partFilter(span);
        const auto end = first + count.get<size_t>();
        while (first < end)
            samples[first++].filter = filter;
    }
    if (first != samples.size())
        throw std::invalid_argument("rigidRig sampleParts must cover all samples");
}

void readSamples(SpringProfile& profile, const Rig& rig, const Json& entries,
                 const std::map<std::string, size_t>& indices, const std::vector<std::optional<size_t>>& nearest) {
    const auto node = [&](const Json& key) { return rig.resolve(key.get_ref<const std::string&>(), profile.model); };
    const auto limit = profile.rigid ? 10 * profile.rigid->count : 4 * profile.links.size();
    auto& samples = profile.samples;
    auto& influences = samples.influences;
    auto& skinContacts = samples.contacts;
    size_t meshVertices = 0, meshFaces = 0;
    if (!entries.is_array() || entries.size() > limit)
        throw std::invalid_argument("spring3D too many skinContacts for this profile");
    for (const auto& item : entries) {
        const float compliance = number(item, "compliance", .01f, 0, 1000);
        if (!profile.rigid && (item.contains("parts") || item.contains("unlessParts") || item.contains("anyParts")))
            throw std::invalid_argument("spring3D optional contacts require rigidRig");
        const auto filter = partFilter(item);
        bool driven = false;
        const auto vertex = [&](const Json& table, float sign) {
            const size_t maxInfluences = profile.rigid ? 12 : 4;
            if (!table.is_array() || table.empty() || table.size() > maxInfluences)
                throw std::invalid_argument("spring3D expected 1.." + std::to_string(maxInfluences) +
                                            " influences per surface sample");
            float sum = 0;
            for (const auto& entry : table) {
                fields(entry, {"node", "offset", "weight"});
                const auto id = node(entry.at("node"));
                const auto weight = number(entry, "weight", 1, 0, 1);
                sum += weight;
                influences.push_back({id, weight > 0 ? nearest[id] : std::nullopt, point(entry.at("offset")), weight * sign});
                driven |= weight > 0 && nearest[id].has_value();
            }
            if (std::abs(sum - 1) > 1.e-4f)
                throw std::invalid_argument("spring3D contact weights must sum to one");
            for (size_t i = influences.size() - table.size(); i < influences.size(); ++i)
                influences[i].weight /= sum;
        };
        if (item.contains("support")) {
            fields(item, {"support", "samples", "radius", "compliance", "parts", "unlessParts", "anyParts", "sampleParts"});
            const auto& data = item.at("support");
            fields(data, {"vertices", "triangles", "thickness", "friction", "inside", "insideOffset", "reverse",
                          "outerFit", "stiffness", "dissipation", "continuous"});
            const auto& vertices = data.at("vertices");
            const auto& faces = data.at("triangles");
            const auto& probes = item.at("samples");
            meshVertices += vertices.size() + probes.size();
            meshFaces += faces.size();
            if (!profile.rigid || !vertices.is_array() || !probes.is_array() || probes.empty() || !faces.is_array() ||
                meshVertices > 32768 || meshFaces > 65536)
                throw std::invalid_argument("rigidRig expected a weighted support mesh and samples");
            auto& patch = samples.supports.emplace_back();
            patch.filter = filter;
            patch.radius = number(item, "radius", 0, 0, 100);
            patch.thickness = number(data, "thickness", .02f, 1.e-5f, 100);
            patch.friction = number(data, "friction", 0, 0, 2);
            if (data.contains("stiffness") != data.contains("dissipation") ||
                (data.contains("stiffness") && !profile.rigid->pressureHz))
                throw std::invalid_argument("skin support requires pressureHz for a stiffness and dissipation pair");
            patch.stiffness = number(data, "stiffness", 0, 1.e-5f, 1.e10f);
            patch.dissipation = number(data, "dissipation", 0, 1.e-6f, 1.e3f);
            patch.compliance = compliance;
            if (data.contains("inside"))
                patch.inside = node(data.at("inside"));
            if (data.contains("insideOffset")) {
                if (!patch.inside)
                    throw std::invalid_argument("skin support insideOffset requires inside");
                patch.insideOffset = point(data.at("insideOffset"));
            }
            patch.continuous = data.value("continuous", false);
            if (patch.continuous && (patch.inside || !profile.rigid->pressureHz || patch.radius < 1.e-5f))
                throw std::invalid_argument("continuous support needs oriented faces, pressure and nonzero radius");
            patch.reverse = data.value("reverse", false);
            if (patch.reverse && !patch.inside)
                throw std::invalid_argument("reversing a skin support requires inside");
            std::vector<bool> inner(nearest.size());
            std::vector<Vec3> rest;
            for (const auto& v : vertices) {
                const auto start = influences.size();
                driven = false;
                vertex(v, 1);
                if (driven && !patch.inside)
                    throw std::invalid_argument("moving skin support requires an inside direction");
                patch.vertices.push_back({start, v.size(), {}});
                Vec3 p(0);
                for (auto j = start; j < influences.size(); ++j) {
                    const auto& w = influences[j];
                    if (w.link)
                        inner[*w.link] = true;
                    p += Vec3(rig.bindPose.matrices[w.node] * Vec4(w.offset, 1)) * w.weight;
                }
                rest.push_back(p);
            }
            std::vector<articulation::SkinShape::Face> indices3;
            for (const auto& f : faces) {
                if (!f.is_array() || f.size() != 3)
                    throw std::invalid_argument("expected a triangle in a skin support");
                auto& ids = indices3.emplace_back();
                for (size_t k = 0; k < 3; ++k) {
                    if (!f[k].is_number_integer() || f[k].get<uint64_t>() >= vertices.size())
                        throw std::invalid_argument("skin support index out of range");
                    ids[k] = f[k].get<unsigned>();
                }
            }
            patch.shape = std::make_shared<articulation::SkinShape>(rest, indices3);
            for (const auto& v : probes) {
                const auto start = influences.size();
                driven = false;
                vertex(v, 1);
                if (!driven && !profile.rigid->pressureHz)
                    throw std::invalid_argument("skin support sample needs a fitted cloth carrier or pressure");
                for (auto j = start; j < influences.size(); ++j)
                    if (const auto carrier = influences[j].link; carrier && inner[*carrier])
                        throw std::invalid_argument("skin contact must separate disjoint carriers");
                patch.fitSamples |= driven;
                patch.samples.push_back({start, v.size(), {}});
            }
            readSampleParts(item, patch.samples);
            if (data.contains("outerFit")) {
                const auto& outer = data.at("outerFit");
                fields(outer, {"samples", "thickness", "radius", "continuous", "sampleParts"});
                const auto& list = outer.at("samples");
                meshVertices += list.size();
                if (!patch.inside || !list.is_array() || list.empty() || meshVertices > 32768 ||
                    std::find(inner.begin(), inner.end(), true) == inner.end())
                    throw std::invalid_argument("outerFit requires a moving sheet with an inside direction");
                patch.outerThickness = number(outer, "thickness", patch.thickness, 1.e-5f, 100);
                patch.outerRadius = number(outer, "radius", patch.radius, 0, 100);
                patch.sweepOuter = outer.value("continuous", false);
                if (patch.sweepOuter && (!profile.rigid->pressureHz || patch.outerRadius < 1.e-5f))
                    throw std::invalid_argument("continuous outerFit needs pressure and a nonzero radius");
                for (const auto& v : list) {
                    const auto start = influences.size();
                    driven = false;
                    vertex(v, 1);
                    if (driven)
                        throw std::invalid_argument("outerFit needs animated exterior points");
                    patch.outerFit.push_back({start, v.size(), {}});
                }
                readSampleParts(outer, patch.outerFit);
            }
        } else if (item.contains("samples")) {
            fields(item, {"samples", "collide", "radius", "compliance", "patch", "parts", "unlessParts", "anyParts"});
            if (profile.rigid && item.contains("patch"))
                throw std::invalid_argument("rigidRig always batches skin contacts");
            const auto patch = item.value("patch", false) ? skinContacts.size() + 1 : 0;
            const auto radius = number(item, "radius", 0, 0, 100);
            const auto& points = item.at("samples");
            const auto& names = item.at("collide");
            if (!points.is_array() || points.empty() || !names.is_array() || names.empty())
                throw std::invalid_argument("spring3D expected contact samples and colliders");
            uint64_t mask = 0;
            for (const auto& key : names) {
                const auto id = indices.find(key.get<std::string>());
                if (id == indices.end() || (mask & (uint64_t(1) << id->second)))
                    throw std::invalid_argument("spring3D missing or repeated skin collider " + key.dump());
                mask |= uint64_t(1) << id->second;
            }
            samples.mask |= mask;
            for (const auto& sample : points) {
                if (skinContacts.size() >= limit)
                    throw std::invalid_argument("spring3D too many surface samples");
                const auto first = influences.size();
                driven = false;
                vertex(sample, 1);
                if (!driven)
                    throw std::invalid_argument("spring3D sample requires a simulated chain");
                skinContacts.push_back({first, sample.size(), 0, compliance, mask, radius, false, patch, 0, filter});
            }
        } else {
            fields(item, {"a", "b", "fraction", "maxStretch", "compliance", "anchorA", "parts", "unlessParts", "anyParts"});
            if (item.contains("maxStretch") && (!profile.rigid || item.contains("fraction")))
                throw std::invalid_argument("maxStretch needs a rigidRig edge without fraction");
            const auto first = influences.size();
            vertex(item.at("a"), -1);
            const bool anchor = item.value("anchorA", false);
            if (anchor)
                driven = false;
            vertex(item.at("b"), 1);
            if (!driven)
                throw std::invalid_argument("spring3D skin contact requires a simulated chain");
            skinContacts.push_back({first, influences.size() - first, number(item, "fraction", .5f, 0, 1),
                                    compliance, 0, 0, anchor, 0,
                                    item.contains("maxStretch") ? number(item, "maxStretch", 1, 1, 10) : 0.f, filter});
        }
    }
    if (samples.contacts.size() > limit)
        throw std::invalid_argument("spring3D too many surface samples");
    // Apply external pressure before restoring the spacing between
    // layers. A final capsule projection must not drive an outer fold
    // back through its lining. Keep each pressure patch contiguous.
    const auto seam = std::stable_partition(skinContacts.begin(), skinContacts.end(),
                                           [](const auto& c) { return c.mask != 0; });
    if (profile.rigid)
        std::stable_partition(seam, skinContacts.end(), [](const auto& c) { return c.maxStretch == 0; });
}
} // namespace

SpringProfile::SpringProfile(const Rig& rig, const std::string& path, const Json& source) : model(path) {
    const auto node = [&](const Json& key) { return rig.resolve(key.get_ref<const std::string&>(), path); };

    std::map<std::string, size_t> indices;
    if (const auto it = source.find("colliders"); it != source.end()) {
        if (!it->is_object() || it->size() > 64)
            throw std::invalid_argument("spring3D expected up to 64 named colliders");
        for (const auto& [name, item] : it->items()) {
            fields(item, {"nodeA", "nodeB", "a", "b", "radius", "contactHalfLife", "inside", "insideOffset", "friction",
                          "wrap", "support", "continuous", "fitMargin"});
            indices.emplace(name, capsules.size());
            auto& c = capsules.emplace_back();
            c.first = node(item.at("nodeA"));
            c.last = item.contains("nodeB") ? node(item.at("nodeB")) : c.first;
            c.a = item.contains("a") ? point(item.at("a")) : Vec3(0);
            c.b = item.contains("b") ? point(item.at("b")) : (item.contains("nodeB") ? Vec3(0) : c.a);
            c.radius = number(item, "radius", 0, 0, 100);
            c.contactHalfLife = number(item, "contactHalfLife", 0, 0, .5f);
            c.friction = number(item, "friction", 0, 0, 2);
            if (item.contains("inside"))
                c.inside = node(item.at("inside"));
            c.wrap = number(item, "wrap", 0, 0, 10);
            c.support = number(item, "support", 0, 0, 1);
            c.continuous = item.value("continuous", false);
            if (item.contains("fitMargin")) {
                if (source.at("schema") != "ifscape.rigidRig/1")
                    throw std::invalid_argument("fitMargin needs a rigidRig contact");
                c.fitMargin = number(item, "fitMargin", 0, 0, 1);
            }
            if (c.wrap > 0 && !c.inside)
                throw std::invalid_argument("spring3D wrap requires an inside joint");
            if (item.contains("insideOffset")) {
                if (!c.inside)
                    throw std::invalid_argument("spring3D insideOffset requires an inside joint");
                c.insideOffset = point(item.at("insideOffset"));
            }
            if (name.empty() || c.radius <= 0)
                throw std::invalid_argument("spring3D expected a collider name and positive radius");
        }
    }

    if (source.at("schema") == "ifscape.rigidRig/1") {
        teleport = number(source, "teleport", 1.8f, .001f, 1.e6f);
        auto skeleton = std::make_shared<RigidRig>(rig, path, source);
        rigid = skeleton;
        if (source.contains("skinContacts")) {
            for (const auto& c : capsules) {
                if (c.support > 0 || c.contactHalfLife > 0 ||
                    ((c.continuous || c.friction > 0) && (!c.inside || rigid->pressureHz <= 0)))
                    throw std::invalid_argument("rigidRig sweep and friction need a guided pressure contact");
            }
            readSamples(*this, rig, source.at("skinContacts"), indices, rigid->carrier);
            if (samples.contacts.empty() && samples.supports.empty())
                throw std::invalid_argument("rigidRig expected weighted contact samples");
        } else if (source.contains("colliders") || source.contains("surfaceFit")) {
            throw std::invalid_argument("rigidRig surfaceFit or colliders require skinContacts");
        }
        if (source.contains("drives"))
            skeleton->readDrives(rig, *this, source.at("drives"));
        skeleton->bindContacts(*this);
        return;
    }
    fields(source, {"schema", "substeps", "iterations", "teleport", "colliders", "groups", "separations",
                    "mounts", "couplings", "reactions", "skinContacts", "softBody"});
    if (source.at("schema") != "ifscape.spring/1")
        throw std::invalid_argument("spring3D expected schema ifscape.spring/1");
    substeps = count(source, "substeps", 2);
    iterations = count(source, "iterations", 3);
    teleport = number(source, "teleport", 1.8f, .001f, 1.e6f);

    constexpr size_t maxLinks = 2048;
    std::vector<Link> pending;
    std::vector<std::optional<size_t>> drivers(rig.nodes.size());
    const auto empty = Json::array();
    const auto& list = source.contains("groups") ? source.at("groups") : empty;
    if (!list.is_array() || list.size() > 64)
        throw std::invalid_argument("spring3D expected up to 64 groups");
    for (const auto& item : list) {
        fields(item, {"name", "frequency", "damping", "inertia", "velocityHalfLife", "drag", "gravity", "windScale", "radius",
                      "limit", "softLimit", "collide", "stitch", "closed", "chains", "taper", "rootRadius", "bend", "flutter",
                      "mass", "fabric", "viscosity", "edgeContact", "prediction"});
        const auto name = item.value("name", std::string("spring3D"));
        const auto index = groups.size();
        auto& group = groups.emplace_back();
        group.omega = 2.f * std::numbers::pi_v<float> * number(item, "frequency", 3, .1f, 60);
        group.damping = number(item, "damping", .72f, 0, 4);
        group.inertia = number(item, "inertia", .5f, 0, 1);
        group.velocityHalfLife = number(item, "velocityHalfLife", 0, 0, .5f);
        group.drag = number(item, "drag", 1.5f, 0, 50);
        group.gravity = number(item, "gravity", .15f, -4, 4);
        group.wind = number(item, "windScale", 1, 0, 10);
        group.flutter = number(item, "flutter", 0, 0, 3);
        group.mass = number(item, "mass", .001f, 1.e-6f, 100);
        group.viscosity = number(item, "viscosity", 0, 0, 500);
        group.edgeContact = item.value("edgeContact", false);
        group.prediction = number(item, "prediction", 0, 0, .05f);
        prediction = std::max(prediction, group.prediction);
        const auto radius = number(item, "radius", 0, 0, 100);
        const auto rootRadius = number(item, "rootRadius", radius, 0, 100);
        const auto angle = glm::radians(number(item, "limit", 30, 0, 175));
        group.limitCos = std::cos(angle);
        group.limitSin = std::sin(angle);
        if (item.contains("softLimit")) {
            const auto& stop = item.at("softLimit");
            fields(stop, {"angle", "frequency", "damping"});
            group.stopAngle = glm::radians(number(stop, "angle", 0, 0, 175));
            if (!stop.contains("angle") || group.stopAngle >= angle)
                throw std::invalid_argument("spring3D softLimit needs an angle below limit");
            group.stopCos = std::cos(group.stopAngle);
            group.stopOmega = 2.f * std::numbers::pi_v<float> * number(stop, "frequency", 12, .1f, 60);
            group.stopDamping = number(stop, "damping", .7f, 0, 4);
        }
        std::set<size_t> used;
        const auto attach = [&](const Json& paths, std::vector<size_t>& colliders) {
            const auto it = paths.find("collide");
            if (it == paths.end())
                return;
            if (!it->is_array() || it->size() > capsules.size())
                throw std::invalid_argument(name + ": expected an array of collider names");
            for (const auto& key : *it) {
                const auto found = indices.find(key.get<std::string>());
                if (found == indices.end() || !used.insert(found->second).second)
                    throw std::invalid_argument(name + ": missing or repeated spring3D collider " + key.dump());
                colliders.push_back(found->second);
                if (capsules[found->second].continuous) {
                    group.sweepMask |= uint64_t(1) << found->second;
                    sweepMask |= group.sweepMask;
                }
            }
        };
        attach(item, group.colliders);
        for (auto id : group.colliders)
            if (capsules[id].support > 0)
                group.supports.push_back(id);

        const bool fabric = item.contains("fabric");
        group.fabric = fabric;
        if (fabric) {
            if (item.contains("stitch"))
                throw std::invalid_argument(name + ": choose fabric or stitch for a sewn panel");
            const auto& cloth = item.at("fabric");
            fields(cloth, {"stretch", "shear", "pressure", "collide", "radius", "lead", "material"});
            if (cloth.contains("material") && !source.contains("softBody"))
                throw std::invalid_argument("spring3D fabric.material requires softBody");
            attach(cloth, group.surfaces);
            group.lead = number(cloth, "lead", 0, 0, .1f);
            if (cloth.contains("radius"))
                group.surfaceRadius = number(cloth, "radius", 0, 0, 100);
            if (!group.surfaces.empty()) {
                const float margin = group.surfaceRadius.value_or(std::min(rootRadius, radius));
                group.footprint = std::numeric_limits<float>::max();
                for (auto id : group.surfaces) {
                    const auto& c = capsules[id];
                    const float r = margin + c.radius;
                    group.footprint = std::min(group.footprint, c.wrap > 0 ? 4 * r * (r + c.wrap) : 0);
                    group.surfaceMask |= uint64_t(1) << id;
                }
                surfaceMask |= group.surfaceMask;
                lead = std::max(lead, group.lead);
            }
            group.pressure = number(cloth, "pressure", 0, 0, 100);
        }
        const auto stitch = fabric ? 1.f : number(item, "stitch", 0, 0, 1);
        if (group.prediction > 0 && !group.sweepMask)
            throw std::invalid_argument(name + ": prediction needs a continuous collider");
        const auto taper = number(item, "taper", 0, 0, 3);
        const bool closed = item.value("closed", false);
        const auto& chains = item.at("chains");
        if (!chains.is_array() || chains.empty() || (stitch && chains.size() < 2) ||
            (closed && (!stitch || chains.size() < 3)))
            throw std::invalid_argument(name + ": expected chains, two or more for stitching, three to close a ring");
        size_t previous = 0;
        const size_t first = pending.size();
        auto sew = [&](size_t a, size_t b, size_t n) {
            for (size_t i = 0; i < n; ++i) {
                const float stretch = fabric ? group.mass * rowValue(item.at("fabric"), "stretch", i, n, .01f, 1000) : 0;
                pending[a + i].right = b + i;
                pending[b + i].left = a + i;
                stitches.push_back({a + i, b + i, stitch, stretch});
                if (!group.surfaces.empty())
                    panels.push_back({a + i, b + i, i == 0});
                if (fabric) {
                    const float shear = group.mass * rowValue(item.at("fabric"), "shear", i, n, .25f, 1000);
                    // The top row also needs both bias directions. Leaving
                    // it unbraced allows the entire panel to shear at the pin.
                    const auto above = i == 0 ? 0 : i - 1;
                    stitches.push_back({a + above, b + i, 1, shear, i == 0});
                    stitches.push_back({b + above, a + i, 1, shear, i == 0});
                }
            }
        };
        for (const auto& chain : chains) {
            if (chain.is_object())
                fields(chain, {"nodes", "tip"});
            const auto& nodes = chain.is_object() ? chain.at("nodes") : chain;
            const bool tip = chain.contains("tip");
            if (!nodes.is_array() || nodes.size() < (tip ? 1u : 2u))
                throw std::invalid_argument(name + ": each chain needs a driver and a terminal node or local tip");
            const size_t start = pending.size(), n = nodes.size() - (tip ? 0 : 1);
            if (n + start > maxLinks)
                throw std::invalid_argument("spring3D exceeds 2048 driven nodes");
            for (size_t i = 0; i < n; ++i) {
                Link link;
                link.node = node(nodes[i]);
                link.group = index;
                link.response = std::pow(float(i + 1) / float(n), taper);
                link.bend = rowValue(item, "bend", i, n, 0, 1);
                link.radius = n == 1 ? radius : glm::mix(rootRadius, radius, float(i) / float(n - 1));
                if (drivers[link.node])
                    throw std::invalid_argument(name + ": repeated spring3D driver " + nodes[i].dump());
                drivers[link.node] = pending.size();
                if (i + 1 < nodes.size()) {
                    link.child = node(nodes[i + 1]);
                } else {
                    link.tip = point(chain.at("tip"));
                    if (glm::dot(link.tip, link.tip) < 1.e-12f)
                        throw std::invalid_argument(name + ": zero length tip");
                }
                pending.push_back(link);
            }
            if (stitch && start != first) {
                if (start - previous != n)
                    throw std::invalid_argument(name + ": stitched chains need equal driven lengths");
                sew(previous, start, n);
                if (&chain == &chains.back() && closed)
                    sew(start, first, n);
            }
            previous = start;
        }
    }

    readMounts(*this, rig, source, drivers);
    if (pending.empty() && mounts.empty())
        throw std::invalid_argument("spring3D expected at least one chain or mount");

    // Solve parent before child, even when a stitched row or an accessory
    // attached to another chain was declared before its parent group.
    std::vector<size_t> sorted(pending.size());
    std::vector<std::optional<size_t>> nearest(rig.nodes.size());
    for (const auto i : rig.hierarchy.order) {
        if (const int parent = rig.nodes[i].parent; parent >= 0)
            nearest[i] = nearest[parent];
        if (const auto d = drivers[i]) {
            auto& link = pending[*d];
            link.parent = nearest[i];
            nearest[i] = sorted[*d] = links.size();
            links.push_back(link);
        }
        if (nearest[i])
            bindings.push_back({i, *nearest[i]});
    }
    if (links.size() != pending.size())
        throw std::invalid_argument(path + ": spring3D missing joint hierarchy");
    // An exported chain can span unweighted helpers, but it cannot skip
    // another driver. Check the nearest driven ancestor in the same pass
    // order used by the solver, independent of profile declaration order.
    for (size_t i = 0; i < links.size(); ++i) {
        auto& link = links[i];
        link.root = i;
        if (link.parent && links[*link.parent].group == link.group && links[*link.parent].child == link.node)
            link.root = links[*link.parent].root;
        if (!groups[link.group].supports.empty())
            supported.push_back(i);
        if (auto& left = links[i].left)
            left = sorted[*left];
        if (auto& right = links[i].right)
            right = sorted[*right];
        if (const auto child = links[i].child) {
            const int parent = rig.nodes[*child].parent;
            if (parent < 0 || nearest[parent] != i)
                throw std::invalid_argument("spring3D expected the nearest driven ancestor of #" +
                                            std::to_string(*child));
        }
    }
    for (auto& s : stitches) {
        s.a = sorted[s.a];
        s.b = sorted[s.b];
    }
    for (auto& panel : panels) {
        panel.a = sorted[panel.a];
        panel.b = sorted[panel.b];
    }
    if (const auto it = source.find("reactions"); it != source.end())
        readReactions(*this, rig, *it, indices, nearest);

    // A sparse set of opposed layer pairs avoids an all-pairs proximity
    // test. Resolve driver identities after sorting, including numeric aliases.
    if (const auto it = source.find("separations"); it != source.end()) {
        if (!it->is_array() || it->size() > links.size() * 4)
            throw std::invalid_argument("spring3D expected up to four separations per driven node on average");
        std::set<std::pair<size_t, size_t>> seen;
        for (const auto& pair : *it) {
            fields(pair, {"a", "b", "fraction", "slide", "compliance"});
            const auto a = drivers.at(node(pair.at("a")));
            const auto b = drivers.at(node(pair.at("b")));
            if (!a || !b || a == b || !seen.emplace(std::min(*a, *b), std::max(*a, *b)).second)
                throw std::invalid_argument("spring3D separations require distinct, unrepeated driver pairs");
            const auto& inner = links[sorted[*a]];
            const auto slide = pair.value("slide", false);
            if (slide) {
                if (!inner.left && !inner.right)
                    throw std::invalid_argument("spring3D slide requires a sewn surface at a");
                layerNormals.push_back(sorted[*a]);
            }
            const float ma = groups[inner.group].mass, mb = groups[links[sorted[*b]].group].mass;
            const float softness = number(pair, "compliance", 0, 0, 1000) * ma * mb / (ma + mb);
            separations.push_back({sorted[*a], sorted[*b], number(pair, "fraction", .5f, 0, 1),
                                   mb / (ma + mb), softness, slide});
        }
        std::sort(layerNormals.begin(), layerNormals.end());
        layerNormals.erase(std::unique(layerNormals.begin(), layerNormals.end()), layerNormals.end());
    }
    if (source.contains("skinContacts"))
        readSamples(*this, rig, source.at("skinContacts"), indices, nearest);
    if (source.contains("softBody")) {
#ifdef _WIN32
        soft = springs::compileFabric(*this, rig, source, indices, nearest);
#else
        throw std::invalid_argument("spring3D softBody requires Windows");
#endif
    }
}
} // namespace animation

Spring3D::Spring3D(const Context& c, const std::string& model, const Json& profile)
    : profile_(std::make_shared<animation::SpringProfile>(AnimationPlayer3D::source(c, model), model, profile)) {}

size_t Spring3D::size() const {
    if (profile_->rigid)
        return profile_->rigid->count;
    return profile_->links.size() + profile_->mounts.size() + profile_->reactions.size();
}

SpringReport3D Spring3D::step(Context& c, const std::string& id, const SpringTick3D& tick) const {
    auto& mesh = c.world.get(id).mesh;
    if (!mesh || mesh->model != profile_->model || mesh->cloth || !mesh->instances.empty())
        throw std::invalid_argument(id + ": spring3D needs a matching glTF actor without cloth or instances");
    const auto& rig = AnimationPlayer3D::source(c, mesh->model);
    return animation::advanceSprings(rig, *mesh, c.world.matrix(id), profile_, tick);
}

SpringReport3D Spring3D::inspect(const Mesh& mesh) { return mesh.springs ? mesh.springs->report : SpringReport3D{}; }

void Spring3D::reset(Mesh& mesh) {
    mesh.springs.reset();
    mesh.springSlots.reset();
}
} // namespace ifscape

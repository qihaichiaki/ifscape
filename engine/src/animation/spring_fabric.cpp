#include "spring_fabric.hpp"
#include "spring_read.hpp"
#include "physics/fabric/jolt.hpp"
#include <numbers>
#include <set>

namespace ifscape::animation {
struct SoftPose {
    fabric::Snapshot snapshot;
    std::vector<Vec3> pressure;
};
struct SoftFabric {
    struct Point { size_t link; bool pin; };
    size_t frame{};
    int passes{};
    float layerStrength{}, normalWeight{}, lengthStrength{};
    float strain{}, biasStrain{}, recovery{};
    struct Span { size_t a, b; bool anchored; float strain; };
    std::vector<Span> spans;
    std::vector<Point> points;
    std::vector<size_t> colliders;
    std::vector<SpringProfile::Separation> layers;
    SpringProfile::Samples samples;
    std::unique_ptr<fabric::Solver> solver;
};

namespace springs {
namespace {
using namespace spring_read;

fabric::Sheet material(const SpringProfile::Group& group, const Json& data, size_t rows) {
    const auto& cloth = data.at("fabric");
    const auto extra = cloth.value("material", Json::object());
    fields(extra, {"flip", "twist", "maxDistance", "backstop", "backRadius", "tether", "dihedral", "contactSpread"});
    fabric::Sheet sheet;
    sheet.columns = int(data.at("chains").size());
    sheet.closed = data.value("closed", false);
    sheet.flip = extra.value("flip", false);
    sheet.twist = number(extra, "twist", -1, 0, 10000);
    if (sheet.twist >= 0 && rows < 2)
        throw std::invalid_argument("spring3D twist requires at least two connected rods per column");
    sheet.reach = number(extra, "maxDistance", 1.5f, .01f, 5);
    sheet.backstop = number(extra, "backstop", .3f, 0, 5);
    sheet.backRadius = number(extra, "backRadius", .15f, 0, 10);
    sheet.tether = number(extra, "tether", 1.03f, 1, 3);
    sheet.mass = group.mass;
    sheet.gravity = group.gravity;
    sheet.inertia = group.inertia;
    sheet.halfLife = group.velocityHalfLife;
    sheet.frequency = group.omega / (2 * std::numbers::pi_v<float>);
    sheet.viscosity = group.viscosity;
    sheet.drag = group.drag;
    sheet.pressure = group.pressure;
    sheet.wind = group.wind;
    const float taper = data.value("taper", 0.f);
    for (size_t i = 0; i < rows; ++i) {
        const float weight = std::pow(float(i + 1) / float(rows), taper);
        sheet.rows.push_back({rowValue(cloth, "stretch", i, rows, .01f, 1000),
                              rowValue(cloth, "shear", i, rows, .25f, 1000),
                              rowValue(extra, "dihedral", i, rows, 10.f, 10000), weight});
    }
    return sheet;
}

void checkFace(Vec3 x, Vec3 y, Vec3 z) {
    const auto area = glm::length(glm::cross(y - x, z - x));
    if (!(area > 1.e-10f && area < 1.e8f))
        throw std::invalid_argument("spring3D softBody has a degenerate rest triangle");
}
} // namespace

std::shared_ptr<const SoftFabric> compileFabric(SpringProfile& profile, const Rig& rig, const Json& source,
        const std::map<std::string, size_t>& indices, const std::vector<std::optional<size_t>>& drivers) {
    const auto& config = source.at("softBody");
    fields(config, {"frame", "substeps", "iterations", "damping", "radius", "friction", "feedback", "margins",
                    "passes", "tieCompliance", "tieScale", "maxImpulse", "animation", "layerStrength",
                    "normalWeight", "lengthStrength", "strain", "biasStrain", "maxTravel", "recovery"});
    auto result = std::make_shared<SoftFabric>();
    const auto node = [&](const Json& key) { return rig.resolve(key.get_ref<const std::string&>(), profile.model); };
    result->frame = node(config.at("frame"));
    if (drivers[result->frame])
        throw std::invalid_argument("spring3D softBody frame cannot be simulated");
    result->passes = count(config, "passes", 3);
    result->normalWeight = number(config, "normalWeight", 1, 0, 1);
    result->layerStrength = number(config, "layerStrength", 1, 0, 1);
    result->lengthStrength = number(config, "lengthStrength", .8f, 0, 1);
    result->strain = number(config, "strain", 1, 0, 1);
    result->biasStrain = number(config, "biasStrain", 1, 0, 1);
    result->recovery = number(config, "recovery", 0, 0, .5f);
    fabric::Settings settings;
    settings.substeps = count(config, "substeps", 2);
    settings.iterations = count(config, "iterations", 4);
    settings.damping = number(config, "damping", 16, 0, 100);
    settings.radius = number(config, "radius", .005f, 0, 1);
    settings.friction = number(config, "friction", .15f, 0, 2);
    settings.feedback = number(config, "feedback", .5f, 0, 1);
    settings.maxImpulse = number(config, "maxImpulse", 4, .001f, 100);
    settings.animation = number(config, "animation", 1, 0, 1);
    settings.maxTravel = number(config, "maxTravel", 0, 0, 10);
    const float tie = number(config, "tieCompliance", -1, 0, 1000);
    const float slack = number(config, "tieScale", 1, .5f, 2);
    Mesh mesh;
    mesh.model = profile.model;
    const auto bind = rig.evaluate(mesh);
    const auto inverse = glm::inverse(bind.matrices.at(result->frame));
    const auto point = [&](size_t i, Vec3 offset) {
        return Vec3(inverse * bind.matrices.at(i) * Vec4(offset, 1));
    };

    std::vector<unsigned> vertex(profile.links.size());
    std::vector<Vec3> targets(profile.links.size());
    std::set<size_t> used;
    for (size_t k = 0; k < profile.groups.size(); ++k) {
        auto& group = profile.groups[k];
        if (!group.fabric)
            continue;
        group.soft = true;
        const auto& data = source.at("groups").at(k);
        for (const auto* key : {"damping", "limit", "softLimit", "bend", "flutter", "prediction", "edgeContact"})
            if (data.contains(key))
                throw std::invalid_argument(std::string("spring3D softBody does not use strand option ") + key);
        const auto& chains = data.at("chains");
        if (!chains.front().is_array())
            throw std::invalid_argument("spring3D softBody requires explicit chain ends");
        const size_t rows = chains.front().size() - 1, cols = chains.size();
        auto& sheet = settings.sheets.emplace_back(material(group, data, rows));
        // Jolt's contact filter runs per body, not per material. Never
        // silently let a capsule intended for one sheet affect another.
        if (settings.sheets.size() == 1) {
            result->colliders = group.colliders;
            used.insert(group.colliders.begin(), group.colliders.end());
        } else if (group.colliders.size() != used.size() ||
                   !std::all_of(group.colliders.begin(), group.colliders.end(),
                                [&](size_t id) { return used.contains(id); })) {
            throw std::invalid_argument("spring3D all sheets in a softBody must share the same group.collide");
        }
        for (size_t y = 0; y <= rows; ++y) {
            for (size_t x = 0; x < cols; ++x) {
                const auto& chain = chains[x];
                if (!chain.is_array() || chain.size() != rows + 1)
                    throw std::invalid_argument("spring3D softBody requires rectangular sheets");
                const auto id = node(chain[y]);
                const auto i = *drivers.at(node(chain[y ? y - 1 : 0]));
                const auto& link = profile.links[i];
                if (link.group != k || (!y && link.parent))
                    throw std::invalid_argument("spring3D softBody requires independent animated pins");
                const auto position = point(id, Vec3(0));
                if (y) {
                    vertex[i] = unsigned(result->points.size());
                    targets[i] = position;
                }
                sheet.rest.push_back(position);
                result->points.push_back({i, !y});
            }
        }
        for (size_t y = 1; y <= rows; ++y)
            for (size_t x = 0; x < (sheet.closed ? cols : cols - 1); ++x) {
                const size_t a = (y - 1) * cols + x, b = (y - 1) * cols + (x + 1) % cols;
                const auto& v = sheet.rest;
                checkFace(v[a], v[a + cols], (x + y) & 1 ? v[b] : v[b + cols]);
                checkFace(v[b], v[b + cols], (x + y) & 1 ? v[a + cols] : v[a]);
            }
        const auto spread = number(data.at("fabric").value("material", Json::object()), "contactSpread", 0, 0, 100);
        if (spread > 0) {
            // Store only the two neighbours. Even a wide contact on a
            // densely sampled column needs linear space in the profile.
            auto& warp = result->samples.warp;
            warp.resize(profile.links.size());
            const auto begin = result->points.size() - sheet.rest.size();
            for (size_t i = cols; i < sheet.rest.size(); ++i) {
                auto& entry = warp[result->points[begin + i].link];
                if (i >= 2 * cols)
                    entry.prev = result->points[begin + i - cols].link;
                if (i + cols < sheet.rest.size())
                    entry.next = result->points[begin + i + cols].link;
                entry.length = glm::distance(sheet.rest[i - cols], sheet.rest[i]);
                entry.spread = spread;
            }
        }
        group.sweepMask = 0;
        group.viscosity = group.pressure = 0;
        group.edgeContact = false;
    }
    if (settings.sheets.empty())
        throw std::invalid_argument("spring3D softBody requires at least one fabric group");
    std::vector<float> margin(profile.capsules.size());
    if (config.contains("margins")) {
        const auto& map = config.at("margins");
        if (!map.is_object())
            throw std::invalid_argument("spring3D expected a map of collider margins");
        for (const auto& [key, _] : map.items()) {
            if (!indices.contains(key) || !used.contains(indices.at(key)))
                throw std::invalid_argument("spring3D unknown softBody collider " + key);
            margin[indices.at(key)] = number(map, key.c_str(), 0, 0, 1);
        }
    }
    for (size_t id : result->colliders) {
        const auto& c = profile.capsules[id];
        if (c.radius < 1.e-5f)
            throw std::invalid_argument("spring3D softBody requires a collider radius of at least 0.00001 metres");
        const float length = glm::distance(point(c.first, c.a), point(c.last, c.b));
        settings.capsules.push_back({length, c.radius, c.friction, margin[id]});
    }

    const auto soft = [&](size_t i) { return profile.groups[profile.links[i].group].soft; };
    std::vector<SpringProfile::Separation> others;
    for (auto pair : profile.separations) {
        if (soft(pair.a) && soft(pair.b)) {
            result->layers.push_back(pair);
            const auto len = slack * glm::distance(targets[pair.a], targets[pair.b]);
            if (!pair.slide && tie >= 0 && len > 1.e-6f)
                settings.seams.push_back({vertex[pair.a], vertex[pair.b], tie, len});
        } else {
            // The outer chain rides on the solved sheet. Do not stretch
            // the sheet to re-apply a secondary chain's rest separation.
            if (soft(pair.a)) pair.share = 0;
            if (soft(pair.b)) pair.share = 1;
            others.push_back(pair);
        }
    }
    profile.separations = std::move(others);
    // A sheet and a strand evaluate their surface points at different
    // instants. Keep each constraint in the solver that owns its DOFs.
    auto original = std::move(profile.samples);
    profile.samples = {};
    for (auto c : original.contacts) {
        const auto influences = std::span<const SpringProfile::Influence>(original.influences).subspan(c.first, c.count);
        bool sheet = false, chain = false;
        for (const auto& w : influences) {
            if (!w.link)
                continue;
            // The sheet has already advanced by the time a strand steps.
            // Its interpolated skin can support a pendant or a trim. The
            // reciprocal direction would read a future strand position.
            if (c.anchorA && w.weight < 0 && soft(*w.link))
                continue;
            if (soft(*w.link)) sheet = true;
            else chain = true;
        }
        if (sheet && chain)
            throw std::invalid_argument("spring3D one skin contact cannot combine sheet and strand drivers");
        auto& dest = sheet ? result->samples : profile.samples;
        c.first = dest.influences.size();
        dest.influences.insert(dest.influences.end(), influences.begin(), influences.end());
        dest.contacts.push_back(c);
        dest.mask |= c.mask;
    }
    std::erase_if(profile.stitches, [&](const auto& s) {
        if (!soft(s.a))
            return false;
        const float yield = !s.anchored && profile.links[s.a].right == s.b ? result->strain : result->biasStrain;
        if (yield < 1)
            result->spans.push_back({s.a, s.b, s.anchored, yield});
        return true;
    });
    // A spring accessory can slide on the sheet even after the pairs
    // between two sheets have moved into the soft solver.
    std::erase_if(profile.layerNormals, [&](size_t i) {
        return std::none_of(profile.separations.begin(), profile.separations.end(),
                            [i](const auto& pair) { return pair.slide && pair.a == i; });
    });
    std::erase_if(profile.supported, soft);
    profile.sweepMask = 0;
    for (const auto& g : profile.groups)
        profile.sweepMask |= g.sweepMask;
    result->solver = fabric::Solver::create(std::move(settings));
    return result;
}

namespace {
void refine(const SpringProfile& spec, SpringPose& state, const SpringPose* prior, std::vector<Particle>& points,
            std::span<const fabric::Contact> contacts, std::span<const Vec3> skin,
            std::span<const Vec3> directors, const Scenery& scenery, float scale, float seconds) {
    const auto& soft = *spec.soft;
    std::vector<float> impulses(soft.samples.contacts.size());
    std::vector<float> spans;
    spans.reserve(soft.spans.size());
    for (const auto& edge : soft.spans) {
        const auto& a = points[edge.a];
        spans.push_back(glm::distance(edge.anchored ? a.source : a.target, points[edge.b].target));
    }
    // A narrow capsule can pass between soft vertices. Evaluate fingers
    // and similarly small details on the surface including triangle interiors.
    ContactGrid grid;
    std::vector<Push> pushes;
    std::vector<Capsule> capsules;
    const auto mask = spec.surfaceMask | soft.samples.mask;
    if (mask) {
        pushes.resize(points.size());
        capsules.resize(spec.capsules.size());
        prepareContacts(capsules, state, prior, scale, seconds, soft.passes);
        sampleContacts(capsules, state, prior, 1, 1);
        grid.build(capsules, mask);
        if (spec.lead > 0 && prior)
            anticipate(spec, points, capsules, scale, seconds);
    }
    for (int pass = 0; pass < soft.passes; ++pass) {
        if (!pushes.empty())
            surfaces(spec, points, capsules, grid, pushes, scale, state.report);
        size_t layerContacts = 0;
        for (const auto& pair : soft.layers) {
            auto& a = points[pair.a];
            auto& b = points[pair.b];
            const auto& link = spec.links[pair.a];
            const Vec3 gap = b.target - a.target;
            if (glm::dot(gap, gap) < 1.e-12f)
                continue;
            Vec3 n = glm::normalize(gap);
            if (pair.slide) {
                const auto span = points[link.right.value_or(pair.a)].target - points[link.left.value_or(pair.a)].target;
                const auto tangent = a.target - points[link.root].source;
                Vec3 normal = glm::cross(tangent, span);
                if (glm::dot(normal, gap) < 0)
                    normal = -normal;
                if (glm::dot(normal, normal) > 1.e-12f)
                    n = glm::normalize(glm::mix(n, glm::normalize(normal), soft.normalWeight));
            }
            const float d = glm::dot(pair.fraction * gap - (b.tip - a.tip), n);
            if (d <= 0)
                continue;
            const auto push = n * (soft.layerStrength * d / (1 + pair.compliance / (seconds * seconds)));
            a.tip -= pair.share * push;
            b.tip += (1 - pair.share) * push;
            ++layerContacts;
        }
        state.report.separations = layerContacts;
        // Nonlinear extension at the edge of a fold. Preserve the bias
        // allowance until a collision has exhausted the available slack.
        for (size_t j = 0; j < soft.spans.size(); ++j) {
            const auto& edge = soft.spans[j];
            auto& a = points[edge.a];
            auto& b = points[edge.b];
            const Vec3 delta = b.tip - (edge.anchored ? a.source : a.tip);
            const float len = glm::length(delta);
            const float slack = edge.strain * spans[j];
            const float limit = std::clamp(len, spans[j] - slack, spans[j] + slack);
            if (len != limit && len > 1.e-6f) {
                const Vec3 change = delta * ((1 - limit / len) / (edge.anchored ? 1 : 2));
                b.tip -= change;
                if (!edge.anchored)
                    a.tip += change;
            }
        }
        for (auto [i, pin] : soft.points) {
            if (pin)
                continue;
            auto& p = points[i];
            const auto parent = spec.links[i].parent;
            const Vec3 delta = p.tip - (parent ? points[*parent].tip : p.source);
            const float len = std::max(.3f * p.length, glm::length(delta));
            auto goal = delta * (p.length / len);
            if (!directors.empty() && glm::dot(directors[i], directors[i]) > .5f) {
                // A compressed edge no longer gives a reliable direction.
                // Retain the rod's integrated frame through a deep fold.
                goal = p.length * directors[i];
            }
            const Vec3 change = (delta - goal) * (soft.lengthStrength / (parent ? 2 : 1));
            p.tip -= change;
            if (parent)
                points[*parent].tip += change;
        }
        std::fill(impulses.begin(), impulses.end(), 0);
        state.report.skinContacts = skinContacts(spec, soft.samples, points, skin, impulses, seconds, grid, capsules, scale);
        for (const auto& c : contacts) {
            auto& p = points[c.index];
            const float depth = glm::dot(c.point - p.tip, c.normal);
            if (depth > 0)
                p.tip += depth * c.normal;
        }
        if (scenery) {
            state.report.obstacles = 0;
            for (auto [i, pin] : soft.points) {
                if (pin)
                    continue;
                auto& tip = points[i].tip;
                const Vec3 before = tip;
                tip = scenery(before, spec.links[i].radius * scale);
                state.report.obstacles += tip != before;
            }
        }
    }
}
} // namespace

void advanceFabric(const Pose& pose, SpringPose& state, const SpringPose* prior, const SpringTick3D& tick,
                   const glm::mat3& axes, float scale, std::vector<Particle>& points, const Scenery& scenery) {
    const auto& spec = *state.profile;
    const auto& soft = *spec.soft;
    const auto rotation = glm::normalize(glm::quat_cast(axes / scale));
    const auto& ref = pose.matrices[soft.frame];
    const auto basis = glm::mat3(ref);
    const auto reference = glm::normalize(glm::quat_cast(basis));
    const auto rigid = glm::mat3_cast(reference);
    for (int i = 0; i < 3; ++i)
        if (!(glm::distance(rigid[i], basis[i]) < .001f))
            throw std::invalid_argument("spring3D softBody requires a rigid joint frame");
    fabric::Frame frame;
    frame.origin = state.origin;
    frame.scale = scale;
    const auto q = rotation * reference;
    const Vec3 anchor = rotation * (scale * Vec3(ref[3]));
    frame.pivot = anchor;
    frame.rotation = q;
    auto local = [&](Vec3 p) { return glm::conjugate(q) * ((p - anchor) / scale); };
    frame.target.reserve(soft.points.size());
    for (auto [i, pin] : soft.points) {
        const auto& joint = state.joints[i];
        frame.target.push_back(local(pin ? joint.pivot : joint.target));
        if (!pin) {
            auto& p = points[i];
            p.target = joint.target;
            p.source = joint.pivot;
            const auto& old = prior ? prior->joints[i] : joint;
            p.previous = old.target + old.offset;
            p.previousSource = old.pivot;
            p.push = p.motion = Vec3(0);
            p.influence = p.friction = 0;
            p.length = glm::distance(p.target, p.source);
            p.axis = (p.target - p.source) / p.length;
        }
    }
    for (auto id : soft.colliders) {
        const auto& c = state.colliders[id];
        frame.capsules.push_back({local(c.a), local(c.b)});
    }
    std::vector<Vec3> skin;
    skin.reserve(soft.samples.influences.size());
    for (const auto& w : soft.samples.influences) {
        auto p = axes * Vec3(pose.matrices.at(w.node) * Vec4(w.offset, 1));
        if (!(glm::dot(p, p) < 1.e12f))
            throw std::invalid_argument("spring3D expected a finite skin position");
        skin.push_back(p);
    }
    auto history = std::make_shared<SoftPose>();
    const auto hold = soft.recovery > 0 ? std::exp2(-tick.seconds / soft.recovery) : 0;
    if (soft.recovery > 0)
        history->pressure.resize(soft.points.size(), Vec3(0));
    const auto prev = prior ? prior->soft->snapshot : fabric::Snapshot{};
    history->snapshot = soft.solver->step(prev, std::move(frame), tick.wind, tick.seconds,
        [&](std::span<Vec3> output, std::span<const Vec3> axesZ, std::span<const fabric::Contact> localContacts, int steps) {
            state.report.softVertices = output.size();
            state.report.softSubsteps = size_t(steps);
            state.report.softContacts = localContacts.size();
            std::vector<fabric::Contact> contacts;
            contacts.reserve(localContacts.size());
            for (const auto& c : localContacts) {
                const auto& point = soft.points[c.index];
                if (!point.pin)
                    contacts.push_back({point.link, anchor + q * (c.point * scale), q * c.normal});
            }
            std::vector<Vec3> directors(axesZ.empty() ? 0 : points.size(), Vec3(0));
            for (size_t k = 0; k < soft.points.size(); ++k)
                if (!soft.points[k].pin) {
                    const auto i = soft.points[k].link;
                    points[i].tip = anchor + q * (output[k] * scale);
                    if (hold > 0 && prior) {
                        history->pressure[k] = hold * prior->soft->pressure[k];
                        points[i].tip += q * (history->pressure[k] * scale);
                    }
                    if (!axesZ.empty())
                        directors[i] = q * axesZ[k];
                }
            refine(spec, state, prior, points, contacts, skin, directors, scenery, scale, tick.seconds);
            for (size_t k = 0; k < soft.points.size(); ++k) {
                const auto [i, pin] = soft.points[k];
                if (pin)
                    continue;
                auto& joint = state.joints[i];
                const auto& p = points[i];
                joint.offset = p.tip - joint.target;
                if (hold > 0) {
                    // Preserve just the unrelieved indentation in material
                    // space. A fold is free to slide as the pressure decays.
                    auto& load = history->pressure[k];
                    load += glm::conjugate(q) * (p.push / scale);
                    const auto displacement = local(p.tip) - output[k];
                    load *= std::clamp(glm::dot(displacement, load) / std::max(1.e-12f, glm::dot(load, load)), 0.f, 1.f);
                }
                // The main manifold already has Jolt friction. Apply the
                // narrower surface contact's slip once, to momentum only.
                output[k] = local(p.tip - p.recovery(true));
            }
        });
    state.soft = std::move(history);
}
} // namespace springs
} // namespace ifscape::animation

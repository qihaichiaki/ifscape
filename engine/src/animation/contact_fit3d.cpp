#include <ifscape/contact_fit3d.hpp>
#include "contact_space.hpp"
#include "limb.hpp"
#include "rig.hpp"
#include <algorithm>
#include <array>
#include <cmath>
#include <stdexcept>

namespace ifscape {
namespace {
using V = glm::dvec3;
using Basis = glm::dmat3;
constexpr size_t capacity = 4;

bool finite(V v) {
    return std::isfinite(glm::dot(v, v));
}
Basis inverseBasis(const Mat4& world, const std::string& name) {
    const Basis a(world);
    const double det = glm::determinant(a);
    if (!(std::isfinite(det) && std::abs(det) > 1.e-18))
        throw std::invalid_argument("contact fitting requires an invertible transform: " + name);
    return glm::inverse(a);
}

const std::string& contactModel(const Context& c, const std::string& id) {
    const auto& entity = c.world.get(id);
    if (!entity.mesh)
        throw std::invalid_argument(id + ": contact fitting needs a glTF mesh");
    return entity.mesh->model;
}

struct Limb : animation::ContactLimb {
    V error;
    double drive;

    // A translated shoulder can reach a wrist within the shell whose
    // radii are the absolute difference and sum of the two bone lengths.
    V correction(V shift, double amount) const {
        const auto v = baseline + error * amount - shift;
        const double d = glm::length(v);
        if (d > maximum || d < minimum) {
            const auto direction = d > 1.e-9 ? v / d : fallback;
            return direction * (d - std::clamp(d, minimum, maximum));
        }
        return V(0);
    }
};

V fit(std::span<const Limb> limbs, const auto& bounded) {
    // Start at the weighted mean of each grip's desired displacement.
    // Fade the goal itself as well as its influence, so releasing a single
    // remaining hand returns the body smoothly to the authored trajectory.
    V shift(0);
    double total = 0;
    for (const auto& limb : limbs) {
        shift += limb.error * (limb.drive * limb.drive);
        total += limb.drive;
    }
    if (total)
        shift /= total;
    shift = bounded(shift);
    // Simultaneous projections keep conflicting grips symmetric. This
    // fixed work bound is independent of target distance and feasibility.
    for (int pass = 0; pass < 16; ++pass) {
        V move(0);
        double active = 0;
        for (const auto& limb : limbs) {
            if (!limb.drive)
                continue;
            const auto correction = limb.correction(shift, limb.drive);
            if (correction == V(0))
                continue;
            move += correction * limb.drive;
            active += limb.drive;
        }
        if (glm::dot(move, move) < 1.e-18)
            break;
        // A final radial clamp alone can pull an otherwise reachable
        // wrist outside its sphere. Allow the fit to move along the cap.
        const auto next = bounded(shift + move / std::max(1., active));
        if (glm::dot(next - shift, next - shift) < 1.e-18)
            break;
        shift = next;
    }
    return shift;
}
} // namespace

namespace animation {
ContactSpace::ContactSpace(const Context& c, const std::string& actor)
    : context(c), id(actor), model(contactModel(c, actor)), rig(AnimationPlayer3D::source(c, model)) {
    const auto world = context.world.matrix(id);
    basis = Basis(world);
    inverse = inverseBasis(world, id);
    origin = V(world[3]);
}

bool ContactSpace::inside(size_t root, size_t tip) const {
    const auto& tree = rig.hierarchy;
    return tree.first[root] <= tree.first[tip] && tree.first[tip] < tree.end[root];
}

ContactLimb ContactSpace::readLimb(const std::string& name, const std::string& pointName, Vec3 offset,
                                   const std::string& upperName, const std::string& bendName,
                                   const Mesh* preview) const {
    const auto node = rig.resolve(name, model);
    const auto [base, mid] = requireLimb(rig, rig.hierarchy, model, node, name, upperName, bendName);
    struct Preview {
        Mat4 world;
        Pose pose;
        PoseWorkspace work;
    };
    std::optional<Preview> sampled;
    if (preview) {
        if (preview->model != model)
            throw std::invalid_argument(id + ": contact preview uses a different model");
        auto& sample = sampled.emplace();
        sample.world = context.world.matrix(id);
        rig.evaluate(*preview, false, sample.pose, sample.work, PoseOutput::Sockets);
    }
    const auto socket = [&](const std::string& key) {
        if (!sampled)
            return context.socket(id, key);
        const auto i = rig.resolve(key, model);
        rig.resolveJoint(sampled->pose, sampled->work, i);
        return sampled->world * sampled->pose.matrices[i];
    };
    const auto tip = socket(name);
    if (!pointName.empty()) {
        if (!inside(node, rig.resolve(pointName, model)))
            throw std::invalid_argument(id + "/" + pointName + ": contact point must belong to " + name);
        const auto point = socket(pointName);
        offset = Vec3(inverseBasis(tip, name) * (V(point[3]) - V(tip[3]) + Basis(point) * V(offset)));
    }
    const auto position = [&](size_t n) { return local(V(socket("#" + std::to_string(n))[3])); };
    const auto a = position(base), b = position(mid), end = local(V(tip[3]));
    const auto upper = glm::length(b - a), lower = glm::length(end - b);
    const auto contact = V(tip[3]) + Basis(tip) * V(offset);
    if (!(upper > 1.e-9 && lower > 1.e-9 && std::isfinite(upper + lower) && finite(offset) && finite(contact)))
        throw std::invalid_argument(id + "/" + name +
                                    ": contact fitting needs two finite, non-zero bone lengths and a finite point");
    const auto baseline = end - a;
    const auto fallback = glm::length(baseline) > 1.e-9 ? glm::normalize(baseline) : glm::normalize(b - a);
    return {base, offset, contact, baseline, fallback, std::abs(upper - lower), upper + lower};
}
} // namespace animation

void ContactFit3D::step(const Context& c, const std::string& id, std::span<const ContactTarget3D> contacts,
                        const ContactTuning3D& t) {
    if (contacts.size() > capacity)
        throw std::invalid_argument("contactFit3D supports up to four contacts");
    const auto valid = [](float x) { return x >= 0 && std::isfinite(x); };
    if (!valid(t.maxShift) || (t.maxStep && (!valid(*t.maxStep) || !finite(shift))))
        throw std::invalid_argument("contactFit3D needs finite previous shift and non-negative movement budgets");
    const animation::ContactSpace space(c, id);
    const auto& basis = space.basis;
    const auto& inverse = space.inverse;
    std::array<Limb, capacity> limbs;
    for (size_t i = 0; i < contacts.size(); ++i) {
        const auto& contact = contacts[i];
        if (contact.node.empty() || !finite(contact.target) || !finite(contact.offset) ||
            (contact.pole && !finite(*contact.pole)) ||
            !(contact.weight >= 0 && contact.weight <= 1 && contact.drive >= 0 && contact.drive <= 1))
            throw std::invalid_argument("contactFit3D contact " + std::to_string(i + 1) +
                                        " needs a node, finite points and weight/drive in [0,1]");
        auto& limb = limbs[i];
        const auto chain = space.limb(contact);
        limb = {chain, inverse * (V(contact.target) - chain.contact), double(contact.weight) * contact.drive};
        for (size_t j = 0; j < i; j++)
            if (space.inside(limbs[j].root, limb.root) || space.inside(limb.root, limbs[j].root))
                throw std::invalid_argument("contactFit3D needs independent limbs: " + contacts[j].node + " and " +
                                            contact.node);
    }
    bool clamped = false;
    const auto limit = [&](V v, double radius) {
        const auto d = glm::length(v);
        if (d <= radius)
            return v;
        clamped = true;
        return v * (radius / d);
    };
    const auto previous = t.maxStep ? limit(shift, t.maxShift) : V(0);
    const auto bounded = [&](V requested) {
        auto displacement = limit(basis * requested, t.maxShift);
        if (t.maxStep)
            displacement = previous + limit(displacement - previous, *t.maxStep);
        return inverse * displacement;
    };
    const auto localShift = fit(std::span(limbs).first(contacts.size()), bounded);
    std::array<Vec3, capacity> destinations;
    std::array<std::optional<Vec3>, capacity> poles;
    std::array<float, capacity> distances;
    for (size_t i = 0; i < contacts.size(); ++i) {
        const auto& contact = contacts[i];
        const auto& limb = limbs[i];
        destinations[i] = Vec3(space.local(contact.target) - localShift);
        if (contact.pole)
            poles[i] = Vec3(space.local(*contact.pole) - localShift);
        distances[i] = float(glm::length(basis * limb.correction(localShift, 1.)));
        if (!finite(destinations[i]) || (poles[i] && !finite(*poles[i])) || !std::isfinite(distances[i]))
            throw std::invalid_argument(contact.node + ": contactFit3D cannot represent the target in this scale");
        clamped |= distances[i] > 1.e-5f && contact.weight > 0;
    }
    constraints.clear();
    constraints.reserve(contacts.size());
    for (size_t i = 0; i < contacts.size(); ++i) {
        const auto& contact = contacts[i];
        auto& control = constraints.emplace_back();
        control.type = "reach";
        control.node = contact.node;
        control.root = contact.root;
        control.joint = contact.joint;
        control.weight = contact.weight;
        control.target = destinations[i];
        control.offset = limbs[i].offset;
        control.pole = poles[i];
    }
    gaps.assign(distances.begin(), distances.begin() + contacts.size());
    shift = Vec3(basis * localShift);
    limited = clamped;
}
} // namespace ifscape

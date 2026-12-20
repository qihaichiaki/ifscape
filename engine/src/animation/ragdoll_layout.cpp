#include "ragdoll.hpp"
#include <algorithm>
#include <cmath>
#include <numbers>
#include <stdexcept>

namespace ifscape::animation {
namespace {
void require(bool condition, const std::string& text) {
    if (!condition)
        throw std::invalid_argument(text);
}
bool finite(Vec3 v) {
    return std::isfinite(v.x) && std::isfinite(v.y) && std::isfinite(v.z);
}
void fields(const Json& v, std::initializer_list<std::string_view> allowed) {
    require(v.is_object(), "expected an object");
    for (const auto& [key, unused] : v.items())
        require(std::find(allowed.begin(), allowed.end(), key) != allowed.end(), "unknown field '" + key + "'");
}
float number(const Json& row, const char* name, float fallback, float low, float high) {
    const auto v = row.contains(name) ? row.at(name) : Json(fallback);
    const auto n = v.is_number() ? v.get<float>() : NAN;
    require(n >= low && n <= high,
            std::string(name) + ": expected a number in [" + std::to_string(low) + ", " + std::to_string(high) + "]");
    return n;
}
uint16_t bits(const Json& data, const char* name, int fallback) {
    if (!data.contains(name))
        return uint16_t(fallback);
    const auto& raw = data.at(name);
    require(raw.is_number_integer() && raw >= 0 && raw <= 65535, std::string(name) + ": expected 0..65535");
    return raw.get<uint16_t>();
}
Vec3 vector(const Json& row, const char* field) {
    require(row.is_array() && row.size() == 3 && row[0].is_number() && row[1].is_number() && row[2].is_number(),
            std::string(field) + ": expected [x,y,z]");
    const Vec3 v{row[0].get<float>(), row[1].get<float>(), row[2].get<float>()};
    require(finite(v), std::string(field) + ": non-finite vector");
    return v;
}

struct Spec {
    size_t row, node;
    std::string name;
    BodyFrame start;
    Vec3 end;
    Vec3 offset;
};
bool below(const Rig& rig, size_t child, size_t parent) {
    const auto& h = rig.hierarchy;
    return h.first[parent] < h.first[child] && h.first[child] < h.end[parent];
}
std::string proxy(const Context& c, const std::string& owner, const std::string& name) {
    const auto id = owner + "/@ragdoll/" + name;
    require(!c.world.entities().contains(id) && !c.world.joints3D().contains(id), "reserved ID is in use: " + id);
    return id;
}
void hinge(Joint3D& joint, const Json& data, const Spec& bone, Vec3 a, float limit) {
    const Vec3 b = glm::normalize(bone.end - bone.start.point);
    require(glm::length(a) > .0001f, "hinge needs a parent segment");
    a = glm::normalize(a);
    const Vec3 normal = glm::cross(a, b);
    if (data.contains("axis")) {
        const auto local = vector(data.at("axis"), "axis");
        require(glm::length(local) > 1.e-5f, "expected a nonzero local hinge axis");
        joint.axis = bone.start.rotation * glm::normalize(local);
    } else {
        require(glm::length(normal) > .08f, "nearly straight hinge, supply its local axis");
        joint.axis = glm::normalize(normal);
    }
    require(std::abs(glm::dot(b, joint.axis)) < .5f, "hinge axis runs along the bone, check local axes");
    // Limits are measured from straight, RP's reference is the bent pose
    // on attachment. Keep zero legal even on an overextended first frame.
    const auto angle = glm::degrees(std::atan2(glm::dot(normal, joint.axis), glm::dot(a, b)));
    require(angle >= -10 && angle <= limit + 15, "hinge starts outside its bend range, check axis sign and limit");
    joint.limits = Vec2(-std::max(angle, 0.f), std::min(180.f, std::max(0.f, limit - angle)));
}

void capsule(RagdollPlan::Body& part, const Spec& spec, float mass, float radius) {
    const auto line = spec.end - spec.start.point;
    const float length = glm::length(line);
    require(finite(line) && length > .0001f && length < 100 && radius >= .001f && radius <= 20,
            "degenerate or implausibly scaled bone, check tip and radius");
    auto& collider = part.collider;
    part.link.mass = mass;
    const float span = std::max(0.f, length - 1.4f * radius);
    const float diameter = 2 * radius;
    collider.shape = span > .0001f ? "capsule" : "sphere";
    collider.size = {diameter, diameter + span, diameter};
    collider.density = mass / (std::numbers::pi_v<float> * radius * radius * (span + 4 * radius / 3));
    const auto q = spec.start.rotation;
    auto& body = part.initial;
    // The mass and collider travel together. Keep both the joint pivot
    // and the reconstruction of the animated bone at the original point.
    body.point = (spec.start.point + spec.end) * .5f + q * spec.offset;
    body.rotation = glm::normalize(glm::quat(q * Vec3(0, 1, 0), line / length) * q);
    const auto inverse = glm::conjugate(body.rotation);
    part.link.boneLocal = {inverse * (spec.start.point - body.point), inverse * q};
    // A diagonal proxy for compliant angular drives only. The actual
    // collision and mass properties are computed by the physics world.
    const float side = (.4f * radius * radius + span * (span / 12 + .23f * radius)) * mass;
    part.link.inverseInertia = Vec3(1 / side, 1 / (.4f * mass * radius * radius), 1 / side);
}
} // namespace

BodyFrame boneFrame(Mat4 m, const std::string& name) {
    glm::mat3 basis(m);
    for (int i = 0; i < 3; ++i)
        basis[i] = glm::normalize(basis[i]);
    require(finite(Vec3(m[3])) && glm::determinant(basis) > .999f,
            name + ": expected a finite right-handed frame without shear");
    return {Vec3(m[3]), glm::normalize(glm::quat_cast(basis))};
}

RagdollPlan planRagdoll(const Context& c, const std::string& actor, const Rig& rig, const Rig* lod, const Json& profile,
                        Vec3 velocity) {
    fields(profile,
           {"bones", "pinned", "frequency", "category", "mask", "friction", "angularDamping", "linearDamping"});
    const auto& model = c.world.get(actor).mesh->model;
    const auto& rows = profile.at("bones");
    require(rows.is_array() && !rows.empty() && rows.size() <= 16, "expected 1..16 bones");
    require(!profile.contains("pinned") || profile.at("pinned").is_boolean(), "pinned: expected true or false");
    const bool pinned = profile.value("pinned", false);
    const auto category = bits(profile, "category", 0x4000);
    require(category != 0, "category cannot be zero");
    require(finite(velocity), "invalid launch velocity");
    const Mat4 transform = c.world.matrix(actor);
    boneFrame(transform, actor);
    const float scale = glm::length(Vec3(transform[0]));
    for (int i = 1; i < 3; ++i)
        require(std::abs(scale - glm::length(Vec3(transform[i]))) <= .001f * scale, "expected uniform model scale");

    Body3D base;
    base.type = "dynamic";
    base.lockRotation = false;
    base.velocity = velocity;
    base.category = category;
    base.mask = bits(profile, "mask", 0xffff ^ category);
    base.friction = number(profile, "friction", .72f, 0, 10);
    base.angularDamping = number(profile, "angularDamping", 2.8f, 0, 100);
    base.linearDamping = number(profile, "linearDamping", .18f, 0, 100);
    const auto frequency = number(profile, "frequency", 0, 0, 6);
    std::vector<Spec> specs;
    std::set<size_t> seen;
    for (size_t i = 0; i < rows.size(); ++i) {
        try {
            const auto& v = rows[i];
            fields(v, {"node", "tip", "mass", "radius", "joint", "limit", "axis", "frequency", "offset"});
            const auto name = v.at("node").get<std::string>();
            require(v.contains("mass") && v.contains("radius"), name + ": mass and radius are required");
            const auto node = rig.resolve(name, model);
            require(seen.insert(node).second, "duplicate bone " + name);
            const auto start = boneFrame(c.socket(actor, name), name);
            const auto& tip = v.at("tip");
            Vec3 end;
            if (tip.is_string()) {
                const auto& key = tip.get_ref<const std::string&>();
                require(below(rig, rig.resolve(key, model), node), name + ": tip " + key + " must be a descendant");
                end = Vec3(c.socket(actor, key)[3]);
            } else
                end = start.point + start.rotation * (vector(tip, "tip") * scale);
            const auto offset = v.contains("offset") ? vector(v.at("offset"), "offset") * scale : Vec3(0);
            require(glm::length(offset) <= 20, "invalid capsule offset");
            specs.push_back({i, node, name, start, end, offset});
        } catch (const std::exception& e) {
            throw std::invalid_argument("bones[" + std::to_string(i) + "]: " + e.what());
        }
    }
    std::sort(specs.begin(), specs.end(),
              [&](const auto& a, const auto& b) { return rig.hierarchy.first[a.node] < rig.hierarchy.first[b.node]; });
    RagdollPlan plan;
    if (pinned) {
        auto& pin = plan.pin.emplace();
        pin.link.id = proxy(c, actor, "pin");
        pin.initial = specs.front().start;
        pin.collider.type = "kinematic";
        pin.collider.gravity = pin.collider.lockRotation = false;
        pin.collider.category = pin.collider.mask = 0;
        pin.collider.shape = "sphere";
        pin.collider.size = Vec3(.02f);
    }
    plan.bodies.reserve(specs.size());
    for (size_t i = 0; i < specs.size(); ++i) {
        const auto& spec = specs[i];
        const auto& row = rows[spec.row];
        try {
            auto& part = plan.bodies.emplace_back();
            part.collider = base;
            auto& link = part.link;
            link.id = proxy(c, actor, std::to_string(i));
            link.node = spec.name;
            capsule(part, spec, number(row, "mass", 0, .005f, 1.e4f), scale * number(row, "radius", 0, .001f, 10));
            for (size_t p = i; p > 0; --p)
                if (below(rig, spec.node, specs[p - 1].node)) {
                    link.parent = int(p - 1);
                    break;
                }
            require(!i || link.parent >= 0, "all selected bones must descend from " + specs[0].name);
            if (lod) {
                const auto& file = c.world.get(actor).mesh->lodModel;
                const auto node = lod->resolve(spec.name, file);
                if (i)
                    require(below(*lod, node, lod->resolve(specs[link.parent].name, file)),
                            "incompatible LOD hierarchy");
            }
            if (!i && !pinned) {
                require(!row.contains("joint") && !row.contains("limit") && !row.contains("axis") &&
                            !row.contains("frequency"),
                        "free root cannot have a joint or drive");
                continue;
            }
            const auto& parent = i ? plan.bodies[link.parent] : *plan.pin;
            auto& joint = part.joint.emplace();
            joint.type = row.value("joint", std::string("ball"));
            joint.a = parent.link.id;
            joint.b = link.id;
            joint.anchor = spec.start.point;
            link.reference = glm::inverse(parent.initial.rotation) * part.initial.rotation;
            link.frequency = number(row, "frequency", frequency, 0, 6);
            require(joint.type == "hinge" || !row.contains("axis"), "only a hinge accepts axis");
            if (joint.type == "hinge") {
                require(i > 0, "a pinned root must use ball or fixed");
                hinge(joint, row, spec, spec.start.point - specs[link.parent].start.point,
                      number(row, "limit", 155, 1, 180));
                link.hingeAxis = glm::conjugate(spec.start.rotation) * joint.axis;
                if (glm::distance(spec.start.point, specs[link.parent].end) < .005f * scale)
                    plan.bodies[link.parent].link.hingeChild = int(i);
            } else if (joint.type == "ball")
                link.limit = glm::radians(number(row, "limit", 120, 1, 180));
            else {
                require(joint.type == "fixed" && !row.contains("limit") && !row.contains("frequency"),
                        "expected ball, hinge or fixed, fixed has no limit or frequency");
                link.frequency = 0;
            }
        } catch (const std::exception& e) {
            throw std::invalid_argument("bones[" + std::to_string(spec.row) + "] " + spec.name + ": " + e.what());
        }
    }
    return plan;
}
} // namespace ifscape::animation

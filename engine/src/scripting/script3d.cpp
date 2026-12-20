#include "script3d.hpp"
#include "animation/graph_status.hpp"
#include "animation/motion_status.hpp"
#include <type_traits>
#include "scene/components.hpp"
#include <ifscape/character3d.hpp>
#include <ifscape/footing3d.hpp>
#include <ifscape/contact_fit3d.hpp>
#include <ifscape/reaction3d.hpp>
#include <algorithm>
#include <stdexcept>

namespace ifscape::script3d {
namespace {
Json vec(Vec3 v) { return {v.x,v.y,v.z}; }
void layers(Json& result, const SurfaceMix3D& mix, const char* label = "surface", const char* weights = "layers") {
    if (!mix)
        return;
    result[label] = std::string(mix.dominant());
    auto& table = result[weights] = Json::object();
    for (int i = 0; i < 4 && i < int(mix.names->size()); ++i)
        table[mix.names->at(i)] = mix.weights[i];
}
template<class T> Json component(T& value,const Json& patch) {
    if (!patch.is_null()) scene::patch(value,patch);
    return scene::snapshot(value);
}
template<class T> Json optional(std::optional<T>& value,const Json& patch) {
    if (patch.is_boolean() && !patch.get<bool>()) value.reset();
    else if (!patch.is_null()) {
        auto copy=value.value_or(T{});
        scene::patch(copy,patch);
        value=std::move(copy);
    }
    return value?scene::snapshot(*value):Json(nullptr);
}
} // namespace
Json camera(World& w,const Json& patch) { return component(w.camera3d,patch); }
Json environment(World& w,const Json& patch) { return component(w.environment,patch); }
Json ocean(World& w,const Json& patch) { return optional(w.ocean,patch); }
Json light(Entity& e,const Json& patch) { return optional(e.light,patch); }
Json probe(Entity& e,const Json& patch) { return optional(e.probe,patch); }
Json socket(const Mat4& m) {
    return {{"position",vec(m[3])},{"x",vec(m[0])},{"y",vec(m[1])},{"z",vec(m[2])}};
}
Json ray(const Context& c,Vec2 pixel) {
    auto r=cameraRay(c.world.camera3d,pixel,Vec2(c.width,c.height));
    return {{"origin",vec(r.origin)},{"direction",vec(r.direction)}};
}
namespace {
Json raySurface(const Hit& hit) {
    Json result = {{"id", hit.id}, {"point", vec(hit.point)}, {"normal", vec(hit.normal)}, {"distance", hit.distance}};
    if (hit.triangle >= 0) {
        result["triangle"] = hit.triangle;
        result["material"] = hit.material;
        layers(result, hit.surface);
    }
    return result;
}
void fields(const Json& value,std::initializer_list<std::string_view> names) {
    if (!value.is_object()) throw std::invalid_argument("expected a 3D options table");
    for (const auto& [key,v]:value.items())
        if (std::find(names.begin(),names.end(),key)==names.end())
            throw std::invalid_argument("unknown 3D option: "+key);
}
float number(const Json& value) {
    if (!value.is_number() || !std::isfinite(value.get<float>()))
        throw std::invalid_argument("expected a finite number");
    return value.get<float>();
}
float number(const Json& data,const char* key,float fallback) {
    return data.contains(key)?number(data.at(key)):fallback;
}
uint64_t integer(const Json& data,const char* key,uint64_t fallback,uint64_t limit) {
    if (!data.contains(key)) return fallback;
    const auto& n=data.at(key);
    if (!n.is_number_integer() || n.get<uint64_t>()>limit)
        throw std::invalid_argument(std::string(key)+" requires an integer in 0.."+std::to_string(limit));
    return n.get<uint64_t>();
}
uint16_t mask(const Json& data) { return uint16_t(integer(data,"mask",65535,65535)); }
Vec3 point(const Json& a) {
    if (!a.is_array() || a.size()!=3) throw std::invalid_argument("expected a 3D point");
    return {number(a[0]),number(a[1]),number(a[2])};
}
Capsule3D capsule(const Json& shape) {
    const float r=number(shape.at("radius"));
    if (shape.contains("center")) {
        fields(shape,{"center","radius"});
        return Capsule3D::sphere(point(shape.at("center")),r);
    }
    if (shape.contains("feet")) {
        fields(shape,{"feet","radius","height"});
        return Capsule3D::standing(point(shape.at("feet")),r,number(shape.at("height")));
    }
    fields(shape,{"a","b","radius"});
    return {point(shape.at("a")),point(shape.at("b")),r};
}
Json surface(const ShapeHit3D& hit) {
    Json result = {
        {"id", hit.id},       {"point", vec(hit.point)}, {"normal", vec(hit.normal)}, {"distance", hit.distance},
        {"depth", hit.depth}, {"sensor", hit.sensor},    {"fraction", hit.fraction}};
    if (hit.triangle >= 0) {
        result["triangle"] = hit.triangle;
        result["material"] = hit.material;
        layers(result, hit.surface);
    }
    return result;
}
} // namespace

Json raycast(const Context& c, Vec3 origin, Vec3 direction, float range, const std::string& ignore, uint16_t mask) {
    const auto hit = c.raycast(origin, direction, range, ignore, mask);
    return hit ? raySurface(*hit) : Json(nullptr);
}
Json contact(const Json& a,const Json& a1,const Json& b,const Json& b1) {
    const auto target=capsule(b);
    const auto hit=contact3D(capsule(a),capsule(a1),target,b1.is_null()?target:capsule(b1));
    if (!hit) return nullptr;
    return {{"point",vec(hit->point)},{"normal",vec(hit->normal)},{"depth",hit->depth},{"fraction",hit->fraction}};
}
Json sweep(const Context& c,const Json& shape,Vec3 delta,const Json& options,bool all,const Json* end) {
    fields(options,{"ignore","mask","mode"});
    const auto ignore=options.value("ignore","");
    const auto mode=options.value("mode","solids");
    Filter3D filter{ignore,mask(options)};
    if (mode=="all") filter.mode=QueryMode::all;
    else if (mode=="sensors") filter.mode=QueryMode::sensors;
    else if (mode!="solids") throw std::invalid_argument("expected solids, sensors or all");
    const auto scene=c.collision3D();
    const auto probe=capsule(shape);
    if (!all) {
        const auto hit=end?scene.trace(probe,capsule(*end),filter):scene.sweep(probe,delta,filter);
        return hit?surface(*hit):Json(nullptr);
    }
    auto hits=Json::array();
    const auto touches=end?scene.traceAll(probe,capsule(*end),filter):scene.sweepAll(probe,delta,filter);
    for (const auto& hit:touches) hits.push_back(surface(hit));
    return hits;
}
Json cameraBoom(const Context& c,Vec3 pivot,Vec3 desired,const Json& options) {
    fields(options,{"ignore","mask","length","radius","recovery"});
    CameraBoom boom;
    boom.length=number(options,"length",boom.length);
    boom.radius=number(options,"radius",boom.radius);
    boom.recovery=number(options,"recovery",boom.recovery);
    boom.mask=mask(options);
    const auto eye=boom.resolve(c,pivot,desired,options.value("ignore",""));
    return {{"eye",vec(eye)},{"length",boom.length}};
}
Json character(const Context& c,const Json& state,const Json& input,const Json& options) {
    fields(input,{"move","jump","jumpHeld","cancelled"});
    Controls3D controls;
    if (input.contains("move")) {
        const auto& move=input.at("move");
        if (!move.is_array() || move.size()!=2) throw std::invalid_argument("expected move={x,z}");
        controls.move={number(move[0]),number(move[1])};
    }
    controls.jump=input.value("jump",false);
    controls.jumpHeld=input.value("jumpHeld",true);
    controls.cancelled=input.value("cancelled",false);
    fields(options, {"height",          "radius", "skin",   "speed", "accel", "brake",      "airAccel", "airBrake",
                     "gravity",         "jump",   "fall",   "cut",   "slope", "stepHeight", "snap",     "inherit",
                     "turnWithSupport", "coyote", "buffer", "mask",  "ignore"});
    CharacterTuning3D t;
    t.radius=number(options,"radius",t.radius); t.height=number(options,"height",t.height);
    t.skin=number(options,"skin",t.skin); t.speed=number(options,"speed",t.speed);
    t.accel=number(options,"accel",t.accel); t.brake=number(options,"brake",t.brake);
    t.airAccel=number(options,"airAccel",t.airAccel); t.airBrake=number(options,"airBrake",t.airBrake);
    t.gravity=number(options,"gravity",t.gravity); t.jump=number(options,"jump",t.jump);
    t.fall=number(options,"fall",t.fall); t.cut=number(options,"cut",t.cut);
    t.slope=number(options,"slope",t.slope); t.stepHeight=number(options,"stepHeight",t.stepHeight);
    t.snap=number(options,"snap",t.snap); t.inherit=number(options,"inherit",t.inherit);
    t.turnWithSupport = options.value("turnWithSupport", false);
    t.coyote=int(integer(options,"coyote",t.coyote,3600));
    t.buffer=int(integer(options,"buffer",t.buffer,3600));
    t.mask=mask(options);
    Character3D actor;
    actor.feet=point(state.at("feet"));
    if (state.contains("velocity")) actor.velocity=point(state.at("velocity"));
    actor.floorId=state.value("floorId","");
    actor.grace=int(integer(state,"grace",0,3600));
    actor.queued=int(integer(state,"queued",0,3600));
    actor.cutting=state.value("cutting",false);
    actor.supportInstance=integer(state,"supportInstance",0,INT64_MAX);
    if (actor.supportInstance) {
        actor.supportLocal=point(state.at("supportLocal"));
        actor.supportWorld=point(state.at("supportWorld"));
        if (state.contains("supportRotation")) {
            const auto& q = state.at("supportRotation");
            if (!q.is_array() || q.size() != 4)
                throw std::invalid_argument("expected supportRotation {x,y,z,w}");
            actor.supportRotation = glm::quat(number(q[3]), number(q[0]), number(q[1]), number(q[2]));
        }
    }
    actor.step(c.collision3D(),controls,t,options.value("ignore",""));
    Json out = {{"feet", vec(actor.feet)},
                {"velocity", vec(actor.velocity)},
                {"carried", vec(actor.carried)},
                {"carriedYaw", actor.carriedYaw},
                {"floorId", actor.floorId},
                {"wallId", actor.wallId},
                {"ceilingId", actor.ceilingId},
                {"grounded", actor.grounded()},
                {"floorNormal", vec(actor.floorNormal)},
                {"wallNormal", vec(actor.wallNormal)},
                {"jumped", actor.jumped},
                {"landed", actor.landed},
                {"stepped", actor.stepped},
                {"stuck", actor.stuck},
                {"sensors", actor.sensors},
                {"grace", actor.grace},
                {"queued", actor.queued},
                {"cutting", actor.cutting}};
    if (!actor.floorMaterial.empty())
        out["floorMaterial"] = actor.floorMaterial;
    layers(out, actor.floorSurface, "floorSurface", "floorLayers");
    if (actor.supportInstance) {
        out["supportInstance"]=actor.supportInstance;
        out["supportLocal"]=vec(actor.supportLocal); out["supportWorld"]=vec(actor.supportWorld);
        if (const auto& q = actor.supportRotation)
            out["supportRotation"] = {q->x, q->y, q->z, q->w};
    }
    return out;
}
namespace {
Foot3D sole(const Json& data) {
    fields(data, {"hip", "knee", "ankle", "toe", "heel", "ball", "tip", "halfWidth", "stride", "plant", "align",
                  "clearance"});
    Foot3D foot;
    foot.ankle = data.at("ankle").get<std::string>();
    foot.toe = data.value("toe", "");
    if (data.contains("heel"))
        foot.heel = point(data.at("heel"));
    if (data.contains("ball"))
        foot.ball = point(data.at("ball"));
    if (data.contains("tip"))
        foot.tip = point(data.at("tip"));
    return foot;
}
} // namespace

Json footContact(const Context& c, const std::string& id, const Json& foot, const Json& options) {
    fields(options, {"above", "below", "slope", "mask"});
    FootContactQuery3D query;
    query.above = number(options, "above", query.above);
    query.below = number(options, "below", query.below);
    query.slope = number(options, "slope", query.slope);
    query.mask = mask(options);
    const auto contact = sole(foot).contact(c, id, query);
    if (!contact)
        return nullptr;
    auto result = raySurface(contact->hit);
    result["probe"] = std::string(contact->probe);
    result["sole"] = vec(contact->sole);
    result["localPoint"] = vec(contact->localPoint);
    result["gap"] = contact->gap;
    return result;
}

Json footing(const Context& c,const std::string& id,const Json& feet,const Json& options) {
    if (!feet.is_array() || feet.empty() || feet.size()>16)
        throw std::invalid_argument("expected 1..16 foot definitions");
    fields(options,
           {"drop", "floorOffset", "above", "below", "slope", "maxShift", "maxLift", "maxDrop", "dropSpeed", "softness",
            "mask", "locks", "lockSpeed", "nearPlant", "minStance", "support", "velocity", "airborne"});
    FootingTuning3D t;
    t.floorOffset=number(options,"floorOffset",t.floorOffset);
    t.above=number(options,"above",t.above);
    t.below=number(options,"below",t.below);
    t.slope=number(options,"slope",t.slope);
    t.maxShift=number(options,"maxShift",t.maxShift);
    t.maxLift=number(options,"maxLift",t.maxLift);
    t.maxDrop=number(options,"maxDrop",t.maxDrop);
    t.dropSpeed=number(options,"dropSpeed",t.dropSpeed);
    t.softness=number(options,"softness",t.softness);
    t.lockSpeed = number(options, "lockSpeed", t.lockSpeed);
    t.nearPlant = number(options, "nearPlant", t.nearPlant);
    t.minStance = number(options, "minStance", t.minStance);
    if (options.contains("velocity"))
        t.velocity = point(options.at("velocity"));
    t.airborne = options.value("airborne", false);
    t.mask=mask(options);
    const auto xz = [](const Json& a) -> Vec2 {
        if (!a.is_array() || a.size() != 2)
            throw std::invalid_argument("expected footing {x,z}");
        return {number(a[0]), number(a[1])};
    };
    std::array<Foot3D,16> legs;
    size_t n=0;
    for (const auto& data:feet) {
        auto& foot=legs[n++];
        foot = sole(data);
        foot.hip=data.at("hip").get<std::string>();
        foot.knee=data.at("knee").get<std::string>();
        foot.halfWidth=number(data,"halfWidth",foot.halfWidth);
        foot.clearance = number(data, "clearance", foot.clearance);
        foot.plant = number(data, "plant", 0);
        foot.align = number(data, "align", 0);
        if (data.contains("stride")) {
            const auto& s=data.at("stride");
            fields(s,{"from","to","swing"});
            foot.stride=FootStride3D{xz(s.at("from")),xz(s.at("to")),number(s,"swing",0)};
        }
    }
    Footing3D fit;
    fit.drop=number(options,"drop",0);
    fit.placed = options.contains("drop") || options.contains("locks");
    if (options.contains("locks")) {
        const auto& locks = options.at("locks");
        if (!locks.is_object() || locks.size() > 16)
            throw std::invalid_argument("expected up to 16 foot locks keyed by ankle");
        for (const auto& [ankle, lock] : locks.items()) {
            fields(lock, {"position", "shift", "heel"});
            fit.locks.push_back({ankle, xz(lock.at("position")), xz(lock.at("shift"))});
            if (lock.contains("heel"))
                fit.locks.back().heel = xz(lock.at("heel"));
        }
    }
    if (options.contains("support")) {
        const auto& support = options.at("support");
        fields(support, {"from", "travel", "yaw"});
        fit.carry(point(support.at("from")), point(support.at("travel")), number(support, "yaw", 0));
    }
    fit.step(c,id,std::span(legs).first(n),t);
    auto constraints=Json::array();
    for (const auto& control:fit.constraints) constraints.push_back(scene::snapshot(control));
    Json result = {{"drop", fit.drop}, {"placed", fit.placed}, {"constraints", std::move(constraints)}};
    for (const auto& lock : fit.locks) {
        auto& record = result["locks"][lock.ankle];
        record = {{"position", {lock.position.x, lock.position.y}}, {"shift", {lock.shift.x, lock.shift.y}}};
        if (lock.heel)
            record["heel"] = {lock.heel->x, lock.heel->y};
    }
    return result;
}
Json contactFit(const Context& c, const std::string& id, const Json& contacts, const Json& options) {
    fields(options, {"maxShift", "maxStep", "shift"});
    if ((!contacts.is_array() && !(contacts.is_object() && contacts.empty())) || contacts.size() > 4)
        throw std::invalid_argument("contactFit3D needs an array of up to four contacts");
    std::array<ContactTarget3D, 4> goals;
    for (size_t i = 0; i < contacts.size(); ++i) {
        const auto& data = contacts[i];
        fields(data, {"node", "target", "point", "offset", "weight", "drive", "pole"});
        auto& target = goals[i];
        target.node = data.at("node").get<std::string>();
        target.target = point(data.at("target"));
        target.point = data.value("point", "");
        if (data.contains("offset"))
            target.offset = point(data.at("offset"));
        target.weight = number(data, "weight", target.weight);
        target.drive = number(data, "drive", target.drive);
        if (data.contains("pole"))
            target.pole = point(data.at("pole"));
    }
    ContactTuning3D tuning;
    tuning.maxShift = number(options, "maxShift", tuning.maxShift);
    if (options.contains("maxStep"))
        tuning.maxStep = number(options.at("maxStep"));
    ContactFit3D fit;
    if (options.contains("shift"))
        fit.shift = point(options.at("shift"));
    fit.step(c, id, std::span(goals).first(contacts.size()), tuning);
    Json result = {{"shift", vec(fit.shift)}, {"limited", fit.limited}, {"gaps", fit.gaps}};
    auto& rules = result["constraints"] = Json::array();
    for (const auto& rule : fit.constraints)
        rules.push_back(scene::snapshot(rule));
    return result;
}
Json contactPair(const Context& c, const Json& first, const Json& second, const Json& options) {
    const auto endpoint = [](const Json& data) {
        fields(data, {"actor", "node", "point", "offset", "pole"});
        ContactEnd3D out;
        out.actor = data.at("actor").get<std::string>();
        out.node = data.at("node").get<std::string>();
        out.point = data.value("point", "");
        if (data.contains("offset"))
            out.offset = point(data.at("offset"));
        if (data.contains("pole"))
            out.pole = point(data.at("pole"));
        return out;
    };
    fields(options, {"weight", "bias", "span", "center", "softness"});
    ContactPairTuning3D tuning;
    tuning.weight = number(options, "weight", tuning.weight);
    tuning.bias = number(options, "bias", tuning.bias);
    tuning.softness = number(options, "softness", tuning.softness);
    if (options.contains("span"))
        tuning.span = point(options.at("span"));
    if (options.contains("center"))
        tuning.center = point(options.at("center"));
    ContactPair3D pair;
    pair.step(c, endpoint(first), endpoint(second), tuning);
    return {{"first", scene::snapshot(pair.first)},
            {"second", scene::snapshot(pair.second)},
            {"center", vec(pair.center)},
            {"initialGap", pair.initialGap},
            {"gap", pair.gap},
            {"limited", pair.limited}};
}
Json reaction(const Context& c, const std::string& id, const Json& links, const Json& options) {
    fields(options, {"joints", "hits", "seconds"});
    if (options.contains("seconds") && !options.at("seconds").is_number())
        throw std::invalid_argument("reaction3D seconds must be a number");
    if (!links.is_array() || links.empty() || links.size() > 16)
        throw std::invalid_argument("reaction3D needs 1..16 links");
    std::array<ReactionLink3D, 16> chain;
    for (size_t i = 0; i < links.size(); ++i) {
        const auto& data = links[i];
        fields(data, {"node", "inertia", "frequency", "limit"});
        auto& link = chain[i];
        link.node = data.at("node").get<std::string>();
        link.inertia = number(data, "inertia", link.inertia);
        link.frequency = number(data, "frequency", link.frequency);
        link.limit = number(data, "limit", link.limit);
    }
    std::array<ReactionHit3D, 64> hits;
    size_t count = 0;
    if (options.contains("hits")) {
        const auto& input = options.at("hits");
        if ((!input.is_array() && !(input.is_object() && input.empty())) || input.size() > hits.size())
            throw std::invalid_argument("reaction3D hits must be an array of up to 64 impacts");
        for (const auto& hit : input) {
            fields(hit, {"point", "impulse"});
            hits[count++] = {point(hit.at("point")), point(hit.at("impulse"))};
        }
    }
    Reaction3D response;
    if (options.contains("joints")) {
        const auto& joints = options.at("joints");
        if (!joints.is_array() || joints.size() != links.size())
            throw std::invalid_argument("reaction3D joints must match the chain");
        const auto vector = [](const Json& a) {
            if (!a.is_array() || a.size() != 3 || !a[0].is_number() || !a[1].is_number() || !a[2].is_number())
                throw std::invalid_argument("reaction3D joint history needs 3D angles and velocities");
            return glm::dvec3(a[0].get<double>(), a[1].get<double>(), a[2].get<double>());
        };
        response.joints.reserve(joints.size());
        for (const auto& joint : joints) {
            fields(joint, {"node", "angle", "velocity"});
            response.joints.push_back(
                {joint.at("node").get<std::string>(), vector(joint.at("angle")), vector(joint.at("velocity"))});
        }
    }
    response.step(c, id, std::span(chain).first(links.size()), std::span(hits).first(count),
                  options.value("seconds", 1. / 60));
    Json result;
    auto& constraints = result["constraints"] = Json::array();
    for (const auto& rule : response.constraints)
        constraints.push_back(scene::snapshot(rule));
    for (const auto& joint : response.joints) {
        auto& row = result["joints"].emplace_back();
        row["node"] = joint.node;
        row["angle"] = {joint.angle.x, joint.angle.y, joint.angle.z};
        row["velocity"] = {joint.velocity.x, joint.velocity.y, joint.velocity.z};
    }
    return result;
}
Json Animations::ragdoll(Context& c, const std::string& id, const Json& command, const Json& options) {
    if (command.contains("bones")) {
        fields(options, {"velocity"});
        const Vec3 velocity = options.contains("velocity") ? point(options.at("velocity")) : Vec3(0);
        std::erase_if(dolls_, [&](const auto& entry) { return !entry.second.owns(c.world); });
        auto [it, added] = dolls_.try_emplace(id);
        if (!added)
            throw std::invalid_argument(id + ": reset the current ragdoll before starting another");
        try {
            it->second.start(c, id, command, velocity);
        } catch (...) {
            dolls_.erase(it);
            throw;
        }
        return it->second.bodies();
    }
    fields(options, {});
    auto it = dolls_.find(id);
    if (command == false) {
        if (it != dolls_.end()) {
            it->second.reset(c.world);
            dolls_.erase(it);
        }
        return nullptr;
    }
    if (it == dolls_.end() || !it->second.owns(c.world))
        throw std::invalid_argument(id + ": no ragdoll for this actor");
    auto& doll = it->second;
    if (command.contains("drive") || command.contains("release")) {
        const bool drive = command.contains("drive");
        if (command.size() != 1 || command.begin().value() != true)
            throw std::invalid_argument("ragdoll3D expects drive=true or release=true alone");
        if (drive)
            doll.drive(c);
        else
            doll.release(c.world);
        return nullptr;
    }
    if (command.contains("align")) {
        fields(command, {"align"});
        const auto& names = command.at("align");
        if (!names.is_array() || names.empty() || names.size() > 16)
            throw std::invalid_argument(id + ": expected 1..16 recovery clips");
        const auto fit = doll.align(c, names.get<std::vector<std::string>>());
        return {{"clip", fit.clip},
                {"position", vec(fit.position)},
                {"yaw", fit.yaw},
                {"duration", fit.duration},
                {"error", fit.error}};
    }
    fields(command, {"weight", "recovery"});
    const auto f = doll.pose(c, number(command, "weight", 1), command.value("recovery", std::string{}));
    Json rules = Json::array();
    for (const auto& rule : f.constraints)
        rules.push_back(scene::snapshot(rule));
    return {{"pivot", vec(f.pivot)}, {"velocity", vec(f.velocity)}, {"offset", vec(f.offset)},
            {"speed", f.speed},      {"separation", f.separation},  {"constraints", std::move(rules)}};
}
Json frame(const Frame3D& f,float bank) {
    const auto axes=f.matrix(bank);
    return {{"position",vec(f.position)},{"forward",vec(f.forward)},{"right",vec(axes[0])},{"up",vec(axes[1])},
            {"rotation",vec(f.rotation(bank))}};
}
void animate(Entity& e,const std::string& clip,const Json& options) {
    if (!e.mesh) throw std::invalid_argument(e.id+": animate requires a mesh");
    if (!options.is_object()) throw std::invalid_argument("expected animation options");
    for (const auto& [key,v]:options.items())
        if (key!="fade" && key!="loop" && key!="speed" && key!="time" && key!="weight")
            throw std::invalid_argument("unknown animation option: "+key);
    auto& m=*e.mesh;
    const auto speed=options.value("speed",1.f), fade=options.value("fade",0.f);
    const bool loop=options.value("loop",true);
    const float time=options.value("time",0.f);
    if (options.contains("weight")) {
        const float weight=options.at("weight").get<float>();
        if (!(weight>=0 && weight<=1) || clip.empty() || fade!=0)
            throw std::invalid_argument("manual blend requires a clip, weight 0..1 and no fade");
        m.graph.reset();
        if (m.blendAnimation!=clip || options.contains("time")) m.blendTime=time;
        m.blendAnimation=clip; m.blendSpeed=speed; m.blendLoop=loop;
        m.fadeSeconds=0; m.blendWeight=weight;
    } else {
        m.crossFade(clip,fade,loop,speed);
        if (options.contains("time")) (m.blendAnimation.empty()?m.time:m.blendTime)=time;
    }
}
Json Animations::step(Context& c, const std::string& id, const std::string& path, const Json& options) {
    fields(options, {"speed", "rate", "phase", "seconds", "distance"});
    for (const auto& [key, value] : options.items())
        if (!value.is_number())
            throw std::invalid_argument("expected a number for " + key);
    AnimationTick3D tick;
    tick.speed = options.value("speed", tick.speed);
    tick.rate = options.value("rate", tick.rate);
    tick.phase = options.value("phase", tick.phase);
    tick.seconds = c.frozen ? 0. : options.value("seconds", tick.seconds);
    if (options.contains("distance"))
        tick.distance = options.at("distance").get<double>();
    auto& e = c.world.get(id);
    if (!e.mesh)
        throw std::invalid_argument(id + ": animation3D requires a mesh");
    auto& mesh = *e.mesh;
    return animation::frameStatus(mesh, load(c, mesh, path, players_).step(mesh, tick));
}

template <typename T>
const T& Animations::load(Context& c, const Mesh& mesh, const std::string& path, Cache<T>& cache) {
    auto found = cache.find(Lookup{path, mesh.model});
    if (found == cache.end()) {
        try {
            T player(c, mesh.model, c.readJson(path));
            constexpr bool sampled = std::is_same_v<T, MotionMatching3D> || std::is_same_v<T, MotionWarp3D>;
            auto& total = sampled ? matchRows_ : keys_;
            const auto count = total + player.size();
            if (count > (sampled ? 131072 : 8192) ||
                players_.size() + graphs_.size() + matches_.size() + warps_.size() >= 256)
                throw std::invalid_argument("Lua animations exceed 256 profiles, 8192 keys or 131072 motion samples");
            found = cache.emplace(Key{path, mesh.model}, std::move(player)).first;
            total = count;
        } catch (const std::exception& error) {
            throw std::invalid_argument(path + ": " + error.what());
        }
    }
    return found->second;
}

Json Animations::approach(Context& c, const Json& mover, const Json& target, const Json& options) {
    const auto probe = [&](const Json& role, std::optional<Mesh>& pose) {
        fields(role, {"actor", "node", "point", "offset", "animation", "time", "motion", "event", "speed", "layers",
                      "constraints"});
        ContactSample3D sample;
        auto& grip = sample.grip;
        grip.actor = role.at("actor").get<std::string>();
        grip.node = role.at("node").get<std::string>();
        grip.point = role.value("point", "");
        if (role.contains("offset"))
            grip.offset = point(role.at("offset"));
        const bool event = role.contains("motion");
        const bool clip = role.contains("animation");
        if ((event && clip) || event != role.contains("event") || (!event && role.contains("speed")) ||
            (!clip && role.contains("time")))
            throw std::invalid_argument("contactApproach3D expects motion with event, or animation with optional time");
        if (!event && !clip) {
            if (role.contains("layers") || role.contains("constraints"))
                throw std::invalid_argument("contactApproach3D needs an explicit animation or motion for pose edits");
            return sample;
        }
        const auto& live = c.world.get(grip.actor);
        if (!live.mesh)
            throw std::invalid_argument(grip.actor + ": contactApproach3D needs a glTF mesh");
        auto& mesh = pose.emplace();
        mesh.model = live.mesh->model;
        if (event) {
            const auto& player = load(c, mesh, role.at("motion").get<std::string>(), players_);
            player.seekEvent(mesh, role.at("event").get<std::string>(), number(role, "speed", 0));
        } else {
            mesh.play(role.at("animation").get<std::string>(), false);
            mesh.time = number(role, "time", 0);
            if (mesh.animation.empty() || mesh.time < 0)
                throw std::invalid_argument("contactApproach3D needs an animation name and non-negative time");
        }
        const auto read = [&](const char* key, auto& controls, size_t limit) {
            if (!role.contains(key))
                return;
            const auto& values = role.at(key);
            if ((!values.is_array() && !(values.is_object() && values.empty())) || values.size() > limit)
                throw std::invalid_argument(std::string("contactApproach3D expected up to ") + std::to_string(limit) +
                                            " " + key);
            controls.reserve(values.size());
            for (const auto& value : values)
                scene::patch(controls.emplace_back(), value);
        };
        read("layers", mesh.layers, 8);
        read("constraints", mesh.constraints, 16);
        sample.pose = &mesh;
        return sample;
    };

    fields(options, {"height", "yaw", "reserve", "span"});
    ContactApproachTuning3D tuning;
    if (options.contains("yaw"))
        tuning.yaw = number(options.at("yaw"));
    if (options.contains("height"))
        tuning.height = number(options.at("height"));
    if (options.contains("span"))
        tuning.span = point(options.at("span"));
    tuning.reserve = number(options, "reserve", 0);
    std::optional<Mesh> first, second;
    const auto actor = probe(mover, first);
    ContactApproach3D plan;
    if (target.is_array())
        plan.step(c, actor, point(target), tuning);
    else
        plan.step(c, actor, probe(target, second), tuning);
    return {{"position", vec(plan.position)},
            {"nearest", vec(plan.nearest)},
            {"yaw", plan.yaw},
            {"turn", plan.turn},
            {"initialGap", plan.initialGap},
            {"shortfall", plan.shortfall},
            {"limited", plan.limited},
            {"correction", plan.correction},
            {"nearestCorrection", plan.nearestCorrection}};
}

Json Animations::warp(Context& c, const std::string& actor, const std::string& profile, const Json& query) {
    const auto& mesh = c.world.get(actor).mesh;
    if (!mesh)
        throw std::invalid_argument(actor + ": motionWarp3D requires a mesh");
    fields(query, {"from", "to", "target", "yaw"});
    const auto scalar = [&](const char* key) {
        const auto it = query.find(key);
        if (it == query.end() || !it->is_number())
            throw std::invalid_argument(std::string("motionWarp3D needs a number for ") + key);
        return it->get<double>();
    };
    MotionWarpQuery3D q;
    q.from = scalar("from");
    q.to = scalar("to");
    q.target = point(query.at("target"));
    if (query.contains("yaw"))
        q.yaw = scalar("yaw");
    const auto m = load(c, *mesh, profile, warps_).sample(q);
    return {{"rootDelta", vec(m.rootDelta)},
            {"yawDelta", m.yawDelta},
            {"position", vec(m.position)},
            {"yaw", m.yaw},
            {"weight", m.weight},
            {"source", vec(m.source)},
            {"contact", vec(m.contact)},
            {"residual", vec(m.residual)},
            {"yawResidual", m.yawResidual},
            {"supportScale", m.supportScale},
            {"crossed", m.crossed},
            {"limited", m.limited}};
}

namespace {
struct TickOptions {
    double seconds = 1. / 60;
    std::string_view output = "full";
};
TickOptions tickOptions(const Json& options, std::string_view compact) {
    if (options.is_number())
        return {options.get<double>()};
    fields(options, {"seconds", "output"});
    TickOptions result;
    if (const auto it = options.find("seconds"); it != options.end()) {
        if (!it->is_number())
            throw std::invalid_argument("expected a number for seconds");
        result.seconds = it->get<double>();
    }
    if (const auto it = options.find("output"); it != options.end()) {
        const auto* mode = it->get_ptr<const std::string*>();
        if (!mode || (*mode != "full" && *mode != compact && *mode != "events" && *mode != "pose"))
            throw std::invalid_argument(compact == "motion" ? "output must be full, motion, events or pose"
                                                            : "output must be full, events or pose");
        result.output = *mode;
    }
    return result;
}
MotionQuery3D matchQuery(const Json& inputs) {
    fields(inputs, {"velocity", "turnRate", "trajectory", "goal", "pose", "contactWeight"});
    const auto velocity = [](const Json& v) {
        if (!v.is_array() || v.size() != 2)
            throw std::invalid_argument("velocity expects local {x,z} in units/second");
        return Vec2(number(v[0]), number(v[1]));
    };
    MotionQuery3D query;
    if (const auto v = inputs.find("velocity"); v != inputs.end())
        query.velocity = velocity(*v);
    query.turnRate = number(inputs, "turnRate", 0);
    query.contactWeight = number(inputs, "contactWeight", 1);
    if (const auto target = inputs.find("goal"); target != inputs.end()) {
        fields(*target, {"velocity", "yaw", "acceleration", "turnSpeed"});
        auto& goal = query.goal.emplace();
        goal.velocity = velocity(target->at("velocity"));
        goal.yaw = number(*target, "yaw", 0);
        goal.acceleration = number(*target, "acceleration", goal.acceleration);
        goal.turnSpeed = number(*target, "turnSpeed", goal.turnSpeed);
    }
    if (const auto path = inputs.find("trajectory"); path != inputs.end()) {
        if (!path->is_array() || path->size() != 3)
            throw std::invalid_argument("trajectory expects three {x,z,yawDegrees} targets");
        auto& targets = query.trajectory.emplace();
        for (size_t i = 0; i < targets.size(); ++i)
            targets[i] = point((*path)[i]);
    }
    if (const auto pose = inputs.find("pose"); pose != inputs.end()) {
        if (!pose->is_array() || pose->size() != 3)
            throw std::invalid_argument("pose expects observations of the left foot, right foot and hips");
        auto& joints = query.pose.emplace();
        for (size_t i = 0; i < joints.size(); ++i) {
            const auto& joint = (*pose)[i];
            fields(joint, {"position", "velocity"});
            joints[i].position = point(joint.at("position"));
            joints[i].velocity = point(joint.at("velocity"));
        }
    }
    return query;
}
} // namespace

Json Animations::match(Context& c, Entity& actor, const std::string& path, const Json& inputs, const Json& options) {
    auto& mesh = *actor.mesh;
    const auto& matcher = load(c, mesh, path, matches_);
    try {
        const auto [seconds, output] = tickOptions(options, "motion");
        const auto frame = matcher.step(c, mesh, matchQuery(inputs), seconds);
        if (output == "pose")
            return nullptr;
        if (output == "events")
            return animation::eventsStatus(frame);
        return animation::motionStatus(frame, output == "full");
    } catch (const std::exception& error) {
        throw std::invalid_argument(actor.id + ": " + path + ": " + error.what());
    }
}

Json Animations::inspectMatch(const Mesh& mesh) {
    return animation::motionStatus(mesh);
}

Json Animations::graph(Context& c, Entity& actor, const std::string& path, const Json& inputs, const Json& options) {
    auto& mesh = *actor.mesh;
    const auto& graph = load(c, mesh, path, graphs_);
    try {
        const auto [seconds, output] = tickOptions(options, "events");
        const auto frame = graph.step(c, mesh, inputs, seconds);
        if (output == "pose")
            return nullptr;
        if (output == "events")
            return animation::eventsStatus(frame);
        return animation::graphStatus(mesh, frame);
    } catch (const std::exception& error) {
        throw std::invalid_argument(actor.id + ": " + path + ": " + error.what());
    }
}

Json Animations::inspect(const Mesh& mesh) {
    return animation::graphStatus(mesh);
}
Particle particle(const Json& options) {
    Particle p;
    scene::patch(p,options);
    return p;
}
double Paths::define(const std::string& id,const Json& description) {
    if (id.empty() || id.size()>256) throw std::invalid_argument("expected a path name of 1..256 bytes");
    auto old=paths_.find(id);
    const auto used=knots_-(old==paths_.end()?0:old->second.size());
    const auto count=description.is_array()?description.size():description.at("points").size();
    if (count+used>8192) throw std::invalid_argument("Lua paths exceed 8192 knots");
    auto result=paths_.insert_or_assign(id,Path3D::fromJson(description));
    knots_=used+count;
    return result.first->second.length();
}
const Path3D& Paths::get(const std::string& id) const {
    const auto found=paths_.find(id);
    if (found==paths_.end()) throw std::invalid_argument("unknown path: "+id);
    return found->second;
}
} // namespace ifscape::script3d

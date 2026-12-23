#include "components.hpp"
#include "prefabs.hpp"
#include "assets/assets.hpp"
#include "audio/soundbank.hpp"
#include <glm/gtc/matrix_transform.hpp>
#include <glm/gtc/quaternion.hpp>
#include <algorithm>
#include <charconv>
#include <cmath>
#include <set>
#include <stdexcept>
#include <string_view>

namespace ifscape {
namespace {
void require(bool condition, std::string_view message) {
    if (!condition)
        throw std::invalid_argument(std::string(message));
}
template<class T> void decode(const Json& value, T& target) { value.get_to(target); }
void decode(const Json& value, int& target) {
    require(value.is_number_integer() && value.get<double>() >= INT32_MIN && value.get<double>() <= INT32_MAX,
            "expected integer");
    target = value.get<int>();
}
void decode(const Json& value, float& target) {
    require(value.is_number(), "expected number");
    target = value.get<float>();
    require(std::isfinite(target), "expected finite number");
}
void decode(const Json& value, uint16_t& target) {
    require(value.is_number_integer() && value>=0 && value<=65535,"expected unsigned 16-bit integer");
    target=value.get<uint16_t>();
}
template<class T> Json encode(const T& value) { return value; }
void decode(const Json& value,Reverb& v) { scene::patch(v,value); }
Json encode(const Reverb& v) { return scene::snapshot(v); }
template<int N> void decode(const Json& value, glm::vec<N,float>& v) {
    if constexpr (N == 4) {
        if (value.is_string()) { v = hex(value.get<std::string>()); return; }
    }
    if (!value.is_array() || value.size() != N)
        throw std::invalid_argument("expected " + std::to_string(N) + " coordinates");
    for (int i=0; i<N; ++i) {
        v[i] = value.at(i).get<float>();
        require(std::isfinite(v[i]), "non-finite vector element");
    }
}
template<int N> Json encode(const glm::vec<N,float>& v) {
    Json a = Json::array();
    for (int i=0; i<N; ++i) a.push_back(v[i]);
    return a;
}
using Materials=std::map<std::string,Material3D>;
void decode(const Json& value, NodeRules3D& rules) {
    require(value.is_object(), "expected a glTF node visibility dictionary");
    rules = NodeRules3D(value.get<NodeRules3D::Values>());
}
Json encode(const NodeRules3D& rules) {
    return rules.values();
}
void decode(const Json& value, Materials& slots, scene::MaterialLibrary* library) {
    require(value.is_object(),"expected a material dictionary");
    slots.clear();
    for (const auto& [name,props]:value.items()) {
        require(!name.empty(),"missing material name");
        try {
            if (library)
                library->apply(slots[name], props);
            else
                scene::patch(slots[name], props);
        } catch (const std::exception& e) {
            throw std::invalid_argument(name + ": " + e.what());
        }
    }
}
Json encode(const Materials& slots) {
    auto value=Json::object();
    for (const auto& [name,props]:slots) value[name]=scene::snapshot(props);
    return value;
}

void decode(const Json& value,std::optional<Vec3>& v) {
    if (value.is_null()) v.reset();
    else decode(value,v.emplace());
}
Json encode(const std::optional<Vec3>& v) { return v?encode(*v):Json(nullptr); }
template <class T, class F> void air(T& a, F field) {
    field("seaLevel", a.seaLevel);
    field("scale", a.scale);
    field("rayleigh", a.rayleigh);
    field("mie", a.mie);
    field("ozone", a.ozone);
    field("anisotropy", a.anisotropy);
    field("multipleScattering", a.multipleScattering);
    field("skyLight", a.skyLight);
}
void decode(const Json& value, std::optional<Atmosphere3D>& field) {
    if (value.is_null() || value == false) {
        field.reset();
        return;
    }
    require(value.is_object(), "expected atmosphere settings or false");
    // A keyframe can animate one property without replacing the gases,
    // sea level or optical scale selected in the opening scene.
    auto a = field.value_or(Atmosphere3D{});
    size_t known = 0;
    air(a, [&](const char* key, float& x) {
        if (value.contains(key)) {
            decode(value.at(key), x);
            ++known;
        }
    });
    require(value.size() == known, "unknown atmosphere setting");
    a.validate();
    field = a;
}
Json encode(const std::optional<Atmosphere3D>& field) {
    if (!field)
        return false;
    Json result = Json::object();
    air(*field, [&](const char* key, float x) { result[key] = x; });
    return result;
}
void decode(const Json& value, std::optional<AutoExposure>& field) {
    if (value.is_null() || value == false) {
        field.reset();
        return;
    }
    require(value.is_object(), "expected autoExposure settings or false");
    AutoExposure x;
    for (const auto& [name, item] : value.items()) {
        if (name == "minEV")
            decode(item, x.minEV);
        else if (name == "maxEV")
            decode(item, x.maxEV);
        else if (name == "low")
            decode(item, x.low);
        else if (name == "high")
            decode(item, x.high);
        else if (name == "center")
            decode(item, x.center);
        else if (name == "toLight")
            decode(item, x.toLight);
        else if (name == "toDark")
            decode(item, x.toDark);
        else
            require(false, "unknown autoExposure setting: " + name);
    }
    x.validate();
    field = x;
}
Json encode(const std::optional<AutoExposure>& field) {
    if (!field)
        return false;
    const auto& x = *field;
    return {{"minEV", x.minEV},   {"maxEV", x.maxEV},     {"low", x.low},      {"high", x.high},
            {"center", x.center}, {"toLight", x.toLight}, {"toDark", x.toDark}};
}
void decode(const Json& value, std::optional<Caustics3D>& field) {
    if (value.is_null() || value == false) {
        field.reset();
        return;
    }
    require(value.is_object(), "expected a caustics region or false");
    Caustics3D region;
    decode(value.at("at"), region.center);
    decode(value.at("radius"), region.radius);
    if (value.contains("resolution"))
        decode(value.at("resolution"), region.resolution);
    if (value.contains("blend"))
        decode(value.at("blend"), region.blend);
    region.validate();
    field = region;
}
Json encode(const std::optional<Caustics3D>& field) {
    if (!field)
        return false;
    return {{"at", encode(field->center)},
            {"radius", field->radius},
            {"resolution", field->resolution},
            {"blend", field->blend}};
}
void decode(const Json& value, std::optional<DiffuseGI>& field) {
    if (value.is_null() || value == false) {
        field.reset();
        return;
    }
    require(value.is_object(), "expected a diffuseGI grid or false");
    DiffuseGI volume;
    decode(value.at("at"), volume.first);
    decode(value.at("spacing"), volume.spacing);
    const auto& grid = value.at("grid");
    require(grid.is_array() && grid.size() == 3, "expected three diffuseGI dimensions");
    for (int i = 0; i < 3; ++i) {
        int count{};
        decode(grid.at(i), count);
        require(count > 0 && count <= 128, "expected diffuseGI dimensions in 1..128");
        volume.grid[i] = uint32_t(count);
    }
    if (value.contains("response"))
        decode(value.at("response"), volume.response);
    if (value.contains("scroll"))
        decode(value.at("scroll"), volume.scroll);
    if (value.contains("period"))
        decode(value.at("period"), volume.period);
    volume.samples();
    field = volume;
}
Json encode(const std::optional<DiffuseGI>& field) {
    if (!field)
        return false;
    Json result = {{"at", encode(field->first)},
                   {"grid", field->grid},
                   {"spacing", encode(field->spacing)},
                   {"response", field->response}};
    if (field->scroll != "fixed")
        result["scroll"] = field->scroll;
    if (field->period != 1)
        result["period"] = field->period;
    return result;
}
template<class T> void decode(const Json& value,std::vector<T>& layers)
    requires (std::is_same_v<T,AnimationLayer3D> || std::is_same_v<T,PoseConstraint3D> || std::is_same_v<T,MorphWeight3D>) {
    if constexpr (std::is_same_v<T,MorphWeight3D>) require(value.is_array(),"expected an array of morph overrides");
    else {
        constexpr int limit=std::is_same_v<T,AnimationLayer3D>?8:16;
        require(value.is_array() && value.size()<=limit,"expected an array with up to "+std::to_string(limit)+" entries");
    }
    layers.clear();
    for (const auto& entry:value) {
        try { scene::patch(layers.emplace_back(),entry); }
        catch (const std::exception& e) { throw std::invalid_argument(std::to_string(layers.size()-1)+": "+e.what()); }
    }
}
template<class T> Json encode(const std::vector<T>& layers)
    requires (std::is_same_v<T,AnimationLayer3D> || std::is_same_v<T,PoseConstraint3D> || std::is_same_v<T,MorphWeight3D>) {
    auto result=Json::array();
    for (const auto& layer:layers) result.push_back(scene::snapshot(layer));
    return result;
}
void decode(const Json& value, std::vector<WaterPool>& pools) {
    require(value.is_array() && value.size()<=Ocean::maxPools,"expected up to 8 water pools");
    pools.clear();
    for (const auto& entry:value) {
        auto& p=pools.emplace_back();
        require(entry.is_object(),"expected a water pool");
        decode(entry.at("center"),p.center);
        decode(entry.at("radii"),p.radii);
        if (entry.contains("waveHeight")) decode(entry.at("waveHeight"),p.waveHeight);
        if (entry.contains("waveScale")) decode(entry.at("waveScale"),p.waveScale);
        if (entry.contains("clarity")) decode(entry.at("clarity"),p.clarity);
        if (entry.contains("foamWidth")) decode(entry.at("foamWidth"),p.foamWidth);
    }
}
Json encode(const std::vector<WaterPool>& pools) {
    auto result=Json::array();
    for (const auto& p:pools)
        result.push_back({{"center",encode(p.center)},{"radii",encode(p.radii)},{"waveHeight",p.waveHeight},
                          {"waveScale",p.waveScale},{"clarity",p.clarity},{"foamWidth",p.foamWidth}});
    return result;
}
using Occluders=std::vector<Occluder3D>;
void decode(const Json& value,Occluders& volumes) {
    require(value.is_array() && value.size()<=64,"expected up to 64 indirect shadow capsules");
    volumes.clear();
    for (const auto& entry:value) {
        require(entry.is_object(),"expected an indirect shadow capsule");
        auto& v=volumes.emplace_back();
        if (entry.contains("a")) decode(entry.at("a"),v.a);
        if (entry.contains("b")) decode(entry.at("b"),v.b);
        v.radius=entry.value("radius",v.radius);
        v.strength=entry.value("strength",v.strength);
        v.nodeA=entry.value("nodeA",std::string());
        v.nodeB=entry.value("nodeB",std::string());
    }
}
Json encode(const Occluders& volumes) {
    auto result=Json::array();
    for (const auto& v:volumes)
        result.push_back({{"a",encode(v.a)},{"b",encode(v.b)},{"radius",v.radius},{"strength",v.strength},
                          {"nodeA",v.nodeA},{"nodeB",v.nodeB}});
    return result;
}

template <typename T, typename Visit> void textile(T& v, Visit field) {
    field("pin", v.pin);
    field("proxy", v.proxy);
    field("follow", v.follow);
    field("band", v.band);
    field("density", v.density);
    field("stretch", v.stretch);
    field("bend", v.bend);
    field("drag", v.drag);
    field("gravity", v.gravity);
    field("damping", v.damping);
    field("wind", v.wind);
    field("windScale", v.windScale);
    field("gust", v.gust);
    field("iterations", v.iterations);
    field("substeps", v.substeps);
    field("teleport", v.teleport);
    field("friction", v.friction);
    field("thickness", v.thickness);
    field("worldMask", v.worldMask);
    field("strainLimit", v.strainLimit);
}
void decode(const Json& value, std::shared_ptr<const Cloth3D>& spec) {
    if (value == false) {
        spec.reset();
        return;
    }
    require(value.is_object(), "expected cloth settings or false");
    auto next = std::make_shared<Cloth3D>();
    size_t known = 0;
    textile(*next, [&](const char* key, auto& field) {
        if (value.contains(key)) {
            decode(value.at(key), field);
            ++known;
        }
    });
    if (value.contains("floor")) {
        decode(value.at("floor"), next->floor.emplace());
        ++known;
    }
    if (value.contains("capsules")) {
        ++known;
        const auto& items = value.at("capsules");
        require(items.is_array() && items.size() <= 32, "expected up to 32 cloth capsules");
        for (const auto& item : items) {
            require(item.is_object() && item.contains("a") && item.contains("radius"), "capsule requires a and radius");
            auto& cap = next->capsules.emplace_back();
            decode(item.at("a"), cap.a);
            decode(item.at("radius"), cap.radius);
            if (item.contains("b"))
                decode(item.at("b"), cap.b);
            else
                cap.b = cap.a;
            cap.nodeA = item.value("nodeA", std::string{});
            cap.nodeB = item.value("nodeB", cap.nodeA);
            require(item.size() == 2 + item.count("b") + item.count("nodeA") + item.count("nodeB"),
                    "unknown cloth capsule field");
        }
    }
    if (value.contains("hulls")) {
        ++known;
        const auto& groups = value.at("hulls");
        require(groups.is_array() && groups.size() <= 16, "expected up to 16 cloth hulls");
        for (const auto& group : groups) {
            require(group.is_array() && !group.empty() && group.size() <= 16, "cloth hull needs 1..16 parent joints");
            auto& nodes = next->hulls.emplace_back();
            for (const auto& key : group)
                nodes.push_back(key.get<std::string>());
        }
    }
    require(value.size() == known, "unknown cloth field");
    next->validate();
    spec = std::move(next);
}
Json encode(const std::shared_ptr<const Cloth3D>& spec) {
    if (!spec)
        return false;
    Json result = Json::object();
    textile(*spec, [&](const char* key, const auto& field) { result[key] = encode(field); });
    if (spec->floor)
        result["floor"] = *spec->floor;
    if (!spec->hulls.empty())
        result["hulls"] = spec->hulls;
    for (const auto& c : spec->capsules)
        result["capsules"].push_back(
            {{"a", encode(c.a)}, {"b", encode(c.b)}, {"radius", c.radius}, {"nodeA", c.nodeA}, {"nodeB", c.nodeB}});
    return result;
}

void decode(const Json& source, ParticleFields3D& fields) {
    require(source.is_object() && source.size() <= 64, "expected up to 64 named particle layers");
    ParticleFields3D next;
    for (const auto& [name, data] : source.items()) {
        require(!name.empty() && name.size() <= 128, "expected a particle layer name of 1..128 bytes");
        try {
            ParticleField3D value;
            scene::patch(value, data);
            next.emplace_back(name, std::move(value));
        } catch (const std::exception& ex) {
            throw std::invalid_argument(name + ": " + ex.what());
        }
    }
    fields = std::move(next);
}
Json encode(const ParticleFields3D& values) {
    Json out = Json::object();
    for (const auto& [name, field] : values)
        out[name] = scene::snapshot(field);
    return out;
}

// Each component declares its fields once, for both scene loading and inspection.
struct Reader {
    const Json& object;
    scene::MaterialLibrary* library{};
    template<class T> void operator()(const char* name, T& value) const {
        if (!object.is_object()) throw std::invalid_argument("expected object");
        const auto it = object.find(name);
        if (it == object.end())
            return;
        try {
            if constexpr (std::is_same_v<T, Materials>)
                decode(*it, value, library);
            else
                decode(*it, value);
        } catch (const std::exception& e) {
            throw std::invalid_argument(std::string(name) + ": " + e.what());
        }
    }
};
struct Writer {
    Json& object;
    template<class T> void operator()(const char* name, const T& value) const { object[name] = encode(value); }
};
struct PatchReader;
template<class Archive, class T> void fields(Archive a, T& v) {
    // Only writers may omit neutral values. A patch can enable a component
    // that was absent from the previous snapshot.
    [[maybe_unused]] constexpr bool reading = std::is_same_v<Archive, Reader> || std::is_same_v<Archive, PatchReader>;
    using Type = std::remove_const_t<T>;
    if constexpr (std::is_same_v<Type,Sprite>) {
        a("texture",v.texture); a("size",v.size); a("anchor",v.anchor); a("color",v.color);
        a("layer",v.layer); a("columns",v.columns); a("rows",v.rows); a("frames",v.frames);
        a("frame",v.frame); a("first",v.first); a("fps",v.fps); a("time",v.time);
        a("loop",v.loop); a("flipX",v.flipX); a("flipY",v.flipY);
        // Omit the neutral value so archived snapshots keep their schema.
        if (reading || v.flash != 0)
            a("flash", v.flash);
    } else if constexpr (std::is_same_v<Type,Material3D>) {
        a("albedo",v.albedo); a("normal",v.normal); a("orm",v.orm); a("emissionMap",v.emissionMap);
        a("clearcoatMap", v.clearcoatMap);
        a("clearcoatRoughnessMap", v.clearcoatRoughnessMap);
        a("clearcoatNormal", v.clearcoatNormal);
        a("anisotropyMap", v.anisotropyMap);
        a("clearcoat", v.clearcoat);
        a("clearcoatRoughness", v.clearcoatRoughness);
        a("clearcoatNormalScale", v.clearcoatNormalScale);
        a("anisotropy", v.anisotropy);
        a("anisotropyRotation", v.anisotropyRotation);
        a("sheenColor", v.sheenColor);
        a("sheenColorMap", v.sheenColorMap);
        a("sheenRoughness", v.sheenRoughness);
        a("sheenRoughnessMap", v.sheenRoughnessMap);
        a("ior", v.ior);
        a("refraction", v.refraction);
        a("refractionMap", v.refractionMap);
        a("thickness", v.thickness);
        a("attenuationDistance", v.attenuationDistance);
        a("attenuationColor", v.attenuationColor);
        a("color",v.color); a("emission",v.emission);
        a("uvScale",v.uvScale); a("uvOffset",v.uvOffset); a("scroll",v.scroll);
        a("metallic",v.metallic); a("roughness",v.roughness); a("normalScale",v.normalScale);
        a("occlusion",v.occlusion); a("sway",v.sway); a("transmission",v.transmission); a("pin",v.pin);
        a("mirror",v.mirror);
        a("visible", v.visible);
        // Preserve the artist's controls across a temporary switch to PBR.
        a("shading", v.shading);
        a("shadeMap", v.shadeMap);
        a("shadeRamp", v.shadeRamp);
        a("matcapMap", v.matcapMap);
        a("shadeColor", v.shadeColor);
        a("shadeThreshold", v.shadeThreshold);
        a("shadeSoftness", v.shadeSoftness);
        a("inkColor", v.inkColor);
        a("inkWidth", v.inkWidth);
        a("highlight", v.highlight);
        a("rimLight", v.rimLight);
        a("matcapStrength", v.matcapStrength);
        a("shadowStart", v.shadowStart);
    } else if constexpr (std::is_same_v<Type,AnimationLayer3D>) {
        a("animation",v.animation); a("root",v.root); a("exclude",v.exclude);
        a("time",v.time); a("speed",v.speed); a("weight",v.weight); a("loop",v.loop);
        a("modelSpaceRotation",v.modelSpaceRotation); a("additive",v.additive);
        a("reference",v.reference); a("referenceTime",v.referenceTime);
    } else if constexpr (std::is_same_v<Type,PoseConstraint3D>) {
        a("type",v.type); a("node",v.node); a("target",v.target); a("weight",v.weight);
        a("axis",v.axis); a("limit",v.limit); a("pole",v.pole); a("softness",v.softness);
        a("preserveRotation",v.preserveRotation); a("offset",v.offset);
        if (reading || !v.root.empty())
            a("root", v.root);
        if (reading || !v.joint.empty())
            a("joint", v.joint);
    } else if constexpr (std::is_same_v<Type,MorphWeight3D>) {
        a("node",v.node); a("target",v.target); a("weight",v.weight);
    } else if constexpr (std::is_same_v<Type,Mesh>) {
        a("model",v.model); a("texture",v.texture); a("animation",v.animation); a("color",v.color);
        a("metallic",v.metallic); a("roughness",v.roughness); a("emissive",v.emissive);
        a("time",v.time); a("speed",v.speed); a("castShadow",v.castShadow);
        a("receiveShadow",v.receiveShadow); a("loop",v.loop); a("unlit",v.unlit); a("doubleSided",v.doubleSided);
        if (reading || !v.blendAnimation.empty()) {
            a("blendAnimation",v.blendAnimation); a("blendTime",v.blendTime);
            a("blendWeight",v.blendWeight); a("blendSpeed",v.blendSpeed);
            a("blendLoop",v.blendLoop); a("fadeSeconds",v.fadeSeconds);
        }
        if (reading || !v.lodModel.empty() || v.cullDistance > 0) {
            a("lodModel",v.lodModel); a("lodDistance",v.lodDistance); a("cullDistance",v.cullDistance);
            a("fadeDistance",v.fadeDistance);
        }
        if (reading || !v.materials.empty())
            a("materials", v.materials);
        if (reading || !v.occluders.empty())
            a("occluders", v.occluders);
        if (reading || v.nearFade != 0)
            a("nearFade", v.nearFade);
        if (reading || v.nearFadeHeight != 0)
            a("nearFadeHeight", v.nearFadeHeight);
        if (reading || !v.nearFadeNode.empty())
            a("nearFadeNode", v.nearFadeNode);
        if (reading || v.cutaway)
            a("cutaway", v.cutaway);
        if (reading || !v.layers.empty())
            a("layers", v.layers);
        if (reading || !v.constraints.empty())
            a("constraints", v.constraints);
        if (reading || !v.morphs.empty())
            a("morphs", v.morphs);
        if (reading || !v.nodes.empty())
            a("nodes", v.nodes);
        if (reading || !v.instances.empty())
            a("instances", v.instances);
        if (reading || v.cloth)
            a("cloth", v.cloth);
        if (reading || v.decalMask != 1)
            a("decalMask", v.decalMask);
    } else if constexpr (std::is_same_v<Type, ParticleField3D>) {
        a("texture", v.texture);
        a("box", v.box);
        a("velocity", v.velocity);
        a("variation", v.variation);
        a("acceleration", v.acceleration);
        a("sway", v.sway);
        a("color", v.color);
        a("endColor", v.endColor);
        a("start", v.start);
        a("rate", v.rate);
        a("duration", v.duration);
        a("life", v.life);
        a("lifeSpread", v.lifeSpread);
        a("speed", v.speed);
        a("drag", v.drag);
        a("frequency", v.frequency);
        a("size", v.size);
        a("endSize", v.endSize);
        a("sizeSpread", v.sizeSpread);
        a("rotation", v.rotation);
        a("spin", v.spin);
        a("stretch", v.stretch);
        a("glow", v.glow);
        a("fadeIn", v.fadeIn);
        a("fadeOut", v.fadeOut);
        a("softDistance", v.softDistance);
        a("frameRate", v.frameRate);
        a("columns", v.columns);
        a("rows", v.rows);
        a("frames", v.frames);
        a("seed", v.seed);
        a("burst", v.burst);
        a("prewarm", v.prewarm);
        a("randomRotation", v.randomRotation);
    } else if constexpr (std::is_same_v<Type, Decal3D>) {
        a("texture", v.texture);
        a("normalMap", v.normalMap);
        a("orm", v.orm);
        a("color", v.color);
        a("paint", v.paint);
        a("normalScale", v.normalScale);
        a("emissive", v.emissive);
        a("metallic", v.metallic);
        a("roughness", v.roughness);
        a("angle", v.angle);
        a("fade", v.fade);
        a("mask", v.mask);
        a("priority", v.priority);
    } else if constexpr (std::is_same_v<Type, Light3D>) {
        a("color",v.color); a("intensity",v.intensity); a("range",v.range);
        a("cone",v.cone); a("softness",v.softness);
        a("shadows",v.shadows); a("cookie",v.cookie); a("priority",v.priority); a("scatter",v.scatter);
        a("sourceRadius", v.sourceRadius);
    } else if constexpr (std::is_same_v<Type, Probe3D>) {
        a("map",v.map); a("intensity",v.intensity); a("size",v.size);
        a("fade",v.fade); a("priority",v.priority); a("projected",v.projected);
    } else if constexpr (std::is_same_v<Type, Emitter3D>) {
        a("file",v.file); a("gain",v.gain); a("range",v.range); a("rate",v.rate); a("send",v.send);
        a("radius",v.radius); a("priority",v.priority); a("mask",v.mask); a("enabled",v.enabled);
    } else if constexpr (std::is_same_v<Type, AcousticZone>) {
        a("size",v.size); a("fade",v.fade); a("dry",v.dry); a("priority",v.priority);
        a("reverb",v.reverb); a("enabled",v.enabled);
    } else if constexpr (std::is_same_v<Type, Reverb>) {
        a("gain",v.gain); a("decay",v.decay); a("hfRatio",v.hfRatio); a("preDelay",v.preDelay);
    } else if constexpr (std::is_same_v<Type, Body2D> || std::is_same_v<Type, Body3D>) {
        a("type",v.type); a("shape",v.shape); a("size",v.size); a("offset",v.offset);
        a("velocity",v.velocity); a("restitution",v.restitution); a("friction",v.friction);
        a("density",v.density); a("sensor",v.sensor); a("lockRotation",v.lockRotation);
        if constexpr (std::is_same_v<Type,Body2D>) a("gravityScale",v.gravityScale);
        else {
            a("gravity",v.gravity); a("localOffset",v.localOffset);
            a("angularVelocity", v.angularVelocity);
            a("linearDamping", v.linearDamping);
            a("angularDamping", v.angularDamping);
            a("category", v.category);
            a("mask", v.mask);
            a("model", v.model);
            if (reading || !v.nodes.empty())
                a("nodes", v.nodes);
        }
    } else if constexpr (std::is_same_v<Type, Camera2D>) {
        a("center",v.center); a("zoom",v.zoom);
    } else if constexpr (std::is_same_v<Type, Camera3D>) {
        a("eye",v.eye); a("target",v.target); a("up",v.up); a("fov",v.fov);
        a("height",v.height); a("near",v.nearPlane); a("far",v.farPlane); a("ortho",v.ortho);
        a("focus",v.focus); a("aperture",v.aperture);
        if (reading || v.focusRadius != 0)
            a("focusRadius", v.focusRadius);
        if (reading || v.shutter != 0)
            a("shutter", v.shutter);
    } else if constexpr (std::is_same_v<Type, Environment>) {
        a("sky",v.sky); a("horizon",v.horizon); a("ground",v.ground); a("sun",v.sun);
        a("ambient",v.ambient); a("direction",v.direction); a("intensity",v.intensity);
        a("fogStart",v.fogStart); a("fogEnd",v.fogEnd); a("shadowSize",v.shadowSize); a("shadows",v.shadows);
        a("shadowCascades",v.shadowCascades); a("shadowSoftness",v.shadowSoftness);
        a("shadowCache", v.shadowCache);
        a("pointShadowLimit", v.pointShadowLimit);
        a("exposure",v.exposure); a("bloom",v.bloom);
        a("filmic", v.filmic);
        a("warmth", v.warmth);
        a("tint", v.tint);
        a("contrast", v.contrast);
        a("look", v.look);
        a("lookStrength", v.lookStrength);
        a("bloomThreshold",v.bloomThreshold); a("vignette",v.vignette); a("saturation",v.saturation);
        a("ambientOcclusion",v.ambientOcclusion); a("occlusionRadius",v.occlusionRadius); a("fxaa",v.fxaa);
        a("samples",v.samples);
        a("temporalAA", v.temporalAA);
        a("occlusionCulling", v.occlusionCulling);
        a("horizonOcclusion", v.horizonOcclusion);
        a("adaptiveRays", v.adaptiveRays);
        a("reflections", v.reflections);
        a("reflectionDistance", v.reflectionDistance);
        a("reflectionThickness", v.reflectionThickness);
        a("reflectionRoughness", v.reflectionRoughness);
        a("temporalSharpness", v.temporalSharpness);
        a("renderScale", v.renderScale);
        a("clusterPixels", v.clusterPixels);
        a("clouds",v.clouds); a("cloudScale",v.cloudScale); a("cloudSpeed",v.cloudSpeed);
        a("cloudBands", v.cloudBands); a("cloudShade", v.cloudShade);
        a("rampPhase", v.rampPhase);
        a("stars",v.stars); a("shafts",v.shafts); a("haze",v.haze); a("sunSize",v.sunSize);
        a("mistDensity",v.mistDensity); a("mistHeight",v.mistHeight); a("mistHalfHeight",v.mistHalfHeight);
        a("mistColor",v.mistColor); a("mistSun",v.mistSun);
        a("moon",v.moon); a("nebula",v.nebula); a("aurora",v.aurora);
        a("wind",v.wind);
        if (reading || v.windGust != 0) a("windGust",v.windGust);
        a("ibl",v.ibl); a("iblIntensity",v.iblIntensity); a("iblRotation",v.iblRotation);
        a("iblBackground",v.iblBackground);
        a("irradiance", v.irradiance);
        a("irradianceIntensity", v.irradianceIntensity);
        a("irradianceBlend", v.irradianceBlend);
        a("irradianceBias", v.irradianceBias);
        if (reading || v.diffuseGI)
            a("diffuseGI", v.diffuseGI);
        if (reading || v.caustics)
            a("caustics", v.caustics);
        if (reading || v.autoExposure)
            a("autoExposure", v.autoExposure);
        if (reading || v.atmosphere)
            a("atmosphere", v.atmosphere);
        a("mirrorPoint",v.mirrorPoint); a("mirrorNormal",v.mirrorNormal); a("mirrorScale",v.mirrorScale);
    } else if constexpr (std::is_same_v<Type, Ocean>) {
        a("deep",v.deep); a("shallow",v.shallow); a("foam",v.foam); a("height",v.height);
        a("waveHeight",v.waveHeight); a("waveScale",v.waveScale); a("speed",v.speed);
        a("clarity",v.clarity); a("foamWidth",v.foamWidth); a("reflection",v.reflection);
        a("waveBands", v.waveBands);
        if (reading || !v.pools.empty()) a("pools",v.pools);
    } else if constexpr (std::is_same_v<Type, Particle>) {
        a("position",v.position); a("velocity",v.velocity); a("acceleration",v.acceleration);
        a("size",v.size); a("endSize",v.endSize); a("color",v.color); a("endColor",v.endColor);
        a("life",v.life); a("rotation",v.rotation); a("spin",v.spin); a("texture",v.texture);
        a("in3D",v.in3D); a("glow",v.glow); a("stretch",v.stretch);
        a("drag",v.drag); a("model",v.model); a("aspect",v.aspect);
        a("angles",v.angles); a("angularVelocity",v.angularVelocity);
        a("softDistance", v.softDistance);
        a("columns", v.columns);
        a("rows", v.rows);
        a("frames", v.frames);
        a("frameRate", v.frameRate);
    } else if constexpr (std::is_same_v<Type, Entity>) {
        a("id",v.id); a("parent",v.parent); a("position",v.position); a("rotation",v.rotation);
        if (reading || !v.particles3d.empty())
            a("particles3d", v.particles3d);
        if (reading || !v.parentNode.empty())
            a("parentNode", v.parentNode);
        a("scale",v.scale); a("visible",v.visible); a("properties",v.properties);
    } else if constexpr (std::is_same_v<Type, Solver3D>) {
        a("velocityIterations", v.velocityIterations);
        a("positionIterations", v.positionIterations);
        a("substeps", v.substeps);
    } else if constexpr (std::is_same_v<Type, World>) {
        a("name",v.name); a("gravity2d",v.gravity2d); a("gravity3d",v.gravity3d);
        a("properties",v.properties); a("prefabs",v.prefabs);
    } else
        static_assert(sizeof(T) == 0, "Missing JSON schema");
}
template <class T> void read(const Json& j, const char* name, T& value, scene::MaterialLibrary* library = nullptr) {
    if (!j.contains(name)) return;
    try {
        fields(Reader{j.at(name), library}, value);
    } catch (const std::exception& e) {
        throw std::invalid_argument(std::string(name) + ": " + e.what());
    }
}
template <class T>
void read(const Json& j, const char* name, std::optional<T>& value, scene::MaterialLibrary* library = nullptr) {
    if (j.contains(name))
        read(j, name, value.emplace(), library);
}
template<class T> Json write(const T& value) {
    Json j = Json::object();
    fields(Writer{j},value);
    return j;
}
void loadEntity(Entity& entity, const Json& source, scene::MaterialLibrary& library) {
    fields(Reader{source},entity);
    read(source, "sprite", entity.sprite);
    read(source, "mesh", entity.mesh, &library);
    read(source,"body2d",entity.body2d); read(source,"body3d",entity.body3d);
    read(source,"light",entity.light);
    read(source, "decal", entity.decal);
    read(source,"probe",entity.probe);
}
template<int N> bool finiteVector(const glm::vec<N,float>& v) {
    for (int i=0;i<N;++i) if (!std::isfinite(v[i])) return false;
    return true;
}
using scene::assetPath;
template<class Body> void validateBody(const Entity& e, const Body& b) {
    // Called before mutating either physics world, including for runtime edits.
    auto check=[&](bool ok,const char* why) {
        if (!ok) throw std::invalid_argument(e.id+": "+why);
    };
    check(e.parent.empty(),"physics requires a root entity");
    check(b.type=="dynamic" || b.type=="static" || b.type=="kinematic","unsupported body type");
    check(finiteVector(b.size) && glm::all(glm::greaterThan(b.size,decltype(b.size)(0))),"invalid body size");
    check(finiteVector(e.position) && finiteVector(e.rotation) && finiteVector(b.velocity) &&
          finiteVector(decltype(b.offset)(e.position)+b.offset),"non-finite physics transform or velocity");
    check(b.density>0 && std::isfinite(b.density) && b.restitution>=0 && b.restitution<=1 &&
          b.friction>=0 && std::isfinite(b.friction),"invalid material");
    if constexpr (std::is_same_v<Body,Body2D>) {
        check(b.shape=="box" || b.shape=="circle","expected box or circle");
        check(std::isfinite(b.gravityScale),"non-finite gravity scale");
    } else {
        check(finiteVector(b.localOffset) && finiteVector(e.position+b.displacement(e.rotation)),
              "invalid local physics offset");
        check(finiteVector(b.angularVelocity), "invalid angular velocity");
        check((b.type != "static" && !b.lockRotation) || b.angularVelocity == Vec3(0),
              "angular velocity requires a non-static body with lockRotation=false");
        check(b.linearDamping >= 0 && std::isfinite(b.linearDamping) && b.angularDamping >= 0 &&
                  std::isfinite(b.angularDamping),
              "expected nonnegative damping");
        check(b.shape == "box" || b.shape == "sphere" || b.shape == "capsule" || b.shape == "mesh",
              "expected box, sphere, capsule or mesh");
        if (b.shape=="capsule") check(b.size.y>b.size.x,"capsule height must exceed diameter");
        if (b.shape == "mesh") {
            check(b.type == "static", "mesh colliders must be static");
            check(!b.model.empty() || !e.mesh || e.mesh->instances.empty(),
                  "placements require an explicit collision proxy");
            check(finiteVector(e.scale) && glm::all(glm::greaterThanEqual(glm::abs(e.scale), Vec3(1.e-6f))) &&
                      glm::all(glm::lessThanEqual(glm::abs(e.scale), Vec3(1.e5f))),
                  "mesh collider needs absolute scale between 0.000001 and 100000");
            const auto& model = b.model.empty() && e.mesh ? e.mesh->model : b.model;
            const bool generated = !b.model.empty() && model.starts_with("@") && model.size() > 1;
            check(generated || (assetPath(model) && (model.ends_with(".gltf") || model.ends_with(".glb"))),
                  "mesh collider requires a glTF model or a generated @name");
            check(!generated || b.nodes.empty(), "body3d.nodes requires a glTF collision model");
        } else {
            check(b.model.empty(), "body3d.model requires shape mesh");
            check(b.nodes.empty(), "body3d.nodes requires shape mesh");
        }
    }
}
} // namespace

Color hex(std::string_view rgb, float opacity) {
    if (rgb.starts_with('#')) rgb.remove_prefix(1);
    require(rgb.size()==6 || rgb.size()==8,"expected #RRGGBB or #RRGGBBAA");
    Color c(1);
    for (size_t i=0; i<rgb.size()/2; ++i) {
        const char* start = rgb.data()+2*i;
        unsigned byte{};
        const auto result = std::from_chars(start,start+2,byte,16);
        require(result.ec==std::errc{} && result.ptr==start+2,"invalid color");
        c[int(i)] = float(byte)/255.f;
    }
    c.a *= opacity;
    return c;
}
void Atmosphere3D::validate() const {
    require(std::abs(seaLevel) <= 1.e6f && scale >= .01f && scale <= 1000,
            "atmosphere needs seaLevel within +/-1e6 and scale 0.01..1000");
    require(rayleigh >= 0 && rayleigh <= 8 && mie >= 0 && mie <= 64 && ozone >= 0 && ozone <= 8,
            "atmosphere needs rayleigh, ozone in 0..8 and mie in 0..64");
    require(anisotropy >= 0 && anisotropy <= .95f, "atmosphere anisotropy must be in 0..0.95");
    require(multipleScattering >= 0 && multipleScattering <= 2 && skyLight >= 0 && skyLight <= 16,
            "atmosphere needs multipleScattering in 0..2 and skyLight in 0..16");
}
void AutoExposure::validate() const {
    require(minEV >= -12 && minEV <= maxEV && maxEV <= 12, "autoExposure requires -12 <= minEV <= maxEV <= 12");
    require(low >= 0 && high <= 1 && high - low >= .0099999f,
            "autoExposure requires 0 <= low < high <= 1, at least 0.01 apart");
    require(center >= 0 && center <= 1, "autoExposure center must be 0..1");
    require(toLight >= 0 && toLight <= 60 && toDark >= 0 && toDark <= 60,
            "autoExposure half-lives must be 0..60 seconds");
}
void Caustics3D::validate() const {
    for (int i = 0; i < 3; ++i)
        require(std::abs(center[i]) <= 1.e5f, "invalid caustics center");
    require(radius >= .01f && radius <= 1000, "expected caustics radius in 0.01..1000 metres");
    require(resolution >= 64 && resolution <= 1024 && !(resolution & (resolution - 1)),
            "expected caustics resolution 64, 128, 256, 512 or 1024");
    require(blend >= 0 && blend <= 1, "expected caustics blend in 0..1");
}
size_t DiffuseGI::samples() const {
    size_t count = 1;
    for (int i = 0; i < 3; ++i) {
        require(grid[i] > 0 && grid[i] <= 128 && std::abs(first[i]) <= 1.e5f && spacing[i] >= .025f &&
                    spacing[i] <= 100.f,
                "invalid irradiance grid, origin or spacing");
        count *= grid[i];
    }
    require(count <= limit, "irradiance volume exceeds 8192 samples");
    require(response >= 0 && response <= 2, "expected diffuseGI response in 0..2 seconds");
    require(scroll == "fixed" || scroll == "xz" || scroll == "xyz", "expected diffuseGI scroll fixed, xz or xyz");
    require(period >= 1 && period <= 8, "expected diffuseGI period in 1..8 renders");
    return count;
}
Vec3 Body3D::displacement(Vec3 rotation) const {
    return localOffset==Vec3(0)?offset:offset+glm::quat(glm::radians(rotation))*localOffset;
}
Mat4 Transform::matrix() const {
    return glm::translate(Mat4(1),position) * glm::mat4_cast(glm::quat(glm::radians(rotation)))
           * glm::scale(Mat4(1),scale);
}
Mat4 Camera3D::matrix(float aspect) const {
    const float h = height*.5f;
    const Mat4 projection = ortho ? glm::ortho(-h*aspect,h*aspect,-h,h,nearPlane,farPlane)
                                  : glm::perspective(glm::radians(fov),aspect,nearPlane,farPlane);
    return projection * glm::lookAt(eye,target,up);
}
void AnimationLayer3D::validate() const {
    require(!animation.empty(),"animation layer needs a clip");
    require(weight>=0 && weight<=1 && std::isfinite(speed) && std::isfinite(time) &&
            std::isfinite(referenceTime),"invalid animation layer weight, speed or time");
    require(!modelSpaceRotation || (!root.empty() && !additive),"modelSpaceRotation needs a non-additive root");
    require(additive || reference.empty(),"reference requires an additive layer");
    require(!reference.empty() || referenceTime==0,"referenceTime requires a reference clip");
    require(exclude.size()<=32,"expected up to 32 excluded animation branches");
    for (const auto& node:exclude) require(!node.empty() && node!=root,"invalid excluded animation branch");
}
void MorphWeight3D::validate() const {
    require(!node.empty() && !target.empty() && std::isfinite(weight),"expected a morph node, target and finite weight");
}
void Mesh::morph3D(std::string_view node,std::string_view target,std::optional<float> weight) {
    if (node.empty() || target.empty() || (weight && !std::isfinite(*weight)) || model.starts_with("@"))
        throw std::invalid_argument("morph3D requires a glTF mesh, node, target and finite weight");
    const auto it=std::find_if(morphs.begin(),morphs.end(),[&](const auto& value) {
        return value.node==node && value.target==target;
    });
    if (it==morphs.end()) {
        if (weight) morphs.push_back({std::string(node),std::string(target),*weight});
    } else if (weight) it->weight=*weight;
    else morphs.erase(it);
}
void Mesh::play(std::string clip, bool repeat, float rate) {
    graph.reset();
    if (animation != clip) time = 0;
    animation = std::move(clip); loop = repeat; speed = rate;
    blendAnimation.clear(); blendWeight=fadeSeconds=blendTime=0;
}
void Mesh::crossFade(std::string clip,float seconds,bool repeat,float rate) {
    require(std::isfinite(seconds) && seconds>=0 && std::isfinite(rate),"invalid animation transition");
    graph.reset();
    if (seconds==0 || clip.empty()) { play(std::move(clip),repeat,rate); return; }
    if (clip==blendAnimation) {
        blendLoop=repeat; blendSpeed=rate; fadeSeconds=seconds;
        return;
    }
    if (clip==animation) {
        if (blendAnimation.empty()) { loop=repeat; speed=rate; return; }
        // Reversing an in-progress transition must not pop to a different pose.
        std::swap(animation,blendAnimation); std::swap(loop,blendLoop);
        std::swap(time,blendTime); std::swap(speed,blendSpeed);
        blendWeight=1-blendWeight;
    } else {
        if (blendWeight>=.5f && !blendAnimation.empty()) {
            animation=std::move(blendAnimation); time=blendTime; speed=blendSpeed; loop=blendLoop;
        }
        blendAnimation=std::move(clip); blendTime=blendWeight=0;
    }
    blendLoop=repeat; blendSpeed=rate; fadeSeconds=seconds;
}
void Mesh::advance(float seconds) {
    for (auto& layer:layers) layer.time+=seconds*layer.speed;
    time+=seconds*speed;
    if (blendAnimation.empty()) return;
    blendTime+=seconds*blendSpeed;
    if (fadeSeconds<=0) return;
    blendWeight+=seconds/fadeSeconds;
    if (blendWeight>=1.f-1e-6f) {
        time=blendTime; speed=blendSpeed; loop=blendLoop;
        animation=std::move(blendAnimation); blendAnimation.clear();
        blendTime=blendWeight=fadeSeconds=0;
    }
}
Entity& World::get(const std::string& id) {
    if (auto* e = find(id)) return *e;
    throw std::out_of_range("entity not found: " + id);
}
const Entity& World::get(const std::string& id) const {
    const auto it = objects_.find(id);
    if (it == objects_.end()) throw std::out_of_range("entity not found: " + id);
    return it->second;
}
Entity* World::find(const std::string& id) {
    const auto it = objects_.find(id);
    return it == objects_.end() ? nullptr : &it->second;
}
Entity& World::create(std::string id, std::string prefab) {
    if (!prefab.empty())
        return create(std::move(id), prefab, Json::object());
    require(!id.empty(),"entity id cannot be empty");
    auto [it, added] = objects_.try_emplace(id);
    if (!added)
        throw std::invalid_argument("duplicate entity '" + id + "'");
    it->second.id = std::move(id);
    it->second.instance=nextInstance_++;
    return it->second;
}
Entity& World::create(std::string id, const std::string& prefab, const Json& changes) {
    scene::MaterialLibrary library;
    return spawnPrefab(id, prefab, changes, true, library);
}
Entity& World::spawnPrefab(const std::string& id, const std::string& prefab, const Json& changes, bool validateNow,
                           scene::MaterialLibrary& library) {
    const auto rows = scene::instantiate(prefabs, prefab, id, changes);
    const auto before = nextInstance_;
    size_t added = 0;
    try {
        for (const auto& row : rows) {
            const auto& entityId = row.at("id").get_ref<const std::string&>();
            auto& e = create(entityId);
            ++added;
            loadEntity(e, row, library);
            loadAcoustics(entityId, row);
            if (validateNow) {
                validateEntity(entityId, e);
                require(!e.body2d || !e.body3d, entityId + ": conflicting physics dimensions");
                if (e.body2d)
                    validateBody(e, *e.body2d);
                if (e.body3d)
                    validateBody(e, *e.body3d);
            }
        }
    } catch (...) {
        // A failed spawn must not leave voices, bodies or reused names behind.
        // Only erase keys inserted by this call, never pre-existing children.
        for (size_t i = 0; i < added; ++i) {
            const auto& entityId = rows[i].at("id").get_ref<const std::string&>();
            emitters_.erase(entityId);
            zones_.erase(entityId);
            objects_.erase(entityId);
        }
        nextInstance_ = before;
        throw;
    }
    return get(id);
}
void World::destroy(const std::string& id) {
    if (!find(id)) return;
    std::vector<std::string> pending{id};
    while (!pending.empty()) {
        auto key = std::move(pending.back()); pending.pop_back();
        const auto found = objects_.find(key);
        if (found == objects_.end())
            continue;
        const auto instance = found->second.instance;
        objects_.erase(found);
        std::erase_if(joints_, [&](const auto& entry) {
            const auto& j = entry.second;
            return j.a == key || j.b == key;
        });
        emitters_.erase(key);
        zones_.erase(key);
        loads_.erase(key);
        for (const auto& [child, object] : objects_)
            if (object.parent == key || (instance && object.ownerInstance == instance))
                pending.push_back(child);
    }
}
Mat4 World::matrix(const std::string& id) const {
    return spatial(get(id), false);
}
Vec3 World::localPoint(const std::string& id,Vec3 point) const {
    const auto inv=glm::inverse(matrix(id));
    const auto result=Vec3(inv*Vec4(point,1));
    require(finiteVector(result),id+": invalid point or singular transform");
    return result;
}
Vec3 World::worldPoint(const std::string& id,Vec3 point) const {
    const auto result=Vec3(matrix(id)*Vec4(point,1));
    require(finiteVector(result),id+": invalid point or transform");
    return result;
}
std::pair<bool, bool> World::validatePhysics(bool mount) const {
    if (!finiteVector(gravity2d) || !finiteVector(gravity3d)) throw std::invalid_argument("invalid world gravity");
    require(solver3d.velocityIterations >= 1 && solver3d.velocityIterations <= 64 && solver3d.positionIterations >= 1 &&
                solver3d.positionIterations <= 64,
            "solver3d iterations must be 1..64");
    require(solver3d.substeps >= 1 && solver3d.substeps <= 8, "solver3d substeps must be 1..8");
    bool plane = false, space = false;
    for (const auto& [id,e] : objects_) {
        if (e.body2d && e.body3d) throw std::invalid_argument(id+": conflicting physics dimensions");
        if (e.body2d) {
            plane = true;
            validateBody(e, *e.body2d);
        }
        if (e.body3d) {
            space = true;
            validateBody(e, *e.body3d);
            if (mount && e.body3d->shape == "mesh")
                collisionMesh(e);
        }
    }
    for (const auto& [id, joint] : joints_)
        validateJoint(id, joint);
    return {plane, space};
}
namespace {
void validateComponent(const Camera3D& c) {
    require(c.focus>=0 && c.focus<=1.e6f && c.aperture>=0 && c.aperture<=256,
            "camera3d focus must be 0..1000000 m and aperture 0..256 mm");
    require(c.focusRadius >= 0 && c.focusRadius <= 1.e6f, "camera3d focusRadius must be 0..1000000 m");
    require(c.shutter >= 0 && c.shutter <= 360, "camera3d shutter must be 0..360 degrees");
    require(c.nearPlane>0 && c.farPlane>c.nearPlane && c.fov>0 && c.fov<179 && c.height>0 &&
            glm::length(glm::cross(c.target-c.eye,c.up))>1e-6f,"invalid camera3d projection or view");
}
void validateComponent(const Material3D& m) {
    const auto unit=[](float x){ return x>=0 && x<=1; };
    const auto factor=[&](float x){ return x==-1 || unit(x); };
    require(unit(m.color.r) && unit(m.color.g) && unit(m.color.b) && unit(m.color.a),"invalid material tint");
    require(finiteVector(m.emission) && glm::all(glm::greaterThanEqual(m.emission,Vec3(0))),"invalid emission");
    require(finiteVector(m.uvScale) && finiteVector(m.uvOffset) && finiteVector(m.scroll),"invalid UV transform");
    require(factor(m.metallic) && factor(m.roughness) && factor(m.occlusion) &&
            (m.normalScale==-1 || (m.normalScale>=0 && std::isfinite(m.normalScale))),"invalid material factor");
    require(unit(m.transmission) && m.sway>=0 && std::isfinite(m.sway),"invalid transmission or sway");
    require(unit(m.mirror),"mirror strength must be in [0,1]");
    const auto rgba = [&](Color c) { return unit(c.r) && unit(c.g) && unit(c.b) && unit(c.a); };
    require(m.shading == "pbr" || m.shading == "cel" || m.shading == "skin" || m.shading == "face" ||
                m.shading == "hair" || m.shading == "eye" || m.shading == "foliage",
            "expected shading pbr, cel, skin, face, hair, eye or foliage");
    require(rgba(m.shadeColor) && rgba(m.inkColor), "invalid shadeColor or inkColor");
    require(m.shadeThreshold >= -1 && m.shadeThreshold <= 1 && unit(m.shadeSoftness),
            "expected shadeThreshold in [-1,1] and shadeSoftness in [0,1]");
    require(m.inkWidth >= 0 && m.inkWidth <= 4 && m.rimLight >= 0 && m.rimLight <= 4 &&
                m.highlight >= 0 && m.highlight <= 4 && m.matcapStrength >= 0 && m.matcapStrength <= 4,
            "expected inkWidth, rimLight, highlight and matcapStrength in [0,4]");
    require(m.shadowStart >= 0 && m.shadowStart <= 2, "expected shadowStart in [0,2] metres");
    require(
        factor(m.clearcoat) && factor(m.clearcoatRoughness) &&
            (m.clearcoatNormalScale == -1 || (m.clearcoatNormalScale >= 0 && std::isfinite(m.clearcoatNormalScale))),
        "invalid clearcoat factor");
    require(factor(m.anisotropy) && std::isfinite(m.anisotropyRotation), "invalid anisotropy");
    const auto sheen = m.sheenColor;
    require(factor(m.sheenRoughness) && (sheen == Vec3(-1) || (unit(sheen.r) && unit(sheen.g) && unit(sheen.b))),
            "invalid sheen color or roughness");
    require(m.ior == -1 || (m.ior >= 1 && std::isfinite(m.ior)), "expected an index of refraction >= 1");
    require(factor(m.refraction), "invalid refraction factor");
    const auto distance = [](float d) { return d == -1 || (d >= 0 && std::isfinite(d)); };
    require(distance(m.thickness) && distance(m.attenuationDistance), "invalid thickness or attenuation distance");
    const auto color = m.attenuationColor;
    require(color == Vec3(-1) || (unit(color.r) && unit(color.g) && unit(color.b)), "invalid attenuation color");
    for (const auto* texture : m.textures()) {
        if (texture->empty())
            continue;
        const auto ext = assetExtension(*texture);
        require(assetPath(*texture) && (ext == ".png" || ext == ".jpg" || ext == ".jpeg"),
                "expected a material image (PNG or JPEG under assets/)");
    }
}
bool probePath(std::string_view path) { return assetPath(path) && path.ends_with(".ibl"); }
void validateComponent(const Emitter3D& e) {
    audio::validateClipPath(e.file);
    require(e.gain>=0 && e.gain<=1 && e.send>=0 && e.send<=1 && e.rate>=.25f && e.rate<=4,
            "invalid emitter gain, send or rate");
    require(e.range>0 && std::isfinite(e.range) && e.radius>=0 && std::isfinite(e.radius) &&
            e.priority>=-32768 && e.priority<=32767,"invalid emitter range, radius or priority");
}
void validateComponent(const Reverb& r) {
    require(r.gain>=0 && r.gain<=1 && r.decay>=.2f && r.decay<=6 &&
            r.hfRatio>=.1f && r.hfRatio<=1 && r.preDelay>=0 && r.preDelay<=.12f,
            "invalid reverb gain, decay, hfRatio or preDelay");
}
void validateComponent(const AcousticZone& z) {
    require(finiteVector(z.size) && glm::all(glm::greaterThan(z.size,Vec3(0))) &&
            std::isfinite(z.fade) && z.fade>=0 && z.dry>=0 && z.dry<=1 &&
            z.priority>=-32768 && z.priority<=32767,"invalid acoustic zone box, fade, dry gain or priority");
    validateComponent(z.reverb);
}
void validateComponent(const ParticleField3D& p) {
    const auto unit = [](float x) { return x >= 0 && x <= 1; };
    const auto bounded = [](const Vec3& x) { return glm::all(glm::lessThanEqual(glm::abs(x), Vec3(100000.f))); };
    const auto color = [&](Color c) { return unit(c.r) && unit(c.g) && unit(c.b) && unit(c.a); };
    require(color(p.color) && color(p.endColor), "expected particle colors in [0,1]");
    require(bounded(p.box) && bounded(p.variation) && bounded(p.velocity) && bounded(p.acceleration) &&
                bounded(p.sway) && glm::all(glm::greaterThanEqual(p.box, Vec3(0))) &&
                glm::all(glm::greaterThanEqual(p.variation, Vec3(0))),
            "invalid particle field box, variation or motion");
    require(std::abs(p.start) <= 1e9 && p.rate >= 0 && p.rate <= 1048576 && p.burst >= 0 && p.burst <= 1048576 &&
                p.duration >= 0 && p.duration <= 1e9 && p.life > 0 && p.life <= 120 && unit(p.lifeSpread) &&
                std::ceil(double(p.rate) * std::min(p.life, p.prewarm || !p.duration ? p.life : p.duration)) +
                        p.burst <=
                    1048576,
            "invalid particle timing or more than 1048576 candidates");
    require(p.speed >= 0 && p.speed <= 100000 && p.drag >= 0 && p.drag <= 1000 && p.frequency >= 0 &&
                p.frequency <= 1000 && p.size >= 0 && p.size <= 10000 && p.endSize >= 0 && p.endSize <= 10000 &&
                unit(p.sizeSpread) && std::abs(p.rotation) <= 1e6 && std::abs(p.spin) <= 1e6 && p.stretch >= 0 &&
                p.stretch <= 120 && p.glow >= 0 && p.glow <= 1024 && unit(p.fadeIn) && unit(p.fadeOut),
            "invalid particle field appearance");
    require(p.softDistance >= 0 && p.softDistance <= 10000 && p.frameRate >= 0 && p.frameRate <= 1000 &&
                p.columns >= 1 && p.columns <= 256 && p.rows >= 1 && p.rows <= 256 && p.frames >= 0 &&
                p.frames <= p.columns * p.rows,
            "invalid particle softness, frame count, grid or frame rate");
    const auto ext = assetExtension(p.texture);
    if (!p.texture.empty())
        require(assetPath(p.texture) && (ext == ".png" || ext == ".jpg" || ext == ".jpeg"),
                "expected a particle image (PNG or JPEG under assets/)");
    else
        require(p.columns == 1 && p.rows == 1 && p.frames == 0 && p.frameRate == 0,
                "animated particles need a texture");
}
void validateComponent(const Decal3D& d) {
    const auto unit = [](float x) { return x >= 0 && x <= 1; };
    require(unit(d.color.r) && unit(d.color.g) && unit(d.color.b) && unit(d.color.a) && unit(d.paint),
            "invalid decal tint or paint");
    require((d.metallic == -1 || unit(d.metallic)) && (d.roughness == -1 || unit(d.roughness)) && d.normalScale >= 0 &&
                d.normalScale <= 8 && d.emissive >= 0 && d.emissive <= 128,
            "invalid decal surface");
    require(d.angle > 0 && d.angle <= 180 && d.fade >= 0 && d.fade <= .5f && d.priority >= -32768 &&
                d.priority <= 32767,
            "invalid decal angle, fade or priority");
    for (const auto* image : d.textures()) {
        if (image->empty())
            continue;
        const auto ext = assetExtension(*image);
        require(assetPath(*image) && (ext == ".png" || ext == ".jpg" || ext == ".jpeg"),
                "expected a decal image (PNG or JPEG under assets/)");
    }
}
void validateComponent(const Probe3D& p) {
    require(probePath(p.map),"expected a baked assets/*.ibl probe");
    require(p.intensity>=0 && p.fade>=0 && std::isfinite(p.intensity+p.fade) &&
            p.priority>=-32768 && p.priority<=32767 && finiteVector(p.size) &&
            glm::all(glm::greaterThan(p.size,Vec3(0))),"invalid probe box, priority, fade or intensity");
}
void validateComponent(const Environment& environment) {
    if (environment.diffuseGI)
        environment.diffuseGI->samples();
    if (environment.caustics)
        environment.caustics->validate();
    if (environment.atmosphere)
        environment.atmosphere->validate();
    if (environment.autoExposure)
        environment.autoExposure->validate();
    require(environment.shadowSize>0 && glm::length(environment.direction)>1e-6f &&
            environment.fogEnd>environment.fogStart,"invalid shadow size, sun direction or fog range");
    const auto& env=environment;
    require(env.mirrorScale>=0 && env.mirrorScale<=1 && finiteVector(env.mirrorPoint) &&
            finiteVector(env.mirrorNormal) && glm::length(env.mirrorNormal)>1.e-6f,
            "invalid mirror plane or render scale");
    require(env.ibl.empty() || probePath(env.ibl),"expected a baked assets/*.ibl environment");
    require(env.irradiance.empty() || (assetPath(env.irradiance) && env.irradiance.ends_with(".irradiance")),
            "expected a baked assets/*.irradiance volume");
    require(env.irradianceIntensity >= 0 && env.irradianceIntensity <= 64 && env.irradianceBlend >= 0 &&
                env.irradianceBlend <= 1 && env.irradianceBias >= 0 && env.irradianceBias <= .5f,
            "invalid irradiance intensity, blend or normal bias");
    require(env.look.empty() || (assetPath(env.look) && env.look.ends_with(".look")),
            "expected a baked assets/*.look color volume");
    require(env.warmth >= -1 && env.warmth <= 1 && env.tint >= -1 && env.tint <= 1,
            "warmth and tint must be in [-1,1]");
    require(env.contrast >= .25f && env.contrast <= 2, "contrast must be in [0.25,2]");
    require(env.lookStrength >= 0 && env.lookStrength <= 1, "lookStrength must be in [0,1]");
    require(env.iblIntensity>=0 && std::isfinite(env.iblIntensity) && std::isfinite(env.iblRotation) &&
            env.iblBackground>=0 && env.iblBackground<=1,"invalid probe intensity, rotation or background");
    require(env.shadowCascades>=1 && env.shadowCascades<=3,"shadowCascades must be 1..3");
    require(env.pointShadowLimit >= 0 && env.pointShadowLimit <= 8, "pointShadowLimit must be 0..8");
    require(env.samples==1 || env.samples==2 || env.samples==4,"samples must be 1, 2 or 4");
    require(env.shadowSoftness>=0 && env.shadowSoftness<=1,"shadowSoftness must be in [0,1]");
    require(env.temporalSharpness >= 0 && env.temporalSharpness <= 1, "temporalSharpness must be in [0,1]");
    require(env.renderScale >= .5f && env.renderScale <= 1, "renderScale must be in [0.5,1]");
    require(env.clusterPixels >= 0 && env.clusterPixels <= 16, "clusterPixels must be in [0,16]");
    require(env.reflections >= 0 && env.reflections <= 1 && env.reflectionRoughness >= .1f &&
                env.reflectionRoughness <= 1 && env.reflectionDistance > 0 && std::isfinite(env.reflectionDistance) &&
                env.reflectionThickness > 0 && std::isfinite(env.reflectionThickness),
            "invalid dynamic reflection settings");
    require(env.moon>=0 && env.moon<=1 && env.nebula>=0 && env.aurora>=0,"invalid night sky");
    require(finiteVector(env.wind),"invalid wind");
    require(env.windGust>=0 && env.windGust<=1,"expected windGust in [0,1]");
    require(env.mistDensity>=0 && std::isfinite(env.mistDensity) && std::isfinite(env.mistHeight) &&
            env.mistHalfHeight>=.001f && std::isfinite(env.mistHalfHeight) &&
            env.mistSun>=0 && env.mistSun<=1 && finiteVector(env.mistColor),"invalid height fog");
    require(env.exposure>=-12 && env.exposure<=12 && env.bloom>=0 && env.bloomThreshold>=0 &&
            env.vignette>=0 && env.vignette<=1 && env.saturation>=0 &&
            env.ambientOcclusion>=0 && env.ambientOcclusion<=1 && env.occlusionRadius>0,
            "invalid exposure, bloom, vignette, saturation or ambient occlusion");
    require(env.cloudBands >= 0 && env.cloudBands <= 1 &&
                glm::all(glm::greaterThanEqual(env.cloudShade, Color(0))) &&
                glm::all(glm::lessThanEqual(env.cloudShade, Color(1))),
            "expected cloudBands in [0,1] and a cloudShade color");
    require(env.rampPhase >= 0 && env.rampPhase <= 1, "expected rampPhase in [0,1]");
    require(env.clouds>=0 && env.clouds<=1 && env.cloudScale>0 && env.stars>=0 && env.shafts>=0 &&
            env.haze>=0 && env.sunSize>0 && env.intensity>=0,"invalid atmosphere or sunlight");
}
void validateComponent(const Ocean& ocean) {
    require(ocean.pools.size()<=Ocean::maxPools,"too many water pools");
    for (const auto& p:ocean.pools)
        require(finiteVector(p.center) && finiteVector(p.radii) && p.radii.x>0 && p.radii.y>0 &&
                p.waveHeight>=0 && p.waveScale>0 && p.clarity>0 && p.foamWidth>=0,
                "invalid pool dimensions or surface parameters");
    require(ocean.waveBands >= 0 && ocean.waveBands <= 1, "expected waveBands in [0,1]");
    require(ocean.waveHeight>=0 && ocean.waveScale>0 && ocean.clarity>0 && ocean.foamWidth>=0 &&
                       ocean.reflection>=0 && ocean.reflection<=1,"invalid ocean surface parameters");
}
void validateComponent(const Light3D& l) {
    require(l.range > 0 && l.intensity >= 0 && l.cone >= 0 && l.cone < 90 && l.softness >= 0 && l.softness <= 1 &&
                l.priority >= -32768 && l.priority <= 32767 && l.scatter >= 0 && std::isfinite(l.scatter) &&
                l.sourceRadius >= 0 && std::isfinite(l.sourceRadius),
            "invalid local light or priority");
    require((!l.shadows && l.cookie.empty()) || (l.range >= .01f && (l.cone == 0 || l.cone >= .1f)),
            "projected lights need a point or spot cone >= 0.1 degrees and range >= 0.01");
    if (!l.cookie.empty()) {
        require(l.cone >= .1f, "a light cookie requires a spotlight");
        require(assetPath(l.cookie), "expected an assets/ light cookie");
        const auto ext = assetExtension(l.cookie);
        require(ext == ".png" || ext == ".jpg" || ext == ".jpeg", "expected a PNG or JPEG light cookie");
    }
}
void validateComponent(const AnimationLayer3D& layer) { layer.validate(); }
void validateComponent(const PoseConstraint3D& control) { control.validate(); }
void validateComponent(const MorphWeight3D& morph) { morph.validate(); }
void validateComponent(const Particle& p) {
    require(p.life>0 && p.size>=0 && p.endSize>=0 && p.glow>=0 && p.stretch>=0,
            "invalid particle lifetime, size, glow or stretch");
    require(p.drag>=0 && p.drag<=1000,"invalid particle drag");
    require(p.softDistance >= 0 && p.softDistance <= 10000 && p.frameRate >= 0 && p.frameRate <= 1000 &&
                p.columns >= 1 && p.columns <= 256 && p.rows >= 1 && p.rows <= 256 && p.frames >= 0 &&
                p.frames <= p.columns * p.rows,
            "invalid particle softness, frame count, grid or frame rate");
    const bool sheet = p.columns > 1 || p.rows > 1 || p.frameRate > 0 || p.frames > 0;
    require(!sheet || (p.in3D && !p.texture.empty()), "animated particles need a 3D billboard and texture");
    require(!p.softDistance || (p.in3D && p.model.empty()), "softDistance needs a 3D billboard");
    require(p.model.empty() || (p.in3D && p.texture.empty() && glm::all(glm::greaterThan(p.aspect,Vec3(0)))),
            "a mesh particle needs in3D, positive aspect and no texture");
}
struct PatchReader {
    const Json& source;
    size_t& read;
    template<class T> void operator()(const char* key,T& value) const {
        if (!source.contains(key)) return;
        Reader{source}(key,value);
        ++read;
    }
};
} // namespace

namespace scene {
template<class T> Json snapshot(const T& value) { return write(value); }
template<class T> void patch(T& value,const Json& changes) {
    require(changes.is_object(),"component patch must be an object");
    auto candidate=value;
    size_t read=0;
    fields(PatchReader{changes,read},candidate);
    if (read!=changes.size()) {
        const auto keys=write(value);
        for (const auto& [key,v]:changes.items())
            require(keys.contains(key),"unknown component field: "+key);
    }
    validateComponent(candidate);
    if constexpr (std::is_same_v<T,Ocean>) {
        if (changes.contains("pools")) candidate.ripples.clear();
    }
    value=std::move(candidate);
}
template Json snapshot(const Camera3D&);
template void patch(Camera3D&,const Json&);
template Json snapshot(const Environment&);
template void patch(Environment&,const Json&);
template Json snapshot(const Ocean&);
template void patch(Ocean&,const Json&);
template Json snapshot(const Light3D&);
template void patch(Light3D&,const Json&);
template Json snapshot(const Probe3D&);
template void patch(Probe3D&,const Json&);
template Json snapshot(const Decal3D&);
template Json snapshot(const ParticleField3D&);
template void patch(ParticleField3D&, const Json&);
template void patch(Decal3D&, const Json&);
template Json snapshot(const Reverb&);
template void patch(Reverb&,const Json&);
template Json snapshot(const Emitter3D&);
template void patch(Emitter3D&,const Json&);
template Json snapshot(const AcousticZone&);
template void patch(AcousticZone&,const Json&);
template Json snapshot(const Material3D&);
template void patch(Material3D&,const Json&);
template Json snapshot(const AnimationLayer3D&);
template void patch(AnimationLayer3D&,const Json&);
template Json snapshot(const PoseConstraint3D&);
template void patch(PoseConstraint3D&,const Json&);
template Json snapshot(const MorphWeight3D&);
template void patch(MorphWeight3D&,const Json&);
template Json snapshot(const Particle&);
template void patch(Particle&,const Json&);
void MaterialLibrary::apply(Material3D& value, const Json& changes) {
    const auto it = changes.find("source");
    if (it == changes.end())
        return patch(value, changes);
    const auto& path = it->get_ref<const std::string&>();
    require(assetPath(path) && path.ends_with(".material.json"), "expected assets/*.material.json");
    auto found = sources_.find(path);
    if (found == sources_.end()) {
        require(bool(read_), "missing material loader for " + path);
        try {
            Material3D base;
            const auto doc = read_(path);
            require(!doc.contains("source"), "a material asset cannot reference another material");
            patch(base, doc);
            base.sourceFile = path;
            found = sources_.emplace(path, std::move(base)).first;
        } catch (const std::exception& e) {
            throw std::invalid_argument(path + ": " + e.what());
        }
    }
    if (changes.size() == 1) {
        value = found->second;
        return;
    }
    auto overrides = changes;
    overrides.erase("source");
    auto candidate = found->second;
    patch(candidate, overrides);
    value = std::move(candidate);
}
void MaterialLibrary::freeze(Json& node) {
    if (node.contains("mesh") && node.at("mesh").contains("materials")) {
        for (auto& [slot, props] : node.at("mesh").at("materials").items()) {
            if (!props.contains("source"))
                continue;
            Material3D value;
            apply(value, props);
            props = snapshot(value);
        }
    }
    if (node.contains("children"))
        for (auto& child : node.at("children"))
            freeze(child);
}
} // namespace scene
void World::setEmitter3D(const std::string& id,std::optional<Emitter3D> value) {
    get(id);
    if (!value) { emitters_.erase(id); return; }
    validateComponent(*value);
    require(emitters_.size()<maxEmitters3D || emitters_.contains(id),"at most 256 3D emitters");
    emitters_.insert_or_assign(id,std::move(*value));
}
void World::setAcousticZone(const std::string& id,std::optional<AcousticZone> value) {
    get(id);
    if (!value) { zones_.erase(id); return; }
    validateComponent(*value);
    require(zones_.size()<maxAcousticZones || zones_.contains(id),"at most 64 acoustic zones");
    zones_.insert_or_assign(id,std::move(*value));
}
void World::loadAcoustics(const std::string& id,const Json& source) {
    if (source.contains("emitter3d")) {
        Emitter3D value;
        scene::patch(value,source.at("emitter3d"));
        setEmitter3D(id,std::move(value));
    }
    if (source.contains("acousticZone")) {
        AcousticZone value;
        scene::patch(value,source.at("acousticZone"));
        setAcousticZone(id,std::move(value));
    }
}
void World::validate() const {
    require(!name.empty(),"scene name required");
    require(properties.is_object() && prefabs.is_object(),"properties and prefabs must be objects");
    require(camera2d.zoom>0,"camera2d.zoom must be positive");
    validatePhysics();
    validateComponent(camera3d);
    validateComponent(environment);
    if (ocean) validateComponent(*ocean);
    for (const auto& [id, e] : objects_)
        validateEntity(id, e);
}
void World::validateEntity(const std::string& id, const Entity& e) const {
    if (id != e.id || id.empty())
        throw std::invalid_argument("invalid entity id: " + id);
    // Construct per-entity diagnostics only on failure. Large scenes are
    // validated once on decode and again after the game start hook.
    const auto check = [&](bool ok, const char* reason) {
        if (!ok)
            throw std::invalid_argument(id + ": " + reason);
    };
    check(e.properties.is_object(), "properties must be an object");
    if (!e.particles3d.empty()) {
        check(e.particles3d.size() <= 64, "at most 64 particle layers");
        std::set<std::string_view> seen;
        for (const auto& [name, field] : e.particles3d) {
            check(!name.empty() && name.size() <= 128 && seen.insert(name).second,
                  "invalid or duplicate particle layer name");
            try {
                validateComponent(field);
            } catch (const std::invalid_argument& ex) {
                throw std::invalid_argument(id + ".particles3d." + name + ": " + ex.what());
            }
        }
    }
    if (!e.parent.empty() || !e.parentNode.empty())
        spatial(e, sockets_.expired());
    if (e.mesh) {
        const auto& m = *e.mesh;
        check(!m.model.empty(), "mesh has no model");
        m.nodes.validate(m.model, m.lodModel);
        if (m.cloth) {
            m.cloth->validate();
            const auto& proxy = m.cloth->proxy;
            check(proxy.empty() || (assetPath(proxy) && (proxy.ends_with(".glb") || proxy.ends_with(".gltf"))),
                  "cloth proxy must be a glTF model in assets/");
            check(!m.model.starts_with("@") && m.animation.empty() && m.blendAnimation.empty() && m.instances.empty() &&
                      m.lodModel.empty() && m.nodes.empty() && m.layers.empty() && m.constraints.empty() &&
                      m.morphs.empty(),
                  "cloth requires one static glTF surface");
            check(m.cloth->hulls.empty() || !e.parent.empty(), "cloth hulls require a parent");
            for (const auto& cap : m.cloth->capsules)
                check((cap.nodeA.empty() && cap.nodeB.empty()) || !e.parent.empty(),
                      "cloth capsule joint requires a parent");
        }
        if (!m.instances.empty()) {
            check(assetPath(m.instances) && m.instances.ends_with(".instances"),
                  "expected an assets/*.instances placement file");
            check(m.animation.empty() && m.blendAnimation.empty() && m.layers.empty() && m.constraints.empty() &&
                      m.morphs.empty() && m.occluders.empty(),
                  "placements require a static mesh without animation or occluder capsules");
            check(m.color.a == 1, "placements require an opaque mesh tint");
        }
        if (!m.morphs.empty()) {
            check(!m.model.starts_with("@"), "morphs need a glTF model");
            std::set<std::pair<std::string, std::string>> used;
            for (const auto& v : m.morphs) {
                v.validate();
                check(used.emplace(v.node, v.target).second, "duplicate morph override");
            }
        }
        check(m.layers.size() <= AnimationLayer3D::limit && (m.layers.empty() || !m.model.starts_with("@")),
              "expected up to 12 animation layers on a glTF model");
        for (const auto& layer : m.layers) {
            try {
                layer.validate();
            } catch (const std::exception& err) {
                throw std::invalid_argument(id + ": " + err.what());
            }
        }
        check(m.constraints.size() <= 16 && (m.constraints.empty() || !m.model.starts_with("@")),
              "expected up to 16 pose constraints on a glTF model");
        for (const auto& control : m.constraints) {
            try {
                control.validate();
            } catch (const std::exception& err) {
                throw std::invalid_argument(id + ": " + err.what());
            }
        }
        check(m.nearFade >= 0 && std::isfinite(m.nearFade), "invalid mesh nearFade");
        check(m.nearFadeHeight >= 0 && std::isfinite(m.nearFadeHeight) &&
                  (!m.nearFadeHeight || m.instances.empty()),
              "nearFadeHeight requires a nonnegative height and an individual mesh");
        check(m.nearFadeNode.empty() || (m.nearFadeHeight > 0 && m.nearFadeNode != "*" &&
              m.nearFadeNode.find('\0') == std::string::npos), "nearFadeNode requires an axis and a node name");
        check(m.occluders.size() <= 64, "too many indirect shadow capsules");
        for (const auto& v : m.occluders)
            check(finiteVector(v.a) && finiteVector(v.b) && v.radius > 0 && std::isfinite(v.radius) &&
                      v.strength >= 0 && v.strength <= 1,
                  "invalid indirect shadow capsule");
        check(m.blendWeight >= 0 && m.blendWeight <= 1 && m.fadeSeconds >= 0 &&
                  (!m.blendAnimation.empty() || (m.blendWeight == 0 && m.fadeSeconds == 0)),
              "invalid clip blend");
        check(m.cullDistance >= 0 && m.lodDistance >= 0 && m.fadeDistance >= 0 &&
                  (m.lodModel.empty() == (m.lodDistance == 0)) &&
                  (m.cullDistance == 0 || m.cullDistance > m.lodDistance),
              "invalid mesh LOD distances");
        for (const auto& [slot, surface] : m.materials) {
            check(!slot.empty(), "missing material name");
            check(m.instances.empty() || surface.color.a == 1, "placements require opaque material tints");
            try {
                validateComponent(surface);
            } catch (const std::exception& err) {
                throw std::invalid_argument(id + "." + slot + ": " + err.what());
            }
        }
    }
    if (e.light) {
        try {
            validateComponent(*e.light);
        } catch (const std::invalid_argument& error) {
            throw std::invalid_argument(id + ": " + error.what());
        }
    }
    if (e.decal) {
        try {
            validateComponent(*e.decal);
        } catch (const std::invalid_argument& error) {
            throw std::invalid_argument(id + ": " + error.what());
        }
    }
    if (e.probe) {
        try {
            validateComponent(*e.probe);
        } catch (const std::invalid_argument& error) {
            throw std::invalid_argument(id + ": " + error.what());
        }
    }
    if (e.sprite) {
        const auto& s = *e.sprite;
        check(s.flash >= 0 && s.flash <= 1, "sprite flash must be in [0,1]");
        check(s.size.x > 0 && s.size.y > 0 && s.columns > 0 && s.rows > 0 && s.first >= 0 && s.frames > 0 &&
                  int64_t(s.frames) + s.first <= int64_t(s.columns) * s.rows && s.frame >= 0 && s.frame < s.frames &&
                  s.fps >= 0,
              "invalid sprite/atlas");
    }
}
World World::fromJson(const Json& description, const DocumentLoader& readAsset) {
    World w;
    fields(Reader{description},w);
    scene::resolvePrefabs(w.prefabs, readAsset);
    scene::MaterialLibrary library(readAsset);
    read(description,"camera2d",w.camera2d); read(description,"camera3d",w.camera3d);
    read(description,"environment",w.environment);
    read(description,"ocean",w.ocean);
    read(description, "solver3d", w.solver3d);
    const auto& entities = description.at("entities");
    require(entities.is_array(),"scene entities must be an array");
    for (const auto& source : entities) {
        const auto id = source.at("id").get<std::string>();
        try {
            if (source.contains("prefab")) {
                const auto name = source.at("prefab").get<std::string>();
                auto changes = source;
                changes.erase("prefab");
                changes.erase("id");
                w.spawnPrefab(id, name, changes, false, library);
            } else {
                require(!source.contains("children") && !source.contains("source"),
                        "declare child hierarchies and sources in scene prefabs");
                loadEntity(w.create(id), source, library);
                w.loadAcoustics(id, source);
            }
        }
        catch (const std::exception& e) { throw std::invalid_argument("entity '" + id + "': " + e.what()); }
    }
    // Resolve authored instance patches before freezing runtime templates.
    // Changing the source on one instance must not retain the old base.
    for (auto& [name, row] : w.prefabs.items()) {
        try {
            library.freeze(row);
        } catch (const std::exception& e) {
            throw std::invalid_argument("prefab '" + name + "': " + e.what());
        }
    }
    if (description.contains("joints3d"))
        w.loadJoints(description.at("joints3d"));
    w.validate();
    return w;
}
Json scene::worldHeader(const World& world) {
    Json j = write(world);
    j["camera2d"] = write(world.camera2d);
    j["camera3d"] = write(world.camera3d);
    j["environment"] = write(world.environment);
    if (world.ocean)
        j["ocean"] = write(*world.ocean);
    j["solver3d"] = write(world.solver3d);
    for (const auto& [id, joint] : world.joints3D()) {
        auto item = joint.toJson();
        item["id"] = id;
        j["joints3d"].push_back(std::move(item));
    }
    return j;
}

namespace {
// The scene writer, full runtime inspection and private frame comparisons
// must see the same components, including optional sparse components.
template <class Emit> void components(const World& world, const Entity& e, Emit emit) {
    emit("", e);
    if (e.sprite)
        emit("sprite", *e.sprite);
    if (e.mesh)
        emit("mesh", *e.mesh);
    if (e.light)
        emit("light", *e.light);
    if (e.decal)
        emit("decal", *e.decal);
    if (e.probe)
        emit("probe", *e.probe);
    if (auto it = world.emitters3D().find(e.id); it != world.emitters3D().end())
        emit("emitter3d", it->second);
    if (auto it = world.acousticZones().find(e.id); it != world.acousticZones().end())
        emit("acousticZone", it->second);
    if (e.body2d)
        emit("body2d", *e.body2d);
    if (e.body3d)
        emit("body3d", *e.body3d);
}
template <class Archive> void observed(Archive emit, const Vec3& origin, const Mat4* node) {
    emit("worldPosition", origin);
    if (node) {
        auto columns = Json::array();
        for (int i = 0; i < 4; ++i)
            columns.push_back(encode(Vec3((*node)[i])));
        emit("parentNodeFrame", columns);
    }
}
#if defined(IFSCAPE_DEV) && !defined(__EMSCRIPTEN__)
// Deterministic for this executable only. The schema fixes the type of each
// named field. Scalars keep their bits (including signed zero), strings have
// lengths, and compound values reuse the ordinary codec and self-delimiting
// CBOR. Never compare struct padding, object addresses or author-side IDs.
struct Record {
    std::string& bytes;
    template <class T> void scalar(const T& value) const {
        static_assert(std::is_arithmetic_v<T>);
        bytes.append(reinterpret_cast<const char*>(&value), sizeof(value));
    }
    template <class T> void operator()(const char* key, const T& value) const {
        bytes.append(key).push_back('\0');
        if constexpr (std::is_arithmetic_v<T>)
            scalar(value);
        else if constexpr (std::is_same_v<T, std::string>) {
            scalar(value.size());
            bytes.append(value);
        } else if constexpr (std::is_same_v<T, Vec2> || std::is_same_v<T, Vec3> || std::is_same_v<T, Vec4>) {
            for (int i = 0; i < value.length(); ++i)
                scalar(value[i]);
        } else if constexpr (std::is_same_v<T, Json>)
            Json::to_cbor(value, bytes);
        else
            Json::to_cbor(encode(value), bytes);
    }
};
#endif
} // namespace
Json scene::entityRow(const World& world, const Entity& entity, const Vec3* origin, const Mat4* node) {
    Json object;
    components(world, entity, [&](const char* name, const auto& part) {
        if (*name)
            object[name] = write(part);
        else
            object = write(part);
    });
    if (origin)
        observed(Writer{object}, *origin, node);
    return object;
}
#if defined(IFSCAPE_DEV) && !defined(__EMSCRIPTEN__)
void scene::recordRow(const World& world, const Entity& entity, const Vec3& origin, const Mat4* node,
                      std::string& bytes) {
    bytes.clear();
    Record record{bytes};
    components(world, entity, [&](const char* name, const auto& part) {
        bytes.push_back('\0'); // component separator, distinct from a field
        bytes.append(name).push_back('\0');
        fields(record, part);
    });
    bytes.push_back('\0');
    observed(record, origin, node);
}
#endif
Json World::toJson() const {
    auto j = scene::worldHeader(*this);
    auto& entities = j["entities"] = Json::array();
    for (const auto& [id, e] : objects_)
        entities.push_back(scene::entityRow(*this, e));
    return j;
}
} // namespace ifscape

#include "runtime/runtime.hpp"
#include "scene/components.hpp"
#include <algorithm>
#include <cmath>
#include <stdexcept>

namespace ifscape {
namespace {
// Merge a partial component on top of the running scene's values. Only
// serialize the component(s) being edited, never the full level per drag.
void patchComponent(Json& values, const Json& changes) {
    if (!changes.is_object())
        throw std::invalid_argument("observer component must be an object");
    for (const auto& [name, value] : changes.items()) {
        if (!values.contains(name))
            throw std::invalid_argument("unknown observer field: " + name);
        values[name] = value;
    }
}
} // namespace

// A transient render-only world. Never call game hooks, physics, input, save
// or recording here. Even an invalid camera cannot change the playing session.
Json Runtime::observe(const Json& request) {
    if (!live_ || !live_->graphics) throw std::runtime_error("observer needs an active renderer");
    const auto& c=context();
    Context view(c.audio);
    view.width=c.width;
    view.height=c.height;
    view.pixelArt = c.pixelArt;
    view.world=c.world;
    view.particles=c.particles;
    view.trails = c.trails;
    view.frame=c.frame;
    view.time=c.time;
    view.worldTime = c.worldTime;
    view.frozen = c.frozen;
    // A visual clock for comparing moving surfaces at one simulation tick.
    // The player, audio, transforms and input trace stay completely paused.
    if (request.contains("timeOffset")) {
        const double seconds = request.at("timeOffset").get<double>();
        if (!(seconds >= 0 && seconds <= 60))
            throw std::invalid_argument("observer time offset must be 0 to 60 seconds");
        view.worldTime += seconds;
    }
    // Screen-space annotations belong only to the original player view.
    const bool camera = request.contains("camera2d") || request.contains("camera3d");
    const bool lighting = request.contains("environment") || request.contains("ocean");
    if (!camera && !lighting && !request.contains("preview") && !request.contains("previews") &&
        !request.contains("hidden"))
        view.regions_ = c.regions_;
    auto& world=view.world;
    auto edits = request.value("previews", Json::array());
    if (!edits.is_array() || edits.size() > 128)
        throw std::invalid_argument("observer needs at most 128 entity previews");
    if (request.contains("preview") && !request.at("preview").empty()) {
        if (!edits.empty())
            throw std::invalid_argument("use preview or previews");
        edits.push_back(request.at("preview"));
    }
    if (camera || lighting || !edits.empty()) {
        // Validate the complete proposed batch with the ordinary scene decoder.
        Json setup={{"name","observer"},{"entities",Json::array()}};
        for (const auto* key:{"camera2d","camera3d"})
            if (request.contains(key)) setup[key]=request.at(key);
        if (lighting) {
            World sample;
            sample.environment = world.environment;
            sample.ocean = world.ocean;
            const auto source = sample.toJson();
            for (const auto* key : {"environment", "ocean"})
                if (request.contains(key)) {
                    if (!source.contains(key))
                        throw std::invalid_argument("no ocean in this scene");
                    setup[key] = source.at(key);
                    patchComponent(setup[key], request.at(key));
                }
        }
        for (const auto& preview : edits) {
            auto& e=world.get(preview.at("id").get<std::string>());
            auto& entry=setup.at("entities").emplace_back(Json{{"id",e.id}});
            for (const auto* key:{"position","rotation","scale"})
                if (preview.contains(key)) entry[key]=preview.at(key);
            if (preview.contains("light")) {
                if (!e.light)
                    throw std::invalid_argument(e.id + ": no light to preview");
                World sample;
                sample.create(e.id).light = e.light;
                entry["light"] = sample.toJson().at("entities").at(0).at("light");
                patchComponent(entry["light"], preview.at("light"));
            }
            if (preview.contains("materials")) {
                const auto& slots = preview.at("materials");
                if (!e.mesh || !slots.is_object())
                    throw std::invalid_argument(e.id + ": expected material slots for a mesh");
                // Replace only the specified overrides. A missing slot falls
                // through to the wildcard or the model's embedded material.
                for (const auto& [slot, value] : slots.items()) {
                    if (slot.empty())
                        throw std::invalid_argument("missing material name");
                    if (value.is_null()) {
                        e.mesh->materials.erase(slot);
                    } else {
                        Material3D material;
                        scene::patch(material, value);
                        e.mesh->materials.insert_or_assign(slot, std::move(material));
                    }
                }
            }
        }
        const auto settings=World::fromJson(setup);
        if (setup.contains("camera2d")) world.camera2d=settings.camera2d;
        if (setup.contains("camera3d")) world.camera3d=settings.camera3d;
        if (setup.contains("environment"))
            world.environment = settings.environment;
        if (setup.contains("ocean"))
            world.ocean = settings.ocean;
        for (const auto& preview : edits) {
            const auto id = preview.at("id").get<std::string>();
            const auto& e = settings.get(id);
            auto& target=world.get(id);
            if (preview.contains("position")) target.position=e.position;
            if (preview.contains("rotation")) target.rotation=e.rotation;
            if (preview.contains("scale")) target.scale=e.scale;
            if (preview.contains("light"))
                target.light = e.light;
        }
    }
    if (request.contains("hidden")) {
        for (const auto& key:request.at("hidden")) {
            if (auto* e=world.find(key.get<std::string>())) e->visible=false;
        }
    }
    Json result={{"ok",true},{"frame",c.frame},{"generation",generation_}};
    if (request.contains("point")) {
        const auto& p=request.at("point");
        const Vec2 point{p.at(0).get<float>(),p.at(1).get<float>()};
        std::optional<Rect> area;
        if (request.contains("rect")) {
            const auto& r=request.at("rect");
            area=Rect{r.at(0).get<float>(),r.at(1).get<float>(),r.at(2).get<float>(),r.at(3).get<float>()};
            if (!(area->x>=0 && area->y>=0 && area->w>0 && area->h>0 &&
                  area->x+area->w<=c.width+.01f && area->y+area->h<=c.height+.01f))
                throw std::invalid_argument("rectangle outside the design area");
        }
        const auto hit=live_->graphics->pick(view,point,width_,height_,area);
        const auto& b=hit.bounds;
        result["pick"]={{"id",hit.id},{"surface",hit.surface},{"coverage",hit.coverage},
                        {"bounds",hit.id.empty()?Json(nullptr):Json::array({b.x,b.y,b.w,b.h})}};
        if (!hit.region.is_null()) result["pick"]["region"]=hit.region;
        if (!hit.regionCandidates.empty()) result["pick"]["regions"]=hit.regionCandidates;
    } else {
        live_->graphics->draw(view,width_,height_,false);
    }
    return result;
}
} // namespace ifscape

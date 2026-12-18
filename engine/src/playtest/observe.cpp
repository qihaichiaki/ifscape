#include "runtime/runtime.hpp"
#include <algorithm>
#include <cmath>
#include <stdexcept>

namespace ifscape {
// A transient render-only world. Never call game hooks, physics, input, save
// or recording here. Even an invalid camera cannot change the playing session.
Json Runtime::observe(const Json& request) {
    if (!live_ || !live_->graphics) throw std::runtime_error("observer needs an active renderer");
    const auto& c=context();
    Context view(c.audio);
    view.width=c.width;
    view.height=c.height;
    view.world=c.world;
    view.particles=c.particles;
    view.frame=c.frame;
    view.time=c.time;
    // Screen-space annotations belong only to the original player view.
    if (!request.contains("camera2d") && !request.contains("camera3d") &&
        !request.contains("preview") && !request.contains("hidden")) view.regions_=c.regions_;
    auto& world=view.world;
    const auto preview=request.value("preview",Json::object());
    if (request.contains("camera2d") || request.contains("camera3d") || !preview.empty()) {
        // Use the normal scene decoder and validation for camera fields.
        Json setup={{"name","observer"},{"entities",Json::array()}};
        for (const auto* key:{"camera2d","camera3d"})
            if (request.contains(key)) setup[key]=request.at(key);
        if (!preview.empty()) {
            auto& e=world.get(preview.at("id").get<std::string>());
            auto& entry=setup.at("entities").emplace_back(Json{{"id",e.id}});
            for (const auto* key:{"position","rotation","scale"})
                if (preview.contains(key)) entry[key]=preview.at(key);
        }
        const auto settings=World::fromJson(setup);
        if (setup.contains("camera2d")) world.camera2d=settings.camera2d;
        if (setup.contains("camera3d")) world.camera3d=settings.camera3d;
        for (const auto& [id,e]:settings.entities()) {
            auto& target=world.get(id);
            if (preview.contains("position")) target.position=e.position;
            if (preview.contains("rotation")) target.rotation=e.rotation;
            if (preview.contains("scale")) target.scale=e.scale;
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

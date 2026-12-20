#include "runtime/runtime.hpp"
#include "playtest/motion.hpp"
#include "playtest/pixels.hpp"
#include "playtest/sequence.hpp"
#include "physics/cloth/surface.hpp"
#include "scene/components.hpp"
#include <ifscape/input_track.hpp>
#include <algorithm>
#include <cmath>
#include <set>
#include <stdexcept>

namespace ifscape {
namespace {
// During draw/pick the renderer consumes a const Context synchronously. A
// camera or gizmo gesture only needs a private camera, a handful of poses
// and a visibility mask. Keep the stable entity addresses, including those
// referenced by physics, instead of cloning every mesh and material per move.
class ViewObjects {
    using Table = std::map<std::string, Entity>;
    Table& view_;
    Table* source_{};
    std::vector<std::pair<Entity*, Transform>> poses_;
    std::vector<Entity*> hidden_;
    std::vector<std::string> added_;

  public:
    explicit ViewObjects(Table& view) : view_(view) {}
    ViewObjects(const ViewObjects&) = delete;
    ViewObjects& operator=(const ViewObjects&) = delete;
    static bool eligible(const Json& request, const Json& edits) {
        // Opt in only these read-only operations. Material, animation,
        // lighting and structural changes still get a full private world.
        for (const auto& [key, value] : request.items())
            if (key != "op" && key != "camera2d" && key != "camera3d" && key != "preview" && key != "previews" &&
                key != "hidden" && key != "point" && key != "rect" && key != "image" && key != "lightingStats" &&
                key != "lightingLayout" && key != "cells" && key != "clearFog")
                return false;
        for (const auto& edit : edits)
            for (const auto& [key, value] : edit.items())
                if (key != "id" && key != "position" && key != "rotation" && key != "scale")
                    return false;
        return true;
    }
    void borrow(Table& objects, World& target, const World& source) {
        Table rows;
        rows.swap(objects);
        try {
            target = source; // copy all other state while the table is detached
        } catch (...) {
            objects.swap(rows);
            throw;
        }
        view_.swap(rows);
        source_ = &objects;
    }
    void save(Entity& entity) {
        if (source_)
            poses_.emplace_back(&entity, static_cast<const Transform&>(entity));
    }
    void hide(Entity& entity) {
        if (source_ && entity.visible)
            hidden_.push_back(&entity);
        entity.visible = false;
    }
    void append(Table& cells) {
        if (source_) {
            added_.reserve(cells.size());
            for (const auto& row : cells)
                added_.push_back(row.first);
        }
        view_.merge(cells);
    }
    ~ViewObjects() {
        if (!source_)
            return;
        for (auto* entity : hidden_)
            entity->visible = true;
        for (auto it = poses_.rbegin(); it != poses_.rend(); ++it)
            static_cast<Transform&>(*it->first) = it->second;
        for (const auto& id : added_)
            view_.erase(id);
        source_->swap(view_);
    }
};

// Parse with the same controller used by Lua and C++. Only its private
// state advances. A query never applies these events to the active scene.
Json sampleInput(const Json& query) {
    InputTrack track(query.at("recording"));
    auto tick = [&](const Json& value) {
        if (!value.is_number_integer() || value < 0 || value > track.duration())
            throw std::invalid_argument("input tick out of range");
        return value.get<uint32_t>();
    };
    Json result = {{"duration", track.duration()}, {"commands", track.size()}};
    if (query.contains("start") || query.contains("end")) {
        const auto start = query.contains("start") ? tick(query.at("start")) : 0u;
        const auto end = query.contains("end") ? tick(query.at("end")) : track.duration();
        result["recording"] = track.slice(start, end);
    }
    if (query.contains("times")) {
        const auto& times = query.at("times");
        if (!times.is_array() || times.size() > 64)
            throw std::invalid_argument("expected up to 64 input ticks");
        auto& rows = result["samples"] = Json::array();
        size_t bytes = 0;
        for (const auto& at : times) {
            const auto frame = tick(at);
            if (frame < track.frame()) throw std::invalid_argument("input ticks must be sorted");
            track.seek(frame);
            auto row = track.snapshot();
            bytes += row.dump().size();
            if (bytes > 1024 * 1024) throw std::invalid_argument("input sample too large");
            rows.push_back(std::move(row));
        }
    }
    return result;
}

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

void checkFile(std::string_view file, bool model = false) {
    if (model ? file == "@cube" || file == "@sphere" : file.empty())
        return;
    const auto ext = assetExtension(file);
    const bool type = model ? ext == ".glb" || ext == ".gltf" : ext == ".png" || ext == ".jpg" || ext == ".jpeg";
    if (!type || !file.starts_with("assets/") || file.find_first_of(":\\") != file.npos || file.find('\0') != file.npos)
        throw std::invalid_argument("expected an observer model or texture under assets/");
    while (true) {
        const auto part = file.substr(0, file.find('/'));
        if (part.empty() || part.ends_with('.') || part.ends_with(' '))
            throw std::invalid_argument("invalid observer resource path");
        if (part.size() == file.size())
            return;
        file.remove_prefix(part.size() + 1);
    }
}


// Decode with the normal scene rules. A duplicated child may keep its
// existing parent. Use placeholders only while validating the batch.
void addVisuals(World& world, const Json& rows, const World::DocumentLoader& read, bool isolated) {
    // An isolated contact sheet may need a separate optical target behind each of 64 samples.
    const unsigned limit = isolated ? 128u : 64u;
    if (!rows.is_array() || rows.empty() || rows.size() > limit)
        throw std::invalid_argument("observer needs 1 to " + std::to_string(limit) + " visual additions");
    Json setup = {{"name", "preview"}, {"entities", rows}};
    std::set<std::string> anchors;
    for (const auto& row : rows) {
        const auto parent = row.value("parent", "");
        if (!parent.empty() && world.find(parent) && anchors.insert(parent).second) {
            auto& anchor = setup["entities"].emplace_back(Json{{"id", parent}});
            const auto& owner = world.get(parent);
            if (owner.mesh && owner.mesh->instances.empty())
                anchor["mesh"] = {{"model", owner.mesh->model}};
        }
        for (const auto& [key, value] : row.items()) {
            if (key != "id" && key != "parent" && key != "position" && key != "rotation" && key != "scale" &&
                key != "mesh" && key != "light" && key != "probe" && key != "parentNode" && key != "decal")
                throw std::invalid_argument("unsupported observer addition field: " + key);
        }
    }
    const auto additions = World::fromJson(setup, read);
    for (const auto& row : rows) {
        const auto& source = additions.get(row.at("id").get<std::string>());
        if (source.mesh) {
            const auto& mesh = *source.mesh;
            checkFile(mesh.model, true);
            if (!mesh.lodModel.empty())
                checkFile(mesh.lodModel, true);
            checkFile(mesh.texture);
        }
        if (source.decal)
            for (const auto* file : source.decal->textures())
                checkFile(*file);
        auto& entity = world.create(source.id);
        const auto instance = entity.instance;
        entity = source;
        entity.instance = instance;
    }
    for (const auto& row : rows)
        if (row.contains("parentNode"))
            world.matrix(row.at("id").get<std::string>());
}
} // namespace

// A transient render-only world. Never call game hooks, physics, input, save
// or recording here. Even an invalid camera cannot change the playing session.
Json Runtime::observe(const Json& request, const Json* pixels) {
    if (!live_ || !live_->graphics) throw std::runtime_error("observer needs an active renderer");
    auto& c = context();
    const World::DocumentLoader read = [&](const std::string& name) { return c.readJson(name); };
    scene::MaterialLibrary library(read);
    Json result = {{"ok", true}, {"frame", c.frame}, {"generation", generation_}};
    if (request.contains("clothHulls")) {
        const auto& e = c.world.get(request.at("clothHulls").get<std::string>());
        if (!e.mesh || !e.mesh->deformation || !e.mesh->cloth || e.mesh->deformation->input != e.mesh->cloth)
            throw std::invalid_argument("clothHulls needs a solved garment");
        const auto& anchor = e.mesh->deformation->solver.frame();
        auto& clouds = result["clothHulls"] = Json::array();
        for (const auto& shape : anchor.hulls)
            clouds.push_back(shape.vertices(anchor.origin, e.mesh->cloth->thickness));
        return result;
    }
    if (request.contains("inputTrack")) {
        result["inputTrack"] = sampleInput(request.at("inputTrack"));
        return result;
    }
    const bool isolated = request.value("isolated", false);
    const bool sequence = request.contains("sequence");
    if (sequence && (isolated || request.contains("motion")))
        throw std::invalid_argument("sequence requires a live scene and no motion overrides");
    if (request.value("onlySequence", false)) {
        result["sequence"] = playtest::sampleSequence(request.at("sequence"), c.world);
        return result;
    }
    const auto sample = [&](const World& source, World* edit) {
        const auto& args = request.at("motion");
        const bool held = !isolated && c.frozen && !args.value("advanceFrozen", false);
        auto data = playtest::sampleMotion(args, *live_->assets, live_->sockets, source, held, edit);
        if (!isolated) {
            data["scene"] = live_->scene;
            data["frozen"] = c.frozen;
            data["worldTime"] = c.worldTime;
            if (args.value("camera", false))
                data["camera"] = scene::snapshot(c.world.camera3d);
        }
        result["motion"] = std::move(data);
    };
    if (request.value("onlyMotion", false)) {
        if (isolated) {
            World studio;
            studio.media_ = live_->assets;
            studio.sockets_ = live_->socketCache;
            addVisuals(studio, request.at("additions"), read, true);
            sample(studio, nullptr);
        } else
            sample(c.world, nullptr);
        return result;
    }
    auto edits = request.value("previews", Json::array());
    if (!edits.is_array() || edits.size() > 128)
        throw std::invalid_argument("observer needs at most 128 entity previews");
    if (request.contains("preview") && !request.at("preview").empty()) {
        if (!edits.empty())
            throw std::invalid_argument("use preview or previews");
        edits.push_back(request.at("preview"));
    }
    Context view(c.audio);
    ViewObjects objects(view.world.objects_);
    view.width=c.width;
    view.height=c.height;
    view.pixelArt = c.pixelArt;
    if (!isolated) {
        if (ViewObjects::eligible(request, edits))
            objects.borrow(c.world.objects_, view.world, c.world);
        else
            view.world = c.world;
        view.particles = c.particles;
        view.trails = c.trails;
    } else if (!request.contains("additions") &&
               (!request.contains("environment") || !request.at("environment").contains("ibl"))) {
        throw std::invalid_argument("isolated preview needs visual additions or an environment map");
    }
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
    if (sequence) {
        result["sequence"] = playtest::sampleSequence(request.at("sequence"), c.world, &view.world);
        // Optional animation phase for wind, clouds, water and UV motion. The
        // gameplay clock and all entity poses still belong to the frozen tick.
        if (request.value("sequenceClock", false)) {
            const double at = result.at("sequence").at("at").get<double>();
            if (!(at >= 0 && at <= 86400))
                throw std::invalid_argument("sequence clock must be within 0..86400 seconds");
            view.worldTime = at;
        }
    }
    // Screen-space annotations belong only to the original player view.
    const bool cameraOverride = request.contains("camera2d") || request.contains("camera3d");
    const bool lighting = request.contains("environment") || request.contains("ocean");
    if (!sequence && !cameraOverride && !lighting && !request.contains("preview") && !request.contains("previews") &&
        !request.contains("hidden") && !request.contains("additions"))
        view.regions_ = c.regions_;
    auto& world=view.world;
    if (isolated) {
        world.media_ = live_->assets;
        world.sockets_ = live_->socketCache;
    }
    if (cameraOverride || lighting || !edits.empty()) {
        // Validate the complete proposed batch with the ordinary scene decoder.
        Json setup={{"name","observer"},{"entities",Json::array()}};
        for (const auto* key:{"camera2d","camera3d"})
            if (request.contains(key)) setup[key]=request.at(key);
        if (lighting) {
            World lightingPreview;
            lightingPreview.environment = world.environment;
            lightingPreview.ocean = world.ocean;
            const auto source = lightingPreview.toJson();
            for (const auto* key : {"environment", "ocean"})
                if (request.contains(key)) {
                    if (!source.contains(key))
                        throw std::invalid_argument("no ocean in this scene");
                    setup[key] = source.at(key);
                    // The sparse scene writer omits disabled lighting regions.
                    if (std::string_view(key) == "environment")
                        for (const auto* field : {"diffuseGI", "caustics", "atmosphere"})
                            if (request.at(key).contains(field) && !setup[key].contains(field))
                                setup[key][field] = false;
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
                entry["light"] = scene::snapshot(*e.light);
                patchComponent(entry["light"], preview.at("light"));
            }
            if (preview.contains("probe")) {
                if (!e.probe)
                    throw std::invalid_argument(e.id + ": no probe to preview");
                entry["probe"] = scene::snapshot(*e.probe);
                patchComponent(entry["probe"], preview.at("probe"));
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
                        library.apply(material, value);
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
            objects.save(target);
            if (preview.contains("position")) target.position=e.position;
            if (preview.contains("rotation")) target.rotation=e.rotation;
            if (preview.contains("scale")) target.scale=e.scale;
            if (preview.contains("light"))
                target.light = e.light;
            if (preview.contains("probe"))
                target.probe = e.probe;
        }
    }
    if (request.value("clearFog", false)) {
        const auto& camera = world.camera3d;
        const double half =
            camera.ortho ? camera.height * .5 : camera.farPlane * std::tan(glm::radians(camera.fov) * .5);
        const double distance = std::hypot(half * c.width / c.height, half, camera.farPlane);
        world.environment.fogStart = static_cast<float>(std::min(distance + 1, 1.e30));
        world.environment.fogEnd = world.environment.fogStart * 2;
        world.environment.mistDensity = 0;
    }
    bool trimCells = false;
    if (request.contains("cells")) {
        if (isolated || !live_->cells)
            throw std::invalid_argument("cell observation needs a partitioned scene");
        auto preview = live_->cells->preview(world, static_cast<float>(c.width) / c.height, request.at("cells"));
        if (!preview.objects.empty() && !live_->beforeCells) {
            const auto assets = live_->assets->stats();
            auto& keep = live_->beforeCells.emplace();
            for (const auto& entry : assets.at("files").items())
                keep.insert(entry.key());
        }
        objects.append(preview.objects);
        trimCells = preview.trim;
        result["cells"] = std::move(preview.report);
    }
    if (request.contains("additions"))
        addVisuals(world, request.at("additions"), read, isolated);
    if (trimCells && live_->beforeCells)
        trimPreview(&world);
    if (request.contains("hidden")) {
        for (const auto& key:request.at("hidden")) {
            if (auto* e = world.find(key.get<std::string>()))
                objects.hide(*e);
        }
    }
    if (request.contains("motion"))
        sample(world, &world);
    // A later inspect must describe the game camera even after a different
    // view has replaced the GPU's transient counters. Reuse across all
    // observer gestures and thumbnails until the next player presentation.
    if (live_->beforeObserver.is_null()) {
        live_->beforeObserver = {{"calls", live_->graphics->drawCalls()}, {"gpu", live_->graphics->stats()}};
    }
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
        if (request.contains("cells")) {
            const auto cell = live_->cells->source(hit.id);
            if (!cell.is_null())
                result["pick"]["cell"] = cell;
        }
        if (!hit.region.is_null()) result["pick"]["region"]=hit.region;
        if (!hit.regionCandidates.empty()) result["pick"]["regions"]=hit.regionCandidates;
    } else {
        if (pixels) {
            result["surfaces"] = playtest::samplePixels(*live_->graphics, view, width_, height_, *pixels,
                                                        [&] { live_->graphics->draw(view, width_, height_, true); });
        } else
            live_->graphics->draw(view, width_, height_, false);
        if (request.value("lightingStats", false)) {
            const auto stats = live_->graphics->stats();
            if (stats.contains("stage")) {
                const auto& stage = stats.at("stage");
                constexpr const char* fields[] = {"probeVolumes",     "localLights",
                                                  "lightOverflow",    "spotShadows",
                                                  "projectors",       "projectorOverflow",
                                                  "volumeLights",     "volumeOverflow",
                                                  "reflectionDraws",  "shadowCache",
                                                  "clusters",         "gridLights",
                                                  "lightUploadBytes", "indirectShadows",
                                                  "indirectOverflow", "irradiance",
                                                  "caustics",         "shadowMethod",
                                                  "shadowLights",     "pointShadowSupported",
                                                  "pointShadowLimit", "pointShadows",
                                                  "pointShadowSize",  "pointShadowOverflow",
                                                  "reflections",      "lights",
                                                  "scatteringLights", "probes",
                                                  "temporal",         "atmosphere"};
                for (const char* key : fields)
                    if (stage.contains(key))
                        result["lighting"][key] = stage.at(key);
                if (request.value("lightingLayout", false) && stage.contains("irradiance"))
                    live_->graphics->describeField(result["lighting"]["irradiance"]);
            }
        }
    }
    return result;
}
} // namespace ifscape

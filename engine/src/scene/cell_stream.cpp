#include "cell_stream.hpp"
#include "rendering/graphics.hpp"
#include <algorithm>
#include <cmath>
#include <stdexcept>

namespace ifscape {
namespace {
void require(bool ok, const std::string& reason) {
    if (!ok)
        throw std::invalid_argument("partition: " + reason);
}
bool finitePoint(Vec3 p) {
    return std::isfinite(p.x) && std::isfinite(p.y) && std::isfinite(p.z);
}
Entity& appendObject(std::map<std::string, Entity>& table, const std::string& id, const Entity& source,
                     uint64_t instance, const std::string& prefix, Vec3 origin) {
    auto& e = table.emplace(id, source).first->second;
    e.id = id;
    e.instance = instance;
    if (e.parent.empty()) {
        e.position += origin;
        require(finitePoint(e.position), id + ": invalid translated position");
    } else
        e.parent = prefix + e.parent;
    return e;
}
auto difference(const std::set<size_t>& a, const std::set<size_t>& b) {
    std::set<size_t> result;
    std::set_difference(a.begin(), a.end(), b.begin(), b.end(), std::inserter(result, result.end()));
    return result;
}
Json coords(Vec3 v) {
    return Json::array({v.x, v.y, v.z});
}
} // namespace
CellStream::CellStream(const Json& spec, const Paths& paths, const World& world) : index_(spec), library_(paths) {
    for (const auto& [id, entity] : world.entities())
        require(!owner(id), "persistent entity '" + id + "' uses a cell prefix");
    require(index_.follow.empty() || world.entities().contains(index_.follow),
            "missing persistent follow entity '" + index_.follow + "'");
}
std::optional<size_t> CellStream::owner(std::string_view id) const {
    const auto slash = id.find('/');
    if (slash == id.npos)
        return {};
    auto found = index_.byName.find(id.substr(0, slash));
    if (found == index_.byName.end())
        return {};
    return found->second;
}

void CellStream::transfer(World& w, const Set& arriving, const Set& departing) {
    // Construct a detached batch. A bad document, collision proxy, voice
    // budget, or id must leave current entities and references untouched.
    World batch;
    batch.media_ = w.media_;
    batch.sockets_ = w.sockets_;
    uint64_t instance = w.nextInstance_;
    for (auto key : arriving) {
        const auto& cell = index_.cells[key];
        const auto prefix = cell.id + "/";
        const auto first = w.objects_.lower_bound(prefix);
        require(first == w.objects_.end() || !first->first.starts_with(prefix),
                "cell prefix already in use: " + prefix);
        const auto& prototype = library_.acquire(cell.scene);
        for (const auto& [local, source] : prototype.objects_) {
            auto& e = appendObject(batch.objects_, prefix + local, source, instance++, prefix, cell.origin);
            if (e.body3d && e.body3d->shape == "mesh")
                w.collisionMesh(e);
        }
        for (const auto& [id, e] : prototype.emitters_)
            batch.emitters_.emplace(prefix + id, e);
        for (const auto& [id, z] : prototype.zones_)
            batch.zones_.emplace(prefix + id, z);
        for (const auto& [local, source] : prototype.joints_) {
            const auto id = prefix + local;
            require(!w.joints_.contains(id), "joint ID already in use: " + id);
            auto& joint = batch.joints_.emplace(id, source).first->second;
            joint.a = prefix + source.a;
            joint.b = prefix + source.b;
            joint.anchor += cell.origin;
            joint.state.instance = instance++;
            require(finitePoint(joint.anchor), id + ": invalid translated joint anchor");
        }
    }
    for (const auto& [id, entity] : batch.objects_)
        if (!entity.parentNode.empty())
            batch.matrix(id);
    auto removing = [&](const std::string& id) {
        auto member = owner(id);
        return member && departing.contains(*member);
    };
    if (!departing.empty())
        for (const auto& [id, e] : w.objects_)
            if (!e.parent.empty() && removing(e.parent) && !removing(id))
                throw std::invalid_argument("partition: detach '" + id + "' from departing parent '" + e.parent +
                                            "' first");
    const auto kept = [&](const auto& records) {
        return std::count_if(records.begin(), records.end(), [&](const auto& row) { return !removing(row.first); });
    };
    require(kept(w.emitters_) + batch.emitters_.size() <= World::maxEmitters3D, "too many active emitters");
    require(kept(w.zones_) + batch.zones_.size() <= World::maxAcousticZones, "too many active acoustic zones");

    if (!departing.empty())
        std::erase_if(w.joints_,
                      [&](const auto& entry) { return removing(entry.second.a) || removing(entry.second.b); });
    for (auto key : departing) {
        const auto prefix = index_.cells[key].id + "/";
        auto it = w.objects_.lower_bound(prefix);
        while (it != w.objects_.end() && it->first.starts_with(prefix)) {
            w.emitters_.erase(it->first);
            w.zones_.erase(it->first);
            w.loads_.erase(it->first);
            it = w.objects_.erase(it);
        }
    }
    w.objects_.merge(batch.objects_);
    w.emitters_.merge(batch.emitters_);
    w.zones_.merge(batch.zones_);
    w.joints_.merge(batch.joints_);
    w.nextInstance_ = instance;
    activations_ += arriving.size();
    departures_ += departing.size();
    if (!departing.empty())
        pendingTrim_ = true;
}
bool CellStream::update(Context& ctx) {
    return change(ctx, manual_, pins_);
}
void CellStream::trimmed(uint64_t files, uint64_t bytes) {
    planned_ = 0;
    pendingTrim_ = false;
    ++trims_;
    discardedFiles_ += files;
    discardedBytes_ += bytes;
}
bool CellStream::overrideSources(Context& ctx, std::vector<Vec3> points, const std::vector<std::string>& pins) {
    Set keys;
    for (const auto& id : pins) {
        auto it = index_.byName.find(id);
        require(it != index_.byName.end(), "unknown pinned cell '" + id + "'");
        keys.insert(it->second);
    }
    const auto changed = change(ctx, points, std::move(keys));
    manual_ = std::move(points);
    return changed;
}
bool CellStream::change(Context& ctx, std::vector<Vec3> points, Set pins) {
    if (points.empty())
        points.push_back(index_.follow.empty() ? ctx.world.camera3d.eye : ctx.world.worldPoint(index_.follow, Vec3(0)));
    for (auto p : points)
        require(finitePoint(p), "non-finite source");
    if (frame_ != ctx.frame) {
        if (baseline_ != active_)
            baseline_ = active_;
        frame_ = ctx.frame;
    }
    if (points == sources_ && pins == pins_)
        return false;
    auto neighbors = index_.nearPoints(points);
    checked_ = neighbors.checked;
    for (auto key : pins)
        neighbors.distance[key] = 0;
    Set next;
    std::vector<std::pair<double, size_t>> order;
    for (const auto& [key, distance] : neighbors.distance) {
        double threshold = active_.contains(key) ? index_.keep : index_.load;
        bool needed = distance <= threshold * threshold;
        if (needed)
            next.insert(key);
        // Files required for the current tick always outrank speculative work.
        order.emplace_back(needed ? -1.0 : distance, key);
    }
    std::sort(order.begin(), order.end());
    std::vector<std::string> wanted;
    std::set<std::string_view> seen;
    for (const auto& [rank, key] : order) {
        const auto& file = index_.cells[key].scene;
        if (seen.insert(file).second)
            wanted.push_back(file);
    }
    if (wanted != requested_) {
        library_.request(wanted);
        requested_ = std::move(wanted);
    }
    const bool changed = next != active_;
    if (changed)
        transfer(ctx.world, difference(next, active_), difference(active_, next));
    active_ = std::move(next);
    pins_ = std::move(pins);
    sources_ = std::move(points);
    return changed;
}
void CellStream::prefetch(Graphics& renderer) {
#ifndef __EMSCRIPTEN__
    if (index_.prefetchBytes == 0)
        return;
    std::vector<MediaHint> pending;
    if (library_.hints(planned_, requested_, pending))
        renderer.prefetch(pending, index_.prefetchBytes);
#else
    (void)renderer;
#endif
}
Json CellStream::state() const {
    auto ids = [&](const Set& keys) {
        Json names = Json::array();
        for (auto key : keys)
            names.push_back(index_.cells[key].id);
        return names;
    };
    auto sources = Json::array();
    for (auto point : sources_)
        sources.push_back(coords(point));
    auto instances = Json::object();
    for (auto key : active_) {
        const auto& cell = index_.cells[key];
        instances[cell.id] = {{"scene", cell.scene}, {"origin", coords(cell.origin)}};
    }
    return {{"frame", frame_},
            {"total", index_.cells.size()},
            {"active", ids(active_)},
            {"entered", ids(difference(active_, baseline_))},
            {"left", ids(difference(baseline_, active_))},
            {"pinned", ids(pins_)},
            {"sources", std::move(sources)},
            {"instances", std::move(instances)}};
}
void CellStream::inspect(Json& j) const {
    j["partition"] = state();
    auto stats = library_.stats();
    stats["checked"] = checked_;
    stats["activations"] = activations_;
    stats["departures"] = departures_;
    stats["trims"] = trims_;
    stats["retiredFiles"] = discardedFiles_;
    stats["retiredBytes"] = discardedBytes_;
    j["resources"]["partition"] = std::move(stats);
    for (auto& [id, entity] : j.at("entities").items()) {
        if (auto key = owner(id); key && active_.contains(*key)) {
            const auto& cell = index_.cells[*key];
            entity["cell"] = {{"id", cell.id}, {"scene", cell.scene}, {"entity", id.substr(cell.id.size() + 1)}};
        }
    }
}

#ifdef IFSCAPE_DEV
namespace {
// Cull the declared coverage box, not the scene's individual meshes. Zero-sized
// bounds represent a streaming point, so allow the same margin as an arriving player.
bool visibleCell(const scene::Cell& cell, const Mat4& rows, float distance) {
    auto low = cell.low, high = cell.high;
    for (int i = 0; i < 3; ++i)
        if (low[i] == high[i]) {
            low[i] -= distance;
            high[i] += distance;
        }
    for (int axis = 0; axis < 3; ++axis)
        for (float sign : {-1.f, 1.f}) {
            const auto plane = rows[3] + rows[axis] * sign;
            const Vec3 p{plane.x >= 0 ? high.x : low.x, plane.y >= 0 ? high.y : low.y, plane.z >= 0 ? high.z : low.z};
            if (glm::dot(Vec3(plane), p) + plane.w < 0)
                return false;
        }
    return true;
}
} // namespace

CellStream::Preview CellStream::preview(const World& world, float aspect, const Json& request) {
    constexpr size_t limit = 64;
    const auto& camera = world.camera3d;
    std::vector<std::pair<double, size_t>> candidates;
    if (request == "camera") {
        const auto rows = glm::transpose(camera.matrix(aspect));
        for (size_t i = 0; i < index_.cells.size(); ++i) {
            const auto& cell = index_.cells[i];
            if (active_.contains(i) || !visibleCell(cell, rows, index_.load))
                continue;
            const glm::dvec3 offset =
                glm::dvec3(camera.target) - glm::dvec3(glm::clamp(camera.target, cell.low, cell.high));
            candidates.emplace_back(glm::dot(offset, offset), i);
        }
        std::partial_sort(candidates.begin(), candidates.begin() + std::min(limit, candidates.size()),
                          candidates.end());
    } else {
        require(request.is_array() && request.size() <= limit, "expected cells: 'camera' or up to 64 IDs");
        Set named;
        for (const auto& name : request) {
            auto found = index_.byName.find(name.get<std::string>());
            require(found != index_.byName.end(), "unknown preview cell " + name.dump());
            require(named.insert(found->second).second, "duplicate preview cell " + name.dump());
            if (!active_.contains(found->second))
                candidates.emplace_back(0, found->second);
        }
    }
    Preview view;
    Json extra = Json::object(), errors = Json::array();
    const auto count = candidates.size();
    candidates.resize(std::min(limit, count));
    // Reserve an instance range separate from gameplay and observer additions.
    uint64_t instance = uint64_t{1} << 62;
    size_t budget = 16 * 1024 * 1024;
    uintmax_t bytes = 0;
    decltype(previews_) next;
    decltype(visited_) media;
    for (const auto& item : candidates) {
        const auto& cell = index_.cells[item.second];
        try {
            const auto prefix = cell.id + "/";
            const auto first = world.objects_.lower_bound(prefix);
            require(first == world.objects_.end() || !first->first.starts_with(prefix),
                    "preview cell prefix already in use");
            std::shared_ptr<const scene::CellLibrary::Preview> source;
            if (auto found = next.find(cell.scene); found != next.end())
                source = found->second;
            else if (auto cached = previews_.find(cell.scene); cached != previews_.end()) {
                source = cached->second;
                require(source->bytes <= budget, "preview scene budget exceeded");
                budget -= source->bytes;
            } else
                source = library_.preview(cell.scene, budget);
            require(view.objects.size() + source->world.objects_.size() <= 4096, "preview exceeds 4096 extra entities");
            auto total = bytes;
            auto files = media.size();
            for (const auto& [name, size] : source->media)
                if (!media.contains(name)) {
                    require(size <= 128 * 1024 * 1024 - total && files < 256,
                            "preview exceeds 256 media files or 128 MiB of source assets");
                    total += size;
                    ++files;
                }
            World batch;
            batch.media_ = world.media_;
            batch.sockets_ = world.sockets_;
            for (const auto& [key, e] : source->world.objects_)
                appendObject(batch.objects_, prefix + key, e, instance++, prefix, cell.origin);
            for (const auto& [id, e] : batch.objects_)
                if (!e.parentNode.empty())
                    batch.matrix(id);
            extra[cell.id] = {
                {"scene", cell.scene}, {"origin", coords(cell.origin)}, {"entities", batch.objects_.size()}};
            view.objects.merge(batch.objects_);
            bytes = total;
            media.insert(source->media.begin(), source->media.end());
            next.emplace(cell.scene, std::move(source));
        } catch (const std::exception& e) {
            if (errors.size() < 4)
                errors.push_back({{"id", cell.id}, {"scene", cell.scene}, {"message", e.what()}});
        }
    }
    previews_.swap(next);
    visited_.insert(media.begin(), media.end());
    uintmax_t retained = 0;
    for (const auto& entry : visited_)
        retained += entry.second;
    if (visited_.size() > 384 || retained > 192 * 1024 * 1024) {
        visited_.swap(media);
        view.trim = true;
    }
    view.report = {{"skipped", count - extra.size()},
                   {"entities", view.objects.size()},
                   {"extra", std::move(extra)},
                   {"issues", std::move(errors)},
                   {"mediaBytes", bytes}};
    return view;
}
Json CellStream::source(const std::string& id) const {
    if (auto index = owner(id)) {
        const auto& cell = index_.cells[*index];
        return {{"id", cell.id},
                {"scene", cell.scene},
                {"entity", id.substr(cell.id.size() + 1)},
                {"origin", coords(cell.origin)},
                {"preview", !active_.contains(*index)}};
    }
    return nullptr;
}
void CellStream::clearPreview() {
    // A view may have consumed a warm upload originally intended for the
    // game. Reconsider the existing ring without changing its membership.
    if (!visited_.empty())
        planned_ = 0;
    previews_.clear();
    visited_.clear();
}
#endif
} // namespace ifscape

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
            const auto id = prefix + local;
            auto& e = batch.objects_.emplace(id, source).first->second;
            e.id = id;
            e.instance = instance++;
            if (e.parent.empty()) {
                e.position += cell.origin;
                require(finitePoint(e.position), id + ": invalid translated position");
            } else
                e.parent = prefix + e.parent;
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
} // namespace ifscape

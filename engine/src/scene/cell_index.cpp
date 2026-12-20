#include "cell_index.hpp"
#include "prefabs.hpp"
#include <algorithm>
#include <cmath>
#include <numeric>
#include <stdexcept>

namespace ifscape::scene {
namespace {
void require(bool test, const std::string& message) {
    if (!test)
        throw std::invalid_argument("partition: " + message);
}
void fields(const Json& j, std::initializer_list<std::string_view> keys) {
    require(j.is_object(), "expected an object");
    for (const auto& [key, value] : j.items())
        require(std::find(keys.begin(), keys.end(), key) != keys.end(), "unknown field '" + key + "'");
}
Vec3 vector(const Json& obj, const char* key) {
    if (!obj.contains(key))
        return Vec3(0);
    const auto& v = obj.at(key);
    require(v.is_array() && v.size() == 3, std::string(key) + " needs three coordinates");
    Vec3 result;
    for (int i = 0; i < 3; ++i) {
        require(v[i].is_number() && std::isfinite(v[i].get<float>()), std::string(key) + " needs finite numbers");
        result[i] = v[i].get<float>();
    }
    return result;
}
float distanceField(const Json& obj, const char* key, float fallback) {
    if (!obj.contains(key))
        return fallback;
    const auto& n = obj.at(key);
    require(n.is_number() && std::isfinite(n.get<float>()) && n.get<float>() >= 0,
            std::string(key) + " must be nonnegative");
    return n.get<float>();
}
bool validName(const std::string& id) {
    return !id.empty() && id != "." && id != ".." && id.find_first_of("/\\") == id.npos && id.find('\0') == id.npos;
}
double squareDistance(Vec3 point, Vec3 low, Vec3 high) {
    const glm::dvec3 delta = glm::dvec3(point) - glm::dvec3(glm::clamp(point, low, high));
    return glm::dot(delta, delta);
}
} // namespace

CellIndex::CellIndex(const Json& spec) {
    fields(spec, {"follow", "loadDistance", "keepDistance", "prepareDistance", "prefetchMiB", "cells"});
    const auto& memory = spec.contains("prefetchMiB") ? spec.at("prefetchMiB") : Json(64);
    require(memory.is_number_integer() && memory >= 0 && memory <= 512, "prefetchMiB must be an integer from 0 to 512");
    prefetchBytes = memory.get<size_t>() * 1024 * 1024;
    follow = spec.value("follow", std::string{});
    load = distanceField(spec, "loadDistance", 32.f);
    keep = distanceField(spec, "keepDistance", load + 8.f);
    prepare = distanceField(spec, "prepareDistance", keep + 16.f);
    require(load <= keep && keep <= prepare, "expected loadDistance <= keepDistance <= prepareDistance");
    const auto& rows = spec.at("cells");
    require(rows.is_array(), "expected a cells array");
    cells.reserve(rows.size());
    for (const auto& row : rows) {
        fields(row, {"id", "scene", "origin", "center", "size"});
        Cell cell;
        cell.id = row.at("id").get<std::string>();
        cell.scene = row.at("scene").get<std::string>();
        require(validName(cell.id), "invalid cell id '" + cell.id + "'");
        require(cell.scene.starts_with("scenes/") && cell.scene.ends_with(".json") &&
                    assetPath("assets/" + cell.scene.substr(7)),
                cell.id + " requires a scenes/*.json file");
        cell.origin = vector(row, "origin");
        const auto center = cell.origin + vector(row, "center"), size = vector(row, "size");
        cell.low = center - .5f * size;
        cell.high = center + .5f * size;
        for (int i = 0; i < 3; ++i)
            require(size[i] >= 0 && std::isfinite(cell.low[i]) && std::isfinite(cell.high[i]),
                    cell.id + ": invalid cell bounds");
        cells.push_back(std::move(cell));
    }
    std::sort(cells.begin(), cells.end(), [](const auto& a, const auto& b) { return a.id < b.id; });
    for (size_t i = 0; i < cells.size(); ++i)
        require(byName.emplace(cells[i].id, i).second, "duplicate cell '" + cells[i].id + "'");
    if (!cells.empty()) {
        indices_.resize(cells.size());
        std::iota(indices_.begin(), indices_.end(), size_t{});
        nodes_.emplace_back();
        split(0, 0, cells.size());
    }
}
void CellIndex::split(size_t index, size_t begin, size_t end) {
    const auto& first = cells[indices_[begin]];
    Node node{first.low, first.high, begin, end};
    for (size_t i = begin + 1; i < end; ++i) {
        const auto& c = cells[indices_[i]];
        node.low = glm::min(node.low, c.low);
        node.high = glm::max(node.high, c.high);
    }
    if (end - begin > 8) {
        const auto extent = node.high - node.low;
        int axis = extent.x > extent.z ? 0 : 2;
        if (extent.y > extent[axis])
            axis = 1;
        size_t mid = begin + (end - begin) / 2;
        std::nth_element(
            indices_.begin() + begin, indices_.begin() + mid, indices_.begin() + end, [&](size_t a, size_t b) {
                const auto center = [&](size_t m) { return double(cells[m].low[axis]) + cells[m].high[axis]; };
                return center(a) == center(b) ? a < b : center(a) < center(b);
            });
        node.children = nodes_.size();
        nodes_.resize(node.children + 2);
        split(node.children, begin, mid);
        split(node.children + 1, mid, end);
    }
    nodes_[index] = node;
}
CellIndex::Neighbors CellIndex::nearPoints(const std::vector<Vec3>& points) const {
    Neighbors result;
    if (nodes_.empty())
        return result;
    const double limit = double(prepare) * prepare;
    for (auto point : points) {
        auto visit = [&](auto& self, size_t index) -> void {
            const auto& n = nodes_[index];
            if (squareDistance(point, n.low, n.high) > limit)
                return;
            if (n.children) {
                self(self, n.children);
                self(self, n.children + 1);
            } else
                for (size_t i = n.begin; i < n.end; ++i) {
                    ++result.checked;
                    size_t key = indices_[i];
                    const auto& c = cells[key];
                    double d = squareDistance(point, c.low, c.high);
                    if (d > limit)
                        continue;
                    auto [it, added] = result.distance.try_emplace(key, d);
                    if (!added)
                        it->second = std::min(it->second, d);
                }
        };
        visit(visit, 0);
    }
    return result;
}
} // namespace ifscape::scene

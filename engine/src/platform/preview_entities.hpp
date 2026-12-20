#pragma once

#include "runtime/runtime.hpp"
#include "scene/components.hpp"
#include <string>
#include <vector>

namespace ifscape {

// Private to a hidden Windows development player. Compare inspected values,
// never authored files: scripts, physics and streaming can move other rows.
class PreviewEntities {
    struct Row {
        std::string id;
        std::string bytes;
    };
    std::vector<Row> rows_;
    std::string token_;
    static constexpr size_t limit = 64 * 1024 * 1024;

    Json collect(const Runtime& runtime, const std::string& requested, const std::string& token, Json& report) {
        const auto& objects = runtime.context().world.entities();
        if (objects.size() < 256 || objects.size() > 131072) {
            clear();
            return runtime.inspect();
        }
        if (objects.size() != rows_.size()) {
            clear();
            rows_.resize(objects.size());
        }
        bool match = !requested.empty() && requested == token_;
        size_t retained = rows_.capacity() * sizeof(Row);
        size_t index = 0, omitted = 0;
        std::string encoded;
        auto unchanged = [&](const std::string& id) {
            auto& row = rows_.at(index++);
            if (row.id != id) {
                match = false;
                row.id = id;
            }
            const bool same = row.bytes == encoded;
            if (!same)
                row.bytes = encoded;
            retained += row.id.capacity() + row.bytes.capacity() + 2;
            if (retained > limit)
                throw std::length_error("entity cache full");
            if (match && same) {
                ++omitted;
                return true;
            }
            if (index - omitted > 4096 || (index - omitted) * 2 > rows_.size())
                match = false;
            return false;
        };
        auto result =
            runtime.inspect([&](const World& world, const Entity& entity, const Vec3& origin, const Mat4* node) {
                scene::recordRow(world, entity, origin, node, encoded);
                return unchanged(entity.id);
            });
        if (!index) {
            // Streaming adds cell provenance to the completed JSON. Compare
            // that final object, not a row sampled before the cell update.
            auto& entities = result.at("entities");
            if (entities.size() != rows_.size()) {
                clear();
                return result;
            }
            Json changed = Json::object();
            for (const auto& [id, object] : entities.items()) {
                encoded.clear();
                Json::to_cbor(object, encoded);
                if (!unchanged(id) && match)
                    changed[id] = object;
            }
            if (match)
                entities.swap(changed);
        } else if (index != rows_.size()) {
            throw std::logic_error("incomplete inspection");
        } else if (!match && omitted) {
            // A late rename or large rewrite invalidated an earlier omission.
            // Only re-inspect the same paused world. Never retry the mount.
            result = runtime.inspect();
        }
        Json frame = {{"id", token}, {"count", rows_.size()}, {"cacheBytes", retained}};
        if (match)
            frame["base"] = requested;
        token_ = token;
        report["entityFrame"] = std::move(frame);
        return result;
    }

  public:
    void clear() {
        std::vector<Row>().swap(rows_);
        token_.clear();
    }

    Json capture(const Runtime& runtime, const Json& request, const std::string& token, Json& report) {
        const auto& action = request.at("action");
        const auto& key = request.at("entityBase");
        if ((action != "hold" && action != "remount") || !key.is_string())
            return runtime.inspect();
        const auto& base = key.get_ref<const std::string&>();
        if (!base.empty() && (base.size() != 32 || base.find_first_not_of("0123456789abcdef") != std::string::npos))
            return runtime.inspect();
        try {
            return collect(runtime, base, token, report);
        } catch (const std::exception&) {
            clear();
            report.erase("entityFrame");
            return runtime.inspect();
        }
    }
};

} // namespace ifscape

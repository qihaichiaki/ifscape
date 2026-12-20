#pragma once

#include <ifscape/ifscape.hpp>
#include <string>
#include <vector>

namespace ifscape {

// Private to a hidden Windows development player. Compare the exact inspected
// values, not scene files: scripts, physics and streaming can move other rows.
class PreviewEntities {
    struct Row {
        std::string id;
        std::string bytes;
    };
    std::vector<Row> rows_;
    std::string token_;
    static constexpr size_t limit = 64 * 1024 * 1024;

    void capture(Json& report, const std::string& requested, const std::string& token) {
        auto& entities = report.at("final").at("entities");
        if (!entities.is_object() || entities.size() < 256 || entities.size() > 131072) {
            clear();
            return;
        }
        if (entities.size() != rows_.size()) {
            clear();
            rows_.resize(entities.size());
        }
        bool match = !requested.empty() && requested == token_;
        std::vector<size_t> changed;
        size_t retained = rows_.capacity() * sizeof(Row);
        size_t index = 0;
        std::string encoded;
        for (auto it = entities.cbegin(); it != entities.cend(); ++it, ++index) {
            auto& row = rows_[index];
            if (it.key() != row.id) {
                match = false;
                row.id = it.key();
            }
            // CBOR preserves types and signed zero. Keep a single baseline
            // without retaining a second tree of JSON allocations.
            encoded.clear();
            Json::to_cbor(it.value(), encoded);
            if (encoded != row.bytes) {
                if (match) {
                    changed.push_back(index);
                    if (changed.size() > 4096 || changed.size() * 2 > entities.size())
                        match = false;
                }
                row.bytes = encoded;
            }
            retained += row.id.capacity() + row.bytes.capacity() + 2;
            if (retained > limit) {
                clear();
                return;
            }
        }
        Json frame = {{"id", token}, {"count", rows_.size()}, {"cacheBytes", retained}};
        Json delta = Json::object();
        if (match) {
            frame["base"] = requested;
            for (const auto n : changed) {
                const auto& id = rows_[n].id;
                delta[id] = entities.at(id);
            }
        }
        token_ = token;
        report["entityFrame"] = std::move(frame);
        if (match)
            entities.swap(delta);
    }

  public:
    void clear() {
        std::vector<Row>().swap(rows_);
        token_.clear();
    }

    void apply(const Json& request, const std::string& token, Json& report) {
        if (!request.contains("entityBase") || !report.value("ok", false))
            return;
        try {
            const auto& action = request.at("action");
            if (action != "hold" && action != "remount")
                return;
            const auto& base = request.at("entityBase").get_ref<const std::string&>();
            if (!base.empty() && (base.size() != 32 || base.find_first_not_of("0123456789abcdef") != std::string::npos))
                return;
            capture(report, base, token);
        } catch (const std::exception&) {
            // The successful game operation must never be retried because
            // a transport optimization failed. The original rows are intact.
            clear();
            report.erase("entityFrame");
        }
    }
};

} // namespace ifscape

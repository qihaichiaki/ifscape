#pragma once

#include "cell_index.hpp"
#include "cell_library.hpp"

namespace ifscape {
struct Graphics;
class CellStream {
  public:
    CellStream(const Json& spec, const Paths& paths, const World& world);
    bool update(Context& ctx);
    bool requestedTrim() const { return pendingTrim_; }
    void trimmed(uint64_t files, uint64_t bytes);
    void prefetch(Graphics& renderer);
    bool overrideSources(Context& ctx, std::vector<Vec3> points, const std::vector<std::string>& pins);
    Json state() const;
    void inspect(Json& report) const;
#ifdef IFSCAPE_DEV
    struct Preview {
        std::map<std::string, Entity> objects;
        Json report;
        bool trim{};
    };
    Preview preview(const World& world, float aspect, const Json& cells);
    Json source(const std::string& id) const;
    void clearPreview();
#endif

  private:
    using Set = std::set<size_t>;
    scene::CellIndex index_;
    scene::CellLibrary library_;
#ifdef IFSCAPE_DEV
    std::map<std::string, std::shared_ptr<const scene::CellLibrary::Preview>> previews_;
    std::map<std::string, uintmax_t> visited_;
#endif
    std::vector<Vec3> manual_, sources_;
    Set active_, baseline_, pins_;
    std::vector<std::string> requested_;
    size_t checked_{};
    uint64_t frame_{}, activations_{}, departures_{};
    bool pendingTrim_{};
    uint64_t trims_{}, discardedFiles_{}, discardedBytes_{};
    uint64_t planned_{};
    std::optional<size_t> owner(std::string_view id) const;
    bool change(Context& ctx, std::vector<Vec3> points, Set pins);
    void transfer(World& world, const Set& arriving, const Set& departing);
};
} // namespace ifscape

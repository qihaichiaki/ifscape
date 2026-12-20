#pragma once
#include "gl.hpp"

namespace ifscape::render {
// Scene correction and display transform. Look volumes are immutable
// within an asset generation. Rendering the lens never grades twice.
class Grading {
    struct Volume {
        Image texture;
        int side{};
        bool linear{};
        Vec3 low{}, high{};
        size_t bytes() const { return size_t(side) * side * side * 8; }
    };

  public:
    explicit Grading(Assets& assets);
    const Volume& load(const std::string& file);
    void trim(const Assets::Names& keep);
    void apply(Program& program, const Environment& env);
    Json stats() const;

  private:
    Assets& assets_;
    Image blank_;
    std::map<std::string, Volume> cache_;
    std::string current_;
    bool filmic_{};
};
} // namespace ifscape::render

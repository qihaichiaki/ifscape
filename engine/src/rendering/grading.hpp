#pragma once
#include "gl.hpp"
#include "color_table.hpp"

namespace ifscape::render {
// Scene correction and display transform. Look volumes are immutable
// within an asset generation. Rendering the lens never grades twice.
class Grading {
    struct Volume : ColorTable {
        Image texture;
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

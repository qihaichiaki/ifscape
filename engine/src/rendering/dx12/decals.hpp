#pragma once
#include "images.hpp"

namespace ifscape::render::dx12 {
class Decals {
  public:
    void begin();
    void add(Images&, const Decal3D&, const Mat4&, const std::string& id);
    glm::uvec4 upload(Device&);
    Json stats() const;
#ifdef IFSCAPE_DEV
    std::vector<std::string> names;
#endif
  private:
    // No strings or asset pointers cross frames. Image views remain live in
    // Images and are resolved again after hot reload or cell eviction.
    struct Input {
        Mat4 matrix;
        Vec4 color, surface, blend;
        glm::uvec4 maps;
        int32_t priority;
    };
    std::vector<Input> inputs_, previous_;
    std::shared_ptr<RawBuffer> page_;
    glm::uvec4 layout_{};
    uint32_t nodes_{}, peak_{}, references_{};
    bool reused_{};
};
} // namespace ifscape::render::dx12

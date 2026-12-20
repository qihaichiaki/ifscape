#pragma once
#include "scene.hpp"
#include "surface.hpp"

namespace ifscape::render::dx12 {
class Lens {
    Device& d_;
    struct Layers {
        ColorSurface front, back;
        Layers(Device& d, int w, int h) : front(d, w, h), back(d, w, h) {}
    };
    struct Buffers {
        Layers split, blur;
        ColorSurface widest;
        Buffers(Device&, int w, int h, int tile);
    };
    Pipeline split_, support_, blur_, focus_;
    std::shared_ptr<Buffers> buffers_;
    std::shared_ptr<ColorSurface> glass_;
    float radius_{}, reach_{}, invNear_{}, invFar_{};
    int span_{};

  public:
    explicit Lens(Device& d) : d_(d) {}
    bool begin(Viewport, int width, int height, const Camera3D&, bool glass);
    CpuView glass(CpuView z);
    void finishGlass() { glass_->read(d_); }
    bool active() const { return bool(buffers_); }
    void resolve(PostData&);
    size_t bytes() const;
    Json stats() const;
};
inline void passOptions(Device& d, const PostData& data) {
    static_assert(sizeof(PostData) <= 80 && sizeof(PostData) % 4 == 0);
    d.cmd->SetGraphicsRoot32BitConstants(1, sizeof(PostData) / 4, &data, 0);
}
} // namespace ifscape::render::dx12

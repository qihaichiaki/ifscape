#pragma once
#include "gl.hpp"
#include <array>

namespace ifscape::render {
Vec3 radiance(Vec3 srgb);

class Shadows {
public:
    static constexpr int resolution=2048;
    void prepare(const Camera3D& camera,const Environment& environment);
    const Mat4& begin(int index);
    void apply(Program& shader) const;
    int count() const { return count_; }
    size_t bytes() const { return size_t(resolution)*resolution*layers_*4; }
private:
    int count_{}, layers_{};
    float angularRadius_{};
    std::array<Mat4,3> matrices_{};
    Framebuffer shadow_;
    Image depths_;
    Sampler raw_;
};

// A CPU-built screen grid is usable on WebGL 2 as well as desktop GL 3.3.
// It stores indices after the light records, so a fragment visits only its tile.
class LightGrid {
public:
    static constexpr int columns=32,rows=18,slices=48,perTile=16,capacity=512;
    static constexpr int clusters=columns*rows*slices, stride=16;
    struct Light {
        Vec4 centerRadius,energyCosOuter,axisCosInner;
        float score;
    };
    void gather(const World& world);
    void build(const Mat4& viewProjection,int width,int height);
    void apply(Program& shader) const;
    size_t total() const { return lights_.size(); }
    int count() const { return count_; }
    int overflow() const { return overflow_; }
private:
    Image atlas_;
    std::vector<Light> lights_;
    std::vector<std::array<Vec4,4>> data_;
    Vec2 scale_{};
    int count_{},overflow_{};
    bool initialized_{};
};
} // namespace ifscape::render

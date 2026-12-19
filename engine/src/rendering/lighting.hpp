#pragma once
#include "gl.hpp"
#include <array>

namespace ifscape::render {
Vec3 radiance(Vec3 srgb);

class DepthLayers {
public:
    void prepare(int size,int count,int unit);
    void begin(int layer) const;
    void bind(int unit) const;
    size_t bytes() const { return size_t(size_)*size_*layers_*4; }
private:
    Framebuffer target_;
    Image depths_;
    int layers_{},size_{};
};

class Shadows {
public:
    static constexpr int resolution=2048;
    void prepare(const Camera3D& camera,const Environment& environment);
    const Mat4& begin(int index);
    void apply(Program& shader) const;
    int count() const { return count_; }
    size_t bytes() const { return layers_.bytes(); }
private:
    int count_{};
    float angularRadius_{};
    std::array<Mat4,3> matrices_{};
    DepthLayers layers_;
    Sampler raw_;
    bool initialized_{};
};

// A CPU-built screen grid is usable on WebGL 2 as well as desktop GL 3.3.
// It stores indices after the light records, so a fragment visits only its tile.
class LightGrid {
public:
    static constexpr int columns=32,rows=18,slices=48,perTile=16,capacity=512;
    static constexpr int clusters=columns*rows*slices, stride=16;
    static constexpr int maxSpots=8, resolution=1024, cookieSize=512;
    void gather(const World& world,Textures& textures);
    const Mat4& begin(int shadow) const;
    void build(const Mat4& viewProjection,int width,int height);
    void apply(Program& shader) const;
    size_t total() const { return lights_.size(); }
    int count() const { return count_; }
    int overflow() const { return overflow_; }
    int shadows() const { return shadows_; }
    int projections() const { return spots_; }
    int dropped() const { return dropped_; }
    int volumes() const { return lampCount_; }
    int volumeOverflow() const { return skippedVolumes_; }
    void medium(Program& shader) const;
    size_t bytes() const;
private:
    struct Light {
        Vec4 centerRadius,energyCosOuter,axisCosInner;
        Vec3 up;
        float score;
        const Light3D* source;
        Vec4 projection{-1.f}; // projection matrix, shadow layer, cookie layer, texel scale
    };
    void project(Textures& textures);
    void cookies(Textures& textures,const std::array<std::string_view,maxSpots>& names,int count);
    DepthLayers layers_;
    Image filters_;
    std::array<std::string,maxSpots> resident_;
    int shadows_{},spots_{},dropped_{},filtersAllocated_{};
    std::array<Mat4,maxSpots> matrices_{};
    std::array<int,maxSpots> shadowIndex_{};
    std::array<Vec4,4*maxSpots> lamps_{};
    int lampCount_{},skippedVolumes_{};
    Image atlas_;
    std::vector<Light> lights_;
    std::vector<std::array<Vec4,4>> data_;
    Vec2 scale_{};
    int count_{},overflow_{};
    bool initialized_{};
};
} // namespace ifscape::render

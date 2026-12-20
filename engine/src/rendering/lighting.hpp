#pragma once
#include "gl.hpp"
#include "frame_data.hpp"
#include "cluster.hpp"
#include <array>

namespace ifscape::render {
void applyMist(Program& shader,const World& world,Vec4 clip={0,0,0,1});

class DepthLayers {
public:
  void prepare(int size, int count, int unit, int layout = 0);
  void begin(int layer, bool clear = true) const;
  GLuint texture() const { return depths_.id(); }
  void bind(int unit) const;
  unsigned revision() const { return revision_; }
  int resolution() const { return size_; }
  size_t bytes() const { return size_t(size_) * size_ * layers_ * 4; }

private:
    Framebuffer target_;
    Image depths_;
    int layers_{}, size_{}, layout_{};
    unsigned revision_{};
};

struct ShadowView {
    const DepthLayers& target;
    const Mat4& vp;
    int layer;
    // Four point-light faces share one array layer. A full layer serves
    // the sun or a spotlight and keeps its original viewport.
    int tile = -1;
    int size() const { return tile < 0 ? target.resolution() : target.resolution() / 2; }
    int x() const { return tile < 0 ? 0 : (tile & 1) * size(); }
    int y() const { return tile < 0 ? 0 : (tile >> 1) * size(); }
    void begin(bool clear = true, bool partial = false) const;
};

class Shadows {
public:
    static constexpr int resolution=2048;
    void clearFrame() { count_=0; }
    void prepare(const Camera3D& camera,const Environment& environment);
    ShadowView shadow(int index) const { return {layers_, matrices_[index], index}; }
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

// GL 4.3 assigns each cluster on the GPU. WebGL 2 packs
// a 32-bit entry per cell on the CPU, with longer lists in an overflow area.
class LightGrid {
public:
    static constexpr int columns=ClusterView::columns,rows=ClusterView::rows,clusters=ClusterView::count;
    static constexpr int perTile=16,capacity=512,stride=128,headers=capacity*2*4;
    static constexpr int atlasRows(int banks) {
        return (headers+banks*(clusters/4+clusters*2)+stride-1)/stride;
    }
    static constexpr int maxSpots=8, resolution=1024, cookieSize=512;
    static constexpr int maxPoints = 8, pointSize = resolution / 2;
    void gather(const World& world,Textures& textures);
    void clearFrame() {
        lights_.clear();
        occluders_.clear();
        count_=overflow_=contacts_=excess_=0;
        shadows_=spots_=dropped_=lampCount_=skippedVolumes_=0;
        points_ = pointOverflow_ = pointLimit_ = 0;
        uploaded_=0;
    }
    void occlude(Vec3 a,Vec3 b,float radius,float strength);
    ShadowView shadow(int index) const { return {layers_, matrices_[shadowIndex_[index]], index}; }
    int pointFaces() const { return points_ * 6; }
    ShadowView pointFace(int index) const { return {layers_, pointViews_[index], shadows_ + index / 4, index % 4}; }
    void describePointShadows(Json& result) const;
    void build(Assets& assets, const Mat4& viewProjection, int width, int height);
    void describe(Json& result) const;
    void apply(Program& shader) const;
    size_t total() const { return lights_.size(); }
    int count() const { return count_; }
    int overflow() const { return overflow_; }
    int occluders() const { return contacts_; }
    int occlusionOverflow() const { return excess_; }
    int shadows() const { return shadows_; }
    int projections() const { return spots_; }
    int dropped() const { return dropped_; }
    int volumes() const { return lampCount_; }
    int volumeOverflow() const { return skippedVolumes_; }
    void medium(Program& shader) const;
    size_t bytes() const;
    size_t uploadBytes() const { return uploaded_; }
private:
    struct Light {
        Vec4 centerRadius,energyCosOuter,axisCosInner;
        Vec3 up;
        float score;
        const Light3D* source;
        unsigned sceneOrder{};
        Vec4 projection{-1.f}; // projection matrix, shadow layer, cookie layer, texel scale
    };
    void project(Textures& textures, int pointLimit);
    void pointShadows(int limit);
    void cookies(Textures& textures,const std::array<std::string_view,maxSpots>& names,int count);
    DepthLayers layers_;
    Image filters_;
    std::array<std::string,maxSpots> resident_;
    int shadows_{},spots_{},dropped_{},filtersAllocated_{};
    std::array<Mat4,maxSpots> matrices_{};
    std::array<int,maxSpots> shadowIndex_{};
    int points_{}, pointOverflow_{}, pointLimit_{};
    std::array<Mat4, 6 * maxPoints> pointViews_{};
    std::array<Vec4,4*maxSpots> lamps_{};
    int lampCount_{},skippedVolumes_{};
    std::vector<Light> lights_;
    struct Capsule { Vec4 centerRadius,a,b; };
    std::vector<Capsule> occluders_;
#ifndef __EMSCRIPTEN__
    struct NativeGrid {
        explicit NativeGrid(Assets& assets) : shader(assets, "light_grid.comp") {}
        static constexpr int lights = 2048, contacts = 1024;
        static constexpr unsigned perCell = 64, perContact = 32;
        Program shader;
        Buffer records, cells, spans, counters;
        std::vector<Vec4> sources, upload;
        std::array<std::vector<Vec4>, ClusterView::slices> slabs;
        size_t allocated{}, payload{};
        mutable std::array<GLuint, 4> values{};
        mutable bool pending{};
        std::array<GLuint, 4> stats() const;
    };
    std::optional<NativeGrid> native_;
    void buildNative(Assets&, const Mat4&);
#else
    Image atlas_;
    int banks_{};
    std::vector<Vec4> data_;
    std::vector<std::array<uint16_t,perTile>> slots_;
#endif
    size_t uploaded_{};
    Vec2 scale_{};
    int count_{}, overflow_{}, contacts_{}, excess_{};
};
} // namespace ifscape::render

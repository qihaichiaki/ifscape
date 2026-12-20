#pragma once
#include <ifscape/ifscape.hpp>
#include <algorithm>
#include <array>
#include <cmath>

namespace ifscape::render {
// Matches cluster() in lighting.glsl. Perspective depth is clip W.
// Use an orthonormal frame even for the handedness reversal of a mirror.
class ClusterView {
public:
    static constexpr int columns=32, rows=18, slices=48, count=columns*rows*slices;
    explicit ClusterView(const Mat4& vp):vp_(vp) {
        const auto planes=glm::transpose(vp);
        const Vec3 x(planes[0]), y(planes[1]), z(planes[3]);
        span_={glm::length(x),glm::length(y)};
        ortho_=glm::length(z)<1.e-6f;
        axes_=glm::transpose(glm::mat3(x/span_.x,y/span_.y,ortho_?glm::normalize(Vec3(planes[2])):glm::normalize(z)));
    }

    // Visit a conservative set of tiles for either a sphere (cosine < 0)
    // or the spherical sector of a finite spotlight. The latter is tighter
    // than a cone with a flat cap at range / cos(halfAngle).
    struct Slab {
        int slice;
        glm::ivec2 first, last;
        Vec2 step;
        float depth, reach, limit;
        Vec3 center, axis;
        float sine;
    };
    bool orthographic() const { return ortho_; }

    template <class F> void slabs(Vec4 bounds, Vec3 direction, float cosine, F&& output) const {
        const Vec4 clip=vp_*Vec4(Vec3(bounds),1);
        const Vec3 p(Vec2(clip)/span_,clip.w);
        const float radius=bounds.w*1.0001f+1.e-4f;
        const bool spot=cosine>=0;
        const Vec3 axis=axes_*direction;
        const float sine=spot?std::sqrt(std::max(0.f,1-cosine*cosine)):0.f;
        const auto extent=[&](float d) {
            if (!spot || d>=cosine) return radius;
            const float lateral=std::sqrt(std::max(0.f,1-d*d));
            return radius*std::max(0.f,cosine*d+sine*lateral)+radius*.0001f;
        };
        // Project the sector onto the three view axes before binning.
        Vec3 lo=p-Vec3(extent(-axis.x),extent(-axis.y),extent(-axis.z));
        Vec3 hi=p+Vec3(extent(axis.x),extent(axis.y),extent(axis.z));
        if (ortho_) lo.z=hi.z=clip.w;
        if (hi.z<=0) return;
        lo.z=std::max(lo.z,0.f);
        const auto slice=[](float w) { return std::min(slices-1,int(std::log2(1+w)*4)); };
        const int start=slice(lo.z),end=slice(hi.z);
        for (int z=start;z<=end;++z) {
            const float nearZ=std::max(lo.z,depth_[z]);
            const float farZ=z==slices-1?hi.z:std::min(hi.z,depth_[z+1]);
            const float dz=std::max({nearZ-p.z,0.f,p.z-farZ});
            const float extentXY=std::sqrt(std::max(0.f,radius*radius-dz*dz));
            const Vec2 a=span_*glm::max(Vec2(lo),Vec2(p)-extentXY);
            const Vec2 b=span_*glm::min(Vec2(hi),Vec2(p)+extentXY);
            if (a.x>farZ || a.y>farZ || b.x< -farZ || b.y< -farZ) continue;
            const auto cell=[](Vec2 e) {
                return glm::ivec2(glm::clamp((e*.5f+.5f)*Vec2(columns,rows),Vec2(0),Vec2(columns-1,rows-1)));
            };
            const Vec2 first=nearZ<=1.e-6f?Vec2(-1):glm::min(a/nearZ,a/farZ);
            const Vec2 last=nearZ<=1.e-6f?Vec2(1):glm::max(b/nearZ,b/farZ);
            const auto begin=cell(first),endCell=cell(last);
            const float half=(farZ-nearZ)*.5f, depth=(farZ+nearZ)*.5f;
            const Vec2 step=2.f*depth/(span_*Vec2(columns,rows));
            // A sphere enclosing a tile frustum within this slab. At the
            // edge of the screen the projected motion is at most half/span.
            const float reach=glm::length(Vec3(.5f*step+half/span_,half))+radius*.0002f;
            const float limit=(radius+reach)*(radius+reach);
            output(Slab{z, begin, endCell, step, depth, reach, limit, p, axis, sine});
        }
    }

    template <class F> void visit(Vec4 bounds, Vec3 direction, float cosine, F&& tile) const {
        slabs(bounds, direction, cosine, [&](const Slab& s) {
            const auto& [z, begin, endCell, step, depth, reach, limit, p, axis, sine] = s;
            for (int y=begin.y;y<=endCell.y;++y)
                for (int x = begin.x; x <= endCell.x; ++x) {
                    if (!ortho_) {
                        const Vec3 delta(Vec2(x + .5f - columns * .5f, y + .5f - rows * .5f) * step - Vec2(p),
                                         depth - p.z);
                        const float dd = glm::dot(delta, delta);
                        if (dd > limit)
                            continue;
                        if (cosine >= 0) {
                            const float t = glm::dot(delta, axis), cap = reach + sine * t;
                            if (t < -reach || cosine * cosine * (dd - t * t) > cap * cap)
                                continue;
                        }
                    }
                    tile((z * rows + y) * columns + x);
                }
        });
    }

private:
    Mat4 vp_;
    glm::mat3 axes_;
    Vec2 span_;
    bool ortho_;
    inline static const auto depth_=[] {
        std::array<float,slices+1> result{};
        for (int i=0;i<=slices;++i) result[i]=std::exp2(i*.25f)-1;
        return result;
    }();
};
} // namespace ifscape::render

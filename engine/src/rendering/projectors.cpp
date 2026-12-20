#include "lighting.hpp"
#include "cube.hpp"
#include "native_device.hpp"
#include <glm/gtc/matrix_transform.hpp>
#include <algorithm>
#include <cmath>
#include <stdexcept>

namespace ifscape::render {
namespace {
bool hasPointShadows() {
#ifdef __EMSCRIPTEN__
    return false;
#else
    return true;
#endif
}
} // namespace

void LightGrid::describePointShadows(Json& result) const {
    result["pointShadowSupported"] = hasPointShadows();
    result["pointShadowLimit"] = pointLimit_;
    result["pointShadowSize"] = hasPointShadows() ? pointSize : 0;
    result["pointShadows"] = points_;
    result["pointShadowOverflow"] = pointOverflow_;
}

void LightGrid::pointShadows(int limit) {
    std::array<Light*, maxPoints> selected{};
    points_ = pointOverflow_ = 0;
    pointLimit_ = hasPointShadows() ? std::clamp(limit, 0, maxPoints) : 0;
    for (auto& light : lights_) {
        const auto& lamp = *light.source;
        if (!lamp.shadows || lamp.cone != 0)
            continue;
        if (points_ >= pointLimit_ || lamp.range < .01f)
            ++pointOverflow_;
        else
            selected[points_++] = &light;
    }
    // Preserve physical tiles when only a light's priority or score changes.
    std::sort(selected.begin(), selected.begin() + points_,
              [](const Light* a, const Light* b) { return a->sceneOrder < b->sceneOrder; });
    for (int i = 0; i < points_; ++i) {
        auto& light = *selected[i];
        const float range = light.centerRadius.w;
        const Vec3 origin(light.centerRadius);
        // Four guard texels per side keep PCF footprints on the same tile.
        const float slope = float(pointSize) / (pointSize - 8.f);
        const auto projection = glm::perspective(2.f * std::atan(slope), 1.f, std::min(.025f, range * .01f), range);
        const auto translate = glm::translate(Mat4(1), -origin);
        for (int k = 0; k < 6; ++k)
            pointViews_[i * 6 + k] = projection * glm::lookAt(Vec3(0), cubeAxes[k], cubeUp[k]) * translate;
        // Point lights use analytic face coordinates and share spotDepth.
        // A - B / majorDistance is the perspective hardware depth.
        light.energyCosOuter.w = -3.f;
        light.projection = {-2.f, float(4 * shadows_ + 6 * i), .5f - .5f * projection[2][2], -.5f * projection[3][2]};
    }
}

void LightGrid::project(Textures& textures, int pointLimit) {
    std::array<std::string_view,maxSpots> names{};
    std::array<Light*, maxSpots> casters{};
    shadows_=spots_=dropped_=0;
    int count=0;
    for (auto& l:lights_) {
        const auto& lamp=*l.source;
        if (lamp.cone == 0 || (!lamp.shadows && lamp.cookie.empty()))
            continue;
        if (spots_==maxSpots || lamp.cone<.1f || lamp.cone>=90 || lamp.range<.01f) {
            ++dropped_;
            continue;
        }
        const Vec3 direction(l.axisCosInner),position(l.centerRadius);
        auto up=l.up;
        if (glm::length(glm::cross(direction,up))<1.e-6f)
            up=std::abs(direction.y)>.95f?Vec3(0,0,1):Vec3(0,1,0);
        const float half=glm::radians(lamp.cone);
        const auto projection=glm::perspective(half*2,1.f,std::min(.08f,lamp.range*.05f),lamp.range);
        matrices_[spots_]=projection*glm::lookAt(position,position+direction,up);
        l.projection.x=float(spots_);
        l.projection.w=2.f*std::tan(half)/resolution;
        if (lamp.shadows)
            casters[shadows_++] = &l;
        if (!lamp.cookie.empty()) names[count++]=lamp.cookie;
        ++spots_;
    }
    // Priority selects the projectors, but camera movement and brightness
    // changes must not shuffle the depth layers of an unchanged selection.
    std::sort(casters.begin(), casters.begin() + shadows_,
              [](const Light* a, const Light* b) { return a->sceneOrder < b->sceneOrder; });
    for (int layer = 0; layer < shadows_; ++layer) {
        auto& light = *casters[layer];
        light.projection.y = float(layer);
        shadowIndex_[layer] = int(light.projection.x);
    }
    // A moving camera can reorder lights every frame. Key texture slots by
    // filename so moving a light never triggers a new upload.
    std::sort(names.begin(),names.begin()+count);
    count=int(std::unique(names.begin(),names.begin()+count)-names.begin());
    for (auto& l:lights_) if (l.projection.x>=0 && !l.source->cookie.empty())
        l.projection.z=float(std::find(names.begin(),names.begin()+count,l.source->cookie)-names.begin());
    pointShadows(pointLimit);
    layers_.prepare(resolution, shadows_ + (pointFaces() + 3) / 4, 14, shadows_);
    cookies(textures,names,count);
    lampCount_=skippedVolumes_=0;
    for (const auto& l:lights_) if (l.source->scatter>0) {
        if (lampCount_==maxSpots) { ++skippedVolumes_; continue; }
        auto index=lampCount_++*4;
        lamps_[index]=l.centerRadius;
        lamps_[index+1]=l.energyCosOuter*Vec4(Vec3(l.source->scatter),1);
        lamps_[index+2]=l.axisCosInner;
        lamps_[index+3]=l.projection;
    }
}
void LightGrid::medium(Program& shader) const {
    apply(shader);
    shader.set("lampCount",lampCount_);
    glUniform4fv(shader.location("lamps[0]"),lampCount_*4,&lamps_.front()[0]);
}
void LightGrid::cookies(Textures& textures,const std::array<std::string_view,maxSpots>& names,int count) {
    // Copy on changes only. Use the texture bank's existing decoded images,
    // including embedded mip chains used elsewhere in the same scene.
    if (!filtersAllocated_ || (count>0 && count>filtersAllocated_)) {
        glActiveTexture(GL_TEXTURE15);
        glBindTexture(GL_TEXTURE_2D_ARRAY,filters_.id());
        filtersAllocated_=count?count:-1;
        const int n=count?cookieSize:1;
        glTexImage3D(GL_TEXTURE_2D_ARRAY,0,GL_RGBA8,n,n,std::max(1,count),0,GL_RGBA,GL_UNSIGNED_BYTE,nullptr);
        glTexParameteri(GL_TEXTURE_2D_ARRAY,GL_TEXTURE_MIN_FILTER,count?GL_LINEAR_MIPMAP_LINEAR:GL_LINEAR);
        glTexParameteri(GL_TEXTURE_2D_ARRAY,GL_TEXTURE_MAG_FILTER,GL_LINEAR);
        glTexParameteri(GL_TEXTURE_2D_ARRAY,GL_TEXTURE_WRAP_S,GL_CLAMP_TO_EDGE);
        glTexParameteri(GL_TEXTURE_2D_ARRAY,GL_TEXTURE_WRAP_T,GL_CLAMP_TO_EDGE);
        resident_.fill({});
    }
    bool dirty=false;
    for (int i=0;i<count;++i) {
        if (resident_[i]==names[i]) continue;
        const auto& source=textures.get(std::string(names[i]),true);
        Framebuffer from,to;
        glBindFramebuffer(GL_READ_FRAMEBUFFER,from.id());
        glFramebufferTexture2D(GL_READ_FRAMEBUFFER,GL_COLOR_ATTACHMENT0,GL_TEXTURE_2D,source.id(),0);
        glBindFramebuffer(GL_DRAW_FRAMEBUFFER,to.id());
        glFramebufferTextureLayer(GL_DRAW_FRAMEBUFFER,GL_COLOR_ATTACHMENT0,filters_.id(),0,i);
        glBlitFramebuffer(0,0,source.width,source.height,0,0,cookieSize,cookieSize,GL_COLOR_BUFFER_BIT,GL_LINEAR);
        glBindFramebuffer(GL_FRAMEBUFFER,0);
        resident_[i]=names[i];
        dirty=true;
    }
    if (dirty) {
        glActiveTexture(GL_TEXTURE15);
        glBindTexture(GL_TEXTURE_2D_ARRAY,filters_.id());
        glGenerateMipmap(GL_TEXTURE_2D_ARRAY);
        checkGL("light cookie upload");
    }
}
size_t LightGrid::bytes() const {
    size_t storage = 0;
#ifndef __EMSCRIPTEN__
    if (native_)
        storage = native_->allocated + native_->payload;
#else
    if (banks_)
        storage = size_t(atlasRows(banks_)) * stride * sizeof(Vec4);
#endif
    return storage + layers_.bytes() + size_t(std::max(filtersAllocated_, 0)) * cookieSize * cookieSize * 4 * 4 / 3;
}
} // namespace ifscape::render

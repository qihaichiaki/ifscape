#include "lighting.hpp"
#include "native_device.hpp"
#include <glm/gtc/matrix_transform.hpp>
#include <algorithm>
#include <cmath>
#include <stdexcept>

namespace ifscape::render {
Vec3 radiance(Vec3 c) {
    c=glm::max(c,Vec3(0));
    return glm::mix(c/12.92f,glm::pow((c+.055f)/1.055f,Vec3(2.4f)),glm::greaterThan(c,Vec3(.04045f)));
}
void applyMist(Program& program,const World& world,Vec4 clip) {
    const auto& env=world.environment;
    const auto& camera=world.camera3d;
    program.set("mistProfile",Vec4(env.mistDensity,env.mistHeight,1.f/env.mistHalfHeight,
                                  std::min(camera.farPlane,std::max(0.f,env.fogEnd))));
    if (env.mistDensity<=0) return;
    program.set("mistPlane",clip);
    program.set("mistTint",Vec4(radiance(Vec3(env.mistColor)),env.mistSun));
    Vec3 forward=glm::normalize(camera.target-camera.eye);
    if (camera.ortho) forward=glm::reflect(forward,Vec3(clip));
    program.set("mistAxis",camera.ortho?forward:Vec3(0));
}
namespace {
Mat4 sunMatrix(Vec3 center,Vec3 toward,float span,int resolution) {
    const Vec3 up=std::abs(toward.y)>.97f?Vec3(0,0,1):Vec3(0,1,0);
    const Mat4 view=glm::lookAt(center+toward*span*1.8f,center,up);
    const float radius=span*.5f;
    auto result=glm::ortho(-radius,radius,-radius,radius,.02f,span*4.f)*view;
    const Vec2 projected=Vec2(result*Vec4(0,0,0,1))*float(resolution)*.5f;
    const Vec2 adjustment=(glm::round(projected)-projected)*(2.f/resolution);
    result[3].x+=adjustment.x; result[3].y+=adjustment.y;
    return result;
}
} // namespace

void DepthLayers::bind(int unit) const {
    glActiveTexture(GL_TEXTURE0+unit);
    glBindTexture(GL_TEXTURE_2D_ARRAY,depths_.id());
}
void DepthLayers::prepare(int size, int count, int unit, int layout) {
    if (layout_ != layout) {
        // A different number of full-size spot layers shifts all packed
        // cube faces even if the existing allocation is large enough.
        layout_ = layout;
        ++revision_;
    }
    if (layers_ && count<=layers_ && (!count || size==size_)) return;
    // A complete texture is required on WebGL even for inactive samplers.
    size_=count?size:1;
    layers_=std::max(1,count);
    ++revision_;
    bind(unit);
    glTexImage3D(GL_TEXTURE_2D_ARRAY,0,GL_DEPTH_COMPONENT24,size_,size_,layers_,0,
                 GL_DEPTH_COMPONENT,GL_UNSIGNED_INT,nullptr);
    glTexParameteri(GL_TEXTURE_2D_ARRAY,GL_TEXTURE_MIN_FILTER,GL_LINEAR);
    glTexParameteri(GL_TEXTURE_2D_ARRAY,GL_TEXTURE_MAG_FILTER,GL_LINEAR);
    glTexParameteri(GL_TEXTURE_2D_ARRAY,GL_TEXTURE_COMPARE_MODE,GL_COMPARE_REF_TO_TEXTURE);
    glTexParameteri(GL_TEXTURE_2D_ARRAY,GL_TEXTURE_COMPARE_FUNC,GL_LEQUAL);
    glTexParameteri(GL_TEXTURE_2D_ARRAY,GL_TEXTURE_WRAP_S,GL_CLAMP_TO_EDGE);
    glTexParameteri(GL_TEXTURE_2D_ARRAY,GL_TEXTURE_WRAP_T,GL_CLAMP_TO_EDGE);
    glBindFramebuffer(GL_FRAMEBUFFER,target_.id());
    glFramebufferTextureLayer(GL_FRAMEBUFFER,GL_DEPTH_ATTACHMENT,depths_.id(),0,0);
    const GLenum none=GL_NONE;
    glDrawBuffers(1,&none); glReadBuffer(GL_NONE);
    const auto status=glCheckFramebufferStatus(GL_FRAMEBUFFER);
    glBindFramebuffer(GL_FRAMEBUFFER,0);
    if (status!=GL_FRAMEBUFFER_COMPLETE)
        throw std::runtime_error("incomplete shadow framebuffer: "+std::to_string(status));
}
void DepthLayers::begin(int layer, bool clear) const {
    glBindFramebuffer(GL_FRAMEBUFFER,target_.id());
    glFramebufferTextureLayer(GL_FRAMEBUFFER,GL_DEPTH_ATTACHMENT,depths_.id(),0,layer);
    glViewport(0,0,size_,size_);
    if (clear)
        glClear(GL_DEPTH_BUFFER_BIT);
}

void ShadowView::begin(bool clear, bool partial) const {
    if (tile < 0) {
        target.begin(layer, clear);
        return;
    }
    target.begin(layer, false);
    glViewport(x(), y(), size(), size());
    if (!clear)
        return;
    if (!partial) {
        glEnable(GL_SCISSOR_TEST);
        glScissor(x(), y(), size(), size());
    }
    glClear(GL_DEPTH_BUFFER_BIT);
    if (!partial)
        glDisable(GL_SCISSOR_TEST);
}

void Shadows::prepare(const Camera3D& camera,const Environment& env) {
    count_=env.shadows?std::clamp(env.shadowCascades,1,3):0;
    angularRadius_=std::min(.072f,.031f*env.shadowSoftness*env.sunSize);
    layers_.prepare(resolution,count_,3);
    if (!initialized_) {
        // The same immutable depth layers serve a comparison sampler for
        // filtering and a non-comparison sampler for blocker estimation.
        glSamplerParameteri(raw_.id(),GL_TEXTURE_MIN_FILTER,GL_NEAREST);
        glSamplerParameteri(raw_.id(),GL_TEXTURE_MAG_FILTER,GL_NEAREST);
        glSamplerParameteri(raw_.id(),GL_TEXTURE_COMPARE_MODE,GL_NONE);
        glSamplerParameteri(raw_.id(),GL_TEXTURE_WRAP_S,GL_CLAMP_TO_EDGE);
        glSamplerParameteri(raw_.id(),GL_TEXTURE_WRAP_T,GL_CLAMP_TO_EDGE);
        initialized_=true;
    }
    const auto toward=glm::normalize(env.direction);
    const auto forward=glm::normalize(camera.target-camera.eye);
    float span=env.shadowSize;
    for (int i=0;i<count_;++i) {
        // Fixed world-space spans stabilize projection size across changes
        // in FOV. Far cascades lead the camera to cover the approach.
        auto center=i==0?camera.target:camera.eye+forward*(span*.28f);
        matrices_[i]=sunMatrix(center,toward,span,resolution);
        span*=3.6f;
    }
}
void Shadows::apply(Program& shader) const {
    layers_.bind(3);
    shader.set("shadowMap",3); shader.set("cascadeCount",count_);
    layers_.bind(9);
    glBindSampler(9,raw_.id());
    shader.set("shadowDepth",9); shader.set("angularRadius",angularRadius_);
    const char* names[]={"shadowMatrices[0]","shadowMatrices[1]","shadowMatrices[2]"};
    for (int i=0;i<count_;++i) shader.set(names[i],matrices_[i]);
}

void LightGrid::gather(const World& world,Textures& textures) {
    lights_.clear();
    for (const auto& [id,e]:world.entities()) {
        if (!e.light || !e.visible || e.light->intensity<=0 || e.light->range<=0) continue;
        const auto& lamp=*e.light;
        const auto transform=world.matrix(id);
        const Vec3 pos(transform[3]),delta=pos-world.camera3d.eye;
        Vec3 axis=-Vec3(transform[2]);
        axis=glm::length(axis)>1e-6f?glm::normalize(axis):Vec3(0,0,-1);
        const float angle=glm::radians(lamp.cone);
        const Vec3 energy=radiance(Vec3(lamp.color))*lamp.intensity;
        const float outer=angle>0?std::cos(angle):-2.f;
        const float inner=std::cos(angle*(1-lamp.softness));
        lights_.push_back({Vec4(pos, lamp.range), Vec4(energy, outer), Vec4(axis, inner), Vec3(transform[1]),
                           glm::length(energy) / (1 + glm::dot(delta, delta)), &lamp, unsigned(lights_.size())});
    }
    std::stable_sort(lights_.begin(),lights_.end(),[](const Light& a,const Light& b) {
        if (a.source->priority!=b.source->priority) return a.source->priority>b.source->priority;
        return a.score>b.score;
    });
    project(textures, world.environment.pointShadowLimit);
}
void LightGrid::occlude(Vec3 a,Vec3 b,float radius,float strength) {
    if (radius<=0 || strength<=0) return;
    const float reach=.5f*glm::length(b-a)+5.f*radius;
    occluders_.push_back({Vec4((a+b)*.5f,reach),Vec4(a,radius),Vec4(b,strength)});
}
void LightGrid::build(Assets& assets, const Mat4& vp, int width, int height) {
    scale_=Vec2(float(columns)/std::max(1,width),float(rows)/std::max(1,height));
    count_=overflow_=contacts_=excess_=0;
#ifndef __EMSCRIPTEN__
    if (device().compute) {
        buildNative(assets, vp);
        return;
    }
#endif
    const int needed=occluders_.empty()?1:2;
    glActiveTexture(GL_TEXTURE6);
    glBindTexture(GL_TEXTURE_2D,atlas_.id());
    if (banks_<needed) {
        banks_=needed;
        glTexImage2D(GL_TEXTURE_2D,0,GL_RGBA32F,stride,atlasRows(banks_),0,GL_RGBA,GL_FLOAT,nullptr);
        glTexParameteri(GL_TEXTURE_2D,GL_TEXTURE_MIN_FILTER,GL_NEAREST);
        glTexParameteri(GL_TEXTURE_2D,GL_TEXTURE_MAG_FILTER,GL_NEAREST);
        glTexParameteri(GL_TEXTURE_2D,GL_TEXTURE_WRAP_S,GL_CLAMP_TO_EDGE);
        glTexParameteri(GL_TEXTURE_2D,GL_TEXTURE_WRAP_T,GL_CLAMP_TO_EDGE);
    }
    if (lights_.empty() && occluders_.empty()) return;
    data_.assign(headers+needed*clusters/4,Vec4(0));
    slots_.resize(clusters);
    std::array<uint8_t,clusters> counts{};
    const ClusterView view(vp);
    const auto index=[&](Vec4 bounds,std::array<Vec4,4> record,int bank,int& count,int& overflow) {
        int id=-1;
        view.visit(bounds,Vec3(record[2]),bank==0?record[1].w:-2.f,[&](int at) {
            if (id<0) {
                if (count>=capacity) { id=0; ++overflow; return; }
                // One-based ids leave zero as a terminator for the list.
                id=bank*capacity+(++count);
                std::copy(record.begin(),record.end(),data_.begin()+4*(id-1));
            }
            if (!id) return;
            auto& used=counts[at];
            if (used>=perTile) { ++overflow; return; }
            slots_[at][used++]=uint16_t(id);
        });
    };
    const auto compact=[&](int bank) {
        for (int k=0;k<clusters;++k) {
            const int n=counts[k];
            if (!n) continue;
            const auto& ids=slots_[k];
            const int key=headers+(bank*clusters+k)/4;
            // Two 11-bit ids fit exactly in a float. For longer lists the
            // negative header points to one or two additional RGBA texels.
            if (n<=2) {
                data_[key][k%4]=float(ids[0]+(n>1?2048*ids[1]:0));
                continue;
            }
            const int start=int(data_.size());
            data_[key][k%4]=-float(16*start+n-1);
            data_.resize(start+(n+7)/8,Vec4(0));
            for (int i=0;i<n;i+=2)
                data_[start+i/8][i/2%4]=float(ids[i]+(i+1<n?2048*ids[i+1]:0));
        }
    };
    for (const auto& l:lights_)
        index(l.centerRadius,{l.centerRadius,l.energyCosOuter,l.axisCosInner,l.projection},0,count_,overflow_);
    if (count_) compact(0);
    if (!occluders_.empty()) {
        counts.fill(0);
        for (const auto& v:occluders_) index(v.centerRadius,{v.a,v.b,Vec4(0),Vec4(0)},1,contacts_,excess_);
        if (contacts_) compact(1);
    }
    if (count_ || contacts_) {
        data_.resize((data_.size()+stride-1)/stride*stride);
        uploaded_+=data_.size()*sizeof(Vec4);
        glTexSubImage2D(GL_TEXTURE_2D,0,0,0,stride,GLsizei(data_.size()/stride),GL_RGBA,GL_FLOAT,data_.data());
    }
}
void LightGrid::apply(Program& shader) const {
#ifndef __EMSCRIPTEN__
    if (native_) {
        glBindBufferBase(NativeDevice::storage, 0, native_->records.id());
        glBindBufferBase(NativeDevice::storage, 1, native_->cells.id());
    } else
#endif
    {
        glActiveTexture(GL_TEXTURE6);
        glBindTexture(GL_TEXTURE_2D, atlas_.id());
    }
    layers_.bind(14); shader.set("spotDepth",14);
    glActiveTexture(GL_TEXTURE15); glBindTexture(GL_TEXTURE_2D_ARRAY,filters_.id());
    shader.set("spotCookie",15);
    if (spots_) glUniformMatrix4fv(shader.location("spotMatrix[0]"),spots_,GL_FALSE,&matrices_.front()[0][0]);
    shader.set("indirectShadows",contacts_);
    shader.set("lightGrid",6); shader.set("gridScale",scale_); shader.set("localLights",count_);
}
} // namespace ifscape::render

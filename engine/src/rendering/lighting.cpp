#include "lighting.hpp"
#include <glm/gtc/matrix_transform.hpp>
#include <algorithm>
#include <cmath>
#include <stdexcept>

namespace ifscape::render {
Vec3 radiance(Vec3 c) {
    c=glm::max(c,Vec3(0));
    return glm::mix(c/12.92f,glm::pow((c+.055f)/1.055f,Vec3(2.4f)),glm::greaterThan(c,Vec3(.04045f)));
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
void DepthLayers::prepare(int size,int count,int unit) {
    if (layers_ && count<=layers_ && (!count || size==size_)) return;
    // A complete texture is required on WebGL even for inactive samplers.
    size_=count?size:1;
    layers_=std::max(1,count);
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
void DepthLayers::begin(int layer) const {
    glBindFramebuffer(GL_FRAMEBUFFER,target_.id());
    glFramebufferTextureLayer(GL_FRAMEBUFFER,GL_DEPTH_ATTACHMENT,depths_.id(),0,layer);
    glViewport(0,0,size_,size_);
    glClear(GL_DEPTH_BUFFER_BIT);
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
const Mat4& Shadows::begin(int index) {
    layers_.begin(index);
    return matrices_[index];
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
        lights_.push_back({Vec4(pos,lamp.range),Vec4(energy,outer),Vec4(axis,inner),Vec3(transform[1]),
                           glm::length(energy)/(1+glm::dot(delta,delta)),&lamp});
    }
    std::stable_sort(lights_.begin(),lights_.end(),[](const Light& a,const Light& b) {
        if (a.source->priority!=b.source->priority) return a.source->priority>b.source->priority;
        return a.score>b.score;
    });
    project(textures);
}
void LightGrid::occlude(Vec3 a,Vec3 b,float radius,float strength) {
    if (radius<=0 || strength<=0) return;
    const float reach=.5f*glm::length(b-a)+5.f*radius;
    occluders_.push_back({Vec4((a+b)*.5f,reach),Vec4(a,radius),Vec4(b,strength)});
}
void LightGrid::build(const Mat4& vp,int width,int height) {
    scale_=Vec2(float(columns)/std::max(1,width),float(rows)/std::max(1,height));
    count_=overflow_=contacts_=excess_=0;
    const int needed=occluders_.empty()?1:2;
    glActiveTexture(GL_TEXTURE6);
    glBindTexture(GL_TEXTURE_2D,atlas_.id());
    if (banks_<needed) {
        banks_=needed;
        glTexImage2D(GL_TEXTURE_2D,0,GL_RGBA32F,4*stride,banks_*(clusters+capacity)/stride,0,GL_RGBA,GL_FLOAT,nullptr);
        glTexParameteri(GL_TEXTURE_2D,GL_TEXTURE_MIN_FILTER,GL_NEAREST);
        glTexParameteri(GL_TEXTURE_2D,GL_TEXTURE_MAG_FILTER,GL_NEAREST);
        glTexParameteri(GL_TEXTURE_2D,GL_TEXTURE_WRAP_S,GL_CLAMP_TO_EDGE);
        glTexParameteri(GL_TEXTURE_2D,GL_TEXTURE_WRAP_T,GL_CLAMP_TO_EDGE);
    }
    if (lights_.empty() && occluders_.empty()) return;
    data_.assign(needed*clusters,{Vec4(-1),Vec4(-1),Vec4(-1),Vec4(-1)});
    std::array<unsigned char,clusters> counts{};
    const Mat4 planes=glm::transpose(vp);
    const Vec3 span(glm::length(Vec3(planes[0])),glm::length(Vec3(planes[1])),glm::length(Vec3(planes[3])));
    const auto index=[&](Vec4 bounds,std::array<Vec4,4> record,int base,int& count,int& overflow) {
        const Vec4 p=vp*Vec4(Vec3(bounds),1);
        const Vec3 r=span*bounds.w;
        if (p.w+r.z<=0) return;
        Vec2 low(-1),high(1);
        if (p.w>r.z) {
            const Vec2 a=Vec2(p)-Vec2(r),b=Vec2(p)+Vec2(r);
            low=glm::min(a/(p.w-r.z),a/(p.w+r.z)); high=glm::max(b/(p.w-r.z),b/(p.w+r.z));
            if (low.x>1 || low.y>1 || high.x< -1 || high.y< -1) return;
        }
        if (count>=capacity) { ++overflow; return; }
        const auto tile=[](Vec2 v) {
            return glm::ivec2(glm::clamp((v*.5f+.5f)*Vec2(columns,rows),Vec2(0),Vec2(columns-1,rows-1)));
        };
        const auto first=tile(low),last=tile(high);
        const int row=int(data_.size());
        data_.push_back(record);
        ++count;
        // Perspective clip W is view distance along the camera axis. In an
        // orthographic view W=1 everywhere, giving an ordinary 2D grid.
        const auto slice=[](float w) {
            return std::min(slices-1,int(std::log2(1+std::max(0.f,w))*4));
        };
        const int start=slice(p.w-r.z),end=slice(p.w+r.z);
        for (int z=start;z<=end;++z) {
            for (int y=first.y;y<=last.y;++y) for (int x=first.x;x<=last.x;++x) {
                const int at=(z*rows+y)*columns+x;
                auto& used=counts[at];
                if (used>=perTile) { ++overflow; continue; }
                data_[base+at][used/4][used%4]=float(row);
                ++used;
            }
        }
    };
    for (const auto& l:lights_)
        index(l.centerRadius,{l.centerRadius,l.energyCosOuter,l.axisCosInner,l.projection},0,count_,overflow_);
    if (!occluders_.empty()) {
        counts.fill(0);
        for (const auto& v:occluders_) index(v.centerRadius,{v.a,v.b,Vec4(0),Vec4(0)},clusters,contacts_,excess_);
    }
    if (count_ || contacts_) {
        data_.resize((data_.size()+stride-1)/stride*stride);
        glTexSubImage2D(GL_TEXTURE_2D,0,0,0,4*stride,GLsizei(data_.size()/stride),GL_RGBA,GL_FLOAT,data_.data());
    }
}
void LightGrid::apply(Program& shader) const {
    glActiveTexture(GL_TEXTURE6);
    glBindTexture(GL_TEXTURE_2D,atlas_.id());
    layers_.bind(14); shader.set("spotDepth",14);
    glActiveTexture(GL_TEXTURE15); glBindTexture(GL_TEXTURE_2D_ARRAY,filters_.id());
    shader.set("spotCookie",15);
    if (spots_) glUniformMatrix4fv(shader.location("spotMatrix[0]"),spots_,GL_FALSE,&matrices_.front()[0][0]);
    shader.set("indirectShadows",contacts_);
    shader.set("lightGrid",6); shader.set("gridScale",scale_); shader.set("localLights",count_);
}
} // namespace ifscape::render

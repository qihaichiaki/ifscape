#include "effects.hpp"
#include "lighting.hpp"
#include <algorithm>
#include <cmath>

namespace ifscape::render {
Effects::Effects(Assets& assets,Textures& textures) : shader_(assets,"effects.vert","effects.frag"),textures_(textures) {
    glBindVertexArray(array_.id());
    glBindBuffer(GL_ARRAY_BUFFER,vertices_.id());
    const auto attribute=[](GLuint location,int count,size_t offset) {
        glEnableVertexAttribArray(location);
        glVertexAttribPointer(location,count,GL_FLOAT,GL_FALSE,sizeof(Vertex),reinterpret_cast<void*>(offset));
    };
    attribute(0,3,offsetof(Vertex,position)); attribute(1,2,offsetof(Vertex,uv));
    attribute(2,4,offsetof(Vertex,color)); attribute(3,1,offsetof(Vertex,mode));
    glBindVertexArray(0);
}
void Effects::submit(GLuint texture,const Vertex& a,const Vertex& b,const Vertex& c,const Vertex& d) {
    if (runs_.empty() || runs_.back().texture!=texture) runs_.push_back({texture,int(stream_.size()),0});
    runs_.back().count+=6;
    stream_.insert(stream_.end(),{a,b,c,c,b,d});
}
int Effects::draw(const Context& c,const Mat4& vp) {
    const auto& camera=c.world.camera3d;
    const auto forward=glm::normalize(camera.target-camera.eye);
    const auto right=glm::normalize(glm::cross(forward,camera.up));
    const auto up=glm::cross(right,forward);
    stream_.clear(); runs_.clear();
    ribbons::build(c, forward, right, [&](const auto& a, const auto& b, const auto& x, const auto& y) {
        submit(textures_.white().id(), a, b, x, y);
    });
    for (const auto& p:c.particles) {
        if (!p.in3D || p.glow<=0 || p.life<=0 || !p.model.empty()) continue;
        const float t=std::clamp(p.age/p.life,0.f,1.f);
        const float size=glm::mix(p.size,p.endSize,t);
        const auto color=glm::mix(p.color,p.endColor,t);
        if (size<=0 || color.a<=0) continue;
        float angle=glm::radians(p.rotation);
        const auto motion=p.velocity-forward*glm::dot(p.velocity,forward);
        const float streak=glm::length(motion)*p.stretch;
        if (streak>.0001f) angle=std::atan2(glm::dot(motion,up),glm::dot(motion,right));
        const Vec3 x=(right*std::cos(angle)+up*std::sin(angle))*(size+streak)*.5f;
        const Vec3 y=(up*std::cos(angle)-right*std::sin(angle))*size*.5f;
        const Vec4 tint(radiance(Vec3(color))*p.glow,color.a);
        const float mode=p.texture.empty()?1.f:0.f;
        const auto q=p.position;
        submit(textures_.get(p.texture).id(),{q-x+y,{0,0},tint,mode},{q+x+y,{1,0},tint,mode},
               {q-x-y,{0,1},tint,mode},{q+x-y,{1,1},tint,mode});
    }
    if (stream_.empty()) return 0;
    glEnable(GL_DEPTH_TEST); glDepthFunc(GL_LESS);
    glDepthMask(GL_FALSE); glEnable(GL_BLEND); glBlendFuncSeparate(GL_SRC_ALPHA,GL_ONE,GL_ZERO,GL_ONE);
    glDisable(GL_CULL_FACE);
    shader_.use();
    shader_.set("viewProjection",vp); shader_.set("image",0);
    shader_.set("eye",camera.eye);
    shader_.set("fog",Vec2(c.world.environment.fogStart,c.world.environment.fogEnd));
    applyMist(shader_,c.world);
    glBindVertexArray(array_.id());
    glBindBuffer(GL_ARRAY_BUFFER,vertices_.id());
    glBufferData(GL_ARRAY_BUFFER,GLsizeiptr(stream_.size()*sizeof(Vertex)),stream_.data(),GL_STREAM_DRAW);
    glActiveTexture(GL_TEXTURE0);
    for (const auto& run:runs_) {
        glBindTexture(GL_TEXTURE_2D,run.texture);
        glDrawArrays(GL_TRIANGLES,run.first,run.count);
    }
    glDepthMask(GL_TRUE); glDisable(GL_BLEND);
    checkGL("3D effects");
    return int(runs_.size());
}
} // namespace ifscape::render

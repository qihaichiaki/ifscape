#include "effects.hpp"
#include "lighting.hpp"
#include <algorithm>
#include <cmath>

namespace ifscape::render {
namespace {
// Limit both tangents by the shorter neighbouring step. The edge can
// pause and reverse in a single tick without looping past its extremum.
Vec3 tangent(Vec3 entering,Vec3 leaving) {
    float a=glm::length(entering),b=glm::length(leaving);
    if (a<1.e-6f || b<1.e-6f) return Vec3(0);
    return (entering/a+leaving/b)*(.5f*std::min(a,b));
}
Vec3 curve(Vec3 a,Vec3 b,Vec3 c,Vec3 d,float t) {
    auto ab=b-a,bc=c-b,cd=d-c;
    Vec3 p=tangent(ab,bc),q=tangent(bc,cd);
    return b+bc*(t*t*(3-2*t))+t*(1-t)*((1-t)*p-t*q);
}
}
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
    for (const auto& [name,strip]:c.trails) {
        if (strip.size()<2) continue;
        Vertex a{},b{};
        Vec3 last=right;
        for (size_t i=0;i<strip.size();++i) {
            const auto& s=strip[i];
            const auto prev=i?i-1:0;
            const auto next=std::min(i+1,strip.size()-1);
            const float t=1-std::clamp(s.age/s.life,0.f,1.f);
            const Vec4 tint(radiance(Vec3(s.color))*s.glow,s.color.a*t*t);
            if (s.base) {
                const Vec4 inner(radiance(Vec3(s.baseColor))*s.glow,s.baseColor.a*t*t);
                const Vertex u{*s.base,{0,0},inner,3}, v{s.point,{1,0},tint,3};
                if (i && strip[prev].base && strip[prev].age-s.age<3*dt) {
                    const auto& from=strip[prev];
                    const auto& lead=strip[prev?prev-1:prev];
                    const auto& tail=strip[next];
                    const bool before=lead.base && i>1 && lead.age-from.age<3*dt;
                    const bool after=tail.base && next>i && s.age-tail.age<3*dt;
                    // Subdivide only the moving head of long-lived strips, bounding
                    // the extra vertex work per ribbon. Never smooth across a break.
                    Vertex x=a,y=b;
                    if (i+24>=strip.size() && (before || after)) {
                        const auto low=before?*lead.base:2.f*a.position-u.position;
                        const auto high=after?*tail.base:2.f*u.position-a.position;
                        const auto left=before?lead.point:2.f*b.position-v.position;
                        const auto rightEdge=after?tail.point:2.f*v.position-b.position;
                        for (int k=1;k<4;++k) {
                            const float f=.25f*k;
                            Vertex l{curve(low,a.position,u.position,high,f),u.uv,glm::mix(a.color,u.color,f),3};
                            Vertex r{curve(left,b.position,v.position,rightEdge,f),v.uv,glm::mix(b.color,v.color,f),3};
                            submit(textures_.white().id(),x,y,l,r);
                            x=l; y=r;
                        }
                    }
                    submit(textures_.white().id(),x,y,u,v);
                }
                a=u; b=v;
                continue;
            }
            auto side=glm::cross(strip[next].point-strip[prev].point,camera.ortho?forward:s.point-camera.eye);
            side=glm::length(side)>1e-6f?glm::normalize(side):last;
            if (glm::dot(side,last)<0) side=-side;
            last=side;
            const auto offset=side*(s.width*.5f*std::sqrt(t));
            const Vertex u{s.point-offset,{0,0},tint,2},v{s.point+offset,{1,0},tint,2};
            if (i && !strip[prev].base && strip[prev].age-s.age<3*dt) submit(textures_.white().id(),a,b,u,v);
            a=u; b=v;
        }
    }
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

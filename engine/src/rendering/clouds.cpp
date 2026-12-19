#include "clouds.hpp"
#include "lighting.hpp"
#include <algorithm>
#include <array>
#include <cmath>

namespace ifscape::render {
namespace {
struct Lattice {
    static constexpr int cells=16;
    std::array<Vec4,cells*cells*cells> offsets;
    Lattice() {
        uint32_t seed=0x50e17c83;
        const auto random=[&] {
            seed^=seed<<13; seed^=seed>>17; seed^=seed<<5;
            return float(seed>>8)*(1.f/16777216.f);
        };
        for (auto& v:offsets) for (int i=0;i<4;++i) v[i]=random();
    }
    const Vec4& at(int x,int y,int z,int size) const {
        const int mask=size-1;
        return offsets[((z&mask)*cells+(y&mask))*cells+(x&mask)];
    }
    float smooth(Vec3 point,int period) const {
        Vec3 p=point*float(period);
        glm::ivec3 base(p);
        Vec3 f=glm::fract(p); f=f*f*(3.f-2.f*f);
        const auto row=[&](int y,int z) {
            return glm::mix(at(base.x,y,z,period).w,at(base.x+1,y,z,period).w,f.x);
        };
        const auto layer=[&](int z) { return glm::mix(row(base.y,z),row(base.y+1,z),f.y); };
        return glm::mix(layer(base.z),layer(base.z+1),f.z);
    }
    float billow(Vec3 point,int period) const {
        const Vec3 p=point*float(period),f=glm::fract(p);
        glm::ivec3 base(p);
        float best=1;
        for (int z=-1;z<=1;++z) for (int y=-1;y<=1;++y) for (int x=-1;x<=1;++x) {
            const Vec3 q=Vec3(at(base.x+x,base.y+y,base.z+z,period))+Vec3(x,y,z)-f;
            best=std::min(best,glm::dot(q,q));
        }
        return 1-std::sqrt(best);
    }
};
std::vector<uint8_t> field(int side) {
    const Lattice lattice;
    std::vector<uint8_t> texels;
    texels.reserve(side*side*side*4);
    const auto put=[&](float v){ texels.push_back(uint8_t(std::clamp(v,0.f,1.f)*255+.5f)); };
    for (int z=0;z<side;++z) for (int y=0;y<side;++y) for (int x=0;x<side;++x) {
        const Vec3 p=(Vec3(x,y,z)+.5f)/float(side);
        put(.58f*lattice.smooth(p,4)+.28f*lattice.smooth(p,8)+.14f*lattice.smooth(p,16));
        put(lattice.billow(p,4)); put(lattice.billow(p,8)); put(lattice.billow(p,16));
    }
    return texels;
}
} // namespace

Clouds::Clouds(Assets& assets) : shader_(assets,"sky.vert","clouds.frag") {
    static const auto texels=field(side);
    glActiveTexture(GL_TEXTURE7);
    glBindTexture(GL_TEXTURE_3D,noise_.id());
    glTexImage3D(GL_TEXTURE_3D,0,GL_RGBA8,side,side,side,0,GL_RGBA,GL_UNSIGNED_BYTE,texels.data());
    glTexParameteri(GL_TEXTURE_3D,GL_TEXTURE_MIN_FILTER,GL_LINEAR);
    glTexParameteri(GL_TEXTURE_3D,GL_TEXTURE_MAG_FILTER,GL_LINEAR);
    glTexParameteri(GL_TEXTURE_3D,GL_TEXTURE_WRAP_S,GL_REPEAT);
    glTexParameteri(GL_TEXTURE_3D,GL_TEXTURE_WRAP_T,GL_REPEAT);
    glTexParameteri(GL_TEXTURE_3D,GL_TEXTURE_WRAP_R,GL_REPEAT);
    checkGL("cloud noise");
}
void Clouds::bind(Program& shader,const Context& c) const {
    const auto& env=c.world.environment;
    glActiveTexture(GL_TEXTURE7); glBindTexture(GL_TEXTURE_3D,noise_.id());
    shader.set("noiseVolume",7);
    shader.set("weather",Vec3(env.clouds,env.cloudScale,float(c.worldTime)*env.cloudSpeed));
}
void Clouds::march(const Context& c,const Target& target,const Mat4& inverse,Vec3 eye,bool hdr,bool reflection) {
    const auto& env=c.world.environment;
    const int factor=reflection?3:2;
    layer_.resize((target.width()+factor-1)/factor,(target.height()+factor-1)/factor,hdr,false);
    layer_.bind();
    glDisable(GL_CULL_FACE); glDisable(GL_DEPTH_TEST); glDisable(GL_BLEND);
    glBindVertexArray(screen_.id());
    shader_.use();
    bind(shader_,c);
    shader_.set("inverseView",inverse); shader_.set("eyePosition",eye);
    shader_.set("toSun",glm::normalize(env.direction));
    shader_.set("lightColor",radiance(Vec3(env.sun))*env.intensity);
    shader_.set("skyColor",radiance(Vec3(env.sky)));
    shader_.set("ambient",radiance(Vec3(env.ambient)));
    shader_.set("horizon",radiance(Vec3(env.horizon)));
    shader_.set("steps",reflection?32:80);
    glDrawArrays(GL_TRIANGLES,0,3);
    target.bind();
    layer_.color(8);
    checkGL("cloud layer");
}
} // namespace ifscape::render

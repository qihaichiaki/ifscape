#include "sea.hpp"
#include "scene/swell.hpp"
#include <cmath>

namespace ifscape::render {
Sea::Sea(Assets& assets) : shader_(assets,"sea.vert","sea.frag") {
    std::vector<uint32_t> indices;
    indices.reserve(6*sectors*rings);
    for (int row=0;row<rings;++row) for (int i=0;i<sectors;++i) {
        const unsigned a=row*sectors+i,b=row*sectors+(i+1)%sectors;
        indices.insert(indices.end(),{a,b,a+sectors,b,b+sectors,a+sectors});
    }
    glBindVertexArray(grid_.id());
    glBindBuffer(GL_ELEMENT_ARRAY_BUFFER,indices_.id());
    glBufferData(GL_ELEMENT_ARRAY_BUFFER,GLsizeiptr(indices.size()*sizeof(uint32_t)),indices.data(),GL_STATIC_DRAW);
    glBindVertexArray(0);
}
int Sea::draw(const Context& c,const Mat4& vp,const Pipeline& pipeline,const Shadows& shadows,const LightGrid& lights) {
    const auto& camera=c.world.camera3d;
    const auto& env=c.world.environment;
    const auto& ocean=*c.world.ocean;
    pipeline.beginWater();
    glEnable(GL_DEPTH_TEST); glDepthFunc(GL_LESS); glDepthMask(GL_TRUE);
    glDisable(GL_BLEND); glDisable(GL_CULL_FACE);
    shader_.use();
    pipeline.scene.color(0);
    pipeline.scene.depth(1);
    (pipeline.reflection?*pipeline.reflection:pipeline.scene).color(2);
    shader_.set("underwater",0); shader_.set("opaqueDepth",1); shader_.set("planar",2);
    lights.apply(shader_); shadows.apply(shader_);
    shader_.set("viewProjection",vp);
    shader_.set("inverseView",Mat4(glm::inverse(glm::dmat4(vp))));
    shader_.set("sectors",sectors); shader_.set("rings",rings);
    shader_.set("extent",camera.farPlane*1.5f);
    shader_.set("eye",camera.eye);
    shader_.set("toSun",glm::normalize(env.direction));
    shader_.set("sunlight",radiance(Vec3(env.sun))*env.intensity);
    shader_.set("fogColor",radiance(Vec3(env.horizon)));
    shader_.set("fogRange",Vec2(env.fogStart,env.fogEnd));
    applyMist(shader_,c.world);
    shader_.set("atmosphere",radiance(Vec3(env.ambient)));
    shader_.set("ground",radiance(Vec3(env.ground)));
    shader_.set("haze",env.haze);
    shader_.set("sky",radiance(Vec3(env.sky)));
    shader_.set("tide",Vec4(ocean.height,ocean.waveHeight,ocean.waveScale,float(c.worldTime)*ocean.speed));
    const auto waves=scene::spectrum(ocean,c.worldTime);
    constexpr const char* keys[]={"waves[0]","waves[1]","waves[2]","waves[3]"};
    for (size_t i=0;i<waves.size();++i) shader_.set(keys[i],waves[i].field);
    shader_.set("noiseVolume",7);
    shader_.set("weather",Vec3(env.clouds,env.cloudScale,float(c.worldTime)*env.cloudSpeed));
    shader_.set("deep",radiance(Vec3(ocean.deep)));
    shader_.set("shallows",radiance(Vec3(ocean.shallow)));
    shader_.set("foam",radiance(Vec3(ocean.foam)));
    shader_.set("clarity",ocean.clarity); shader_.set("foamWidth",ocean.foamWidth);
    shader_.set("reflection",ocean.reflection);
    glBindVertexArray(grid_.id());
    glDrawElements(GL_TRIANGLES,6*sectors*rings,GL_UNSIGNED_INT,nullptr);
    checkGL("ocean surface");
    return 2*sectors*rings;
}
} // namespace ifscape::render

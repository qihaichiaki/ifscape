#include "stage.hpp"
#include <glm/gtc/matrix_transform.hpp>
#include <glm/gtc/type_ptr.hpp>
#include <algorithm>
#include <cmath>
#include <stdexcept>

namespace ifscape::render {
namespace {
Vec3 linear(Vec3 color) { return glm::pow(glm::max(color,Vec3(0)),Vec3(2.2f)); }
Mat4 sunMatrix(Vec3 center,Vec3 toward,float span,int resolution) {
    const Vec3 up=std::abs(toward.y)>.97f?Vec3(0,0,1):Vec3(0,1,0);
    const Mat4 view=glm::lookAt(center+toward*span*1.8f,center,up);
    const float radius=span*.5f;
    auto result=glm::ortho(-radius,radius,-radius,radius,.02f,span*4.f)*view;
    // Keep a world-space point on whole shadow texels as the camera follows a character.
    const Vec2 projected=Vec2(result*Vec4(0,0,0,1))*float(resolution)*.5f;
    const Vec2 adjustment=(glm::round(projected)-projected)*(2.f/resolution);
    result[3].x+=adjustment.x; result[3].y+=adjustment.y;
    return result;
}
bool inFrustum(const Primitive& p,const Mat4& mvp) {
    const Mat4 rows=glm::transpose(mvp);
    for (int axis=0;axis<3;axis++) for (float side : {-1.f,1.f}) {
        const Vec4 plane=rows[3]+rows[axis]*side;
        if (glm::dot(plane,Vec4(p.center,1)) < -p.radius*glm::length(Vec3(plane))) return false;
    }
    return true;
}
} // namespace

Stage::Stage(Assets& assets,Textures& bank) : assets_(assets),textures_(bank),
    shader_(assets,"world.vert","world.frag"),depth_(assets,"world.vert","depth.frag"),
    sky_(assets,"sky.vert","sky.frag"),pipeline_(assets) {
    glBindBuffer(GL_UNIFORM_BUFFER,bones_.id());
    glBufferData(GL_UNIFORM_BUFFER,64*sizeof(Mat4),nullptr,GL_DYNAMIC_DRAW);
    glBindBufferBase(GL_UNIFORM_BUFFER,0,bones_.id());
    // Bones is the only uniform block in each shader. New programs bind it to index 0.
    glActiveTexture(GL_TEXTURE0);
    glBindTexture(GL_TEXTURE_2D,shadowDepth_.id());
    glTexImage2D(GL_TEXTURE_2D,0,GL_DEPTH_COMPONENT24,mapSize,mapSize,0,
                 GL_DEPTH_COMPONENT,GL_UNSIGNED_INT,nullptr);
    glTexParameteri(GL_TEXTURE_2D,GL_TEXTURE_MIN_FILTER,GL_LINEAR);
    glTexParameteri(GL_TEXTURE_2D,GL_TEXTURE_MAG_FILTER,GL_LINEAR);
    glTexParameteri(GL_TEXTURE_2D,GL_TEXTURE_COMPARE_MODE,GL_COMPARE_REF_TO_TEXTURE);
    glTexParameteri(GL_TEXTURE_2D,GL_TEXTURE_COMPARE_FUNC,GL_LEQUAL);
    glTexParameteri(GL_TEXTURE_2D,GL_TEXTURE_WRAP_S,GL_CLAMP_TO_EDGE);
    glTexParameteri(GL_TEXTURE_2D,GL_TEXTURE_WRAP_T,GL_CLAMP_TO_EDGE);
    glBindFramebuffer(GL_FRAMEBUFFER,shadow_.id());
    glFramebufferTexture2D(GL_FRAMEBUFFER,GL_DEPTH_ATTACHMENT,GL_TEXTURE_2D,shadowDepth_.id(),0);
    const GLenum none=GL_NONE;
    glDrawBuffers(1,&none); glReadBuffer(GL_NONE);
    const auto status=glCheckFramebufferStatus(GL_FRAMEBUFFER);
    glBindFramebuffer(GL_FRAMEBUFFER,0);
    if (status!=GL_FRAMEBUFFER_COMPLETE) throw std::runtime_error("incomplete shadow framebuffer: "+std::to_string(status));
    checkGL("3D initialization");
}
Model& Stage::asset(const std::string& file) {
    if (const auto it=models_.find(file);it!=models_.end()) return it->second;
    return models_.emplace(file,Model::load(assets_,textures_,file)).first->second;
}
void Stage::prepare(const World& world) {
    for (const auto& [id,e]:world.entities()) if (e.mesh) {
        const auto& mesh=*e.mesh;
        for (const auto* file:{&mesh.model,&mesh.lodModel}) if (!file->empty()) {
            const auto& model=asset(*file);
            for (const auto* clip:{&mesh.animation,&mesh.blendAnimation})
                if (!clip->empty() && !model.clips.contains(*clip))
                    throw std::runtime_error(id+": unknown clip "+*clip+" in "+*file);
        }
        if (!e.mesh->texture.empty()) textures_.get(e.mesh->texture,true);
    }
}
void Stage::clearFrame() {
    // Draw items borrow mesh pointers from a single world. Only model assets
    // may outlive it when the renderer is reused for a reset.
    items_.clear(); poses_.clear();
    calls_=triangles_=visible_=0; shadows_=false;
}
void Stage::gather(const Context& c) {
    for (const auto& [id,e] : c.world.entities()) {
        if (!e.mesh || !e.visible || e.mesh->color.a<=0) continue;
        const auto& mesh=*e.mesh;
        const auto matrix=c.world.matrix(id);
        if (std::abs(glm::determinant(glm::mat3(matrix)))<1e-10f) continue;
        const auto range=glm::length(c.world.camera3d.eye-Vec3(matrix[3]));
        if (mesh.cullDistance>0 && range>=mesh.cullDistance) continue;
        const auto& model=asset(!mesh.lodModel.empty() && range>=mesh.lodDistance?mesh.lodModel:mesh.model);
        const Pose* pose=&model.bindPose;
        if (!mesh.animation.empty() || !mesh.blendAnimation.empty()) pose=&poses_.emplace_back(model.evaluate(mesh));
        const Texture* overrideTexture=mesh.texture.empty()?nullptr:&textures_.get(mesh.texture,true);
        for (const auto& p:model.geometry) {
            const bool skinned=p.skin>=0;
            const auto world=skinned?matrix:matrix*pose->matrices[p.node];
            const auto* base=overrideTexture?overrideTexture:p.material.base;
            const auto distance=glm::length(c.world.camera3d.eye-Vec3(world*Vec4(p.center,1)));
            const bool transparent=p.material.blend || mesh.color.a<.999f;
            items_.push_back({&p,&mesh,base,skinned?&pose->palettes[p.skin]:nullptr,world,distance,transparent});
        }
    }
    std::stable_sort(items_.begin(),items_.end(),[](const Item& a,const Item& b) {
        if (a.transparent!=b.transparent) return !a.transparent;
        return a.transparent && a.distance>b.distance;
    });
}
#ifdef IFSCAPE_DEV
void Stage::renderPass(Program& program,const Mat4& vp,bool shadow,const PickPalette* ids) {
#else
void Stage::renderPass(Program& program,const Mat4& vp,bool shadow) {
#endif
    program.use();
    program.set("viewProjection",vp);
    program.set("albedoMap",0);
    glEnable(GL_DEPTH_TEST); glDepthFunc(GL_LESS); glDepthMask(GL_TRUE); glDisable(GL_BLEND);
    glBindBufferBase(GL_UNIFORM_BUFFER,0,bones_.id());
    glBindBuffer(GL_UNIFORM_BUFFER,bones_.id());
    const std::vector<Mat4>* previous=nullptr;
    bool translucent=false;
    for (const auto& item:items_) {
        const auto& p=*item.geometry;
        const auto& m=*item.mesh;
        const auto& mat=p.material;
        if (shadow && (!m.castShadow || item.transparent)) continue;
        if (!item.palette && !inFrustum(p,vp*item.transform)) continue;
        if (item.transparent && !translucent) {
            glEnable(GL_BLEND);
            glBlendFuncSeparate(GL_SRC_ALPHA,GL_ONE_MINUS_SRC_ALPHA,GL_ONE,GL_ONE_MINUS_SRC_ALPHA);
            glDepthMask(GL_FALSE); translucent=true;
        }
        if (mat.doubleSided || m.doubleSided) glDisable(GL_CULL_FACE);
        else { glEnable(GL_CULL_FACE); glCullFace(GL_BACK); }
        glFrontFace(glm::determinant(glm::mat3(item.transform))<0?GL_CW:GL_CCW);
        if (item.palette && item.palette!=previous) {
            glBufferSubData(GL_UNIFORM_BUFFER,0,GLsizeiptr(item.palette->size()*sizeof(Mat4)),item.palette->data());
            previous=item.palette;
        }
        program.set("model",item.transform);
        program.set("skinned",int(item.palette!=nullptr));
        program.set("factor",mat.factor*Vec4(linear(Vec3(m.color)),m.color.a));
        program.set("alphaCutoff",mat.cutoff);
        (item.base?*item.base:textures_.white()).bind(0);
#ifdef IFSCAPE_DEV
        if (ids) {
            program.set("entityId",ids->meshes.at(&m));
            program.set("blendMode",int(item.transparent));
        } else
#endif
        if (!shadow) {
            ++visible_;
            (mat.metalRough?*mat.metalRough:textures_.white()).bind(1);
            (mat.glow?*mat.glow:textures_.white()).bind(2);
            program.set("material",Vec2(m.metallic<0?mat.metallic:m.metallic,m.roughness<0?mat.roughness:m.roughness));
            program.set("emissive",mat.emissive+linear(Vec3(m.color))*m.emissive);
            program.set("unlit",int(m.unlit||mat.unlit));
            program.set("receiveShadow",int(m.receiveShadow && shadows_));
            program.set("blendMode",int(item.transparent));
        }
        glBindVertexArray(p.vao.id());
        glDrawElements(GL_TRIANGLES,p.count,GL_UNSIGNED_INT,nullptr);
#ifdef IFSCAPE_DEV
        if (ids) continue;
#endif
        ++calls_; triangles_+=p.count/3;
    }
    glFrontFace(GL_CCW); glDisable(GL_CULL_FACE); glDisable(GL_BLEND); glDepthMask(GL_TRUE);
}
#ifdef IFSCAPE_DEV
void Stage::pick(const Context& c,Program& program,const PickPalette& ids) {
    // Keep the frame's performance counters intact. The prepared items include
    // node animation and skinning, with the same depth order as the color pass.
    items_.clear(); poses_.clear();
    gather(c);
    renderPass(program,c.world.camera3d.matrix(float(c.width)/c.height),false,&ids);
}
#endif
int Stage::draw(const Context& c,Viewport viewport) {
    const auto& camera=c.world.camera3d;
    const auto& env=c.world.environment;
    const auto vp=camera.matrix(float(c.width)/c.height);
    const Vec3 dir=glm::normalize(env.direction);
    const auto light=sunMatrix(camera.target,dir,env.shadowSize,mapSize);
    clearFrame();
    shadows_=env.shadows;
    gather(c);
    if (shadows_) {
        glBindFramebuffer(GL_FRAMEBUFFER,shadow_.id());
        glViewport(0,0,mapSize,mapSize);
        glClear(GL_DEPTH_BUFFER_BIT);
        glEnable(GL_POLYGON_OFFSET_FILL); glPolygonOffset(1.4f,2.f);
        renderPass(depth_,light,true);
        glDisable(GL_POLYGON_OFFSET_FILL);
        glBindFramebuffer(GL_FRAMEBUFFER,0);
        checkGL("shadow pass");
    }
    pipeline_.resize(viewport,c.world);
    pipeline_.scene.bind();
    glDepthMask(GL_TRUE);
    glClear(GL_DEPTH_BUFFER_BIT);
    glDisable(GL_DEPTH_TEST); glDisable(GL_CULL_FACE); glDepthMask(GL_FALSE);
    sky_.use();
    sky_.set("inverseView",glm::inverse(vp)); sky_.set("sky",linear(Vec3(env.sky)));
    sky_.set("horizon",linear(Vec3(env.horizon))); sky_.set("ground",linear(Vec3(env.ground)));
    sky_.set("sun",linear(Vec3(env.sun))); sky_.set("toSun",dir);
    glBindVertexArray(empty_.id());
    glDrawArrays(GL_TRIANGLES,0,3); ++calls_;
    shader_.use();
    shader_.set("lightProjection",light);
    shader_.set("metalRoughMap",1); shader_.set("emissiveMap",2); shader_.set("shadowMap",3);
    glActiveTexture(GL_TEXTURE3); glBindTexture(GL_TEXTURE_2D,shadowDepth_.id());
    shader_.set("eye",camera.eye); shader_.set("toSun",dir); shader_.set("sunlight",linear(Vec3(env.sun))*env.intensity);
    shader_.set("atmosphere",linear(Vec3(env.ambient))); shader_.set("ground",linear(Vec3(env.ground)));
    shader_.set("fogColor",linear(Vec3(env.horizon))); shader_.set("fogRange",Vec2(env.fogStart,env.fogEnd));
    renderPass(shader_,vp,false);
    glActiveTexture(GL_TEXTURE0);
    checkGL("PBR pass");
    calls_+=pipeline_.finish(c,viewport,pipeline_.scene);
    return calls_;
}
Json Stage::stats() const {
    Json animations=Json::object();
    size_t bytes=0,parts=0,skins=0;
    for (const auto& [file,model] : models_) {
        for (const auto& p : model.geometry) { bytes+=p.bytes; ++parts; }
        for (const auto& [name,clip]:model.clips) animations[file][name]=clip.duration;
        skins+=model.skins.size();
    }
    return {{"modelCount",models_.size()},{"primitiveCount",parts},{"meshBytes",bytes},
            {"hdr",pipeline_.hdr()},{"targetBytes",pipeline_.bytes()},
            {"skinnedRigs",skins},{"animations",animations},{"visibleDraws",visible_},
            {"drawnTrianglesWithShadows",triangles_},{"shadowMapSize",shadows_?mapSize:0}};
}
} // namespace ifscape::render

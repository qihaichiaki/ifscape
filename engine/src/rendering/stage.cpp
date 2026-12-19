#include "stage.hpp"
#include <glm/gtc/matrix_transform.hpp>
#include <algorithm>
#include <cmath>
#include <stdexcept>

namespace ifscape::render {
namespace {
bool usesSkyNoise(const Environment& env) {
    return env.clouds>0 || env.moon>0 || env.nebula>0 || env.aurora>0;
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
    sky_(assets,"sky.vert","sky.frag"),pipeline_(assets),effects_(assets,bank) {
    glBindBuffer(GL_UNIFORM_BUFFER,bones_.id());
    glBufferData(GL_UNIFORM_BUFFER,64*sizeof(Mat4),nullptr,GL_DYNAMIC_DRAW);
    glBindBufferBase(GL_UNIFORM_BUFFER,0,bones_.id());
    checkGL("3D initialization");
}
Model& Stage::asset(const std::string& file) {
    if (const auto it=models_.find(file);it!=models_.end()) return it->second;
    auto& model=models_.emplace(file,Model::load(assets_,textures_,file)).first->second;
    for (auto& p:model.geometry) p.drawOrder=++serial_;
    return model;
}
void Stage::prepare(const World& world) {
    if (world.ocean && !sea_) sea_.emplace(assets_);
    if (usesSkyNoise(world.environment) && !clouds_) clouds_.emplace(assets_);
    for (const auto& [id,e]:world.entities()) if (e.mesh) {
        const auto& mesh=*e.mesh;
        for (const auto* file:{&mesh.model,&mesh.lodModel}) if (!file->empty()) {
            const auto& model=asset(*file);
            for (const auto* clip:{&mesh.animation,&mesh.blendAnimation})
                if (!clip->empty() && !model.clips.contains(*clip))
                    throw std::runtime_error(id+": unknown clip "+*clip+" in "+*file);
        }
        if (!mesh.texture.empty()) textures_.get(mesh.texture,true);
    }
}
void Stage::clearFrame() {
    items_.clear(); queue_.clear(); poses_.clear();
    calls_=triangles_=visible_=batched_=culled_=reduced_=mirrorCalls_=0;
}
void Stage::gather(const Context& c) {
    for (const auto& [id,e] : c.world.entities()) {
        if (!e.mesh || !e.visible || e.mesh->color.a<=0) continue;
        const auto& mesh=*e.mesh;
        const auto matrix=e.parent.empty()?e.matrix():c.world.matrix(id);
        if (std::abs(glm::determinant(glm::mat3(matrix)))<1e-10f) continue;
        const auto range=glm::length(c.world.camera3d.eye-Vec3(matrix[3]));
        if (mesh.cullDistance>0 && range>=mesh.cullDistance) { ++culled_; continue; }
        const bool farModel=!mesh.lodModel.empty() && range>=mesh.lodDistance;
        if (farModel) ++reduced_;
        const auto& model=asset(farModel?mesh.lodModel:mesh.model);
        const Pose* pose=&model.bindPose;
        if (!mesh.animation.empty() || !mesh.blendAnimation.empty()) pose=&poses_.emplace_back(model.evaluate(mesh));
        const Texture* overrideTexture=mesh.texture.empty()?nullptr:&textures_.get(mesh.texture,true);
        for (const auto& p:model.geometry) {
            const bool skinned=p.skin>=0;
            const auto world=skinned?matrix:matrix*pose->matrices[p.node];
            const auto* base=overrideTexture?overrideTexture:p.material.base;
            const auto distance=glm::length(c.world.camera3d.eye-Vec3(world*Vec4(p.center,1)));
            const bool transparent=p.material.blend || mesh.color.a<.999f;
            const bool mirrored=glm::determinant(glm::mat3(world))<0;
            items_.push_back({&p,&mesh,base,skinned?&pose->palettes[p.skin]:nullptr,world,distance,transparent,mirrored});
        }
    }
    std::stable_sort(items_.begin(),items_.end(),[](const Item& a,const Item& b) {
        if (a.transparent!=b.transparent) return !a.transparent;
        if (a.transparent) return a.distance>b.distance;
        return a.geometry->drawOrder<b.geometry->drawOrder;
    });
}
void Stage::uploadGroup(const Primitive&) {
    glBindBuffer(GL_ARRAY_BUFFER,instances_.id());
    glBufferData(GL_ARRAY_BUFFER,GLsizeiptr(group_.size()*sizeof(Instance)),group_.data(),GL_STREAM_DRAW);
    for (GLuint i=0;i<5;++i) {
        glVertexAttribPointer(7+i,4,GL_FLOAT,GL_FALSE,sizeof(Instance),reinterpret_cast<void*>(i*sizeof(Vec4)));
        glEnableVertexAttribArray(7+i);
        glVertexAttribDivisor(7+i,1);
    }
}
void Stage::renderPass(Program& program,const Mat4& vp,Pass pass
#ifdef IFSCAPE_DEV
                       ,const PickPalette* ids
#endif
) {
    const bool picking=pass==Pass::Pick,shadow=pass==Pass::Shadow,mirror=pass==Pass::Reflection;
    program.use();
    program.set("viewProjection",vp); program.set("albedoMap",0);
    glEnable(GL_DEPTH_TEST); glDepthFunc(GL_LESS); glDepthMask(GL_TRUE); glDisable(GL_BLEND);
    glBindBufferBase(GL_UNIFORM_BUFFER,0,bones_.id());
    glBindBuffer(GL_UNIFORM_BUFFER,bones_.id());
    if (pass==Pass::Transparent) {
        glEnable(GL_BLEND);
        glBlendFuncSeparate(GL_SRC_ALPHA,GL_ONE_MINUS_SRC_ALPHA,GL_ONE,GL_ONE_MINUS_SRC_ALPHA);
        glDepthMask(GL_FALSE);
    }
    queue_.clear();
    for (const auto& item:items_) {
        if (!picking && item.transparent!=(pass==Pass::Transparent)) continue;
        if (shadow && !item.mesh->castShadow) continue;
        if (!item.palette && !inFrustum(*item.geometry,vp*item.transform)) continue;
        queue_.push_back(&item);
    }
    const std::vector<Mat4>* previous=nullptr;
    for (size_t i=0;i<queue_.size();) {
        const auto& item=*queue_[i++];
        const auto& p=*item.geometry;
        const auto& m=*item.mesh;
        const auto& mat=p.material;
        // Never batch across blend order, different skin palettes, or entity
        // IDs. A single geometry can carry distinct tints in one draw.
        const auto compatible=[&](const Item& other) {
            const auto& n=*other.mesh;
            return other.geometry==&p && other.base==item.base && other.mirrored==item.mirrored &&
                n.doubleSided==m.doubleSided && (shadow ||
                (n.metallic==m.metallic && n.roughness==m.roughness && n.emissive==m.emissive &&
                 n.unlit==m.unlit && n.receiveShadow==m.receiveShadow));
        };
        const auto instance=[](const Item& part) {
            const auto color=part.mesh->color;
            return Instance{part.transform,Vec4(radiance(Vec3(color)),color.a)};
        };
        const auto first=instance(item);
        group_.clear();
        if (!item.palette && !item.transparent && !picking && i<queue_.size() && compatible(*queue_[i])) {
            group_.push_back(first);
            do { group_.push_back(instance(*queue_[i++])); } while (i<queue_.size() && compatible(*queue_[i]));
        }
        const auto count=group_.empty()?1:int(group_.size());
        if (mat.doubleSided || m.doubleSided) glDisable(GL_CULL_FACE);
        else { glEnable(GL_CULL_FACE); glCullFace(GL_BACK); }
        glFrontFace(item.mirrored!=mirror?GL_CW:GL_CCW);
        if (item.palette && item.palette!=previous) {
            glBufferSubData(GL_UNIFORM_BUFFER,0,GLsizeiptr(item.palette->size()*sizeof(Mat4)),item.palette->data());
            previous=item.palette;
        }
        program.set("model",first.transform); program.set("tint",first.color);
        program.set("instanced",int(count>1)); program.set("skinned",int(item.palette!=nullptr));
        program.set("factor",mat.factor); program.set("alphaCutoff",mat.cutoff);
        (item.base?*item.base:textures_.white()).bind(0);
#ifdef IFSCAPE_DEV
        if (picking) {
            program.set("entityId",ids->meshes.at(&m));
            program.set("blendMode",int(item.transparent));
        } else
#endif
        if (!shadow) {
            if (!mirror) visible_+=count;
            (mat.metalRough?*mat.metalRough:textures_.white()).bind(1);
            (mat.glow?*mat.glow:textures_.white()).bind(2);
            (mat.normal?*mat.normal:textures_.white()).bind(4);
            (mat.occlusion?*mat.occlusion:textures_.white()).bind(5);
            program.set("material",Vec2(m.metallic<0?mat.metallic:m.metallic,m.roughness<0?mat.roughness:m.roughness));
            program.set("maps",Vec2(mat.normal?mat.normalScale:0,mat.occlusion?mat.occlusionStrength:0));
            program.set("emissive",mat.emissive);
            program.set("glow",m.emissive);
            program.set("unlit",int(m.unlit||mat.unlit));
            program.set("receiveShadow",int(m.receiveShadow));
            program.set("blendMode",int(item.transparent));
        }
        glBindVertexArray(p.vao.id());
        if (count>1) {
            uploadGroup(p);
            glDrawElementsInstanced(GL_TRIANGLES,p.count,GL_UNSIGNED_INT,nullptr,count);
            // VAOs keep array enables. Disable so a later single-item pass
            // (in particular picking) cannot read a recycled stream.
            for (GLuint a=7;a<12;++a) glDisableVertexAttribArray(a);
            batched_+=count-1;
        } else glDrawElements(GL_TRIANGLES,p.count,GL_UNSIGNED_INT,nullptr);
        if (picking) continue;
        if (mirror) ++mirrorCalls_;
        ++calls_; triangles_+=p.count/3*count;
    }
    glFrontFace(GL_CCW); glDisable(GL_CULL_FACE); glDisable(GL_BLEND); glDepthMask(GL_TRUE);
}
#ifdef IFSCAPE_DEV
void Stage::pick(const Context& c,Program& program,const PickPalette& ids) {
    const int beforeCull=culled_,beforeLod=reduced_;
    items_.clear(); poses_.clear();
    gather(c);
    renderPass(program,c.world.camera3d.matrix(float(c.width)/c.height),Pass::Pick,&ids);
    culled_=beforeCull; reduced_=beforeLod;
}
#endif
void Stage::view(const Context& c,const Target& target,const Mat4& vp,Vec3 eye,bool mirror) {
    const auto& env=c.world.environment;
    const Vec3 dir=glm::normalize(env.direction);
    // Eliminate large world translations before inverting for sky rays.
    auto rotational=vp;
    rotational[3]=c.world.camera3d.ortho?Vec4(0,0,0,1):
        Vec4(0,0,-2*c.world.camera3d.nearPlane,0);
    const auto inverse=glm::inverse(rotational);
    if (usesSkyNoise(env) && !clouds_) clouds_.emplace(assets_);
    if (env.clouds>0) {
        clouds_->march(c,target,inverse,eye,pipeline_.hdr(),mirror);
        ++calls_;
    } else textures_.white().bind(8);
    target.bind();
    glDepthMask(GL_TRUE); glClear(GL_DEPTH_BUFFER_BIT);
    glDisable(GL_DEPTH_TEST); glDisable(GL_CULL_FACE); glDepthMask(GL_FALSE);
    sky_.use();
    sky_.set("inverseView",inverse); sky_.set("sky",radiance(Vec3(env.sky)));
    sky_.set("horizon",radiance(Vec3(env.horizon))); sky_.set("ground",radiance(Vec3(env.ground)));
    sky_.set("sun",radiance(Vec3(env.sun))*env.intensity); sky_.set("toSun",dir);
    sky_.set("cloudMap",8); sky_.set("cloudy",int(env.clouds>0));
    sky_.set("sunSize",env.sunSize); sky_.set("stars",env.stars);
    sky_.set("haze",env.haze);
    sky_.set("night",Vec4(env.moon,env.nebula,env.aurora,float(c.worldTime)));
    sky_.set("noiseVolume",7);
    if (clouds_ && env.clouds<=0) clouds_->bind(sky_,c);
    glBindVertexArray(empty_.id());
    glDrawArrays(GL_TRIANGLES,0,3); ++calls_;
    lights_.build(vp,target.width(),target.height());
    shader_.use();
    shader_.set("metalRoughMap",1); shader_.set("emissiveMap",2);
    shader_.set("normalMap",4); shader_.set("occlusionMap",5);
    lights_.apply(shader_); shadows_.apply(shader_);
    shader_.set("noiseVolume",7);
    if (clouds_) clouds_->bind(shader_,c);
    else shader_.set("weather",Vec3(0));
    shader_.set("eye",eye); shader_.set("toSun",dir); shader_.set("sunlight",radiance(Vec3(env.sun))*env.intensity);
    shader_.set("atmosphere",radiance(Vec3(env.ambient))); shader_.set("ground",radiance(Vec3(env.ground)));
    shader_.set("fogColor",radiance(Vec3(env.horizon))); shader_.set("fogRange",Vec2(env.fogStart,env.fogEnd));
    shader_.set("clipBelow",mirror?c.world.ocean->height:-1.e20f);
    shader_.set("haze",env.haze);
    shader_.set("sky",radiance(Vec3(env.sky)));
    renderPass(shader_,vp,mirror?Pass::Reflection:Pass::Opaque);
    glActiveTexture(GL_TEXTURE0);
    checkGL("PBR pass");
}
int Stage::draw(const Context& c,Viewport viewport) {
    const auto& camera=c.world.camera3d;
    const auto vp=camera.matrix(float(c.width)/c.height);
    clearFrame();
    gather(c); lights_.gather(c.world);
    pipeline_.resize(viewport,c.world);
    shadows_.prepare(camera,c.world.environment);
    if (shadows_.count()) {
        glDepthMask(GL_TRUE);
        glEnable(GL_POLYGON_OFFSET_FILL); glPolygonOffset(1.2f,1.6f);
        for (int i=0;i<shadows_.count();++i) renderPass(depth_,shadows_.begin(i),Pass::Shadow);
        glDisable(GL_POLYGON_OFFSET_FILL);
        checkGL("shadow pass");
    }
    if (pipeline_.reflection) {
        Mat4 mirror(1.f);
        mirror[1].y=-1; mirror[3].y=2*c.world.ocean->height;
        view(c,*pipeline_.reflection,vp*mirror,Vec3(mirror*Vec4(camera.eye,1)),true);
    }
    view(c,pipeline_.scene,vp,camera.eye,false);
    if (pipeline_.water) {
        if (!sea_) sea_.emplace(assets_);
        triangles_+=sea_->draw(c,vp,pipeline_,shadows_,lights_);
        ++calls_;
    }
    const Target& surface=pipeline_.water?*pipeline_.water:pipeline_.scene;
    renderPass(shader_,vp,Pass::Transparent);
    calls_+=effects_.draw(c,vp);
    calls_+=pipeline_.finish(c,viewport,surface);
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
            {"hdr",pipeline_.hdr()},{"targetBytes",pipeline_.bytes()+shadows_.bytes()+(clouds_?clouds_->bytes():0)},
            {"skinnedRigs",skins},{"animations",animations},{"visibleDraws",visible_},
            {"savedDraws",batched_},{"distanceCulled",culled_},{"reducedDetails",reduced_},
            {"reflectionDraws",mirrorCalls_},{"localLights",lights_.total()},{"gridLights",lights_.count()},
            {"lightOverflow",lights_.overflow()},{"shadowCascades",shadows_.count()},
            {"drawnTrianglesWithShadows",triangles_},{"shadowMapSize",shadows_.count()?Shadows::resolution:0}};
}
} // namespace ifscape::render

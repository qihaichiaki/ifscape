#include "stage.hpp"
#include "proximity.hpp"
#include "physics/cloth/surface.hpp"
#include <glm/gtc/matrix_transform.hpp>
#include <algorithm>
#include <cmath>
#include <stdexcept>

namespace ifscape::render {
namespace {
bool usesSkyNoise(const Environment& env) {
    return env.clouds>0 || env.moon>0 || env.nebula>0 || env.aurora>0;
}
const Material3D& settings(const Material& mat,const Mesh& mesh) {
    if (!mesh.materials.empty()) {
        auto it=mesh.materials.find(mat.name);
        if (it==mesh.materials.end()) it=mesh.materials.find("*");
        if (it!=mesh.materials.end()) return it->second;
    }
    return mat.surface;
}
bool inFrustum(const Box& box,const Mat4& mvp,const Vec3& margin,float gust) {
    const Mat4 rows=glm::transpose(mvp);
    for (int axis=0;axis<3;axis++) for (float side : {-1.f,1.f}) {
        const Vec4 plane=rows[3]+rows[axis]*side;
        if (glm::dot(plane,Vec4(box.center,1)) < -glm::dot(glm::abs(Vec3(plane)),box.half)-margin[axis]*gust-.0001f)
            return false;
    }
    return true;
}
} // namespace

Stage::Stage(Assets& assets, Textures& bank, FrameTimer& timer)
    : assets_(assets), textures_(bank), timer_(timer), shader_(assets, "world.vert", "world.frag"),
      depth_(assets, "world.vert", "depth.frag"), sky_(assets, "sky.vert", "sky.frag"), pipeline_(assets, timer),
      effects_(assets, bank), probes_(assets) {
    glBindBuffer(GL_UNIFORM_BUFFER,bones_.id());
    // One shared buffer. Each draw updates only the active matrices.
    static_assert(animation::maxSkinJoints * sizeof(Mat4) == 16 * 1024);
    glBufferData(GL_UNIFORM_BUFFER, animation::maxSkinJoints * sizeof(Mat4), nullptr, GL_DYNAMIC_DRAW);
    glBindBufferBase(GL_UNIFORM_BUFFER,0,bones_.id());
    checkGL("3D initialization");
}
Model& Stage::asset(const std::string& file) {
    if (const auto it=models_.find(file);it!=models_.end()) return it->second;
    auto& model=models_.emplace(file,Model::load(assets_,textures_,file)).first->second;
    for (auto& p:model.geometry) p.drawOrder=++serial_;
    return model;
}
void Stage::preload(const std::string& file) {
    if (assetExtension(file)==".ibl") probes_.preload(file);
    else if (assetExtension(file) == ".irradiance")
        field(file);
    else if (assetExtension(file) == ".instances")
        placements(file);
    else if (assetExtension(file) == ".look")
        pipeline_.color.load(file);
    else asset(file);
}
void Stage::trim(const Assets::Names& keep, std::set<const Texture*>& referenced) {
    items_.clear();
    queue_.clear();
    poses_ = PosePool{};
    probes_.trim(keep);
    activeField_ = nullptr;
    std::erase_if(fields_, [&](const auto& row) { return !keep.contains(row.first); });
    pipeline_.color.trim(keep);
    placementLayout_.clear();
    std::erase_if(placements_, [&](const auto& row) { return !keep.contains(row.first); });
    lights_.clearFrame();
    std::erase_if(models_, [&](const auto& row) {
        const bool retired = !row.first.starts_with("@") && !keep.contains(row.first);
        for (const auto& part : row.second.geometry) {
            if (retired) {
                morphs_.forget(part);
                continue;
            }
            const auto& m = part.material;
            for (const auto* map : {m.base, m.metalRough, m.glow, m.normal, m.occlusion})
                if (map)
                    referenced.insert(map);
        }
        return retired;
    });
}
void Stage::prepare(const World& world) {
    temporal_.reset();
    probes_.prepare(world);
    field(world.environment.irradiance);
    if (!world.environment.look.empty())
        pipeline_.color.load(world.environment.look);
    if (world.ocean && !sea_) sea_.emplace(assets_);
    if (usesSkyNoise(world.environment) && !clouds_) clouds_.emplace(assets_);
    for (const auto& [id,e]:world.entities())
        if (e.light && !e.light->cookie.empty()) textures_.get(e.light->cookie,true);
    for (const auto& [id,e]:world.entities()) if (e.mesh) {
        const auto& mesh=*e.mesh;
        if (!mesh.instances.empty())
            placements(mesh.instances);
        for (const auto* file:{&mesh.model,&mesh.lodModel}) if (!file->empty()) {
            const auto& model=asset(*file);
            model.select(mesh.nodes, visibleNodes_, *file);
            if (file == &mesh.model)
                for (const auto& v : mesh.occluders)
                    for (const auto* key : {&v.nodeA, &v.nodeB})
                        if (!key->empty())
                            model.resolve(*key, *file);
            if (!mesh.instances.empty())
                for (const auto& part : model.geometry)
                    if ((visibleNodes_.empty() || visibleNodes_[part.node]) &&
                        (part.skin >= 0 || part.morph || part.material.blend))
                        throw std::invalid_argument(
                            id + ": placements require rigid OPAQUE or MASK geometry without morph targets");
            if (file == &mesh.lodModel && model.clips().empty())
                continue;
            if (!mesh.layers.empty() || !mesh.constraints.empty() || !mesh.morphs.empty() || mesh.springs || mesh.inertia)
                model.evaluate(mesh, file == &mesh.lodModel);
            for (const auto* clip:{&mesh.animation,&mesh.blendAnimation})
                if (!clip->empty() && !model.clips().contains(*clip))
                    throw std::runtime_error(id+": unknown clip "+*clip+" in "+*file);
        }
        if (!mesh.texture.empty()) textures_.get(mesh.texture,true);
        for (const auto& [name,s]:mesh.materials) {
            for (const auto* path:{&s.albedo,&s.normal,&s.orm,&s.emissionMap})
                if (!path->empty()) textures_.get(*path,true);
        }
    }
}
void Stage::clearFrame() {
    activeField_ = nullptr;
    fieldRequested_ = false;
    horizonActive_ = false;
    reflectionActive_ = reflectionRequested_ = false;
    surfaceCalls_ = 0;
    temporalActive_ = temporalRequested_ = false;
    items_.clear(); queue_.clear(); poses_.clear();
    morphs_.clearFrame();
    lights_.clearFrame(); shadows_.clearFrame(); probes_.clearFrame();
    calls_ = mirrorCalls_ = shadowCalls_ = placementDraws_ = 0;
    triangles_ = visible_ = batched_ = culled_ = reduced_ = shadowTriangles_ = rejected_ = placementCount_ = 0;
    history_.clearFrame();
}
void Stage::enqueue(const Mesh& mesh, const Mat4& matrix, Vec3 eye, bool far, float transition, bool lit,
                    uint64_t owner, float terrainWeight) {
    const auto& file=far?mesh.lodModel:mesh.model;
    const auto& model=asset(file);
    model.select(mesh.nodes, visibleNodes_, file);
    const auto visible = [&](const Primitive& part) { return visibleNodes_.empty() || visibleNodes_[part.node]; };
    if (!visibleNodes_.empty() && std::none_of(model.geometry.begin(), model.geometry.end(), visible))
        return;
    const Pose* pose=&model.bindPose;
    const bool animated=!mesh.animation.empty() || !mesh.blendAnimation.empty() || !mesh.layers.empty() ||
                        !mesh.constraints.empty() || !mesh.morphs.empty() || mesh.springs || mesh.inertia;
    const auto* stream = mesh.instances.empty() ? nullptr : &placements(mesh.instances);
    if (stream && (animated || !mesh.occluders.empty()))
        throw std::invalid_argument(mesh.instances + ": placements require a rigid mesh without occluder capsules");
    if (animated && !(far && model.clips().empty()))
        pose = &poses_.get(model, mesh, far);
    if (lit && !far && mesh.castShadow && !mesh.occluders.empty()) {
        const auto point = [&](Vec3 offset, const std::string& node) -> std::optional<Vec3> {
            Vec4 p(offset, 1);
            if (!node.empty()) {
                const auto i = model.resolve(node, file);
                if (!visibleNodes_.empty() && !visibleNodes_[i])
                    return {};
                p = pose->matrices[i] * p;
            }
            return Vec3(matrix * p);
        };
        const float scale=std::max({glm::length(Vec3(matrix[0])),glm::length(Vec3(matrix[1])),glm::length(Vec3(matrix[2]))});
        for (const auto& v : mesh.occluders) {
            const auto a = point(v.a, v.nodeA), b = point(v.b, v.nodeB);
            if (a && b)
                lights_.occlude(*a, *b, scale * v.radius, v.strength * transition * mesh.color.a);
        }
    }
    const float fade = proximityFade(mesh, matrix, eye, model, *pose, file);
    const Texture* overrideTexture=mesh.texture.empty()?nullptr:&textures_.get(mesh.texture,true);
    for (const auto& p:model.geometry) {
        if (!visible(p))
            continue;
        const bool skinned=p.skin>=0;
        const auto world=skinned?matrix:matrix*pose->matrices[p.node];
        const auto& s=settings(p.material,mesh);
        if (!s.visible)
            continue;
        const auto* base=!s.albedo.empty()?&textures_.get(s.albedo,true):
            (overrideTexture?overrideTexture:p.material.base);
        const auto* palette=skinned?&pose->palettes[p.skin]:nullptr;
        auto* morph=p.morph?morphs_.request(p,*pose):nullptr;
        if (mesh.cloth && mesh.deformation) {
            const auto& part = mesh.deformation->parts.at(&p - model.geometry.data());
            morph = morphs_.deform(p, part.data, part.box);
        }
        const auto box=palette?p.posedBox(*palette,morph?&morph->offset:nullptr):
                               (morph?p.box.expandedBy(morph->offset):p.box);
        const auto distance=glm::length(eye-Vec3(world*Vec4(box.center,1)));
        const bool transparent=p.material.blend || mesh.color.a*s.color.a<.999f;
        const bool mirrored=glm::determinant(glm::mat3(world))<0;
        Item item{&p,    &mesh,
#ifdef IFSCAPE_DEV
                  &file,
#endif
                  &s,    base,  palette, morph, world, box, distance, transition, transparent, mirrored, {}, owner};
        item.terrainWeight = terrainWeight;
        item.nearFade = fade;
        if (stream)
            place(*stream, item, matrix, pose->matrices[p.node], far);
        else
            items_.push_back(item);
    }
}
void Stage::fragments(const Context& c) {
    const auto count=std::count_if(c.particles.begin(),c.particles.end(),[](const Particle& p) {
        return p.in3D && !p.model.empty();
    });
    // Resize once before enqueueing. Items reference this storage through
    // every pass. Fragments share the normal opaque batching and PBR shader.
    fragments_.resize(count);
    if (!count) return;
    size_t next=0;
    for (const auto& p:c.particles) {
        if (!p.in3D || p.model.empty() || p.life<=0) continue;
        const float t=std::clamp(p.age/p.life,0.f,1.f);
        const auto size=p.aspect*glm::mix(p.size,p.endSize,t);
        const auto color=glm::mix(p.color,p.endColor,t);
        if (color.a<=0 || glm::any(glm::lessThanEqual(size,Vec3(.0001f)))) continue;
        auto& mesh=fragments_[next++];
        mesh.model=p.model;
        mesh.color=Vec4(Vec3(color),1);
        mesh.emissive=p.glow;
        mesh.castShadow=false;
        const Transform transform{p.position,p.angles,size};
        enqueue(mesh,transform.matrix(),c.world.camera3d.eye,false,color.a,false);
    }
}
void Stage::gather(const Context& c,bool effects) {
    if (effects) probes_.gather(c.world);
    wind_=c.world.environment.wind;
    viewer_ = c.world.camera3d.eye;
    const auto window = sightline(c.world.camera3d);
    cutaway_ = window.axis;
    cutawaySize_ = window.size;
    time_=c.worldTime;
    for (const auto& [id,e] : c.world.entities()) {
        if (!e.mesh || !e.visible || e.mesh->color.a<=0) continue;
        const auto& mesh=*e.mesh;
        const auto matrix=e.parent.empty()?e.matrix():c.world.matrix(id);
        if (std::abs(glm::determinant(glm::mat3(matrix)))<1e-10f) continue;
        if (!mesh.instances.empty()) {
            enqueue(mesh, matrix, viewer_, false, 1, effects, e.instance);
            if (!mesh.lodModel.empty())
                enqueue(mesh, matrix, viewer_, true, 1, effects, e.instance);
            continue;
        }
        const auto range=glm::length(c.world.camera3d.eye-Vec3(matrix[3]));
        if (mesh.cullDistance>0 && range>=mesh.cullDistance) { ++culled_; continue; }
        const bool farModel=!mesh.lodModel.empty() && range>=mesh.lodDistance;
        if (farModel) ++reduced_;
        const auto eye=c.world.camera3d.eye;
        const auto weight=[&](float a,float b) {
            if (mesh.fadeDistance<=0 || b<=a) return 1.f;
            return std::min(1.f,(b-range)/std::min(b-a,mesh.fadeDistance));
        };
        if (!farModel && !mesh.lodModel.empty()) {
            const float keep=weight(0,mesh.lodDistance);
            if (keep < 1.f) {
                const auto& parts = asset(mesh.model).geometry;
                if (parts.size() == 1 && parts.front().terrainTarget) {
                    // Each fine vertex has an exact projection onto the far
                    // surface. One continuous depth avoids holes at ridges.
                    enqueue(mesh, matrix, eye, false, 1, effects, e.instance, 1.f - keep);
                    continue;
                }
            }
            enqueue(mesh, matrix, eye, false, keep, effects, e.instance);
            if (keep < 1.f)
                enqueue(mesh, matrix, eye, true, -keep, effects, e.instance);
        } else
            enqueue(mesh, matrix, eye, farModel, weight(mesh.lodDistance, mesh.cullDistance), effects, e.instance);
    }
    if (effects) {
        fragments(c);
        if (probes_.regional()) for (auto& item:items_) {
            const auto& m=item.transform;
            const float scale=std::max({glm::length(Vec3(m[0])),glm::length(Vec3(m[1])),glm::length(Vec3(m[2]))});
            item.probes=probes_.select(Vec3(m*Vec4(item.box.center,1)),item.box.radius()*scale);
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
    glVertexAttribPointer(12,1,GL_FLOAT,GL_FALSE,sizeof(Instance),reinterpret_cast<void*>(offsetof(Instance,transition)));
    glEnableVertexAttribArray(12); glVertexAttribDivisor(12,1);
}
void Stage::buildQueue(const Mat4& vp, Pass pass) {
    const bool picking = pass == Pass::Pick, shadow = pass == Pass::Shadow;
    queue_.clear();
    const auto rows = glm::transpose(vp);
    Vec3 margin;
    for (int axis = 0; axis < 3; ++axis)
        margin[axis] = (glm::length(Vec3(rows[3])) + glm::length(Vec3(rows[axis]))) * glm::length(wind_) * 1.25f;
    for (const auto& item : items_) {
        // Picking chooses the dominant surface throughout a blend. Scene
        // IDs, point edits and material names must not flicker between pixels.
        if (picking && (item.transition < 0 ? item.transition <= -.5f : item.transition < .5f))
            continue;
        if (!picking && item.transparent != (pass == Pass::Transparent))
            continue;
        if (shadow && !item.mesh->castShadow)
            continue;
        if (!inFrustum(item.box, vp * item.transform, margin, item.surface->sway)) {
            if (!picking)
                rejected_ += item.count;
            continue;
        }
        queue_.push_back(&item);
    }
}
void Stage::renderPass(Program& program,const Mat4& vp,Pass pass
#ifdef IFSCAPE_DEV
                       ,const PickPalette* ids
#endif
) {
    const bool picking=pass==Pass::Pick,shadow=pass==Pass::Shadow,mirror=pass==Pass::Reflection;
    const bool focus=pass==Pass::Focus;
    const bool track = temporalActive_ && pass == Pass::Opaque;
    program.use();
    program.set("viewProjection",vp); program.set("albedoMap",0);
    program.set("wind",Vec3(wind_,float(time_)));
    const int samples = pass == Pass::Opaque ? pipeline_.coverage.samples() : 1;
    program.set("fadeSamples", samples <= 16 ? samples : 1);
    glEnable(GL_DEPTH_TEST); glDepthFunc(GL_LESS); glDepthMask(GL_TRUE); glDisable(GL_BLEND);
    glBindBufferBase(GL_UNIFORM_BUFFER,0,bones_.id());
    glBindBuffer(GL_UNIFORM_BUFFER,bones_.id());
    if (pass==Pass::Transparent) {
        glEnable(GL_BLEND);
        glBlendFuncSeparate(GL_SRC_ALPHA,GL_ONE_MINUS_SRC_ALPHA,GL_ONE,GL_ONE_MINUS_SRC_ALPHA);
        glDepthMask(GL_FALSE);
    }
    if (focus) {
        // Reuse the exact back-to-front queue of the transparent pass.
        glDisable(GL_DEPTH_TEST);
        glDepthMask(GL_FALSE);
    } else if (!shadow)
        buildQueue(vp, pass);
    const std::vector<Mat4>* previous=nullptr;
    std::optional<Probes::Pair> bound;
    bool groundActive = false;
    Vec2 groundBlend(0);
    for (size_t i=0;i<queue_.size();) {
        const auto& item=*queue_[i++];
        const auto& p=*item.geometry;
        const auto& m=*item.mesh;
        const auto& mat=p.material;
        const auto& s=*item.surface;
        // Never batch across blend order, different skin palettes, or entity
        // IDs. A single geometry can carry distinct tints in one draw.
        const auto compatible=[&](const Item& other) {
            const auto& n=*other.mesh;
            return !p.terrainTarget && !other.stream && other.geometry == &p && other.palette == item.palette &&
                   other.morph == item.morph && other.base == item.base && other.mirrored == item.mirrored &&
                   (other.surface == &s || *other.surface == s) && n.doubleSided == m.doubleSided &&
                   (shadow || mirror || (other.nearFade == item.nearFade && n.cutaway == m.cutaway)) &&
                   (shadow || (other.probes == item.probes && n.metallic == m.metallic && n.roughness == m.roughness &&
                               n.emissive == m.emissive && n.unlit == m.unlit && n.receiveShadow == m.receiveShadow)) &&
                   (!track || !item.palette || temporal_->compatibleSkin(other.owner, p.drawOrder));
        };
        if (track)
            temporal_->batch();
        const auto instance = [&](const Item& part) {
            if (track)
                temporal_->append(m.cloth ? 0 : part.owner, p.drawOrder, part.transform, part.palette,
                                  part.morph ? part.morph->weights : std::span<const float>{}, s.pin ? -s.sway : s.sway,
                                  part.stream ? part.stream->identity : 0, part.terrainWeight);
            const auto color=part.mesh->color;
            return Instance{part.transform,Vec4(radiance(Vec3(color)),color.a),part.transition};
        };
        const auto first=instance(item);
        const auto blend = Vec2(item.terrainWeight, track && p.terrainTarget ? temporal_->priorTerrain() : 0.f);
        if (blend != groundBlend) {
            program.set("groundBlend", blend);
            groundBlend = blend;
        }
        group_.clear();
        int count = item.count;
        if (item.stream) {
            while (i < queue_.size()) {
                const auto& next = *queue_[i];
                if (next.mesh != &m || next.geometry != &p || next.stream != item.stream ||
                    next.first != item.first + count || next.band != item.band ||
                    (!shadow && next.probes != item.probes))
                    break;
                count += next.count;
                ++i;
            }
        } else if (!item.transparent && !picking && i < queue_.size() && compatible(*queue_[i])) {
            group_.push_back(first);
            do { group_.push_back(instance(*queue_[i++])); } while (i<queue_.size() && compatible(*queue_[i]));
            count = int(group_.size());
        }
        if (mat.doubleSided || m.doubleSided) glDisable(GL_CULL_FACE);
        else { glEnable(GL_CULL_FACE); glCullFace(GL_BACK); }
        glFrontFace(item.mirrored!=mirror?GL_CW:GL_CCW);
        if (item.palette && item.palette!=previous) {
            glBufferSubData(GL_UNIFORM_BUFFER,0,GLsizeiptr(item.palette->size()*sizeof(Mat4)),item.palette->data());
            if (!picking)
                poses_.upload(item.palette->size() * sizeof(Mat4));
            previous=item.palette;
        }
        program.set("model",first.transform); program.set("tint",first.color);
        program.set("transition",first.transition);
        program.set("batchKind", item.stream ? 2 : int(count > 1));
        if (item.stream) {
            program.set("placementNode", *item.node);
            program.set("placementBand", item.band);
            program.set("placementViewer", viewer_);
            program.set("placementPick", int(picking));
        }
        program.set("skinned", int(item.palette != nullptr));
        program.set("factor",mat.factor*Vec4(radiance(Vec3(s.color)),s.color.a));
        program.set("alphaCutoff",focus?std::max(.4f,mat.cutoff):mat.cutoff);
        if (!shadow) program.set("nearFade",mirror?0.f:item.nearFade);
        if (!shadow && !picking) {
            const bool reveal = !mirror && m.cutaway && cutaway_.w > 0;
            program.set("cutaway", reveal ? cutaway_ : Vec4(0));
            if (reveal)
                program.set("cutawaySize", cutawaySize_);
        }
        const bool coverage=mat.cutoff>0 && pass==Pass::Opaque && pipeline_.coverage.samples()>1;
        if (coverage) glEnable(GL_SAMPLE_ALPHA_TO_COVERAGE);
        const auto uv=s.uvOffset+Vec2(glm::fract(glm::dvec2(s.scroll)*time_));
        const bool groundTile = mat.groundScale.x > 0;
        // A terrain mask is indexed by heightfield coordinates. Texture
        // tiling is applied to the atlas lookups, never to its control map.
        program.set("mapping", groundTile ? Vec4(1, 1, 0, 0) : Vec4(s.uvScale, uv));
        program.set("sway", m.cloth ? 0.f : (s.pin ? -s.sway : s.sway));
        (item.base?*item.base:textures_.white()).bind(0);
#ifdef IFSCAPE_DEV
        if (picking) {
            program.set("entityId", ids->meshes.at(&m).encode({*item.modelFile, mat.name, p.nodeSelector, p.node}));
            program.set("blendMode",int(item.transparent));
        } else
#endif
            if (!shadow && !focus && pass != Pass::Surface) {
            if (probes_.regional() && bound!=item.probes) {
                probes_.local(program,item.probes);
                bound=item.probes;
            }
            if (!mirror) visible_+=count;
            const auto map=[&](const std::string& path,const Texture* fallback,int unit) {
                (path.empty()?(fallback?*fallback:textures_.white()):textures_.get(path,true)).bind(unit);
            };
            map(s.orm,mat.metalRough,1); map(s.emissionMap,mat.glow,2);
            map(s.normal, mat.normal, 4);
            if (groundTile) {
                mat.occlusion->bind(5);
                program.set("groundScale", mat.groundScale);
                program.set("groundExtent", mat.groundExtent);
                program.set("groundHeightBlend", mat.groundHeightBlend);
            } else {
                map(s.orm, mat.occlusion, 5);
                if (groundActive)
                    program.set("groundScale", Vec4(0));
            }
            groundActive = groundTile;
            const float metallic=s.metallic<0?m.metallic:s.metallic, roughness=s.roughness<0?m.roughness:s.roughness;
            program.set("material",Vec2(metallic<0?mat.metallic:metallic,roughness<0?mat.roughness:roughness));
            const float normal=s.normalScale<0?(s.normal.empty()?mat.normalScale:1):s.normalScale;
            const float ao=s.occlusion<0?(s.orm.empty()?mat.occlusionStrength:1):s.occlusion;
            program.set("maps",Vec2(mat.normal || !s.normal.empty()?normal:0,mat.occlusion || !s.orm.empty()?ao:0));
            program.set("emissive",mat.emissive+s.emission);
            program.set("transmission",s.transmission);
            program.set("mirrorAmount",s.mirror);
            program.set("coverage",int(coverage));
            program.set("glow",m.emissive);
            program.set("unlit",int(m.unlit||mat.unlit));
            program.set("receiveShadow",int(m.receiveShadow));
            program.set("blendMode",int(item.transparent));
        }
        if (item.stream)
            placementLayout_.bind(p, *item.stream, item.first);
        else if (item.morph)
            morphs_.bind(p, *item.morph);
        else glBindVertexArray(p.vao.id());
        if (track)
            temporal_->bind(bones_.id());
        if (item.stream) {
            glDrawElementsInstanced(GL_TRIANGLES, p.count, GL_UNSIGNED_INT, nullptr, count);
            if (pass == Pass::Opaque) {
                ++placementDraws_;
                placementCount_ += count;
            }
            if (!picking)
                batched_ += count - 1;
        } else if (count > 1) {
            uploadGroup(p);
            glDrawElementsInstanced(GL_TRIANGLES,p.count,GL_UNSIGNED_INT,nullptr,count);
            // VAOs keep array enables. Disable so a later single-item pass
            // (in particular picking) cannot read a recycled stream.
            for (GLuint a=7;a<13;++a) glDisableVertexAttribArray(a);
            if (track)
                for (GLuint a = 13; a < 16; ++a)
                    glDisableVertexAttribArray(a);
            batched_+=count-1;
        } else
            glDrawElements(GL_TRIANGLES, p.count, GL_UNSIGNED_INT, nullptr);
        if (coverage) glDisable(GL_SAMPLE_ALPHA_TO_COVERAGE);
        if (picking) continue;
        if (item.palette)
            poses_.draw(size_t(count));
        if (mirror) ++mirrorCalls_;
        const int64_t triangles = int64_t(p.count / 3) * count;
        if (shadow) {
            ++shadowCalls_;
            shadowTriangles_ += triangles;
        }
        ++calls_;
        triangles_ += triangles;
    }
    if (groundBlend != Vec2(0))
        program.set("groundBlend", Vec2(0));
    if (groundActive)
        program.set("groundScale", Vec4(0));
    glFrontFace(GL_CCW); glDisable(GL_CULL_FACE); glDisable(GL_BLEND); glDepthMask(GL_TRUE);
}
#ifdef IFSCAPE_DEV
void Stage::pick(const Context& c,Program& program,const PickPalette& ids) {
    const auto beforeCull = culled_, beforeLod = reduced_;
    items_.clear(); poses_.clear();
    gather(c,false);
    program.use();
    program.set("eye",c.world.camera3d.eye);
    renderPass(program,c.world.camera3d.matrix(float(c.width)/c.height),Pass::Pick,&ids);
    culled_=beforeCull; reduced_=beforeLod;
}
#endif
void Stage::view(const Context& c, const Target& target, const Mat4& vp, Vec3 eye, std::optional<Vec4> clip,
                 const BakePass* bake) {
    const bool mirror=clip.has_value();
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
    if (!mirror && pipeline_.coverage.samples()>1) pipeline_.coverage.bind();
    else target.bind();
    glDepthMask(GL_TRUE); glClear(GL_DEPTH_BUFFER_BIT);
    glDisable(GL_DEPTH_TEST); glDisable(GL_CULL_FACE); glDepthMask(GL_FALSE);
    sky_.use();
    probes_.sky(sky_);
    sky_.set("inverseView",inverse); sky_.set("sky",radiance(Vec3(env.sky)));
    sky_.set("horizon",radiance(Vec3(env.horizon))); sky_.set("ground",radiance(Vec3(env.ground)));
    sky_.set("sun", bake ? Vec3(0) : radiance(Vec3(env.sun)) * env.intensity);
    sky_.set("toSun", dir);
    sky_.set("cloudMap",8); sky_.set("cloudy",int(env.clouds>0));
    sky_.set("sunSize",env.sunSize); sky_.set("stars",env.stars);
    sky_.set("haze",env.haze);
    sky_.set("eye",eye);
    applyMist(sky_,c.world,clip.value_or(Vec4(0,0,0,1)));
    sky_.set("night",Vec4(env.moon,env.nebula,env.aurora,float(c.worldTime)));
    sky_.set("noiseVolume",7);
    if (clouds_ && env.clouds<=0) clouds_->bind(sky_,c);
    glBindVertexArray(empty_.id());
    glDrawArrays(GL_TRIANGLES,0,3); ++calls_;
    if (!mirror)
        timer_.mark("sky");
    lights_.build(assets_, vp, target.width(), target.height());
    if (!mirror)
        timer_.mark("lights");
    const bool motion = !mirror && temporalActive_;
    const bool reflective = !mirror && !bake && reflectionActive_;
    auto& surfaceShader = bake         ? bake->program
                          : motion     ? temporal_->material
                          : reflective ? reflections_->material(assets_)
                                       : shader_;
    surfaceShader.use();
    probes_.environment(surfaceShader);
    surfaceShader.set("metalRoughMap", 1);
    surfaceShader.set("emissiveMap", 2);
    surfaceShader.set("normalMap", 4);
    surfaceShader.set("occlusionMap", 5);
    lights_.apply(surfaceShader);
    const auto* volume = bake ? bake->previous : activeField_;
    if (volume)
        volume->bind(surfaceShader, env);
    else if (IrradianceField::supported())
        surfaceShader.set("fieldSettings", Vec4(0));
    if (bake)
        surfaceShader.set("fieldRange", bake->range);
    shadows_.apply(surfaceShader);
    surfaceShader.set("noiseVolume", 7);
    if (clouds_)
        clouds_->bind(surfaceShader, c);
    else
        surfaceShader.set("weather", Vec3(0));
    surfaceShader.set("eye", eye);
    surfaceShader.set("toSun", dir);
    surfaceShader.set("sunlight", radiance(Vec3(env.sun)) * env.intensity);
    surfaceShader.set("atmosphere", radiance(Vec3(env.ambient)));
    surfaceShader.set("ground", radiance(Vec3(env.ground)));
    surfaceShader.set("fogColor", radiance(Vec3(env.horizon)));
    surfaceShader.set("fogRange", Vec2(env.fogStart, env.fogEnd));
    surfaceShader.set("clipPlane", clip.value_or(Vec4(0, 0, 0, 1)));
    applyMist(surfaceShader, c.world, clip.value_or(Vec4(0, 0, 0, 1)));
    const bool live=!mirror && pipeline_.mirror.has_value();
    if (live) pipeline_.mirror->color(8);
    else textures_.white().bind(8);
    surfaceShader.set("mirrorMap", 8);
    surfaceShader.set("mirrorView", Vec4(live ? glm::normalize(env.mirrorNormal) : Vec3(0), live ? 1.f : 0.f));
    surfaceShader.set("invSize", Vec2(1.f / target.width(), 1.f / target.height()));
    surfaceShader.set("haze", env.haze);
    surfaceShader.set("sky", radiance(Vec3(env.sky)));
    Horizon::bind(surfaceShader, !mirror && horizonActive_ ? &*horizon_ : nullptr, env.ambientOcclusion);
    if (motion)
        temporal_->attach(target, pipeline_.coverage);
    if (reflective)
        reflections_->begin(motion);
    renderPass(surfaceShader, motion ? temporal_->sampleMatrix() : vp, mirror ? Pass::Reflection : Pass::Opaque);
    if (reflective)
        reflections_->end(motion);
    if (motion) {
        if (pipeline_.coverage.samples() > 1)
            pipeline_.coverage.drawMotion(false);
        else
            target.unpair();
    }
    glActiveTexture(GL_TEXTURE0);
    checkGL("PBR pass");
}
const Target& Stage::lightFrame(const Context& c, Viewport viewport, bool continuous) {
    const auto& camera=c.world.camera3d;
    const auto vp=camera.matrix(float(c.width)/c.height);
    clearFrame();
    gather(c,true); lights_.gather(c.world,textures_);
    fieldRequested_ = !c.world.environment.irradiance.empty();
    if (fieldRequested_ && c.world.environment.irradianceBlend > 0)
        activeField_ = field(c.world.environment.irradiance);
    temporalRequested_ = c.world.environment.temporalAA;
    temporalActive_ = continuous && temporalRequested_ && Temporal::supported();
    horizonActive_ = Horizon::enabled(c.world.environment);
    reflectionRequested_ = c.world.environment.reflections > 0;
    reflectionActive_ = reflectionRequested_ && Reflections::fits(viewport);
    pipeline_.resize(viewport, c.world, temporalActive_, horizonActive_);
    if (reflectionActive_) {
        if (!reflections_)
            reflections_.emplace(assets_);
        reflections_->prepare(viewport, pipeline_.coverage.samples());
    } else
        reflections_.reset();
    if (temporalActive_) {
        if (!temporal_ || temporal_->reflections != reflectionActive_)
            temporal_.emplace(assets_, reflectionActive_);
        temporal_->begin(c, viewport, vp, pipeline_.coverage.samples());
    } else if (continuous)
        temporal_.reset();
    if (horizonActive_ && !horizon_)
        horizon_.emplace(assets_);
    else if (!horizonActive_ && continuous)
        horizon_.reset();
    shadowMaps(c);
    if (pipeline_.reflection) {
        Mat4 mirror(1.f);
        mirror[1].y=-1; mirror[3].y=2*c.world.ocean->height;
        view(c,*pipeline_.reflection,vp*mirror,Vec3(mirror*Vec4(camera.eye,1)),Vec4(0,1,0,-c.world.ocean->height));
        timer_.mark("oceanReflection");
    }
    if (pipeline_.mirror) {
        const auto& env=c.world.environment;
        const auto n=glm::normalize(env.mirrorNormal);
        const float d=glm::dot(n,env.mirrorPoint);
        Mat4 mirror=Mat4(1)-2.f*glm::outerProduct(Vec4(n,0),Vec4(n,0));
        mirror[3]=Vec4(2.f*d*n,1);
        view(c,*pipeline_.mirror,vp*mirror,Vec3(mirror*Vec4(camera.eye,1)),Vec4(n,-d-.01f));
        pipeline_.mirror->prefilter();
        timer_.mark("planarReflection");
    }
    if (horizonActive_) {
        horizon_->begin(viewport, camera);
        const auto start = calls_;
        renderPass(horizon_->surface, temporalActive_ ? temporal_->sampleMatrix() : vp, Pass::Surface);
        surfaceCalls_ = calls_ - start;
        timer_.mark("surface");
        horizon_->resolve(c, temporalActive_ ? temporal_->offset() : Vec2(0), temporalActive_ ? temporal_->phase() : 0);
        calls_ += 2;
        timer_.mark("horizon");
    }
    view(c,pipeline_.scene,vp,camera.eye);
    timer_.mark("opaque");
    if (reflectionActive_) {
        reflections_->apply(c, pipeline_, temporalActive_ ? temporal_->offset() : Vec2(0), timer_);
        calls_ += 3;
        timer_.mark("screenReflections");
    }
    if (temporalActive_) {
        temporal_->resolve(pipeline_.scene, pipeline_.coverage);
        ++calls_;
        timer_.mark("temporal");
    }
    if (pipeline_.water) {
        if (!sea_) sea_.emplace(assets_);
        triangles_+=sea_->draw(c,vp,pipeline_,shadows_,lights_);
        ++calls_;
        timer_.mark("ocean");
    }
    const Target& surface=pipeline_.water?*pipeline_.water:pipeline_.scene;
    auto& transparent = temporalActive_     ? temporal_->material
                        : reflectionActive_ ? reflections_->material(assets_)
                                            : shader_;
    renderPass(transparent, vp, Pass::Transparent);
    timer_.mark("transparent");
    return surface;
}
void Stage::shadowMaps(const Context& c) {
    shadows_.prepare(c.world.camera3d, c.world.environment);
    history_.enable(c.world.environment.shadowCache);
    timer_.mark("gather");
    if (shadows_.count() || lights_.shadows() || lights_.pointFaces()) {
        glDepthMask(GL_TRUE);
        glEnable(GL_POLYGON_OFFSET_FILL);
        glPolygonOffset(1.2f, 1.6f);
        for (int i = 0; i < shadows_.count(); ++i)
            drawShadow(shadows_.shadow(i), i);
        for (int i = 0; i < lights_.shadows(); ++i)
            drawShadow(lights_.shadow(i), i + 3);
        for (int i = 0; i < lights_.pointFaces(); ++i)
            drawShadow(lights_.pointFace(i), i + 3 + LightGrid::maxSpots);
        glDisable(GL_POLYGON_OFFSET_FILL);
        checkGL("shadow pass");
        timer_.mark("shadows");
    }
}
int Stage::draw(const Context& c, Viewport viewport, bool continuous) {
    const auto& surface = lightFrame(c, viewport, continuous);
    const auto vp=c.world.camera3d.matrix(float(c.width)/c.height);
    calls_+=effects_.draw(c,vp);
    timer_.mark("effects");
    calls_+=pipeline_.finish(c,viewport,surface,lights_,[&](Vec2 lens) {
        if (queue_.empty()) return;
        if (!focus_) focus_.emplace(assets_,"world.vert","focus.frag");
        focus_->use();
        focus_->set("lens",lens);
        focus_->set("eye",c.world.camera3d.eye);
        focus_->set("depthMap",1);
        surface.depth(1);
        // Replace only the signed circle of confusion. Never change scene
        // depth, which also drives fog, occlusion and world-space sprites.
        struct Mask { ~Mask() { glColorMask(GL_TRUE,GL_TRUE,GL_TRUE,GL_TRUE); } } mask;
        glColorMask(GL_FALSE,GL_FALSE,GL_FALSE,GL_TRUE);
        renderPass(*focus_,vp,Pass::Focus);
    });
    return calls_;
}
Json Stage::stats() const {
    Json animations=Json::object();
    size_t bytes=0,parts=0,skins=0,morphBytes=0,morphSlots=0;
    for (const auto& [file,model] : models_) {
        for (const auto& p : model.geometry) {
            bytes+=p.bytes;
            ++parts;
            if (p.morph) morphBytes+=p.morph->bytes();
        }
        morphSlots+=model.morphDefaults.size();
        for (const auto& [name, clip] : model.clips())
            animations[file][name] = clip.duration;
        skins+=model.skins.size();
    }
    Json result = {{"modelCount", models_.size()},
                   {"primitiveCount", parts},
                   {"meshBytes", bytes},
                   {"hdr", pipeline_.hdr()},
                   {"samples", pipeline_.coverage.samples()},
                   {"probeCount", probes_.count()},
                   {"probeBytes", probes_.bytes()},
                   {"probeVolumes", probes_.volumes()},
                   {"targetBytes", pipeline_.bytes() + shadows_.bytes() + lights_.bytes() + history_.gpuBytes() +
                                       (clouds_ ? clouds_->bytes() : 0) + (temporal_ ? temporal_->bytes() : 0) +
                                       (horizon_ ? horizon_->bytes() : 0) + (reflections_ ? reflections_->bytes() : 0)},
                   {"spotShadows", lights_.shadows()},
                   {"projectors", lights_.projections()},
                   {"projectorOverflow", lights_.dropped()},
                   {"volumeLights", lights_.volumes()},
                   {"volumeOverflow", lights_.volumeOverflow()},
                   {"indirectShadows", lights_.occluders()},
                   {"indirectOverflow", lights_.occlusionOverflow()},
                   {"skinnedRigs", skins},
                   {"animations", animations},
                   {"visibleDraws", visible_},
                   {"savedDraws", batched_},
                   {"distanceCulled", culled_},
                   {"reducedDetails", reduced_},
                   {"reflectionDraws", mirrorCalls_},
                   {"localLights", lights_.total()},
                   {"gridLights", lights_.count()},
                   {"shadowDraws", shadowCalls_},
                   {"shadowTriangles", shadowTriangles_},
                   {"frustumCulled", rejected_},
                   {"lightOverflow", lights_.overflow()},
                   {"lightUploadBytes", lights_.uploadBytes()},
                   {"shadowCascades", shadows_.count()},
                   {"drawnTrianglesWithShadows", triangles_},
                   {"shadowMapSize", shadows_.count() ? Shadows::resolution : 0}};
    lights_.describe(result);
    lights_.describePointShadows(result);
    describePlacements(result);
    poses_.describe(result);
    result["color"] = pipeline_.color.stats();
    result["irradiance"] = fieldStats();
    result["shadowCache"] = history_.describe();
    result["reflections"] = {{"method", "screen"},
                             {"requested", reflectionRequested_},
                             {"enabled", reflectionActive_},
                             {"supported", Reflections::supported()},
                             {"targetBytes", reflections_ ? reflections_->bytes() : 0}};
    result["horizonOcclusion"] = {{"enabled", horizonActive_},
                                  {"surfaceDraws", surfaceCalls_},
                                  {"targetBytes", horizon_ ? horizon_->bytes() : 0}};
    result["temporal"] =
        temporalActive_
            ? temporal_->describe()
            : Json{{"requested", temporalRequested_}, {"enabled", false}, {"supported", Temporal::supported()}};
    if (morphSlots) {
        result["morphTargets"]=morphSlots;
        result["morphGeometryBytes"]=morphBytes;
        morphs_.stats(result);
    }
    return result;
}
} // namespace ifscape::render

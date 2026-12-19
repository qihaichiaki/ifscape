#include "probes.hpp"
#include <algorithm>
#include <cmath>
#include <cstring>
#include <stdexcept>

namespace ifscape::render {
namespace {
// IFIBL001, little endian. See toolchain/assets/iblfile.py.
constexpr size_t headerBytes=128, tableBytes=64*64*4;
constexpr int firstUnit=10, lutUnit=13;
void cubeSampling(bool levels) {
    glTexParameteri(GL_TEXTURE_CUBE_MAP,GL_TEXTURE_MIN_FILTER,levels?GL_LINEAR_MIPMAP_LINEAR:GL_NEAREST);
    glTexParameteri(GL_TEXTURE_CUBE_MAP,GL_TEXTURE_MAG_FILTER,levels?GL_LINEAR:GL_NEAREST);
    for (GLenum axis:{GL_TEXTURE_WRAP_S,GL_TEXTURE_WRAP_T,GL_TEXTURE_WRAP_R})
        glTexParameteri(GL_TEXTURE_CUBE_MAP,axis,GL_CLAMP_TO_EDGE);
}
void cube(int unit,const Image& image) {
    glActiveTexture(GL_TEXTURE0+unit);
    glBindTexture(GL_TEXTURE_CUBE_MAP,image.id());
}
uint32_t word(const Bytes& data,size_t offset) {
    uint32_t result;
    std::memcpy(&result,data.data()+offset,sizeof(result));
    return result;
}
} // namespace

Probes::Probes(Assets& assets) : assets_(assets) {
#ifndef __EMSCRIPTEN__
    glEnable(GL_TEXTURE_CUBE_MAP_SEAMLESS);
#endif
    cube(firstUnit,fallback_);
    uint32_t black=0;
    for (int i=0;i<6;++i)
        glTexImage2D(GL_TEXTURE_CUBE_MAP_POSITIVE_X+i,0,GL_RGBA8,1,1,0,GL_RGBA,GL_UNSIGNED_BYTE,&black);
    cubeSampling(false);
    glActiveTexture(GL_TEXTURE0+lutUnit);
    glBindTexture(GL_TEXTURE_2D,dfg_.id());
    glTexParameteri(GL_TEXTURE_2D,GL_TEXTURE_MIN_FILTER,GL_LINEAR);
    glTexParameteri(GL_TEXTURE_2D,GL_TEXTURE_MAG_FILTER,GL_LINEAR);
    glTexParameteri(GL_TEXTURE_2D,GL_TEXTURE_WRAP_S,GL_CLAMP_TO_EDGE);
    glTexParameteri(GL_TEXTURE_2D,GL_TEXTURE_WRAP_T,GL_CLAMP_TO_EDGE);
    glTexImage2D(GL_TEXTURE_2D,0,GL_RG16F,1,1,0,GL_RG,GL_HALF_FLOAT,&black);
    glActiveTexture(GL_TEXTURE0);
    checkGL("probe bindings");
}
const Probes::Map& Probes::load(const std::string& file) {
    if (const auto found=maps_.find(file);found!=maps_.end()) return found->second;
    const auto& data=assets_.bytes(file);
    auto require=[&](bool ok) {
        if (!ok) throw std::runtime_error(file+": invalid or truncated Ifscape .ibl map");
    };
    require(data.size()>=headerBytes+tableBytes && !std::memcmp(data.data(),"IFIBL001",8));
    const auto edge=word(data,8);
    require(edge>=16 && edge<=512 && (edge&(edge-1))==0 && word(data,16)==64);
    Map map;
    map.levels=0;
    std::memcpy(map.sh.data(),data.data()+20,27*sizeof(float));
    for (float x:map.sh) require(std::abs(x)<=1.e6f);
    for (auto n=edge;n;n>>=1) {
        map.bytes+=size_t(n)*n*6*8;
        ++map.levels;
    }
    require(data.size()==headerBytes+tableBytes+map.bytes && word(data,12)==uint32_t(map.levels));
    // Reject negative, infinite or NaN binary16 radiance before GPU upload.
    for (size_t i=headerBytes+1;i<data.size();i+=2) require(data[i]<0x7c);
    if (!table_) {
        glActiveTexture(GL_TEXTURE0+lutUnit);
        glBindTexture(GL_TEXTURE_2D,dfg_.id());
        glTexImage2D(GL_TEXTURE_2D,0,GL_RG16F,64,64,0,GL_RG,GL_HALF_FLOAT,data.data()+headerBytes);
        checkGL("GGX integration");
        table_=true;
    }
    cube(firstUnit,map.cube);
    auto offset=headerBytes+tableBytes;
    for (int level=0;level<map.levels;++level) {
        const int n=int(edge)>>level;
        for (int face=0;face<6;++face) {
            glTexImage2D(GL_TEXTURE_CUBE_MAP_POSITIVE_X+face,level,GL_RGBA16F,n,n,0,GL_RGBA,
                         GL_HALF_FLOAT,data.data()+offset);
            offset+=n*n*8;
        }
    }
    cubeSampling(true);
    glActiveTexture(GL_TEXTURE0);
    checkGL("HDR environment");
    return maps_.emplace(file,std::move(map)).first->second;
}
void Probes::preload(const std::string& file) { load(file); }
void Probes::prepare(const World& w) {
    if (!w.environment.ibl.empty()) load(w.environment.ibl);
    for (const auto& [id,e]:w.entities()) if (e.probe) load(e.probe->map);
}
void Probes::gather(const World& w) {
    const auto& env=w.environment;
    background_=env.ibl.empty()?nullptr:&load(env.ibl);
    const float a=glm::radians(env.iblRotation);
    distant_={std::cos(a),std::sin(a),background_?env.iblIntensity:-1.f,background_?env.iblBackground:0.f};
    rooms_.clear();
    for (const auto& [id,e]:w.entities()) {
        if (!e.visible || !e.probe) continue;
        const auto& volume=*e.probe;
        auto model=w.matrix(id);
        if (std::abs(glm::determinant(glm::mat3(model)))<1.e-10f) continue;
        Vec3 half=.5f*volume.size;
        for (int i=0;i<3;++i) {
            const float magnitude=glm::length(Vec3(model[i]));
            half[i]*=magnitude;
            model[i]/=magnitude;
        }
        rooms_.push_back({&load(volume.map),&volume,glm::inverse(model),half});
    }
}
Probes::Pair Probes::select(Vec3 point,float radius) const {
    Pair found{};
    float distances[2]{};
    for (const auto& room:rooms_) {
        const Vec3 local=Vec3(room.space*Vec4(point,1));
        const Vec3 gap=glm::max(glm::abs(local)-room.halfSize,Vec3(0));
        if (glm::dot(gap,gap)>radius*radius) continue;
        const float distance=glm::dot(local,local);
        const auto before=[&](int i) {
            return !found[i] || room.volume->priority>found[i]->volume->priority ||
                (room.volume->priority==found[i]->volume->priority && distance<distances[i]);
        };
        if (before(0)) {
            found[1]=found[0]; distances[1]=distances[0];
            found[0]=&room; distances[0]=distance;
        } else if (before(1)) {
            found[1]=&room; distances[1]=distance;
        }
    }
    return found;
}
void Probes::bindDistant(Program& p) const {
    cube(firstUnit,background_?background_->cube:fallback_);
    p.set("panorama",firstUnit);
    p.set("distant",distant_);
}
void Probes::sky(Program& p) const { bindDistant(p); }
void Probes::environment(Program& p) const {
    bindDistant(p);
    if (background_) {
        glUniform3fv(p.location("distantSH[0]"),9,background_->sh.data());
        p.set("skyLevels",float(background_->levels-1));
    }
    glActiveTexture(GL_TEXTURE0+lutUnit);
    glBindTexture(GL_TEXTURE_2D,dfg_.id());
    p.set("dfgMap",lutUnit);
    p.set("roomA",firstUnit+1);
    p.set("roomB",firstUnit+2);
    local(p,{});
}
void Probes::local(Program& p,Pair pair) const {
    p.set("roomCount",int(pair[0]!=nullptr)+int(pair[1]!=nullptr));
    p.set("equalPriority",int(pair[1] && pair[0]->volume->priority==pair[1]->volume->priority));
    for (int i=0;i<2;++i) {
        const auto* room=pair[i];
        cube(firstUnit+i+1,room?room->map->cube:fallback_);
        if (!room) continue;
        const auto& v=*room->volume;
        p.set(i?"spaceB":"spaceA",room->space);
        p.set(i?"boxB":"boxA",Vec4(room->halfSize,v.fade));
        p.set(i?"lightB":"lightA",Vec3(v.intensity,float(room->map->levels-1),v.projected?1.f:0.f));
        glUniform3fv(p.location(i?"shB[0]":"shA[0]"),9,room->map->sh.data());
    }
}
size_t Probes::bytes() const {
    size_t total=table_?tableBytes:0;
    for (const auto& [file,map]:maps_) total+=map.bytes;
    return total;
}
} // namespace ifscape::render

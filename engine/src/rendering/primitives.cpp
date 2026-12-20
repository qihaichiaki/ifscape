#include "model.hpp"
#include <glm/gtc/constants.hpp>
#include <algorithm>
#include <cmath>
#include <stdexcept>
#include <limits>

namespace ifscape::render {
namespace {
struct Range {
    Vec3 lo{std::numeric_limits<float>::max()}, hi{-std::numeric_limits<float>::max()};
    void extend(Vec3 p) { lo=glm::min(lo,p); hi=glm::max(hi,p); }
    Box box() const { return {.5f*(lo+hi),.5f*(hi-lo)}; }
};
}
Box Primitive::posedBox(std::span<const Mat4> palette,const Box* offset) const {
    // Normalized, non-negative skin weights put each result inside the
    // union's convex hull. Transform each influencing box once per pose.
    if (influences.empty()) return offset?box.expandedBy(*offset):box;
    Range result;
    for (const auto& [joint,bind]:influences) {
        const auto b=offset?bind.expandedBy(*offset):bind;
        const auto& m=palette[joint];
        Vec3 center(m*Vec4(b.center,1.f));
        auto half=glm::abs(Vec3(m[0]))*b.half.x+glm::abs(Vec3(m[1]))*b.half.y+glm::abs(Vec3(m[2]))*b.half.z;
        result.extend(center-half);
        result.extend(center+half);
    }
    return result.box();
}
void Primitive::upload(std::span<const MeshVertex> v,std::span<const uint32_t> indices) {
    if (v.empty() || indices.empty() || indices.size()%3) throw std::runtime_error("invalid triangle list");
    Range range;
    for (const auto& item:v) range.extend(item.position);
    if (terrainTarget)
        for (const auto& item : v)
            range.extend({item.position.x, item.joints.x, item.position.z});
    box=range.box();
    if (skin>=0) {
        std::array<Range, animation::maxSkinJoints> joints;
        for (const auto& item:v) for (int i=0;i<4;++i)
            if (item.weights[i]>0) joints.at(size_t(item.joints[i])).extend(item.position);
        for (size_t i=0;i<joints.size();++i)
            if (joints[i].lo.x<=joints[i].hi.x) influences.push_back({i,joints[i].box()});
    }
    count=int(indices.size()); bytes=v.size_bytes()+indices.size_bytes();
    glBindVertexArray(vao.id());
    glBindBuffer(GL_ARRAY_BUFFER,vertexBuffer.id());
    glBufferData(GL_ARRAY_BUFFER,GLsizeiptr(v.size_bytes()),v.data(),GL_STATIC_DRAW);
    glBindBuffer(GL_ELEMENT_ARRAY_BUFFER,indexBuffer.id());
    glBufferData(GL_ELEMENT_ARRAY_BUFFER,GLsizeiptr(indices.size_bytes()),indices.data(),GL_STATIC_DRAW);
    attributes();
    glBindVertexArray(0);
    checkGL("mesh upload");
}
void Primitive::attributes() const {
    auto attrib=[](GLuint location,int components,size_t offset) {
        glEnableVertexAttribArray(location);
        glVertexAttribPointer(location,components,GL_FLOAT,GL_FALSE,sizeof(MeshVertex),reinterpret_cast<void*>(offset));
    };
    attrib(0,3,offsetof(MeshVertex,position)); attrib(1,3,offsetof(MeshVertex,normal));
    attrib(2,2,offsetof(MeshVertex,uv)); attrib(3,4,offsetof(MeshVertex,color));
    attrib(4,4,offsetof(MeshVertex,joints)); attrib(5,4,offsetof(MeshVertex,weights));
    attrib(6,4,offsetof(MeshVertex,tangent));
}

Model Model::primitive(const std::string& name) {
    std::vector<MeshVertex> v;
    std::vector<uint32_t> idx;
    if (name=="@cube") {
        for (int i=0;i<3;++i) for (float sign:{-1.f,1.f}) {
            Vec3 normal(0),a(0),b(0);
            normal[i]=sign; a[(i+1)%3]=sign; b[(i+2)%3]=1;
            const uint32_t start=uint32_t(v.size());
            for (Vec2 st:{Vec2(-1,-1),Vec2(1,-1),Vec2(1,1),Vec2(-1,1)})
                v.push_back({.5f*(normal+st.x*a+st.y*b),normal,{st.x*.5f+.5f,.5f-st.y*.5f}});
            idx.insert(idx.end(),{start,start+1,start+2,start,start+2,start+3});
        }
    } else if (name=="@sphere") {
        constexpr uint32_t lon=36,lat=24;
        for (uint32_t iy=0;iy<=lat;++iy) for (uint32_t ix=0;ix<=lon;++ix) {
            const float u=float(ix)/lon, t=float(iy)/lat;
            const float a=u*glm::two_pi<float>(), b=t*glm::pi<float>();
            const Vec3 n(std::sin(b)*std::cos(a),std::cos(b),std::sin(b)*std::sin(a));
            v.push_back({n*.5f,n,{u,t}});
            if (ix<lon && iy<lat) {
                const auto k=iy*(lon+1)+ix;
                idx.insert(idx.end(),{k,k+1,k+lon+1,k+1,k+lon+2,k+lon+1});
            }
        }
    } else throw std::runtime_error("unknown procedural geometry: "+name);
    Model model;
    model.nodes.emplace_back();
    model.geometry.emplace_back().upload(v,idx);
    model.bindPose=model.evaluate({});
    return model;
}
} // namespace ifscape::render

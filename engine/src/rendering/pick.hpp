#pragma once
#ifdef IFSCAPE_DEV
#include "canvas.hpp"
#include "stage.hpp"
#include <algorithm>
#include <cmath>
#include <limits>
#include <stdexcept>

namespace ifscape::render {
namespace {
// Picking can happen between drawing and capturing the original framebuffer.
// Restore every binding and pipeline setting touched by the two passes, even
// if shader compilation, asset loading or framebuffer allocation fails.
struct PickState {
    static GLint get(GLenum name) {
        GLint value{};
        glGetIntegerv(name,&value);
        return value;
    }
    GLint draw=get(GL_DRAW_FRAMEBUFFER_BINDING),read=get(GL_READ_FRAMEBUFFER_BINDING);
    GLint program=get(GL_CURRENT_PROGRAM),vao=get(GL_VERTEX_ARRAY_BINDING);
    GLint buffer=get(GL_ARRAY_BUFFER_BINDING),uniform=get(GL_UNIFORM_BUFFER_BINDING),bones{};
    GLint active=get(GL_ACTIVE_TEXTURE),texture{},viewport[4]{};
    GLint pack=get(GL_PACK_ALIGNMENT),unpack=get(GL_UNPACK_ALIGNMENT);
    GLint front=get(GL_FRONT_FACE),cull=get(GL_CULL_FACE_MODE),depth=get(GL_DEPTH_FUNC);
    GLint src=get(GL_BLEND_SRC_RGB),dst=get(GL_BLEND_DST_RGB);
    GLint srcAlpha=get(GL_BLEND_SRC_ALPHA),dstAlpha=get(GL_BLEND_DST_ALPHA);
    GLboolean mask{};
    static constexpr GLenum tests[]={GL_CULL_FACE,GL_BLEND,GL_DEPTH_TEST,GL_DITHER,GL_SCISSOR_TEST};
    GLboolean enabled[5]{};

    PickState() {
        glGetIntegeri_v(GL_UNIFORM_BUFFER_BINDING,0,&bones);
        glGetIntegerv(GL_VIEWPORT,viewport);
        glGetBooleanv(GL_DEPTH_WRITEMASK,&mask);
        for (int i=0;i<5;++i) enabled[i]=glIsEnabled(tests[i]);
        glActiveTexture(GL_TEXTURE0);
        texture=get(GL_TEXTURE_BINDING_2D);
    }
    ~PickState() {
        glBindFramebuffer(GL_DRAW_FRAMEBUFFER,draw);
        glBindFramebuffer(GL_READ_FRAMEBUFFER,read);
        glViewport(viewport[0],viewport[1],viewport[2],viewport[3]);
        glUseProgram(program);
        glBindVertexArray(vao);
        glBindBuffer(GL_ARRAY_BUFFER,buffer);
        glBindBufferBase(GL_UNIFORM_BUFFER,0,bones);
        glBindBuffer(GL_UNIFORM_BUFFER,uniform);
        glActiveTexture(GL_TEXTURE0);
        glBindTexture(GL_TEXTURE_2D,texture);
        glActiveTexture(active);
        glPixelStorei(GL_PACK_ALIGNMENT,pack);
        glPixelStorei(GL_UNPACK_ALIGNMENT,unpack);
        glFrontFace(front);
        glCullFace(cull);
        glDepthFunc(depth);
        glDepthMask(mask);
        glBlendFuncSeparate(src,dst,srcAlpha,dstAlpha);
        for (int i=0;i<5;++i) {
            if (enabled[i]) glEnable(tests[i]);
            else glDisable(tests[i]);
        }
    }
};

// Only the fitted viewport is needed. Use a shifted viewport for large
// framebuffers so small objects still occupy their original framebuffer pixels.
struct PickTarget {
    Framebuffer target;
    Image color;
    std::optional<Image> depth,surface;
    int width,height;
    Bytes pixels;

    PickTarget(Viewport v,bool three) : width(std::min(v.width,2048)),height(std::min(v.height,2048)),
                                       pixels(size_t(width)*height*4) {
        glBindFramebuffer(GL_FRAMEBUFFER,target.id());
        const auto attach=[&](GLuint id,GLenum point,GLenum format,GLenum data,GLenum type) {
            glBindTexture(GL_TEXTURE_2D,id);
            glTexImage2D(GL_TEXTURE_2D,0,format,width,height,0,data,type,nullptr);
            glTexParameteri(GL_TEXTURE_2D,GL_TEXTURE_MIN_FILTER,GL_NEAREST);
            glTexParameteri(GL_TEXTURE_2D,GL_TEXTURE_MAG_FILTER,GL_NEAREST);
            glFramebufferTexture2D(GL_FRAMEBUFFER,point,GL_TEXTURE_2D,id,0);
        };
        attach(color.id(),GL_COLOR_ATTACHMENT0,GL_RGBA8,GL_RGBA,GL_UNSIGNED_BYTE);
        if (three) {
            attach(depth.emplace().id(),GL_DEPTH_ATTACHMENT,GL_DEPTH_COMPONENT24,GL_DEPTH_COMPONENT,GL_UNSIGNED_INT);
            attach(surface.emplace().id(),GL_COLOR_ATTACHMENT1,GL_RGBA8,GL_RGBA,GL_UNSIGNED_BYTE);
            constexpr GLenum outputs[]{GL_COLOR_ATTACHMENT0,GL_COLOR_ATTACHMENT1};
            glDrawBuffers(2,outputs);
        }
        glBindTexture(GL_TEXTURE_2D,0);
        glDisable(GL_DITHER);
        glDisable(GL_SCISSOR_TEST);
        glPixelStorei(GL_PACK_ALIGNMENT,1);
        checkGL("picking framebuffer allocation");
        if (glCheckFramebufferStatus(GL_FRAMEBUFFER)!=GL_FRAMEBUFFER_COMPLETE)
            throw std::runtime_error("incomplete picking framebuffer");
    }
    void clear() const {
        constexpr GLfloat empty[]{0,0,0,0},farDepth[]{1};
        glDepthMask(GL_TRUE);
        glClearBufferfv(GL_COLOR,0,empty);
        if (depth) {
            glClearBufferfv(GL_DEPTH,0,farDepth);
            glClearBufferfv(GL_COLOR,1,empty);
        }
    }
    uint32_t key(int x,int y,int stride) const {
        const auto* p=pixels.data()+(size_t(y)*stride+x)*4;
        return uint32_t(p[0])|(uint32_t(p[1])<<8)|(uint32_t(p[2])<<16);
    }
};

int samplePixel(float point,int size,int logical) {
    // Undo Viewport::map without losing a pixel to a float round-trip.
    const double p=double(point)*size/logical;
    const double nearest=std::round(p);
    const double tolerance=double(std::numeric_limits<float>::epsilon())*size;
    return std::clamp(int(std::abs(p-nearest)<=tolerance?nearest:p),0,size-1);
}

// ID, depth, and candidate counts all refer to visible fragments. Never
// infer a surface point from the object's origin, bounds or physics body.
Json locate(const Context& c,const std::string& id,Viewport v,int x,int y,const uint8_t* depth) {
    const auto& e=c.world.get(id);
    const auto m=c.world.matrix(id);
    const float u=(x+.5f)/v.width, t=(y+.5f)/v.height;
    const Vec2 pixel(u*c.width,(1-t)*c.height);
    Json result={{"sample",{pixel.x,pixel.y}}};
    if (depth[3] && e.mesh) {
        const double z=(depth[0]+256u*depth[1]+65536u*depth[2])/16777215.;
        const auto vp=c.world.camera3d.matrix(float(c.width)/c.height);
        const auto p=glm::inverse(glm::dmat4(vp))*glm::dvec4(2.*u-1,2.*t-1,2.*z-1,1);
        if (std::abs(p.w)<1e-9 || !std::isfinite(p.w)) return nullptr;
        const auto world=p/p.w;
        const auto local=glm::inverse(glm::dmat4(m))*world;
        result.update(Json{{"kind","mesh"},{"model",e.mesh->model},{"depth",z},
                          {"world",{world.x,world.y,world.z}},{"local",{local.x,local.y,local.z}}});
    } else if (e.sprite) {
        const auto world=c.screenToWorld(pixel);
        const glm::mat2 axes{Vec2(m[0]),Vec2(m[1])};
        if (std::abs(glm::determinant(axes))<1e-10f) return nullptr;
        const auto local=glm::inverse(axes)*(world-Vec2(m[3]));
        result.update(Json{{"kind","sprite"},{"texture",e.sprite->texture},{"layer",e.sprite->layer},
                          {"world",{world.x,world.y}},{"local",{local.x,local.y}}});
    } else return nullptr;
    return result;
}

Pick pickVisible(const Context& c,Viewport v,Vec2 point,Stage* stage,Canvas& canvas,std::optional<Rect> area) {
    PickPalette ids;
    std::vector<const std::string*> names{nullptr};
    for (const auto& [name,e]:c.world.entities()) {
        if (!e.visible || (!e.sprite && !e.mesh)) continue;
        const auto i=names.size();
        if (i>0xffffff) throw std::runtime_error("too many selectable entities");
        names.push_back(&name);
        const Vec3 color=Vec3(i&255,(i>>8)&255,(i>>16)&255)/255.f;
        if (e.mesh) ids.meshes.emplace(&*e.mesh,color);
        if (e.sprite) ids.sprites.emplace(&*e.sprite,color);
    }
    if (names.size()==1) return {};
    std::optional<Program> mesh,sprite;
    if (!ids.meshes.empty()) mesh.emplace(stage->pickShader());
    if (!ids.sprites.empty()) sprite.emplace(canvas.pickShader());
    PickTarget target(v,mesh.has_value());
    const int px=samplePixel(point.x,v.width,c.width);
    const int py=v.height-1-samplePixel(point.y,v.height,c.height);
    const int cols=(v.width-1)/target.width+1,rows=(v.height-1)/target.height+1;
    const int first=py/target.height*cols+px/target.width;
    int left=v.width,bottom=v.height,right=-1,top=-1;
    Pick result;
    uint32_t selected=0;
    std::vector<size_t> counts(names.size());
    const float sx=float(c.width)/v.width,sy=float(c.height)/v.height;
    for (int i=0;i<cols*rows;++i) {
        const int tile=(first+i)%(cols*rows);
        const int x=tile%cols*target.width,y=tile/cols*target.height;
        const int w=std::min(target.width,v.width-x),h=std::min(target.height,v.height-y);
        glViewport(-x,-y,v.width,v.height);
        target.clear();
        if (mesh) stage->pick(c,*mesh,ids);
        if (sprite) canvas.pick(c,*sprite,ids);
        glReadPixels(0,0,w,h,GL_RGBA,GL_UNSIGNED_BYTE,target.pixels.data());
        checkGL("read picking IDs");
        if (i==0) {
            selected=target.key(px-x,py-y,w);
            if (!selected && !area) return {};
            if (selected>=names.size()) throw std::runtime_error("invalid picking ID");
            if (selected) {
                uint8_t depth[4]{};
                if (mesh) {
                    glReadBuffer(GL_COLOR_ATTACHMENT1);
                    glReadPixels(px-x,py-y,1,1,GL_RGBA,GL_UNSIGNED_BYTE,depth);
                    glReadBuffer(GL_COLOR_ATTACHMENT0);
                    checkGL("read surface depth");
                }
                result.id=*names[selected];
                result.surface=locate(c,result.id,v,px,py,depth);
                if (const auto& object = c.world.get(result.id); depth[3] && object.mesh && !result.surface.is_null()) {
                    const auto slot = target.pixels[(size_t(py - y) * w + px - x) * 4 + 3];
                    const auto& keys = ids.meshes.at(&*object.mesh).surfaces;
                    if (slot && slot <= keys.size()) {
                        const auto& hit = keys[slot - 1];
                        result.surface["usedModel"] = hit.file;
                        result.surface["material"] = hit.material;
                        if (!hit.node.empty()) {
                            result.surface["node"] = hit.node;
                            result.surface["nodeIndex"] = hit.nodeIndex;
                        }
                    } else if (keys.size() >= 254)
                        result.surface["truncated"] = true;
                }
            }
        }
        if (area) {
            // Choose by pixel centre. The right and bottom edges are exclusive.
            const int l=std::clamp(int(std::ceil(area->x/sx-.5f))-x,0,w);
            const int r=std::clamp(int(std::ceil((area->x+area->w)/sx-.5f))-x,0,w);
            for (int row=0;row<h;++row) {
                const float pyTop=(v.height-y-row-.5f)*sy;
                if (pyTop<area->y || pyTop>=area->y+area->h) continue;
                for (int col=l;col<r;++col) {
                    const auto key=target.key(col,row,w);
                    if (key && key<counts.size()) ++counts[key];
                }
            }
        }
        if (!selected) continue;
        for (int row=0;row<h;++row) {
            int lo=0,hi=w-1;
            while (lo<w && target.key(lo,row,w)!=selected) ++lo;
            if (lo==w) continue;
            while (hi>lo && target.key(hi,row,w)!=selected) --hi;
            left=std::min(left,x+lo);
            right=std::max(right,x+hi);
            bottom=std::min(bottom,y+row);
            top=std::max(top,y+row);
        }
    }
    if (selected) result.bounds={left*sx,(v.height-1-top)*sy,(right-left+1)*sx,(top-bottom+1)*sy};
    if (area) {
        std::vector<size_t> order;
        for (size_t k=1;k<counts.size();++k) if (counts[k]) order.push_back(k);
        std::stable_sort(order.begin(),order.end(),[&](auto a,auto b){return counts[a]>counts[b];});
        for (const auto k:order) result.coverage.push_back({{"id",*names[k]},{"pixels",counts[k]}});
    }
    return result;
}
} // namespace
} // namespace ifscape::render
#endif

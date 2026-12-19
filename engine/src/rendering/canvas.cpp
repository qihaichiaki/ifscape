#include "canvas.hpp"
#include <algorithm>
#include <array>
#include <cmath>
#include <cstddef>
#include <glm/gtc/matrix_transform.hpp>

namespace ifscape::render {
namespace {
// Keep image effects in the flat style attribute. No new vertex data,
// texture switches, or blend-state changes for flashing characters.
float imageStyle(float flash) { return flash>0 ? -3.f-std::min(1.f,flash) : 0.f; }
uint32_t codepoint(std::string_view s,size_t& i) {
    const auto lead=uint8_t(s[i++]);
    if (lead<0x80) return lead;
    const int count=lead>=0xf0?3:lead>=0xe0?2:lead>=0xc0?1:0;
    if (!count || i+count>s.size()) return 0xfffd;
    uint32_t value=lead & (0x3f>>count);
    for (int k=0;k<count;++k) {
        const auto next=uint8_t(s[i]);
        if ((next&0xc0)!=0x80) return 0xfffd;
        value=(value<<6)|(next&0x3f);
        ++i;
    }
    return value;
}
} // namespace

Canvas::Canvas(Assets& store,Textures& textures) :
    program_(store,"quad.vert","quad.frag"),store_(store),textures_(textures) {
    const auto loadFont=[&](const std::string& base) {
        const auto& sheet=textures.get(base+".png");
        const Json data=store.json(base+".json");
        fontSize_=data.at("size"); baseline_=data.at("baseline");
        for (const auto& [key,entry] : data.at("glyphs").items()) {
            const auto v=entry.get<std::array<float,7>>();
            font_.try_emplace(uint32_t(std::stoul(key)),Glyph{
                {v[0]/sheet.width,v[1]/sheet.height,v[2]/sheet.width,v[3]/sheet.height},
                {v[4],v[5]},{v[2],v[3]},v[6],&sheet});
        }
    };
    loadFont("engine/font");
#ifdef IFSCAPE_DEV
    loadFont("engine/playtest/font");
#endif
    glBindVertexArray(vao_.id());
    glBindBuffer(GL_ARRAY_BUFFER,vbo_.id());
    const auto bind=[](GLuint loc,GLint n,size_t offset){
        glEnableVertexAttribArray(loc);
        glVertexAttribPointer(loc,n,GL_FLOAT,GL_FALSE,sizeof(Vertex),reinterpret_cast<void*>(offset));
    };
    bind(0,3,offsetof(Vertex,p)); bind(1,2,offsetof(Vertex,uv)); bind(2,4,offsetof(Vertex,tint));
    bind(3,2,offsetof(Vertex,local)); bind(4,2,offsetof(Vertex,extent)); bind(5,1,offsetof(Vertex,mode));
    glBindVertexArray(0);
    vertices_.reserve(4096); runs_.reserve(128);
}
void Canvas::quad(const Texture& texture,Vec2 corner,Vec2 down,Vec2 across,Rect uv,Color tint,float mode,float depth,
                  const UI::Command* gradient) {
    if (tint.a<=0 && (!gradient || gradient->endTint.a<=0)) return;
    const Vec2 lo=corner+glm::min(down,Vec2(0))+glm::min(across,Vec2(0));
    const Vec2 hi=corner+glm::max(down,Vec2(0))+glm::max(across,Vec2(0));
    if (hi.x<0 || hi.y<0 || lo.x>resolution_.x || lo.y>resolution_.y) return;
    if (runs_.empty() || runs_.back().texture!=texture.id())
        runs_.push_back({texture.id(),int(vertices_.size()),0});
    const Vec2 size(glm::length(across),glm::length(down));
    auto push=[&](float u,float v){
        const Color color=gradient?glm::mix(tint,gradient->endTint,gradient->horizontal?u:v):tint;
        vertices_.push_back({Vec3(corner+across*u+down*v,depth),{uv.x+uv.w*u,uv.y+uv.h*v},color,{u,v},size,mode});
    };
    // Clip unrotated quads before triangulation. Letting the device clip a
    // large offscreen quad can leave a faint seam when its diagonal overlaps
    // the next translucent quad in a multisampled framebuffer. Crop both UV
    // and local coordinates, keeping the full extent for glows and corners.
    float u0=0,v0=0,u1=1,v1=1;
    if (across.y==0 && down.x==0 && across.x>0 && down.y>0) {
        if (lo.x<0) u0=-corner.x/across.x;
        if (lo.y<0) v0=-corner.y/down.y;
        if (hi.x>resolution_.x) u1=(resolution_.x-corner.x)/across.x;
        if (hi.y>resolution_.y) v1=(resolution_.y-corner.y)/down.y;
    }
    push(u0,v0); push(u1,v0); push(u1,v1); push(u0,v0); push(u1,v1); push(u0,v1);
    runs_.back().count+=6;
}
void Canvas::image(const Texture& texture,Rect r,Color tint,float angle,Rect uv,float mode,float z) {
    const float a=glm::radians(angle);
    const Vec2 x(std::cos(a),std::sin(a));
    const Vec2 across=r.w*x, down=r.h*Vec2(-x.y,x.x);
    const Vec2 corner=Vec2(r.x,r.y)+(Vec2(r.w,r.h)-across-down)*.5f;
    quad(texture,corner,down,across,uv,tint,mode,z);
}
void Canvas::text(const UI::Command& command) {
    const float scale=command.value/fontSize_;
    float y=command.bounds.y+baseline_*scale;
    std::string_view remaining(command.content);
    while (!remaining.empty()) {
        const auto newline=remaining.find('\n');
        const auto line=remaining.substr(0,newline);
        auto glyph=[&](uint32_t ch)->const Glyph& {
            const auto it=font_.find(ch);
            return it!=font_.end()?it->second:font_.at('?');
        };
        float width=0;
        for (size_t i=0;i<line.size();) {
            if (i) width+=command.tracking;
            width+=glyph(codepoint(line,i)).advance*scale;
        }
        float x=command.bounds.x;
        if (command.align==Align::Center) x-=width*.5f;
        if (command.align==Align::Right) x-=width;
        for (size_t i=0;i<line.size();) {
            const auto& g=glyph(codepoint(line,i));
            if (g.size.x>0 && g.size.y>0)
                quad(*g.texture,Vec2(x,y)+g.offset*scale,{0,g.size.y*scale},{g.size.x*scale,0},g.uv,command.tint,-1,.5f);
            x+=g.advance*scale+command.tracking;
        }
        if (newline==std::string_view::npos) break;
        remaining.remove_prefix(newline+1);
        y+=command.value*1.25f;
    }
}
#ifdef IFSCAPE_DEV
void Canvas::sprites(const Context& c,const PickPalette* ids) {
#else
void Canvas::sprites(const Context& c) {
#endif
    std::vector<const Entity*> layers;
    for (const auto& [id,e] : c.world.entities()) if (e.visible && e.sprite) layers.push_back(&e);
    std::stable_sort(layers.begin(),layers.end(),[](const Entity* a,const Entity* b){
        return a->sprite->layer < b->sprite->layer;
    });
    for (const Entity* e : layers) {
        const auto& s=*e->sprite;
        const auto m=c.world.matrix(e->id);
        const Vec2 across=Vec2(m[0])*s.size.x*c.world.camera2d.zoom;
        const Vec2 down=Vec2(m[1])*s.size.y*c.world.camera2d.zoom;
        const Vec2 corner=c.worldToScreen(Vec2(m[3]))-across*s.anchor.x-down*s.anchor.y;
        const auto& texture=textures_.get(s.texture);
        const int tile=s.first+s.frame;
        const float col=1.f/s.columns,row=1.f/s.rows;
        const float dx=s.columns>1 && !texture.nearest?.5f/texture.width:0;
        const float dy=s.rows>1 && !texture.nearest?.5f/texture.height:0;
        Rect uv{float(tile%s.columns)*col+dx,float(tile/s.columns)*row+dy,col-2*dx,row-2*dy};
        if (s.flipX) { uv.x+=uv.w; uv.w=-uv.w; }
        if (s.flipY) { uv.y+=uv.h; uv.h=-uv.h; }
#ifdef IFSCAPE_DEV
        if (ids) {
            quad(texture,corner,down,across,uv,Color(ids->sprites.at(&s),s.color.a),0,.5f);
            continue;
        }
#endif
        quad(texture,corner,down,across,uv,s.color,imageStyle(s.flash),.5f);
    }
}
void Canvas::particles(const Context& c,bool three) {
    const auto& camera=c.world.camera3d;
    const Mat4 vp=camera.matrix(float(c.width)/c.height);
    const float projection=camera.ortho ? c.height/camera.height : c.height*.5f/std::tan(glm::radians(camera.fov)*.5f);
    struct Billboard { const Particle* particle; Vec3 pixel; float scale; };
    std::vector<Billboard> list;
    for (const auto& p : c.particles) {
        if (p.in3D!=three || (three && p.glow>0) || !p.model.empty()) continue;
        if (three) {
            const Vec4 clip=vp*Vec4(p.position,1);
            if (clip.w<=0 || std::abs(clip.z)>clip.w) continue;
            const Vec3 ndc=Vec3(clip)/clip.w;
            list.push_back({&p,{(ndc.x+1)*.5f*c.width,(1-ndc.y)*.5f*c.height,(ndc.z+1)*.5f},projection/clip.w});
        } else list.push_back({&p,Vec3(c.worldToScreen(Vec2(p.position)),.5f),c.world.camera2d.zoom});
    }
    if (three) std::stable_sort(list.begin(),list.end(),[](const Billboard& a,const Billboard& b){
        return a.pixel.z>b.pixel.z;
    });
    for (const auto& item : list) {
        const auto& p=*item.particle;
        const float t=std::clamp(p.age/p.life,0.f,1.f);
        const float size=glm::mix(p.size,p.endSize,t)*item.scale;
        const Rect r{item.pixel.x-size*.5f,item.pixel.y-size*.5f,size,size};
        image(textures_.get(p.texture),r,glm::mix(p.color,p.endColor,t),p.rotation,{0,0,1,1},
              p.texture.empty()?-2.f:0.f,item.pixel.z);
    }
}
int Canvas::flush() {
    if (vertices_.empty()) return 0;
    glBindVertexArray(vao_.id());
    glBindBuffer(GL_ARRAY_BUFFER,vbo_.id());
    glBufferData(GL_ARRAY_BUFFER,GLsizeiptr(vertices_.size()*sizeof(Vertex)),vertices_.data(),GL_STREAM_DRAW);
    glActiveTexture(GL_TEXTURE0);
    for (const auto& r : runs_) {
        glBindTexture(GL_TEXTURE_2D,r.texture);
        glDrawArrays(GL_TRIANGLES,r.first,r.count);
    }
    const int calls=int(runs_.size());
    runs_.clear(); vertices_.clear();
    return calls;
}
#ifdef IFSCAPE_DEV
void Canvas::pick(const Context& c,Program& program,const PickPalette& ids) {
    // A failed texture lookup must not leave ID geometry in the UI batch.
    struct Reset {
        Canvas& canvas;
        ~Reset() { canvas.vertices_.clear(); canvas.runs_.clear(); }
    } reset{*this};
    vertices_.clear(); runs_.clear();
    resolution_={c.width,c.height};
    program.use(); program.set("resolution",resolution_); program.set("image",0);
    glDisable(GL_CULL_FACE); glDisable(GL_BLEND); glDisable(GL_DEPTH_TEST);
    sprites(c,&ids);
    flush();
}
#endif
void Canvas::prepareLighting() {
    if (!lighting_) lighting_.emplace(store_,"quad.vert","light2d.frag");
}
int Canvas::illuminate(const UI& ui,const UI::Command& cmd) {
    // A single multiplicative pass. No off-screen surface, readback or
    // per-light draw. Keep following commands in their original order.
    if (cmd.tint.a<=0) return 0;
    prepareLighting();
    int calls=flush();
    auto& shader=*lighting_;
    shader.use();
    shader.set("resolution",resolution_);
    shader.set("count",int(cmd.lightCount));
    if (cmd.lightCount) {
        std::array<float,4*UI::maxLights> ellipse{};
        std::array<float,3*UI::maxLights> energy{};
        for (size_t i=0;i<cmd.lightCount;++i) {
            const auto& l=ui.light(cmd.firstLight+i);
            for (int k=0;k<2;++k) {
                ellipse[i*4+k]=l.center[k];
                ellipse[i*4+2+k]=1.f/l.radius[k];
            }
            for (int k=0;k<3;++k) energy[i*3+k]=l.color[k]*l.color.a*l.strength;
        }
        glUniform4fv(shader.location("ellipse[0]"),GLsizei(cmd.lightCount),ellipse.data());
        glUniform3fv(shader.location("energy[0]"),GLsizei(cmd.lightCount),energy.data());
    }
    glBlendFuncSeparate(GL_DST_COLOR,GL_ZERO,GL_ZERO,GL_ONE);
    image(textures_.white(),{0,0,resolution_.x,resolution_.y},cmd.tint);
    calls+=flush();
    glBlendFuncSeparate(GL_SRC_ALPHA,GL_ONE_MINUS_SRC_ALPHA,GL_ONE,GL_ONE_MINUS_SRC_ALPHA);
    program_.use();
    return calls;
}
int Canvas::draw(const Context& c) {
    vertices_.clear(); runs_.clear();
    resolution_={c.width,c.height};
    program_.use(); program_.set("resolution",resolution_); program_.set("image",0);
    glDisable(GL_CULL_FACE); glEnable(GL_BLEND);
    glBlendFuncSeparate(GL_SRC_ALPHA,GL_ONE_MINUS_SRC_ALPHA,GL_ONE,GL_ONE_MINUS_SRC_ALPHA);
    glDepthMask(GL_FALSE); glEnable(GL_DEPTH_TEST);
    particles(c,true);
    int calls=flush();
    glDisable(GL_DEPTH_TEST);
    sprites(c);
    particles(c,false);
    for (const auto& cmd : c.ui.commands()) {
        switch (cmd.kind) {
        case UI::Command::Image: {
            const auto& texture=textures_.get(cmd.content);
            auto uv=cmd.uv;
            if (!texture.nearest && (cmd.columns>1 || cmd.rows>1)) {
                const float dx=cmd.columns>1?std::copysign(.5f/texture.width,uv.w):0;
                const float dy=cmd.rows>1?std::copysign(.5f/texture.height,uv.h):0;
                uv={uv.x+dx,uv.y+dy,uv.w-2*dx,uv.h-2*dy};
            }
            image(texture,cmd.bounds,cmd.tint,cmd.value,uv,imageStyle(cmd.flash));
            break;
        }
        case UI::Command::Text: text(cmd); break;
        case UI::Command::Lighting: calls+=illuminate(c.ui,cmd); break;
        case UI::Command::Box: image(textures_.white(),cmd.bounds,cmd.tint,0,{0,0,1,1},cmd.value); break;
        case UI::Command::Stroke: image(textures_.white(),cmd.bounds,cmd.tint,cmd.rotation,cmd.uv,cmd.value); break;
        case UI::Command::Gradient:
            quad(textures_.white(),{cmd.bounds.x,cmd.bounds.y},{0,cmd.bounds.h},{cmd.bounds.w,0},
                 {0,0,1,1},cmd.tint,cmd.value,.5f,&cmd);
            break;
        }
    }
    calls+=flush();
    glDepthMask(GL_TRUE); glDisable(GL_BLEND); glBindVertexArray(0);
    return calls;
}
} // namespace ifscape::render

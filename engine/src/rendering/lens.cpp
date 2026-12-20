#include "pipeline.hpp"
#include <algorithm>
#include <cmath>

namespace ifscape::render {

Lens::Lens(Assets& assets)
    : split_(assets,"sky.vert","lens_split.frag"),tiles_(assets,"sky.vert","lens_tiles.frag"),
      discs_(assets,"sky.vert","lens_discs.frag"),resolve_(assets,"sky.vert","lens_resolve.frag") {}

void Lens::prepare(int w,int h,bool hdr) {
    w=std::max(1,w); h=std::max(1,h);
    if (buffers_ && buffers_->light.width()==w && buffers_->light.height()==h) return;
    // Both draw attachments have to change dimensions together. Detach
    // before recreating them so resize never leaves an incomplete FBO.
    auto& b=buffers_.emplace();
    b.light.resize(w,h,hdr,false);
    radius_=std::clamp(.026f*h,2.f,28.f);
    tile_=int(std::ceil(radius_*.5f))+1;
    const int x=(w+1)/2,y=(h+1)/2;
    for (auto* plane:{&b.nearIn,&b.farIn,&b.nearOut,&b.farOut}) plane->resize(x,y,hdr,false);
    b.tiles.resize((x+tile_-1)/tile_,(y+tile_-1)/tile_,false,false);
    b.nearIn.pairWith(b.farIn);
    b.nearOut.pairWith(b.farOut);
    glBindFramebuffer(GL_FRAMEBUFFER,0);
    checkGL("lens allocation");
}

Vec2 Lens::begin(Program& grade,const Camera3D& camera) const {
    // An entrance pupil of diameter D subtends a view-space disc of
    // diameter D * abs(z/focus - 1) at depth z. Store its signed radius
    // divided by the cap. Positive means beyond the plane of focus.
    const auto& light=buffers_->light;
    const float halfHeight=std::tan(.5f*glm::radians(camera.fov));
    const float reach=.00025f*camera.aperture*float(light.height())/(halfHeight*radius_);
    light.bind();
    const Vec2 params(reach,1/std::max(camera.nearPlane,camera.focusDistance()));
    grade.set("lens",params);
    return params;
}

int Lens::resolve(const Target& output, Vec4 grading, Grading& color, const Environment& env) {
    auto& b=*buffers_;
    auto draw=[]{glDrawArrays(GL_TRIANGLES,0,3);};
    b.nearIn.bind();
    split_.use();
    b.light.color(0);
    split_.set("source",0);
    split_.set("radius",radius_);
    draw();

    b.tiles.bind();
    tiles_.use();
    b.nearIn.color(0);
    tiles_.set("source",0);
    tiles_.set("span",tile_);
    draw();

    b.nearOut.bind();
    discs_.use();
    b.nearIn.color(0); b.farIn.color(1); b.tiles.color(2);
    discs_.set("foreground",0); discs_.set("background",1); discs_.set("tiles",2);
    discs_.set("radius",radius_*.5f);
    discs_.set("span",tile_);
    draw();

    output.bind();
    resolve_.use();
    b.light.color(0); b.nearOut.color(1); b.farOut.color(2);
    resolve_.set("source",0); resolve_.set("foreground",1); resolve_.set("background",2);
    resolve_.set("radius",radius_);
    resolve_.set("grading",grading);
    color.apply(resolve_, env);
    draw();
    return 4;
}

size_t Lens::bytes() const {
    if (!buffers_) return 0;
    const auto& b=*buffers_;
    return b.light.bytes()+b.tiles.bytes()+b.nearIn.bytes()+b.farIn.bytes()+b.nearOut.bytes()+b.farOut.bytes();
}

} // namespace ifscape::render

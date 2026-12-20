#include "pipeline.hpp"
#include "lighting.hpp"
#include <algorithm>
#include <cmath>
#include <stdexcept>
#ifdef __EMSCRIPTEN__
#include <emscripten/html5.h>
#endif

namespace ifscape::render {
namespace {
void sample(GLuint id,int unit) {
    glActiveTexture(GL_TEXTURE0+unit);
    glBindTexture(GL_TEXTURE_2D,id);
}
void storage(GLuint id,int w,int h,GLint format,GLenum external,GLenum type,GLint filter) {
    sample(id,0);
    glTexParameteri(GL_TEXTURE_2D,GL_TEXTURE_MIN_FILTER,filter);
    glTexParameteri(GL_TEXTURE_2D,GL_TEXTURE_MAG_FILTER,filter);
    glTexParameteri(GL_TEXTURE_2D,GL_TEXTURE_WRAP_S,GL_CLAMP_TO_EDGE);
    glTexParameteri(GL_TEXTURE_2D,GL_TEXTURE_WRAP_T,GL_CLAMP_TO_EDGE);
    glTexImage2D(GL_TEXTURE_2D,0,format,w,h,0,external,type,nullptr);
}
} // namespace

void Target::resize(int w, int h, bool hdr, bool depth, bool red) {
    w=std::max(1,w); h=std::max(1,h);
    if (width_ == w && height_ == h && hdr == floatColor_ && depth == depth_.has_value() && red == red_)
        return;
    if (red && hdr)
        throw std::invalid_argument("single channel target must use R8");
    storage(color_.id(), w, h,
            red   ? GL_R8
            : hdr ? GL_RGBA16F
                  : GL_RGBA8,
            red ? GL_RED : GL_RGBA, hdr ? GL_HALF_FLOAT : GL_UNSIGNED_BYTE, GL_LINEAR);
    glBindFramebuffer(GL_FRAMEBUFFER,fbo_.id());
    glFramebufferTexture2D(GL_FRAMEBUFFER,GL_COLOR_ATTACHMENT0,GL_TEXTURE_2D,color_.id(),0);
    if (depth) {
        if (!depth_) depth_.emplace();
        storage(depth_->id(),w,h,GL_DEPTH_COMPONENT24,GL_DEPTH_COMPONENT,GL_UNSIGNED_INT,GL_NEAREST);
    } else depth_.reset();
    glFramebufferTexture2D(GL_FRAMEBUFFER,GL_DEPTH_ATTACHMENT,GL_TEXTURE_2D,depth?depth_->id():0,0);
    const auto status=glCheckFramebufferStatus(GL_FRAMEBUFFER);
    glBindFramebuffer(GL_FRAMEBUFFER,0);
    if (status!=GL_FRAMEBUFFER_COMPLETE)
        throw std::runtime_error("incomplete scene framebuffer "+std::to_string(status)+" at "+
                                 std::to_string(w)+"x"+std::to_string(h));
    width_=w; height_=h; floatColor_=hdr; mipped_=false;
    red_ = red;
}
void Target::bind() const {
    glBindFramebuffer(GL_FRAMEBUFFER,fbo_.id());
    glViewport(0,0,width_,height_);
}
void Target::pairWith(const Target& other) const {
    bind();
    glFramebufferTexture2D(GL_FRAMEBUFFER,GL_COLOR_ATTACHMENT1,GL_TEXTURE_2D,other.color_.id(),0);
    constexpr GLenum pair[]={GL_COLOR_ATTACHMENT0,GL_COLOR_ATTACHMENT1};
    glDrawBuffers(2,pair);
    if (glCheckFramebufferStatus(GL_FRAMEBUFFER)!=GL_FRAMEBUFFER_COMPLETE)
        throw std::runtime_error("incomplete paired colour buffers");
}
void Target::unpair() const {
    bind();
    constexpr GLenum primary = GL_COLOR_ATTACHMENT0;
    glDrawBuffers(1, &primary);
    glFramebufferTexture2D(GL_FRAMEBUFFER, GL_COLOR_ATTACHMENT1, GL_TEXTURE_2D, 0, 0);
}
void Target::copyTo(const Target& dst, bool depth) const {
    glBindFramebuffer(GL_READ_FRAMEBUFFER,fbo_.id());
    glBindFramebuffer(GL_DRAW_FRAMEBUFFER,dst.fbo_.id());
    glBlitFramebuffer(0, 0, width_, height_, 0, 0, dst.width_, dst.height_,
                      GL_COLOR_BUFFER_BIT | (depth ? GL_DEPTH_BUFFER_BIT : 0), GL_NEAREST);
}
void Target::resolve(GLuint source) const {
    glBindFramebuffer(GL_READ_FRAMEBUFFER,source);
    glBindFramebuffer(GL_DRAW_FRAMEBUFFER,fbo_.id());
    glBlitFramebuffer(0,0,width_,height_,0,0,width_,height_,GL_COLOR_BUFFER_BIT|GL_DEPTH_BUFFER_BIT,GL_NEAREST);
}
void Target::color(int unit) const { sample(color_.id(),unit); }
void Target::prefilter() {
    glBindFramebuffer(GL_FRAMEBUFFER,0);
    color(8);
    glGenerateMipmap(GL_TEXTURE_2D);
    glTexParameteri(GL_TEXTURE_2D,GL_TEXTURE_MIN_FILTER,GL_LINEAR_MIPMAP_LINEAR);
    mipped_=true;
    checkGL("mirror prefilter");
}
void Target::depth(int unit) const { sample(depth_.value().id(),unit); }
size_t Target::bytes() const {
    const size_t pixels = size_t(width_) * height_, color = pixels * (red_ ? 1 : floatColor_ ? 8 : 4);
    return color+(mipped_?color/3:0)+(depth_?4*pixels:0);
}

void Multisample::resize(int w, int h, bool hdr, int samples, bool temporal) {
    if (width_ == w && height_ == h && hdr == floatColor_ && samples == requested_ && temporal_ == temporal)
        return;
    temporal_ = temporal;
    width_=w; height_=h; floatColor_=hdr; requested_=samples;
    samples_=1;
    // A non-bound FBO can retain deleted renderbuffers until its own name
    // is released. Drop the attachments even when toggling back to 1x.
    if (color_ || depth_) fbo_=Framebuffer{};
    color_.reset();
    depth_.reset();
    velocities_.reset();
    if (samples<=1) return;
    const GLenum format=hdr?GL_RGBA16F:GL_RGBA8;
    GLint limit=0;
    glGetIntegerv(GL_MAX_SAMPLES,&limit);
#ifndef __EMSCRIPTEN__
    if (temporal_) {
        GLint supported{};
        glGetIntegerv(GL_MAX_COLOR_TEXTURE_SAMPLES, &supported);
        limit = std::min(limit, supported);
    }
#endif
#ifdef __EMSCRIPTEN__
    // RGBA16F rendering does not imply RGBA16F *multisample* support.
    // Query the actual intersection, avoiding WebGL errors on mobile.
    std::array<GLint,16> rgb{},z{};
    glGetInternalformativ(GL_RENDERBUFFER,format,GL_SAMPLES,GLsizei(rgb.size()),rgb.data());
    glGetInternalformativ(GL_RENDERBUFFER,GL_DEPTH_COMPONENT24,GL_SAMPLES,GLsizei(z.size()),z.data());
    for (int n=std::min(samples,limit);n>1;--n) {
        if (std::find(rgb.begin(),rgb.end(),n)!=rgb.end() && std::find(z.begin(),z.end(),n)!=z.end()) break;
        limit=n-1;
    }
#endif
    if (limit<=1) return;
    checkGL("before multisample allocation");
    glBindFramebuffer(GL_FRAMEBUFFER,fbo_.id());
    for (int n=std::min(samples,limit);n>1;n/=2) {
        const auto attach=[&](Renderbuffer& buffer,GLenum internal,GLenum point) {
            glBindRenderbuffer(GL_RENDERBUFFER,buffer.id());
            glRenderbufferStorageMultisample(GL_RENDERBUFFER,n,internal,w,h);
            if (glGetError()!=GL_NO_ERROR) return false;
            glFramebufferRenderbuffer(GL_FRAMEBUFFER,point,GL_RENDERBUFFER,buffer.id());
            return true;
        };
        if (attach(color_.emplace(),format,GL_COLOR_ATTACHMENT0) &&
            attach(depth_.emplace(),GL_DEPTH_COMPONENT24,GL_DEPTH_ATTACHMENT) &&
            glCheckFramebufferStatus(GL_FRAMEBUFFER)==GL_FRAMEBUFFER_COMPLETE) {
            GLint actual = 1;
            glGetRenderbufferParameteriv(GL_RENDERBUFFER, GL_RENDERBUFFER_SAMPLES, &actual);
            bool complete = true;
#ifndef __EMSCRIPTEN__
            if (temporal_) {
                // Mixed silhouette velocities cannot be averaged. Preserve
                // individual coverage samples until the temporal resolve.
                glBindTexture(GL_TEXTURE_2D_MULTISAMPLE, velocities_.emplace().id());
                glTexImage2DMultisample(GL_TEXTURE_2D_MULTISAMPLE, actual, GL_RGBA16F, w, h, GL_TRUE);
                complete = glGetError() == GL_NO_ERROR;
                if (complete) {
                    glFramebufferTexture2D(GL_FRAMEBUFFER, GL_COLOR_ATTACHMENT1, GL_TEXTURE_2D_MULTISAMPLE,
                                           velocities_->id(), 0);
                    complete = glCheckFramebufferStatus(GL_FRAMEBUFFER) == GL_FRAMEBUFFER_COMPLETE;
                }
                glBindTexture(GL_TEXTURE_2D_MULTISAMPLE, 0);
            }
#endif
            if (complete) {
                samples_ = actual;
                break;
            }
        }
        color_.reset();
        depth_.reset();
        velocities_.reset();
    }
    glBindRenderbuffer(GL_RENDERBUFFER,0);
    glBindFramebuffer(GL_FRAMEBUFFER,0);
    checkGL("multisample allocation");
}
void Multisample::bind() const {
    glBindFramebuffer(GL_FRAMEBUFFER,fbo_.id());
    glViewport(0,0,width_,height_);
}
void Multisample::drawMotion(bool enabled) const {
    constexpr GLenum pair[] = {GL_COLOR_ATTACHMENT0, GL_COLOR_ATTACHMENT1};
    glDrawBuffers(enabled ? 2 : 1, pair);
}
void Multisample::sampleMotion(int unit) const {
#ifndef __EMSCRIPTEN__
    glActiveTexture(GL_TEXTURE0 + unit);
    glBindTexture(GL_TEXTURE_2D_MULTISAMPLE, velocities_->id());
#else
    (void)unit;
#endif
}
void Multisample::resolve(const Target& target) const {
    if (samples_>1) target.resolve(fbo_.id());
}
size_t Multisample::bytes() const {
    return samples_ > 1 ? size_t(width_) * height_ * samples_ * ((floatColor_ ? 12 : 8) + (velocities_ ? 8 : 0)) : 0;
}

Pipeline::Pipeline(Assets& assets, FrameTimer& timer)
    : color(assets), assets_(assets), timer_(timer), down_(assets, "sky.vert", "downsample.frag"),
      up_(assets, "sky.vert", "upsample.frag"), grade_(assets, "sky.vert", "grade.frag"),
      present_(assets, "sky.vert", "present.frag") {
#ifdef __EMSCRIPTEN__
    // WebGL 2 allows filtering RGBA16F, but rendering into it is optional.
    hdr_=emscripten_webgl_enable_extension(emscripten_webgl_get_current_context(),"EXT_color_buffer_float");
#endif
}
void Pipeline::resize(Viewport v, const World& w, bool temporal, bool horizon) {
    temporal_ = temporal;
    horizon_ = horizon;
    scene.resize(v.width,v.height,hdr_,true);
    coverage.resize(scene.width(), scene.height(), hdr_, w.environment.samples, temporal);
    graded_.resize(v.width,v.height,false,false);
    if (w.camera3d.aperture>0 && !w.camera3d.ortho) {
        if (!lens_) lens_.emplace(assets_);
        lens_->prepare(v.width,v.height,hdr_);
    } else if (lens_) lens_->release();
    if (w.environment.bloom>0) {
        if (!bloom_) bloom_.emplace();
        int width=v.width,height=v.height;
        for (auto& level:*bloom_) {
            width=(width+1)/2; height=(height+1)/2;
            level.resize(width,height,hdr_,false);
        }
    } else bloom_.reset();
    if (w.ocean) {
        if (!water) water.emplace();
        water->resize(v.width,v.height,hdr_,true);
        if (w.ocean->reflection>0) {
            if (!reflection) reflection.emplace();
            reflection->resize((v.width+1)/2,(v.height+1)/2,hdr_,true);
        } else reflection.reset();
    } else { water.reset(); reflection.reset(); }
    const auto& env=w.environment;
    const float scale=glm::clamp(env.mirrorScale,0.f,1.f);
    if (scale>0 && glm::dot(env.mirrorNormal,w.camera3d.eye-env.mirrorPoint)>0) {
        if (!mirror) mirror.emplace();
        mirror->resize(int(std::ceil(v.width*scale)),int(std::ceil(v.height*scale)),hdr_,true);
    } else mirror.reset();
}
void Pipeline::beginWater() const {
    if (!temporal_ && coverage.samples() > 1) {
        coverage.resolve(scene);
        coverage.bind();
    } else {
        scene.copyTo(*water);
        water->bind();
    }
}
size_t Pipeline::bytes() const {
    size_t result=scene.bytes()+graded_.bytes()+coverage.bytes();
    if (bloom_) for (const auto& t:*bloom_) result+=t.bytes();
    if (water) result+=water->bytes();
    if (reflection) result+=reflection->bytes();
    if (mirror) result+=mirror->bytes();
    if (volume_) result+=volume_->bytes();
    if (lens_) result+=lens_->bytes();
    return result;
}
int Pipeline::finish(const Context& c,Viewport v,const Target& surface,const LightGrid& lights,
                     const std::function<void(Vec2)>& focus) {
    if (!temporal_)
        coverage.resolve(surface);
    timer_.mark("resolve");
    const auto& env=c.world.environment;
    const auto& camera=c.world.camera3d;
    const float exposure=std::exp2(env.exposure);
    glBindVertexArray(screen_.id());
    glDisable(GL_CULL_FACE); glDisable(GL_DEPTH_TEST); glDepthMask(GL_FALSE); glDisable(GL_BLEND);
    int calls=0;
    const auto draw=[&]{ glDrawArrays(GL_TRIANGLES,0,3); ++calls; };
    const float aspect=float(c.width)/c.height;
    if (lights.volumes()) {
        if (!volume_) volume_.emplace();
        if (!scatter_) scatter_.emplace(assets_,"sky.vert","scatter.frag");
        volume_->resize((v.width+1)/2,(v.height+1)/2,hdr_,false);
        volume_->bind();
        surface.depth(0);
        auto& program=*scatter_;
        program.use();
        program.set("depthMap",0);
        program.set("planes",Vec2(camera.nearPlane,camera.farPlane));
        program.set("ortho",int(camera.ortho));
        auto relative=camera;
        relative.target-=relative.eye;
        relative.eye=Vec3(0);
        program.set("inverseVP",Mat4(glm::inverse(glm::dmat4(relative.matrix(aspect)))));
        program.set("eye",camera.eye);
        program.set("extinction",Vec2(1,-env.fogStart)/(env.fogEnd-env.fogStart));
        applyMist(program,c.world);
        lights.medium(program);
        draw();
        timer_.mark("scattering");
    } else volume_.reset();
    if (bloom_) {
        down_.use();
        down_.set("source",0);
        const Target* prev=&surface;
        for (const auto& level:*bloom_) {
            level.bind();
            prev->color(0);
            down_.set("knee",prev==&surface?env.bloomThreshold/exposure:-1.f);
            draw();
            prev=&level;
        }
        glEnable(GL_BLEND); glBlendFunc(GL_ONE,GL_ONE);
        up_.use(); up_.set("source",0);
        for (int i=levels-1;i>0;--i) {
            (*bloom_)[i-1].bind(); (*bloom_)[i].color(0);
            draw();
        }
        glDisable(GL_BLEND);
        timer_.mark("bloom");
    }
    const bool dof=camera.aperture>0 && !camera.ortho;
    grade_.use();
    Vec2 params{};
    if (dof) params=lens_->begin(grade_,camera);
    else {
        graded_.bind();
        grade_.set("lens",Vec2(0));
    }
    surface.color(0); surface.depth(1);
    (bloom_?(*bloom_)[0]:surface).color(2);
    (volume_?*volume_:surface).color(3);
    grade_.set("scatterMap",3); grade_.set("medium",int(bool(volume_)));
    grade_.set("source",0); grade_.set("depthMap",1); grade_.set("bloomMap",2);
    const Vec4 grading(exposure,env.bloom,env.vignette,env.saturation);
    grade_.set("grading",grading);
    color.apply(grade_, env);
    grade_.set("occlusion", Vec2(horizon_ ? 0.f : env.ambientOcclusion, env.occlusionRadius));
    grade_.set("fogRange",Vec2(env.fogStart,env.fogEnd));
    applyMist(grade_,c.world);
    if (env.mistDensity>0) {
        const auto forward=glm::normalize(camera.target-camera.eye);
        const auto right=glm::normalize(glm::cross(forward,camera.up));
        grade_.set("worldY",Vec4(right.y,glm::cross(right,forward).y,-forward.y,camera.eye.y));
    }
    const float halfHeight=camera.ortho?camera.height*.5f:std::tan(glm::radians(camera.fov)*.5f);
    grade_.set("viewScale",Vec2(aspect,1)*halfHeight);
    grade_.set("planes",Vec2(camera.nearPlane,camera.farPlane));
    grade_.set("ortho",int(camera.ortho));
    const auto sun=camera.matrix(aspect)*Vec4(glm::normalize(env.direction),0);
    Vec3 shafts(0);
    if (!camera.ortho && sun.w>.1f) {
        const Vec2 center=Vec2(sun)/sun.w;
        const float edge=std::max(std::abs(center.x),std::abs(center.y));
        shafts=Vec3(center*.5f+.5f,env.shafts*(1-glm::smoothstep(.85f,1.15f,edge)));
    }
    grade_.set("sunBeam",shafts);
    draw();
    timer_.mark("grading");
    if (dof) {
        focus(params);
        glBindVertexArray(screen_.id());
        glDepthMask(GL_FALSE);
        calls += lens_->resolve(graded_, grading, color, env);
        timer_.mark("depthOfField");
    }

    glBindFramebuffer(GL_FRAMEBUFFER,0);
    glViewport(v.x,v.y,v.width,v.height);
    // Keep the resolved depth for Canvas world particles, including on MSAA
    // default framebuffers where a depth blit from a texture is not legal.
    glEnable(GL_DEPTH_TEST); glDepthFunc(GL_ALWAYS); glDepthMask(GL_TRUE);
    present_.use();
    graded_.color(0); surface.depth(1);
    present_.set("source", 0);
    present_.set("depthMap", 1);
    present_.set("fxaa", int(!temporal_ && env.fxaa));
    present_.set("sharpness", temporal_ ? env.temporalSharpness : 0.f);
    draw();
    glDepthFunc(GL_LESS);
    glActiveTexture(GL_TEXTURE0);
    checkGL("scene resolve");
    timer_.mark("present");
    return calls;
}
} // namespace ifscape::render

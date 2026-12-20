#include "stage.hpp"
#include <cmath>
#include <stdexcept>

namespace ifscape::render {
Bytes Stage::probe(const Context& source,const Json& settings,Json& report) {
    const int n=settings.at("size").get<int>();
    if (n<16 || n>1024 || (n&(n-1))) throw std::invalid_argument("unsupported HDR capture resolution");
    if (!pipeline_.hdr()) throw std::runtime_error("capture needs RGBA16F rendering");

    // Isolate the temporary cameras and exclusions. Never advance gameplay,
    // run a draw script or include an existing room probe in its own source.
    Context c(source.audio);
    c.frame=source.frame; c.time=source.time; c.worldTime=source.worldTime;
    c.width=n; c.height=n;
    c.world=source.world;
    auto& camera=c.world.camera3d;
    glm::mat3 basis(1.f);
    if (settings.contains("anchor")) {
        const auto frame=c.world.matrix(settings.at("anchor").get<std::string>());
        camera.eye=Vec3(frame[3]);
        for (int i=0;i<3;++i) basis[i]=glm::normalize(Vec3(frame[i]));
        if (!(glm::determinant(basis)>.9999f))
            throw std::invalid_argument("probe anchor needs a non-mirrored, unsheared frame");
    } else {
        const auto p=settings.at("at").get<std::array<float,3>>();
        camera.eye={p[0],p[1],p[2]};
    }
    if (!std::isfinite(glm::length(camera.eye))) throw std::invalid_argument("invalid capture point");
    camera.ortho=false; camera.fov=90.f;
    camera.nearPlane=std::min(camera.nearPlane,.04f);
    for (const auto& [id,e]:c.world.entities()) if (e.probe) c.world.get(id).probe.reset();
    for (const auto& id:settings.at("exclude")) source.world.get(id.get<std::string>());
    for (const auto& id:settings.at("exclude")) c.world.destroy(id.get<std::string>());
    c.world.environment.bloom=0;
    c.world.environment.samples=1; // toolchain downsamples the supersampled faces
    glDisable(GL_SCISSOR_TEST);
    glPixelStorei(GL_PACK_ALIGNMENT,4);
    if (settings.contains("grid"))
        return bakeField(c, settings, report);

    // glReadPixels writes the lower screen row first. Match the +X..-Z
    // face and (s,t) conventions used by OpenGL and toolchain/assets/ibl.py.
    const Vec3 axes[]={{1,0,0},{-1,0,0},{0,1,0},{0,-1,0},{0,0,1},{0,0,-1}};
    const Vec3 up[]={{0,-1,0},{0,-1,0},{0,0,1},{0,0,-1},{0,-1,0},{0,-1,0}};
    const size_t bytes=size_t(n)*n*8;
    Bytes faces(bytes*6);
    for (int i=0;i<6;++i) {
        camera.up=basis*up[i];
        camera.target=camera.eye+basis*axes[i];
        const auto& target=lightFrame(c,{0,0,n,n});
        target.bind();
        glReadPixels(0,0,n,n,GL_RGBA,GL_HALF_FLOAT,faces.data()+bytes*i);
        checkGL("read HDR face");
    }
    clearFrame();
    glBindFramebuffer(GL_FRAMEBUFFER,0);
    report={{"size",n},{"frame",source.frame},{"scene",c.world.name},{"origin",{camera.eye.x,camera.eye.y,camera.eye.z}}};
    return faces;
}
} // namespace ifscape::render

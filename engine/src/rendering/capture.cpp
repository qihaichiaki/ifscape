#include "stage.hpp"
#include "cube.hpp"
#include "probe_request.hpp"
#include <cmath>
#include <stdexcept>

namespace ifscape::render {
Bytes Stage::probe(const Context& source,const Json& settings,Json& report) {
    if (!pipeline_.hdr()) throw std::runtime_error("capture needs RGBA16F rendering");
    ProbeRequest request(source, settings);
    auto& c = request.c;
    auto& camera=c.world.camera3d;
    const auto& basis = request.basis;
    const int n = c.width;
    glDisable(GL_SCISSOR_TEST);
    glPixelStorei(GL_PACK_ALIGNMENT,4);
    if (request.bounces)
        return bakeField(request, report);

    // glReadPixels writes the lower screen row first. Match the +X..-Z
    // face and (s,t) conventions used by OpenGL and toolchain/assets/ibl.py.
    const size_t bytes=size_t(n)*n*8;
    Bytes faces(bytes*6);
    for (int i=0;i<6;++i) {
        camera.up = basis * cubeUp[i];
        camera.target = camera.eye + basis * cubeAxes[i];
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

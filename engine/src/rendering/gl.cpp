#include "gl.hpp"
#include "native_device.hpp"
#include <glm/gtc/type_ptr.hpp>
#include <algorithm>
#include <stdexcept>

namespace ifscape::render {
namespace {
#ifdef __EMSCRIPTEN__
constexpr const char* preamble="#version 300 es\nprecision highp float;\nprecision highp int;\n"
    "precision highp sampler2D;\nprecision highp sampler2DShadow;\n"
    "precision highp sampler2DArrayShadow;\nprecision highp sampler3D;\nprecision highp samplerCube;\n";
#else
const char* preambleNative() {
    if (device().irradiance)
        return "#version 430 core\n#define IFSCAPE_GPU_GRID 1\n#define IFSCAPE_IRRADIANCE 1\n";
    return device().compute ? "#version 430 core\n#define IFSCAPE_GPU_GRID 1\n" : "#version 330 core\n";
}
#endif
std::string source(Assets& assets,const std::string& file,int depth=0) {
    if (depth>8) throw std::runtime_error("recursive shader include: "+file);
    std::string code=assets.text("engine/shaders/"+file);
    // Only engine-owned libraries are included. Shared code is tracked by
    // the same asset cache and development reload as the top-level shader.
    constexpr std::string_view include="#include \"";
    size_t at=0;
    while ((at=code.find(include,at))!=std::string::npos) {
        if (at>0 && code[at-1]!='\n') { at+=include.size(); continue; }
        const auto start=at+include.size();
        const auto end=code.find('"',start);
        const auto name=code.substr(start,end-start);
        if (end==std::string::npos || !name.ends_with(".glsl") || name.find('.')!=name.size()-5 ||
            name.find_first_not_of("abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_.-")!=std::string::npos)
            throw std::runtime_error("invalid shader include in "+file);
        const auto block=source(assets,name,depth+1);
        if (block.size()+code.size()>1024*1024) throw std::runtime_error("expanded shader too large: "+file);
        code.replace(at,end+1-at,block);
        at+=block.size();
    }
    return code;
}
void attach(GLuint program,GLenum stage,const std::string& file,const std::string& text) {
#ifndef __EMSCRIPTEN__
    const char* preamble = preambleNative();
#endif
    const GLchar* src[]={preamble,text.c_str()};
    const auto shader=glCreateShader(stage);
    glShaderSource(shader,2,src,nullptr);
    glCompileShader(shader);
    GLint ok{};
    glGetShaderiv(shader,GL_COMPILE_STATUS,&ok);
    if (!ok) {
        char info[4096]{};
        glGetShaderInfoLog(shader,sizeof(info),nullptr,info);
        glDeleteShader(shader);
        throw std::runtime_error("shader "+file+": "+info);
    }
    glAttachShader(program,shader);
    glDeleteShader(shader);
}
} // namespace
void checkGL(std::string_view phase) {
    const auto code=glGetError();
    if (code!=GL_NO_ERROR) throw std::runtime_error(std::string(phase)+" GL error "+std::to_string(code));
}
GLuint acquire(Kind kind) {
    GLuint id{};
    switch (kind) {
    case Kind::Array: glGenVertexArrays(1,&id); break;
    case Kind::Buffer: glGenBuffers(1,&id); break;
    case Kind::Texture: glGenTextures(1,&id); break;
    case Kind::Sampler: glGenSamplers(1,&id); break;
    case Kind::Framebuffer: glGenFramebuffers(1,&id); break;
    case Kind::Renderbuffer: glGenRenderbuffers(1,&id); break;
    case Kind::Program: id=glCreateProgram(); break;
    case Kind::Query:
        glGenQueries(1, &id);
        break;
    }
    if (!id) throw std::runtime_error("GPU object allocation failed");
    ++liveObjects;
    return id;
}
void release(Kind kind,GLuint id) {
    switch (kind) {
    case Kind::Array: glDeleteVertexArrays(1,&id); break;
    case Kind::Buffer: glDeleteBuffers(1,&id); break;
    case Kind::Texture: glDeleteTextures(1,&id); break;
    case Kind::Sampler: glDeleteSamplers(1,&id); break;
    case Kind::Framebuffer: glDeleteFramebuffers(1,&id); break;
    case Kind::Renderbuffer: glDeleteRenderbuffers(1,&id); break;
    case Kind::Program: glDeleteProgram(id); break;
    case Kind::Query:
        glDeleteQueries(1, &id);
        break;
    }
    --liveObjects;
}
Program::Program(Assets& assets, const std::string& vertex, const std::string& fragment, Variant variant) {
    std::string prefix;
    if (variant == Variant::Motion || variant == Variant::ReflectiveMotion)
        prefix += "#define IFSCAPE_MOTION 1\n";
    if (variant == Variant::Reflective || variant == Variant::ReflectiveMotion)
        prefix += "#define IFSCAPE_REFLECTIONS 1\n";
    if (variant == Variant::DiffuseCapture)
        prefix += "#define IFSCAPE_DIFFUSE_CAPTURE 1\n";
    const auto code = [&](const std::string& file) {
        auto result = source(assets, file);
        if (!prefix.empty())
            result.insert(0, prefix);
        return result;
    };
#ifdef IFSCAPE_DEV
    vertexSource_ = code(vertex);
    attach(name_.id(),GL_VERTEX_SHADER,vertex,vertexSource_);
#else
    attach(name_.id(), GL_VERTEX_SHADER, vertex, code(vertex));
#endif
    attach(name_.id(), GL_FRAGMENT_SHADER, fragment, code(fragment));
    link(vertex,fragment);
}
#ifndef __EMSCRIPTEN__
Program::Program(Assets& assets, const std::string& compute) {
    if (!device().compute)
        throw std::logic_error("compute is unavailable");
    attach(name_.id(), NativeDevice::computeShader, compute, source(assets, compute));
    link("compute", compute);
}
#endif
#ifdef IFSCAPE_DEV
Vec4 PickPalette::MeshKey::encode(Surface surface) const {
    // RGB still measures whole entities across all primitives. Alpha is a
    // per-mesh index into this pick's visible (LOD file, material, node) triples.
    // The names live in the scene and model cache until readback finishes.
    const auto found = std::find(surfaces.begin(), surfaces.end(), surface);
    const auto index = size_t(found - surfaces.begin());
    if (index >= 254)
        return Vec4(id, 0);
    if (found == surfaces.end())
        surfaces.push_back(surface);
    return Vec4(id, float(index + 1) / 255.f);
}
Program::Program(const Program& base,PickShader kind) {
    // Use the real vertex shaders, including the animation palette. IDs are
    // opaque even for translucent geometry, so overlapping IDs never blend.
    static constexpr auto sprite=R"(
        in vec2 uv;
        in vec4 tint;
        uniform sampler2D image;
        layout(location=0) out vec4 frag;
        layout(location=1) out vec4 surface;
        void main() {
            if (texture(image,uv).a*tint.a < 1.0/255.0) discard;
            frag=vec4(tint.rgb,1.0);
            surface=vec4(0.0);
        })";
    static constexpr auto mesh=R"(
        in vec2 uv;
        in vec4 vertex;
        in vec3 world;
        uniform vec3 eye;
        uniform float nearFade;
        uniform sampler2D albedoMap;
        uniform vec4 factor;
        uniform float alphaCutoff;
        uniform bool blendMode;
        uniform vec4 entityId;
        layout(location=0) out vec4 frag;
        layout(location=1) out vec4 surface;
        void main() {
            float alpha=texture(albedoMap,uv).a*factor.a*vertex.a;
            if (alpha<alphaCutoff || (blendMode && alpha<1.0/255.0)) discard;
            if (nearFade>0.0 && distance(eye,world)<.75*nearFade) discard;
            frag=entityId;
            // WebGL cannot read a depth texture using glReadPixels. Write the
            // depth of this very fragment, including skinning and alpha tests.
            uint d=uint(round(gl_FragCoord.z*16777215.0));
            surface=vec4(float(d&255u),float((d>>8u)&255u),float((d>>16u)&255u),255.0)/255.0;
        })";
    attach(name_.id(),GL_VERTEX_SHADER,"pick vertex",base.vertexSource_);
    attach(name_.id(),GL_FRAGMENT_SHADER,"pick fragment",kind==PickShader::Sprite?sprite:mesh);
    link("pick vertex","pick fragment");
}
#endif
void Program::link(const std::string& vertex,const std::string& fragment) {
    glLinkProgram(name_.id());
    GLint linked=0;
    glGetProgramiv(name_.id(),GL_LINK_STATUS,&linked);
    if (!linked) {
        char info[4096]{};
        glGetProgramInfoLog(name_.id(),sizeof(info),nullptr,info);
        throw std::runtime_error("shader link "+vertex+" / "+fragment+": "+info);
    }
}
GLint Program::location(const char* key) {
    const auto it=locations_.find(key);
    if (it!=locations_.end()) return it->second;
    const auto loc=glGetUniformLocation(name_.id(),key);
    locations_.emplace(key,loc);
    return loc;
}
void Program::set(const char* k,int v) { glUniform1i(location(k),v); }
void Program::set(const char* k,float v) { glUniform1f(location(k),v); }
void Program::set(const char* k,Vec2 v) { glUniform2fv(location(k),1,glm::value_ptr(v)); }
void Program::set(const char* k,Vec3 v) { glUniform3fv(location(k),1,glm::value_ptr(v)); }
void Program::set(const char* k,Vec4 v) { glUniform4fv(location(k),1,glm::value_ptr(v)); }
void Program::set(const char* k,const Mat4& v) { glUniformMatrix4fv(location(k),1,GL_FALSE,glm::value_ptr(v)); }
} // namespace ifscape::render

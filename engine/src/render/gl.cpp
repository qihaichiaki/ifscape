#include "gl.hpp"
#include <glm/gtc/type_ptr.hpp>
#include <stdexcept>

namespace ifscape::render {
namespace {
#ifdef __EMSCRIPTEN__
constexpr const char* preamble="#version 300 es\nprecision highp float;\nprecision highp int;\nprecision highp sampler2D;\nprecision highp sampler2DShadow;\n";
#else
constexpr const char* preamble="#version 330 core\n";
#endif
void attach(GLuint program,GLenum stage,Assets& assets,const std::string& file) {
    const auto text=assets.text("engine/shaders/"+file);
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
    case Kind::Framebuffer: glGenFramebuffers(1,&id); break;
    case Kind::Program: id=glCreateProgram(); break;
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
    case Kind::Framebuffer: glDeleteFramebuffers(1,&id); break;
    case Kind::Program: glDeleteProgram(id); break;
    }
    --liveObjects;
}
Program::Program(Assets& assets,const std::string& vertex,const std::string& fragment) {
    attach(name_.id(),GL_VERTEX_SHADER,assets,vertex);
    attach(name_.id(),GL_FRAGMENT_SHADER,assets,fragment);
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

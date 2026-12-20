#pragma once
#include "graphics.hpp"
#ifdef __EMSCRIPTEN__
#include <GLES3/gl3.h>
#else
#include <glad/gl.h>
#endif
#include <utility>
#include <tuple>

namespace ifscape::render {
enum class Kind { Array, Buffer, Texture, Framebuffer, Renderbuffer, Program, Sampler, Query };
inline size_t liveObjects=0;
void checkGL(std::string_view phase);
GLuint acquire(Kind kind);
void release(Kind kind, GLuint id);

// Move-only names keep OpenGL object ownership tied to the current context.
template<Kind K> class Object {
public:
    Object() : value_(acquire(K)) {}
    ~Object() { if (value_) release(K,value_); }
    Object(const Object&)=delete;
    Object& operator=(const Object&)=delete;
    Object(Object&& o) noexcept : value_(std::exchange(o.value_,0)) {}
    Object& operator=(Object&& o) noexcept { std::swap(value_,o.value_); return *this; }
    GLuint id() const { return value_; }
private:
    GLuint value_{};
};
using Buffer=Object<Kind::Buffer>;
using VertexArray=Object<Kind::Array>;
using Image=Object<Kind::Texture>;
using Framebuffer=Object<Kind::Framebuffer>;
using Renderbuffer=Object<Kind::Renderbuffer>;
using Sampler=Object<Kind::Sampler>;

class Program {
public:
  enum class Variant { Standard, Motion, DiffuseCapture, Reflective, ReflectiveMotion };
  Program(Assets& assets, const std::string& vertex, const std::string& fragment, Variant variant = Variant::Standard);
#ifndef __EMSCRIPTEN__
    Program(Assets& assets, const std::string& compute);
#endif
#ifdef IFSCAPE_DEV
    enum class PickShader { Sprite,Mesh };
    Program(const Program& base,PickShader kind);
#endif
    void use() const { glUseProgram(name_.id()); }
    GLint location(const char* key);
    void set(const char* key,int value);
    void set(const char* key,float value);
    void set(const char* key,Vec2 value);
    void set(const char* key,Vec3 value);
    void set(const char* key,Vec4 value);
    void set(const char* key,const Mat4& value);
private:
    void link(const std::string& vertex,const std::string& fragment);
#ifdef IFSCAPE_DEV
    std::string vertexSource_;
#endif
    Object<Kind::Program> name_;
    std::map<std::string,GLint,std::less<>> locations_;
};

#ifdef IFSCAPE_DEV
// The same entity can have several primitives and a sprite.
struct PickPalette {
    struct MeshKey {
        struct Surface {
            std::string_view file, material, node;
            int nodeIndex = -1;
            bool operator==(const Surface&) const = default;
        };
        Vec3 id;
        mutable std::vector<Surface> surfaces;
        explicit MeshKey(Vec3 rgb) : id(rgb) {}
        Vec4 encode(Surface surface) const;
    };
    std::map<const Mesh*, MeshKey> meshes;
    std::map<const Sprite*,Vec3> sprites;
};
#endif

struct Texture {
    Image image;
    int width{}, height{};
    bool nearest{};
    size_t bytes{};
    GLuint id() const { return image.id(); }
    void bind(int unit=0) const;
    void filters(bool repeat, bool mips) const;
};

#ifndef __EMSCRIPTEN__
class TextureStream;
#endif
class Textures {
public:
    explicit Textures(Assets& store);
    ~Textures();
    bool pixelArt{};
    const Texture& get(const std::string& path,bool repeat=false);
    const Texture& embedded(const std::string& key,std::span<const uint8_t> bytes,bool repeat=true);
#ifdef IFSCAPE_DEV
    void reviewImages(const Bytes& before,const Bytes& after);
#endif
    const Texture& white() const { return white_; }
    size_t count() const { return cache_.size()+1; }
    size_t bytes() const;
    size_t aliases() const { return aliases_.size(); }
    size_t sharedBytes() const { return sharedBytes_; }
    void trim(const Assets::Names& keep, std::set<const Texture*>& referenced);
    void describeCooked(Json& result) const;
    void describeStream(Json& result) const;
    void prefetch(const std::vector<MediaHint>& hints, size_t limit);
    bool pump();

  private:
    std::string warmPath(const MediaHint& hint);
#ifndef __EMSCRIPTEN__
    std::unique_ptr<TextureStream> stream_;
#endif
    Assets& assets_;
    Texture white_;
    std::map<std::pair<std::string,bool>,Texture> cache_;
    std::map<std::tuple<uint64_t, bool, bool>, const Texture*> uploaded_;
    std::map<std::pair<std::string, bool>, const Texture*> aliases_;
    size_t sharedBytes_{};
    const Texture* cooked(const std::string& key);
    const Texture& decode(const std::string& key, std::span<const uint8_t> bytes, bool repeat,
                          ImagePixels prepared = {});
#if !defined(IFSCAPE_DEV) && !defined(__EMSCRIPTEN__)
    struct Cooked {
        std::map<std::string, std::string> index, used;
        std::map<std::string, const Texture*> uploads;
        std::map<std::string, size_t> mipCounts;
        std::set<std::string> fallback, failed;
        std::string error;
        size_t bytes{}, levels{};
    };
    std::optional<Cooked> cooked_;
    const std::string* encoded(const std::string& name);
#endif
};
// Caller provides width * height * 4 bytes. Rows are top to bottom.
void readFramePixels(uint8_t* raw, int width, int height);
std::function<Bytes()> readFrame(int width,int height);
std::unique_ptr<Graphics> createRenderer(Assets&);
} // namespace ifscape::render

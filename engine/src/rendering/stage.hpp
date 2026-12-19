#pragma once
#include "model.hpp"
#include "pipeline.hpp"
#include <deque>

namespace ifscape::render {
class Stage {
public:
    Stage(Assets& assets,Textures& bank);
    void prepare(const World& world);
    void clearFrame();
    int draw(const Context& ctx,Viewport viewport);
#ifdef IFSCAPE_DEV
    Program pickShader() const { return Program(shader_,Program::PickShader::Mesh); }
    void pick(const Context& ctx,Program& program,const PickPalette& ids);
#endif
    Json stats() const;
private:
    struct Item {
        const Primitive* geometry;
        const Mesh* mesh;
        const Texture* base;
        const std::vector<Mat4>* palette;
        Mat4 transform;
        float distance;
        bool transparent;
    };
    Assets& assets_;
    Textures& textures_;
    Program shader_, depth_, sky_;
    Pipeline pipeline_;
    VertexArray empty_;
    Buffer bones_;
    Framebuffer shadow_;
    Image shadowDepth_;
    std::map<std::string,Model> models_;
    std::vector<Item> items_;
    std::deque<Pose> poses_;
    int calls_{}, triangles_{}, visible_{};
    bool shadows_{};
    static constexpr int mapSize=2048;
    Model& asset(const std::string& file);
    void gather(const Context& ctx);
#ifdef IFSCAPE_DEV
    void renderPass(Program& program,const Mat4& vp,bool shadow,const PickPalette* ids=nullptr);
#else
    void renderPass(Program& program,const Mat4& vp,bool shadow);
#endif
};
} // namespace ifscape::render

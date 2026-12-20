#pragma once
#include "gl.hpp"
#include <array>

namespace ifscape::render {
class Probes {
    struct Map {
        Image cube;
        std::array<float,27> sh{};
        int levels=1;
        size_t bytes{};
    };
    struct Room {
        const Map* map;
        const Probe3D* volume;
        Mat4 space;  // inverse rigid pose in world metres
        Vec3 halfSize;
    };
public:
    using Pair=std::array<const Room*,2>;
    explicit Probes(Assets& assets);
    void preload(const std::string& file);
    void prepare(const World& world);
    void trim(const Assets::Names& keep) {
        clearFrame();
        std::erase_if(maps_, [&](const auto& item) { return !keep.contains(item.first); });
    }
    void clearFrame() { rooms_.clear(); background_=nullptr; }
    void gather(const World& world);
    Pair select(Vec3 point,float radius) const;
    bool regional() const { return !rooms_.empty(); }
    void sky(Program& program) const;
    void environment(Program& program) const;
    void local(Program& program,Pair pair) const;
    size_t bytes() const;
    size_t count() const { return maps_.size(); }
    size_t volumes() const { return rooms_.size(); }
private:
    Assets& assets_;
    std::map<std::string,Map,std::less<>> maps_;
    Image fallback_,dfg_;
    bool table_{};
    std::vector<Room> rooms_;
    const Map* background_{};
    Vec4 distant_{};
    const Map& load(const std::string& file);
    void bindDistant(Program& program) const;
};
} // namespace ifscape::render

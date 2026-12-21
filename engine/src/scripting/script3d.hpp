#pragma once
#include <ifscape/animation_graph3d.hpp>
#include <ifscape/motion_matching3d.hpp>
#include <ifscape/motion_warp3d.hpp>
#include <ifscape/motion3d.hpp>
#include <ifscape/ragdoll3d.hpp>
#include <ifscape/spring3d.hpp>

namespace ifscape::script3d {
Json camera(Context&, const Json& patch, const Json& pointer, const Json& cutaway);
Json environment(World& world, const Json& patch);
Json ocean(World& world, const Json& patch);
Json light(Entity& e, const Json& patch);
Json probe(Entity& e, const Json& patch);
Json decal(Entity& e, const Json& patch);
Json particles(Entity& e, const std::string& layer, const Json& patch);
Json ray(const Context&, Vec2 pixel);
Json raycast(const Context&, Vec3 origin, Vec3 direction, float range, const std::string& ignore, uint16_t mask);
Json sweep(const Context&, const Json& shape, Vec3 delta, const Json& filter, bool all, const Json* end=nullptr);
Json contact(const Json& startA, const Json& endA, const Json& startB, const Json& endB);
Json footing(const Context&, const std::string& actor, const Json& feet, const Json& options);
Json buoyancy(const Context&, const Json& hull, const Json& options);
Json footContact(const Context&, const std::string& actor, const Json& foot, const Json& options);
Json contactFit(const Context&, const std::string& actor, const Json& contacts, const Json& options);
Json contactPair(const Context&, const Json& first, const Json& second, const Json& options);
Json reaction(const Context&, const std::string& actor, const Json& chain, const Json& options);
Json cameraBoom(const Context&, Vec3 pivot, Vec3 desired, const Json& options);
Json frame(const Frame3D& pose, float bank = 0);
void animate(Entity& e, const std::string& clip, const Json& options);
void inertia(Context& c, const std::string& id, const Json& options);
Particle particle(const Json& options);

class Animations {
  public:
    Json step(Context& c, const std::string& id, const std::string& path, const Json& options);
    void syncLayers(Context& c, const std::string& id, int slot, const std::string& path, const Json& options);
    Json spring(Context& c, const std::string& id, const std::string& path, const Json& options);
    Json approach(Context& c, const Json& mover, const Json& target, const Json& options);
    Json warp(Context& c, const std::string& actor, const std::string& profile, const Json& query);
    Json ragdoll(Context& c, const std::string& actor, const Json& command, const Json& options);
    Json graph(Context& c, Entity& actor, const std::string& path, const Json& inputs, const Json& options);
    Json match(Context& c, Entity& actor, const std::string& path, const Json& inputs, const Json& options);
    static Json inspectMatch(const Mesh& mesh);
    static Json inspect(const Mesh& mesh);

  private:
    using Key = std::pair<std::string, std::string>;
    using Lookup = std::pair<std::string_view, std::string_view>;
    struct Compare {
        using is_transparent = void;
        bool operator()(Lookup a, Lookup b) const { return a < b; }
    };
    template <typename T> using Cache = std::map<Key, T, Compare>;
    template <typename T> const T& load(Context& c, const Mesh& mesh, const std::string& path, Cache<T>& cache);
    Cache<AnimationPlayer3D> players_;
    Cache<AnimationGraph3D> graphs_;
    Cache<MotionMatching3D> matches_;
    Cache<MotionWarp3D> warps_;
    Cache<Spring3D> springs_;
    std::map<std::string, Ragdoll3D> dolls_;
    size_t keys_ = 0, matchRows_ = 0;
};

// Each sandbox owns its immutable path descriptions. A name can be rebuilt
// explicitly, never by a query made from the isolated draw closure.
class Paths {
public:
    double define(const std::string& id, const Json& description);
    const Path3D& get(const std::string& id) const;
private:
    std::map<std::string,Path3D> paths_;
    size_t knots_=0;
};
} // namespace ifscape::script3d

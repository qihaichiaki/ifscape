#pragma once
#include "assets/assets.hpp"
#include "hierarchy.hpp"
#include <array>
#include <glm/gtc/quaternion.hpp>

namespace ifscape::animation {
// One std140 mat4 per joint fits in the 16 KiB ES 3.0 uniform block minimum.
inline constexpr size_t maxSkinJoints = 256;
// Only TRS varies per sampled pose. Parent indices and baked matrices
// remain on the immutable rig even for interrupted transitions.
struct Joint {
    Vec3 translation{0}, scale{1};
    glm::quat rotation{1, 0, 0, 0};
};
struct Node : Joint {
    int parent=-1;
    Mat4 matrix{1};
    bool baked=false;
    Mat4 local(const Joint& pose) const;
};
struct Skin {
    std::vector<size_t> nodes;
    std::vector<Mat4> inverseBind;
};
struct Track {
    enum Channel { Translation, Rotation, Scale } channel{};
    enum Curve { Linear, Step, Cubic } curve{};
    size_t node{};
    std::vector<float> times;
    std::vector<Vec4> values;
    Vec4 sample(float time) const;
};
// Only mesh nodes with morph targets have slots. Their packed weights
// stay separate from per-joint TRS.
struct MorphSlot {
    size_t node{}, offset{};
    std::string name;
    std::vector<std::string> targets;
};
struct MorphTrack {
    size_t node{},offset{},count{};
    Track::Curve curve{};
    std::vector<float> times,values;
    void sample(float time,std::span<float> out) const;
};
struct RootCurve;
// Group linear TRS channels that share a time axis. Exporters often use
// dense keys for moving joints and just two endpoints for constant tracks.
template <class T> struct KeyRows {
    std::vector<size_t> nodes;
    std::vector<T> values;
};
struct LinearKeys {
    // A one-based column leaves zero available for an unkeyed joint.
    struct Columns {
        uint16_t translation{}, scale{}, rotation{};
    };
    struct Cursor {
        const LinearKeys* keys;
        size_t first, last;
        float weight;
        void apply(size_t node, Joint& local) const;
    };
    std::vector<float> times;
    KeyRows<Vec3> translations, scales;
    KeyRows<glm::quat> rotations;
    std::vector<Columns> columns;
    Cursor locate(float time) const;
    void sample(float time, std::vector<Joint>& local) const;
};
struct Clip {
    std::vector<Track> tracks;
    float duration{};
    std::vector<MorphTrack> morphs;
    std::shared_ptr<const RootCurve> root;
    std::vector<LinearKeys> linear;
    void pack();
    size_t trackCount() const {
        size_t count = tracks.size();
        for (const auto& group : linear)
            count += group.translations.nodes.size() + group.scales.nodes.size() + group.rotations.nodes.size();
        return count;
    }
    template <class F> void eachChannel(F apply) const {
        for (const auto& group : linear) {
            for (auto i : group.translations.nodes)
                apply(i, Track::Translation);
            for (auto i : group.scales.nodes)
                apply(i, Track::Scale);
            for (auto i : group.rotations.nodes)
                apply(i, Track::Rotation);
        }
        for (const auto& track : tracks)
            apply(track.node, track.channel);
    }
};
// One immutable library can serve the renderer and gameplay sockets. Their
// pose buffers, bind matrices and ownership lifetimes remain independent.
struct ClipLibrary {
    using Entries = std::map<std::string, Clip>;
    // Logical models retain distinct weak lifetimes even if their fully
    // decoded key tables (e.g. two geometry levels) are interchangeable.
    explicit ClipLibrary(Entries clips);
    bool identical(const ClipLibrary& other) const;
    std::shared_ptr<const Entries> entries;
    uint64_t keyBytes{};
};
struct Pose {
    std::vector<Mat4> matrices;
    std::vector<std::vector<Mat4>> palettes;
    std::vector<float> morphs;
};
struct LocalPose {
    std::vector<Joint> nodes;
    std::vector<float> morphs;
    void blend(const LocalPose& target, float weight);
};
// Caller-owned scratch. No shared mutable state on the rig; in particular
// simultaneous socket and render queries can use different scratch buffers.
struct PoseWorkspace {
    LocalPose base, target, blend;
    std::vector<uint8_t> resolved;
    std::vector<size_t> chain;
    // Cursors borrow their owning rig's immutable keys between evaluate()
    // and resolveJoint(). Rendering and full-pose edits do not populate them.
    std::vector<LinearKeys::Cursor> cursors;
    size_t blendStart{};
    float blendWeight{};
};
enum class PoseOutput { Skin, Sockets, SpringSource, SpringBase };
struct PoseTransition;
struct MotionCorrection;
// The static collider loader can use the same layout without decoding any
// animation channels, textures, skin matrices or renderable geometry.
struct NodeLayout {
    std::map<std::string, size_t, std::less<>> nodeNames;
    // Only repeated names allocate a list. Keep the original indices so
    // that tools can display every candidate without guessing by order.
    std::map<size_t, std::vector<size_t>> ambiguous;
    std::vector<int> parents; // -1 for a root, -2 for nodes outside the default scene
    std::vector<size_t> sceneOrder;
    // A simplified rig may omit a named joint. Ambiguous names, invalid
    // explicit indices and references outside the active scene still fail.
    std::optional<size_t> findNode(std::string_view key, const std::string& model) const;
    size_t resolve(std::string_view key, const std::string& model) const;
    void select(const NodeRules3D& rules, std::vector<uint8_t>& mask, const std::string& model) const;
};
struct Rig : NodeLayout {
    struct Append {
        size_t node, source;
        float shift{}, turn{};
    };
    std::vector<Append> appends;
    void addAppend(size_t node, const char* extras);
    void orderAppends();
    void appendPose(Pose& pose, const Hierarchy& tree) const;
    std::vector<Node> nodes;
    Hierarchy hierarchy;
    std::vector<Skin> skins;
    std::shared_ptr<const ClipLibrary> library;
    const ClipLibrary::Entries& clips() const {
        static const ClipLibrary::Entries empty;
        return library ? *library->entries : empty;
    }
    std::vector<MorphSlot> morphSlots;
    std::vector<float> morphDefaults;
    size_t morphIndex(std::string_view node,std::string_view target) const;
    const MorphSlot& morphSlot(size_t node) const;
    Pose bindPose;
    LocalPose sample(const std::string& model, const std::string& name, float time, bool loop) const;
    LocalPose basePose(const Mesh& mesh, bool lod = false) const;
    void layerPose(const Mesh& mesh, bool lod, Pose& pose, PoseWorkspace& work, const Hierarchy& tree) const;
    Pose evaluate(const Mesh& mesh, bool lod = false) const;
    void evaluate(const Mesh& mesh, bool lod, Pose& out, PoseWorkspace& work, PoseOutput output) const;
    void skin(Pose& pose) const;
    void resolveJoint(Pose& out, PoseWorkspace& work, size_t node) const;
    void constrain(const Mesh& mesh,Pose& pose,const Hierarchy& order) const;
    static Rig load(Assets& assets,const std::string& file);

  private:
    void sample(LocalPose& pose, const std::string& model, const std::string& name, float time, bool loop) const;
    void basePose(PoseWorkspace& work, const Mesh& mesh, bool lod) const;
    void transform(Pose& pose, const LocalPose& local, size_t node) const;
};

// Independent of a GPU or rendered frame. Multiple attachment queries in the
// same pose share one hierarchy traversal, even during a headless replay.
class Sockets {
public:
  void trim(const std::set<std::string>& keep);
  const NodeLayout& layout(Assets& assets, const std::string& file);
  void validateNodes(Assets& assets, const Mesh& mesh, const NodeRules3D& rules);
  const Rig& rig(Assets& assets, const std::string& file);
  Mat4 sample(Assets& assets, const World& world, const std::string& entity, std::string_view node);
  Mat4 attachment(Assets& assets, const Entity& owner, std::string_view node);
  float morph(Assets& assets, const Mesh& mesh, std::string_view node, std::string_view target);

private:
  const Pose& pose(const Rig& rig, const Mesh& mesh, std::optional<size_t> node = {}, uint64_t instance = 0);
  struct Sample {
      const Rig* rig{};
      std::string clip, blend;
      float time{}, blendTime{}, weight{};
      bool loop{}, blendLoop{};
      std::vector<AnimationLayer3D> layers;
      std::vector<PoseConstraint3D> constraints;
      std::vector<MorphWeight3D> morphs;
      std::shared_ptr<const SpringPose> springs;
      std::shared_ptr<const InertiaPose> inertia;
      std::shared_ptr<const PoseTransition> transition;
      std::shared_ptr<const MotionCorrection> correction;
      Pose pose;
      PoseWorkspace work;
  };
    std::map<std::string,Rig> rigs_;
    std::map<std::string, NodeLayout> layouts_;
    Sample last_;
    std::array<std::unique_ptr<Sample>, 32> attached_;
};
} // namespace ifscape::animation

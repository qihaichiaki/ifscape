#pragma once
#include <ifscape/motion_matching3d.hpp>
#include "root_motion.hpp"

namespace ifscape::animation {
struct Rig;
struct MotionFeet;
using MotionFeatures = std::array<float, 35>;

struct MotionTrack {
    struct Marker {
        std::string name, tag;
        double phase = 0, reversePhase = 0, minSpeed = 0;
    };
    std::string name;
    std::vector<Marker> markers;
    std::shared_ptr<const RootCurve> root;
    std::optional<Vec2> velocity;
    double duration = 0;
    size_t first = 0, intervals = 0;
    std::optional<size_t> next, stance;
    bool bidirectional = false, hasOpposite = false;
    Planar travel;
    std::optional<double> turnHold;
    bool moves() const { return travel.x * travel.x + travel.z * travel.z >= 1.e-6; }
    bool backwards(Vec2 accepted) const { return bidirectional && glm::dot(accepted, *velocity) < 0; }
    bool opposes(Vec2 direction) const;
    double clock(double time) const;
    Planar at(double time) const;
};

struct MotionChoice {
    size_t track = 0;
    double time = 0;
    MotionDecision3D evidence;
    bool change = false, reverseSource = false;
};

struct MotionDatabase {
    struct Block {
        size_t track = 0, begin = 0, end = 0;
        std::array<float, 15> low{}, high{}; // only trajectory channels
    };
    std::string model;
    std::array<size_t, 3> joints{};
    std::array<float, 3> horizons{};
    std::array<double, 6> factors{};
    std::vector<MotionTrack> clips;
    std::vector<MotionFeatures> rows;
    std::vector<Block> blocks;
    std::shared_ptr<const MotionFeet> feet;
    double interval = 0, fade = 0, bias = 0, minRate = 0, maxRate = 0, minEventWeight = .5;

    MotionDatabase(const Rig&, const std::string& model, const Json& index);
    MotionFeatures sample(size_t track, double time) const;
    MotionChoice choose(const MotionQuery3D&, std::optional<size_t> track, double time,
                        std::optional<size_t> finished = {}, double seconds = 0, bool wasBackwards = false) const;
};

struct MatchPlayback {
    std::shared_ptr<const MotionDatabase> owner;
    MotionMatchFrame3D frame;
    size_t current = 0, previous = 0;
    double sourceRate = 1, untilSearch = 0;
    Vec2 sourceSupport{0};
    bool opposed = false, reverseSource = false;
};
} // namespace ifscape::animation

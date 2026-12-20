#pragma once
#include <ifscape/animation_graph3d.hpp>

namespace ifscape::animation {

// Compile all names to indices once. A normal tick only reads declared
// inputs, evaluates this state's outgoing rules, and advances one player.
struct Graph {
    static constexpr size_t maxInputs = 64, maxStates = 128, maxRules = 512;
    using Values = std::array<double, maxInputs>;
    struct Input {
        std::string name;
        bool boolean;
    };
    struct Scalar {
        double constant = 0;
        size_t input = maxInputs;
        double value(const Values& values) const { return input == maxInputs ? constant : values[input]; }
    };
    struct State {
        std::string name;
        AnimationPlayer3D player;
        bool loop;
        Scalar speed, rate;
        std::optional<Scalar> distance, phase;
        std::set<std::string> markers;
        std::vector<size_t> rules;

        AnimationTick3D tick(const Values& values, double seconds, std::optional<double> cursor = {}) const;
    };
    struct Test {
        enum Op { Equal, Above, AtLeast, Below, AtMost } op;
        size_t input;
        double expected;
        bool matches(const Values& values) const;
    };
    struct Rule {
        enum Entry { Start, Resume, Sync } entry = Start;
        std::string name, marker;
        size_t target = 0;
        double after = 0, fade = .12, minEventWeight = 0;
        bool finished = false, interruptible = true, inertial = false;
        std::vector<Test> tests;

        bool matches(const AnimationGraphFrame3D& frame, const Values& values) const;
    };
    std::string model;
    std::vector<Input> inputs;
    Values defaults{};
    std::vector<State> states;
    std::vector<Rule> rules;
    size_t initial = 0, keys = 0;
    bool hasInertia = false;

    Graph(const Context& c, const std::string& file, const Json& data);
    Values read(const Json& patch) const;

  private:
    size_t input(const std::string& name) const;
    size_t state(const std::string& name) const;
    Scalar scalar(const Json& value) const;
    void addState(const Context& c, const std::string& name, const Json& data);
    void tests(Rule& rule, const Json& conditions) const;
    void addRule(const Json& data);
};

} // namespace ifscape::animation

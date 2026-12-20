#include "graph.hpp"
#include <algorithm>
#include <cmath>
#include <limits>
#include <stdexcept>

namespace ifscape::animation {
namespace {
bool motionPath(std::string_view path) {
    if (path.size() > 240 || !path.starts_with("assets/") || !path.ends_with(".json") ||
        path.find_first_of(":\\") != path.npos || path.find('\0') != path.npos)
        return false;
    for (;;) {
        const auto part = path.substr(0, path.find('/'));
        if (part.empty() || part.ends_with('.') || part.ends_with(' '))
            return false;
        if (part.size() == path.size())
            return true;
        path.remove_prefix(part.size() + 1);
    }
}

void expect(bool ok, const std::string& why) {
    if (!ok)
        throw std::invalid_argument(why);
}

template <typename F> auto at(const std::string& label, F&& run) {
    try {
        return run();
    } catch (const std::exception& e) {
        throw std::invalid_argument(label + ": " + e.what());
    }
}

void fields(const Json& data, std::initializer_list<std::string_view> allowed) {
    expect(data.is_object(), "expected an object");
    for (const auto& [key, value] : data.items())
        if (std::find(allowed.begin(), allowed.end(), key) == allowed.end())
            throw std::invalid_argument("unknown field '" + key + "'");
}

void name(const std::string& text) {
    expect(!text.empty() && text.size() <= 256 && text.find('\0') == text.npos && text != "*",
           "expected a name of 1..256 bytes ('*' is reserved)");
}

double number(const Json& value) {
    expect(value.is_number() && std::isfinite(value.get<float>()), "expected a finite number");
    return value.get<double>();
}

double nonnegative(const Json& data, const char* key, double fallback) {
    if (!data.contains(key))
        return fallback;
    return at(key, [&] {
        const double result = number(data.at(key));
        expect(result >= 0, "expected a non-negative number");
        return result;
    });
}

bool flag(const Json& data, const char* key, bool fallback) {
    return at(key, [&] { return data.value(key, fallback); });
}
} // namespace

Graph::Graph(const Context& c, const std::string& file, const Json& data) : model(file) {
    fields(data, {"inputs", "initial", "states", "transitions"});
    if (data.contains("inputs")) {
        const auto& table = data.at("inputs");
        expect(table.is_object() && table.size() <= maxInputs, "inputs must be an object with up to 64 defaults");
        for (const auto& [key, value] : table.items())
            at("inputs." + key, [&] {
                name(key);
                defaults[inputs.size()] = value.is_boolean() ? double(value.get<bool>()) : number(value);
                inputs.push_back({key, value.is_boolean()});
            });
    }
    const auto& nodes = data.at("states");
    expect(nodes.is_object() && !nodes.empty() && nodes.size() <= maxStates, "states must contain 1..128 named states");
    for (const auto& [key, node] : nodes.items())
        at("states." + key, [&] { addState(c, key, node); });
    initial = at("initial", [&] { return state(data.at("initial").get<std::string>()); });

    if (!data.contains("transitions"))
        return;
    const auto& edges = data.at("transitions");
    expect(edges.is_array() && edges.size() <= maxRules, "transitions must be an array with up to 512 rules");
    for (size_t i = 0; i < edges.size(); ++i)
        at("transitions[" + std::to_string(i) + "]", [&] {
            const auto label = edges[i].at("name").get<std::string>();
            at(label, [&] {
                name(label);
                addRule(edges[i]);
            });
        });
}

size_t Graph::input(const std::string& key) const {
    const auto it = std::lower_bound(inputs.begin(), inputs.end(), key,
                                     [](const Input& x, const std::string& label) { return x.name < label; });
    if (it == inputs.end() || it->name != key)
        throw std::invalid_argument("unknown input '" + key + "'");
    return size_t(it - inputs.begin());
}

size_t Graph::state(const std::string& key) const {
    const auto it = std::find_if(states.begin(), states.end(), [&](const State& s) { return s.name == key; });
    expect(it != states.end(), "unknown state '" + key + "'");
    return size_t(it - states.begin());
}

Graph::Scalar Graph::scalar(const Json& value) const {
    if (!value.is_string())
        return {number(value)};
    const auto index = input(value.get_ref<const std::string&>());
    expect(!inputs[index].boolean, "input '" + inputs[index].name + "' must be numeric");
    return {0, index};
}

void Graph::addState(const Context& c, const std::string& key, const Json& data) {
    name(key);
    fields(data, {"clip", "motion", "loop", "events", "phase", "speed", "distance", "rate"});
    expect(data.contains("clip") != data.contains("motion"), "choose exactly one of clip or motion");
    Json profile;
    std::string source = "clip";
    if (data.contains("clip")) {
        profile["clips"] = Json::array({Json{{"clip", data.at("clip")}}});
        if (data.contains("loop"))
            profile["loop"] = data.at("loop");
        if (data.contains("events"))
            profile["events"] = data.at("events");
    } else {
        expect(!data.contains("loop") && !data.contains("events"), "set loop and events inside motion");
        const auto& motion = data.at("motion");
        source = "motion";
        if (motion.is_string()) {
            const auto& file = motion.get_ref<const std::string&>();
            expect(motionPath(file), "motion requires an assets/*.json path, got '" + file + "'");
            source += " " + file;
            profile = at(source, [&] { return c.readJson(file); });
        } else
            profile = motion;
    }

    auto player = at(source, [&] { return AnimationPlayer3D(c, model, profile); });
    State node{key, std::move(player), profile.value("loop", true), {}, {1}, {}, {}, {}, {}};
    if (data.contains("phase")) {
        node.phase = at("phase", [&] { return scalar(data.at("phase")); });
        const double start = node.phase->value(defaults);
        expect(start >= 0 && start <= 1, "phase must be in [0,1]");
    }
    if (data.contains("speed"))
        node.speed = at("speed", [&] { return scalar(data.at("speed")); });
    if (data.contains("rate"))
        node.rate = at("rate", [&] { return scalar(data.at("rate")); });
    if (data.contains("distance")) {
        node.distance = at("distance", [&] { return scalar(data.at("distance")); });
        expect(node.distance->constant >= 0 && node.speed.constant >= 0, "distance and speed must be non-negative");
        const auto& clips = profile.at("clips");
        expect(clips.front().value("speed", 0.) >= 0 && clips.back().value("speed", 0.) > 0,
               "distance requires non-negative motion speeds and at least one moving clip");
    }
    if (profile.contains("events"))
        for (const auto& marker : profile.at("events"))
            node.markers.insert(marker.at("name").get<std::string>());
    keys += node.player.size();
    states.push_back(std::move(node));
}

void Graph::tests(Rule& rule, const Json& conditions) const {
    expect(conditions.is_object() && !conditions.empty(), "when requires at least one input condition");
    for (const auto& [key, condition] : conditions.items())
        at("when." + key, [&] {
            const auto index = input(key);
            if (inputs[index].boolean) {
                expect(condition.is_boolean(), "expected a boolean (true or false)");
                rule.tests.push_back({Test::Equal, index, double(condition.get<bool>())});
                return;
            }
            if (!condition.is_object()) {
                rule.tests.push_back({Test::Equal, index, number(condition)});
                return;
            }
            fields(condition, {"gt", "gte", "lt", "lte"});
            expect(!condition.empty() && !(condition.contains("gt") && condition.contains("gte")) &&
                       !(condition.contains("lt") && condition.contains("lte")),
                   "use at most one lower and one upper bound");
            double lower = -std::numeric_limits<double>::infinity(), upper = -lower;
            for (const auto& [op, operand] : condition.items()) {
                const auto value = number(operand);
                if (op == "gt" || op == "gte") {
                    lower = value;
                    rule.tests.push_back({op == "gt" ? Test::Above : Test::AtLeast, index, value});
                } else {
                    upper = value;
                    rule.tests.push_back({op == "lt" ? Test::Below : Test::AtMost, index, value});
                }
            }
            expect(lower < upper || (lower == upper && condition.contains("gte") && condition.contains("lte")),
                   "empty numeric interval");
        });
}

void Graph::addRule(const Json& data) {
    fields(data, {"name", "from", "to", "when", "after", "finished", "on", "fade", "entry", "interruptible",
                  "minEventWeight", "blend"});
    Rule rule;
    rule.name = data.at("name").get<std::string>();
    expect(std::none_of(rules.begin(), rules.end(), [&](const Rule& r) { return r.name == rule.name; }),
           "duplicate transition name");
    const auto from = data.at("from").get<std::string>();
    const auto source = from == "*" ? maxStates : at("from", [&] { return state(from); });
    rule.target = at("to", [&] { return state(data.at("to").get<std::string>()); });
    expect(source != rule.target, "a transition cannot target its own state");
    const auto entry = data.value("entry", std::string("start"));
    expect(entry == "start" || entry == "resume" || entry == "sync", "entry must be start, resume or sync");
    rule.entry = entry == "sync" ? Rule::Sync : entry == "resume" ? Rule::Resume : Rule::Start;
    rule.after = nonnegative(data, "after", 0);
    rule.fade = nonnegative(data, "fade", rule.fade);
    if (data.contains("blend")) {
        const auto& blend = data.at("blend");
        expect(blend == "crossfade" || blend == "inertial", "blend must be crossfade or inertial");
        rule.inertial = blend == "inertial";
        expect(!rule.inertial || rule.fade > 0, "blend inertial needs a positive fade");
        hasInertia = hasInertia || rule.inertial;
    }
    rule.minEventWeight = nonnegative(data, "minEventWeight", 0);
    expect(rule.minEventWeight <= 1, "minEventWeight must be in [0,1]");
    rule.interruptible = flag(data, "interruptible", true);
    rule.finished = flag(data, "finished", false);
    if (data.contains("on")) {
        rule.marker = data.at("on").get<std::string>();
        expect(!rule.marker.empty(), "on requires a marker name");
    }
    if (data.contains("when"))
        tests(rule, data.at("when"));
    expect(!rule.tests.empty() || rule.after > 0 || rule.finished || !rule.marker.empty(),
           "provide when, positive after, finished:true or on");

    bool reachable = false;
    for (size_t i = 0; i < states.size(); ++i) {
        auto& node = states[i];
        if (i == rule.target || (source != maxStates && i != source))
            continue;
        if ((rule.finished && node.loop) || (!rule.marker.empty() && !node.markers.contains(rule.marker)))
            continue;
        node.rules.push_back(rules.size());
        reachable = true;
    }
    expect(reachable, "no eligible source state for '" + from + "' (check loop and on '" + rule.marker + "')");
    keys += 1 + rule.tests.size();
    rules.push_back(std::move(rule));
}

Graph::Values Graph::read(const Json& patch) const {
    if (!patch.is_object())
        throw std::invalid_argument("inputs must be an object");
    auto values = defaults;
    for (const auto& [key, value] : patch.items()) {
        const auto i = input(key);
        if (inputs[i].boolean) {
            if (!value.is_boolean())
                throw std::invalid_argument("input '" + key + "' requires a boolean");
            values[i] = double(value.get<bool>());
        } else {
            if (!value.is_number() || !std::isfinite(value.get<float>()))
                throw std::invalid_argument("input '" + key + "' requires a finite number");
            values[i] = value.get<double>();
        }
    }
    return values;
}
} // namespace ifscape::animation

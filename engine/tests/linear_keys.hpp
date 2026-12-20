#pragma once

void linearKeyTests() {
    using namespace animation;
    Rig plain;
    plain.nodes.resize(5);
    plain.nodes[0].parent = 3;
    plain.nodes[1].parent = 0;
    plain.nodes[2].parent = 0;
    plain.nodes[4].parent = 2;
    plain.nodeNames = {{"spine", 0}, {"head", 1}, {"arm", 2}, {"hips", 3}, {"hand", 4}};
    plain.nodes[1].translation = {0, .3f, 0};
    plain.nodes[4].translation = {.6f, 0, 0};
    plain.skins.push_back({{0, 1, 2, 3, 4}, std::vector<Mat4>(5, Mat4(1))});
    const std::vector<float> times{.03f, .19f, .56f, 1};
    auto& move = plain.clips["move"];
    move.duration = 1;
    move.tracks = {
        {Track::Translation, Track::Linear, 3, times, {{0, 0, 0, 0}, {0, 1, 0, 0}, {1, 2, 3, 0}, {0, 0, 0, 0}}},
        {Track::Rotation, Track::Linear, 0, times, {{0, 0, 0, 1}, {0, 1, 0, 1}, {0, 0, -1, -1}, {0, 0, 0, -2}}},
        {Track::Scale, Track::Linear, 2, times, {{1, 1, 1, 0}, {1, 1, 2, 0}, {1, 2, 3, 0}, {1, 1, 1, 0}}},
        {Track::Rotation, Track::Linear, 3, times, {{0, 0, 0, 1}, {1, 0, 0, 1}, {-1, -1, 0, -1}, {0, 0, 0, 2}}},
    };
    auto& aim = plain.clips["aim"] = move;
    aim.tracks.front().node = 2;
    aim.tracks.back().values[2] = {0, 1, 0, 0};
    auto packed = plain;
    for (auto& [name, clip] : packed.clips) {
        clip.pack();
        check(clip.linear && clip.tracks.empty() && clip.trackCount() == 4 && clip.linear->times == times,
              "one full-precision time axis replaces homogeneous linear channels");
    }
    for (const auto mode : {Track::Step, Track::Cubic, Track::Linear}) {
        auto other = move;
        other.tracks[1].curve = mode;
        if (mode == Track::Linear)
            other.tracks[1].times[2] += .001f;
        other.pack();
        check(!other.linear && other.tracks.size() == 4, "mixed curves or distinct time grids remain independent");
    }
    Mesh mesh;
    mesh.animation = "move";
    mesh.blendAnimation = "aim";
    mesh.blendWeight = .36f;
    auto& layer = mesh.layers.emplace_back();
    layer.animation = "aim";
    layer.root = "spine";
    layer.exclude = {"head"};
    layer.weight = .67f;
    for (const bool repeat : {false, true})
        for (const bool additive : {false, true})
            for (int step = -5; step < 125; ++step) {
                mesh.loop = mesh.blendLoop = layer.loop = repeat;
                mesh.time = step * .01f;
                mesh.blendTime = 1.1f - mesh.time;
                layer.time = mesh.time * .8f;
                layer.additive = additive;
                layer.modelSpaceRotation = !additive;
                layer.reference = additive ? "move" : "";
                layer.referenceTime = additive ? .27f : 0;
                const auto a = plain.evaluate(mesh), b = packed.evaluate(mesh);
                for (size_t i = 0; i < a.matrices.size(); ++i) {
                    bool same = true;
                    for (int k = 0; k < 4; ++k)
                        same &= glm::length(a.palettes[0][i][k] - b.palettes[0][i][k]) < 1.e-5f;
                    check(same, "packed pose preserves signed rotations, masks, nonuniform time and blend endpoints");
                }
            }
}

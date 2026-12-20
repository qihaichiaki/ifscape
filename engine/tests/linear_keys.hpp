#pragma once

void linearKeyTests() {
    using namespace animation;
    Rig plain;
    ClipLibrary::Entries source;
    plain.nodes.resize(5);
    plain.nodes[0].parent = 3;
    plain.nodes[1].parent = 0;
    plain.nodes[2].parent = 0;
    plain.nodes[4].parent = 2;
    plain.parents = {3, 0, 0, -1, 2};
    plain.nodeNames = {{"spine", 0}, {"head", 1}, {"arm", 2}, {"hips", 3}, {"hand", 4}};
    plain.nodes[1].translation = {0, .3f, 0};
    plain.nodes[4].translation = {.6f, 0, 0};
    plain.skins.push_back({{0, 1, 2, 3, 4}, std::vector<Mat4>(5, Mat4(1))});
    const std::vector<float> times{.03f, .19f, .56f, 1};
    auto& move = source["move"];
    move.duration = 1;
    move.tracks = {
        {Track::Translation, Track::Linear, 3, times, {{0, 0, 0, 0}, {0, 1, 0, 0}, {1, 2, 3, 0}, {0, 0, 0, 0}}},
        {Track::Rotation, Track::Linear, 0, times, {{0, 0, 0, 1}, {0, 1, 0, 1}, {0, 0, -1, -1}, {0, 0, 0, -2}}},
        {Track::Scale, Track::Linear, 2, times, {{1, 1, 1, 0}, {1, 1, 2, 0}, {1, 2, 3, 0}, {1, 1, 1, 0}}},
        {Track::Rotation, Track::Linear, 3, times, {{0, 0, 0, 1}, {1, 0, 0, 1}, {-1, -1, 0, -1}, {0, 0, 0, 2}}},
    };
    auto& aim = source["aim"] = move;
    aim.tracks.front().node = 2;
    aim.tracks.back().values[2] = {0, 1, 0, 0};
    auto packed = plain;
    auto entries = source;
    for (auto& [name, clip] : entries) {
        clip.pack();
        check(clip.linear.size() == 1 && clip.tracks.empty() && clip.trackCount() == 4 && clip.linear[0].times == times,
              "one full-precision time axis replaces homogeneous linear channels");
    }
    for (const auto mode : {Track::Step, Track::Cubic, Track::Linear}) {
        auto other = move;
        other.tracks[1].curve = mode;
        if (mode == Track::Linear)
            other.tracks[1].times[2] += .001f;
        other.pack();
        check(other.linear.size() == 1 && other.tracks.size() == 1 && other.trackCount() == 4 &&
                  other.tracks[0].node == 0 && other.tracks[0].curve == mode,
              "a sparse, stepped or cubic channel no longer disables packing for the whole clip");
    }
    {
        auto sparse = move;
        sparse.tracks.back().node = 32000;
        sparse.pack();
        check(sparse.linear.at(0).columns.empty(), "a high sparse node id does not inflate each time axis");
    }
    {
        auto indexed = plain;
        auto clips = source;
        for (auto& [name, clip] : clips) {
            clip.tracks.push_back({Track::Scale, Track::Linear, 4, {0, 1}, {{1, 1, 1, 0}, {1, 2, 1, 0}}});
            clip.tracks.push_back({Track::Translation, Track::Linear, 4, {0, 1}, {{.2f, 0, 0, 0}, {.6f, 0, 0, 0}}});
            clip.pack();
        }
        indexed.hierarchy.build(indexed.nodes);
        indexed.library = std::make_shared<ClipLibrary>(std::move(clips));
        PoseWorkspace scratch;
        Pose pose;
        Mesh player;
        player.blendAnimation = "aim";
        for (const bool loop : {true, false})
            for (const float weight : {0.f, .45f, 1.f})
                for (const float at : {-2.3f, -.001f, 0.f, .03f, .23f, .56f, 1.f, 1.73f}) {
                    player.loop = player.blendLoop = loop;
                    player.animation = weight == 1.f ? "" : "move";
                    player.time = at;
                    player.blendTime = -at;
                    player.blendWeight = weight;
                    const auto full = indexed.evaluate(player);
                    scratch.resolved.clear();
                    indexed.evaluate(player, false, pose, scratch, PoseOutput::Sockets);
                    check(scratch.cursors.size() == (weight == .45f ? 4 : 2),
                          "one cursor per distinct active time axis");
                    for (size_t i : {4, 2, 1, 3, 0}) {
                        indexed.resolveJoint(pose, scratch, i);
                        check(pose.matrices[i] == full.matrices[i],
                              "exact signed interpolation on deferred socket chains");
                    }
                }
        indexed.evaluate(player, false, pose, scratch, PoseOutput::Sockets);
        check(scratch.cursors.empty(), "bulk skeleton reads switch back to contiguous local sampling");
        indexed.resolveJoint(pose, scratch, 3);
        indexed.evaluate(player, false, pose, scratch, PoseOutput::Sockets);
        check(!scratch.cursors.empty(), "a root-only probe restores sparse socket reads");
    }
    for (auto& [name, clip] : source) {
        clip.tracks.push_back({Track::Scale, Track::Linear, 4, {0, 1}, {{1, 1, 1, 0}, {1, 1, 1, 0}}});
        clip.tracks.push_back({Track::Translation, Track::Linear, 4, {0, 1}, {{0, 0, 0, 0}, {.6f, 0, 0, 0}}});
        clip.tracks.push_back({Track::Translation, Track::Step, 1, {.1f, .55f}, {{0, 1, 0, 0}, {0, 2, .3f, 0}}});
        clip.tracks.push_back(
            {Track::Scale,
             Track::Cubic,
             0,
             {.15f, .85f},
             {{0, 0, 0, 0}, {1, 1, 1, 0}, {.5f, 1, 0, 0}, {0, 0, .1f, 0}, {1, 1.2f, .8f, 0}, {0, 0, 0, 0}}});
        auto& mixed = entries.at(name) = clip;
        mixed.pack();
        mixed.pack();
        check(mixed.linear.size() == 2 && mixed.tracks.size() == 2 && mixed.trackCount() == clip.tracks.size(),
              "retargeted endpoint channels share their own clock alongside dense joints and mixed curves");
        std::set<std::pair<size_t, Track::Channel>> channels;
        mixed.eachChannel([&](size_t i, Track::Channel channel) { channels.emplace(i, channel); });
        check(channels.size() == clip.tracks.size(), "masks visit every channel across time groups");
    }
    plain.library = std::make_shared<ClipLibrary>(std::move(source));
    packed.library = std::make_shared<ClipLibrary>(std::move(entries));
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
                const auto joints = packed.basePose(mesh, false);
                for (size_t i = 0; i < packed.nodes.size(); ++i) {
                    const auto& j = joints.nodes[i];
                    Mat4 translation(1), scale(1);
                    translation[3] = Vec4(j.translation, 1);
                    for (int axis = 0; axis < 3; ++axis)
                        scale[axis][axis] = j.scale[axis];
                    const auto expected = translation * glm::mat4_cast(j.rotation) * scale;
                    check(packed.nodes[i].local(j) == expected, "direct TRS composition preserves glTF matrix order");
                }
                for (size_t i = 0; i < a.matrices.size(); ++i) {
                    bool same = true;
                    for (int k = 0; k < 4; ++k)
                        same &= glm::length(a.palettes[0][i][k] - b.palettes[0][i][k]) < 1.e-5f;
                    check(same, "packed pose preserves signed rotations, masks, nonuniform time and blend endpoints");
                }
            }
}

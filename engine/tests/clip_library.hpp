#pragma once

void clipLibraryTests(const fs::path& fixture) {
    using namespace animation;
    const auto root = fixture / "libraries";
    const auto model = readBytes(fixture / "assets/rig.gltf");
    const auto writeMotion = [&](const std::string& path, float y) {
        const float track[] = {0, 1, 0, 1, 0, 0, y, 0};
        writeBytes(root / path, {reinterpret_cast<const uint8_t*>(track), sizeof track});
    };
    const auto height = [](const Rig& rig) { return rig.sample("rig", "wave", 1, false).nodes.at(1).translation.y; };

    ClipLibrary::Entries records;
    auto& clip = records["cycle"];
    clip.duration = 1;
    clip.tracks.push_back({Track::Translation, Track::Step, 2, {0, 1}, {{}, {1, 0, 0, 0}}});
    clip.morphs.push_back({0, 2, 1, Track::Linear, {0, 1}, {0, .2f}});
    auto& dense = clip.linear.emplace_back();
    dense.times = {0, 1};
    dense.scales = {{1}, {Vec3(1), Vec3(2)}};
    const auto curve = [](double yaw) {
        auto path = std::make_shared<RootCurve>();
        path->keys = {{0, {}}, {1, {1, 2, yaw}}};
        return path;
    };
    clip.root = curve(30);
    const ClipLibrary reference(records);
    check(reference.identical(ClipLibrary(records)) && reference.keyBytes == 152,
          "payload accounting includes dense, sparse, morph and root keys");
    const auto different = [&](auto edit) {
        auto copy = records;
        edit(copy.at("cycle"));
        return !reference.identical(ClipLibrary(std::move(copy)));
    };
    check(different([](Clip& c) { c.tracks[0].values[1].z = -0.f; }) &&
              different([](Clip& c) { c.tracks[0].curve = Track::Linear; }) &&
              different([](Clip& c) { c.linear[0].scales.nodes[0] = 0; }) &&
              different([](Clip& c) { c.linear[0].times[1] = .99f; }) &&
              different([](Clip& c) { c.morphs[0].offset = 3; }) &&
              different([](Clip& c) { c.morphs[0].values[1] += .01f; }) &&
              different([&](Clip& c) { c.root = curve(31); }),
          "table equality includes signs, metadata, times, morph layouts and root curves");

    Assets assets({root});
    constexpr auto a = "assets/a/rig.gltf", b = "assets/b/rig.gltf";
    writeBytes(root / a, model);
    writeBytes(root / b, model);
    writeMotion("assets/a/track.bin", 5);
    writeMotion("assets/b/track.bin", 9);
    const auto shared = assets.source(a).identity;
    check(shared == assets.source(b).identity, "the glTF headers are byte-identical");
    const auto first = Rig::load(assets, a);
    const auto second = Rig::load(assets, a);
    const auto other = Rig::load(assets, b);
    check(first.library && first.library == second.library && first.library != other.library,
          "two consumers of one logical model share only that model's decoded animation data");
    check(height(first) == 5 && height(other) == 9, "relative animation buffers resolve against each model directory");
    check(&first.clips() != &other.clips() && assets.stats()["animationTracks"]["sets"] == 2,
          "different external values can never alias the same track set");
    check(assets.stats()["animationLibraries"] == Json{{"indexed", 2}, {"live", 2}, {"owners", 3}},
          "observer counts live weak entries separately from rig owners");

    assets.trimMedia({a, b, "assets/b/track.bin"});
    writeMotion("assets/a/track.bin", 7);
    const auto changed = Rig::load(assets, a);
    check(assets.source(a).identity == shared && changed.library != first.library && height(changed) == 7 &&
              height(first) == 5,
          "changing just a sidecar replaces the cached library without mutating an old pose");
    check(Rig::load(assets, b).library == other.library, "a neighboring model keeps its original keyframes");
    const auto trialName = "assets/a/trial.gltf";
    writeBytes(root / trialName, model);
    std::weak_ptr<const ClipLibrary> rejected;
    {
        Assets::Trial trial(assets);
        const auto candidate = Rig::load(assets, trialName);
        rejected = candidate.library;
        check(candidate.library != changed.library, "logical aliases retain independent lifecycle keys");
        check(&candidate.clips() == &changed.clips(), "an unchanged track set also serves a pending trial");
    }
    check(rejected.expired() && assets.stats()["animationLibraries"]["indexed"] == 2 &&
              Rig::load(assets, a).library == changed.library,
          "a rejected reload cannot pin new clips or invalidate the active library");
    assets.clear();
    check(!assets.stats().contains("animationLibraries") && height(first) == 5,
          "rig owners outlive a cleared source cache");
    check(Rig::load(assets, a).library != changed.library, "cold reload decodes fresh animation data");
    assets.clear();

    Sockets sockets;
    writeMotion("assets/track.bin", 11);
    std::vector<std::weak_ptr<const ClipLibrary>> observers;
    for (int i = 0; i < 96; ++i) {
        const auto path = "assets/cell-" + std::to_string(i) + ".gltf";
        writeBytes(root / path, model);
        observers.push_back(sockets.rig(assets, path).library);
    }
    check(assets.stats()["animationLibraries"]["live"] == observers.size(),
          "many resident logical aliases can share file bytes without sharing relative dependencies");
    const auto info = assets.stats().at("animationTracks");
    const auto bytes = observers.front().lock()->keyBytes;
    check(bytes > 0 && info["sets"] == 1 && info["keyBytes"] == bytes && info["logicalBytes"] == 96 * bytes &&
              info["sharedBytes"] == 95 * bytes,
          "one live track set serves independently decoded resources");
    const std::string last = "assets/cell-95.gltf";
    const std::weak_ptr<const ClipLibrary::Entries> table = observers.front().lock()->entries;
    sockets.trim({last});
    assets.trimMedia({last, "assets/track.bin"});
    check(observers.front().expired() && !table.expired() && assets.stats()["animationTracks"]["sharedBytes"] == 0,
          "unloading the first alias must not retire a separate owner");
    const auto& again = sockets.rig(assets, "assets/cell-0.gltf");
    check(again.library->entries == table.lock() && height(again) == 11,
          "a reloaded cell can reuse a table held by the last remaining alias");
    sockets.trim({});
    check(std::all_of(observers.begin(), observers.end(), [](const auto& key) { return key.expired(); }),
          "the asset index cannot retain discarded socket keyframes");
    assets.trimMedia({});
    check(!assets.stats().contains("animationLibraries") && !assets.stats().contains("animationTracks") &&
              table.expired() && assets.count() == 0,
          "trimming removes stale animation index entries under pressure");
}

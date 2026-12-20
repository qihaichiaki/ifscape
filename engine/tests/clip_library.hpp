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
    sockets.trim({});
    check(std::all_of(observers.begin(), observers.end(), [](const auto& key) { return key.expired(); }),
          "the asset index cannot retain discarded socket keyframes");
    assets.trimMedia({});
    check(!assets.stats().contains("animationLibraries") && assets.count() == 0,
          "trimming removes stale animation index entries under pressure");
}

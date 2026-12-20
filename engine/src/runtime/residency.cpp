#include "runtime.hpp"
#include "scene/media.hpp"
#include <algorithm>

namespace ifscape {
namespace {
Assets::Names inUse(Session& s) {
    auto& c = s.ctx;
    Assets::Names keep;
    auto mark = [&](const std::string& key) {
        if (!key.empty())
            keep.insert(key);
    };
    for (const auto& item : s.preload)
        mark(item.get_ref<const std::string&>());
    scene::mediaIn(c.world, [&](const std::string& key, bool) { mark(key); });
    for (const auto& p : c.particles) {
        mark(p.model);
        mark(p.texture);
    }
    for (const auto& command : c.ui.commands())
        if (command.kind == UI::Command::Image)
            mark(command.content);
    return keep;
}
} // namespace
#ifdef IFSCAPE_DEV
void Runtime::trimPreview(const World* view) {
    // An editor pan must not retire gameplay preloads, animation state,
    // physics contacts, or increment the streamer's counters.
    auto& s = *live_;
    auto keep = inUse(s);
    keep.insert(s.beforeCells->begin(), s.beforeCells->end());
    if (view)
        scene::mediaIn(*view, [&](const std::string& key, bool) {
            if (!key.empty())
                keep.insert(key);
        });
    s.assets->expand(keep);
    s.graphics->trim(keep);
    s.sockets.trim(keep);
    s.assets->trimMedia(keep);
    if (!view) {
        s.cells->clearPreview();
        s.beforeCells.reset();
    }
}
#endif
void Runtime::trimMedia() {
    // Retire in a single batch after all game/physics hooks, including a
    // manual teleport followed by a second transfer in the same tick.
    auto& s = *live_;
    auto& c = s.ctx;
    auto keep = inUse(s);
    s.assets->expand(keep);
    if (s.graphics)
        s.graphics->trim(keep);
    s.sockets.trim(keep);
    std::erase_if(c.world.collisionMeshes_,
                  [&](const auto& entry) { return !entry.first.starts_with("@") && !keep.contains(entry.first); });
    std::erase_if(c.contacts,
                  [&](const auto& contact) { return !c.world.find(contact.a) || !c.world.find(contact.b); });
    const auto beforeFiles = s.assets->count();
    const auto beforeBytes = Assets::liveBytes();
    s.assets->trimMedia(keep);
    s.cells->trimmed(beforeFiles - s.assets->count(), beforeBytes - Assets::liveBytes());
}
} // namespace ifscape

#include "runtime.hpp"
#include <algorithm>

namespace ifscape {
void Runtime::trimMedia() {
    // Retire in a single batch after all game/physics hooks, including a
    // manual teleport followed by a second transfer in the same tick.
    auto& s = *live_;
    auto& c = s.ctx;
    Assets::Names keep;
    auto mark = [&](const std::string& key) {
        if (!key.empty())
            keep.insert(key);
    };
    for (const auto& item : s.preload)
        mark(item.get_ref<const std::string&>());
    mark(c.world.environment.ibl);
    for (const auto& [id, e] : c.world.entities()) {
        if (e.light)
            mark(e.light->cookie);
        if (e.probe)
            mark(e.probe->map);
        if (e.sprite)
            mark(e.sprite->texture);
        if (e.body3d)
            mark(e.body3d->model);
        if (!e.mesh)
            continue;
        const auto& mesh = *e.mesh;
        mark(mesh.model);
        mark(mesh.lodModel);
        mark(mesh.texture);
        for (const auto& [slot, surface] : mesh.materials) {
            mark(surface.albedo);
            mark(surface.normal);
            mark(surface.orm);
            mark(surface.emissionMap);
        }
    }
    for (const auto& p : c.particles) {
        mark(p.model);
        mark(p.texture);
    }
    for (const auto& command : c.ui.commands())
        if (command.kind == UI::Command::Image)
            mark(command.content);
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

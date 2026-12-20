#pragma once

#include <ifscape/ifscape.hpp>

namespace ifscape::scene {
// Shared by background planning and the game thread's retirement pass.
// Only PBR repeat samplers are eligible for cooked DDS uploads.
template <class F> void mediaIn(const World& world, const F& mark) {
    mark(world.environment.ibl, false);
    mark(world.environment.irradiance, false);
    mark(world.environment.look, false);
    for (const auto& [id, e] : world.entities()) {
        if (e.light)
            mark(e.light->cookie, true);
        for (const auto& [_, field] : e.particles3d)
            mark(field.texture, false);
        if (e.decal)
            for (const auto* path : e.decal->textures())
                mark(*path, true);
        if (e.probe)
            mark(e.probe->map, false);
        if (e.sprite)
            mark(e.sprite->texture, false);
        if (e.body3d)
            mark(e.body3d->model, false);
        if (!e.mesh)
            continue;
        const auto& mesh = *e.mesh;
        mark(mesh.model, false);
        mark(mesh.lodModel, false);
        mark(mesh.instances, false);
        mark(mesh.texture, true);
        for (const auto& [slot, surface] : mesh.materials)
            for (const auto* file : surface.textures())
                mark(*file, true);
    }
}
} // namespace ifscape::scene

#pragma once
#include <ifscape/character3d.hpp>
#include "navigation.hpp"
#include "scene/surface_status.hpp"

namespace ifscape::script3d {
// The Lua game owns this state and may edit or restore it between ticks.
// Decode only step inputs. Normals, contacts and game metadata are observations.
int character(auto& io, const Context& c) {
    Character3D actor;
    bool feet = false, local = false, world = false;
    io.record(1, [&](std::string_view key) {
        if (key == "feet") {
            actor.feet = io.point();
            feet = true;
        } else if (key == "velocity")
            actor.velocity = io.point();
        else if (key == "floorId")
            actor.floorId = io.str(-1);
        else if (key == "grace")
            actor.grace = int(io.natural(key, 3600));
        else if (key == "queued")
            actor.queued = int(io.natural(key, 3600));
        else if (key == "cutting")
            actor.cutting = io.flag(-1);
        else if (key == "supportInstance")
            actor.supportInstance = io.natural(key, INT64_MAX);
        else if (key == "supportLocal") {
            actor.supportLocal = io.point();
            local = true;
        } else if (key == "supportWorld") {
            actor.supportWorld = io.point();
            world = true;
        } else if (key == "supportRotation") {
            const auto q = io.rotation();
            actor.supportRotation = glm::quat(q.w, q.x, q.y, q.z);
        } else
            return false;
        return true;
    });
    if (!feet)
        throw std::invalid_argument("character3D requires feet");
    if (actor.supportInstance && (!world || !local))
        throw std::invalid_argument("character3D requires supportLocal and supportWorld for a moving support");
    Controls3D input;
    io.options(2, [&](std::string_view key) {
        if (key == "move")
            input.move = io.template tuple<2>(-1, "expected move={x,z}");
        else if (key == "jump")
            input.jump = io.flag(-1);
        else if (key == "jumpHeld")
            input.jumpHeld = io.flag(-1);
        else if (key == "cancelled")
            input.cancelled = io.flag(-1);
        else
            return false;
        return true;
    });
    CharacterTuning3D t;
    std::string ignore;
    io.options(3, [&](std::string_view key) {
        if (key == "height")
            t.height = io.scalar(-1);
        else if (key == "radius")
            t.radius = io.scalar(-1);
        else if (key == "skin")
            t.skin = io.scalar(-1);
        else if (key == "speed")
            t.speed = io.scalar(-1);
        else if (key == "accel")
            t.accel = io.scalar(-1);
        else if (key == "brake")
            t.brake = io.scalar(-1);
        else if (key == "airAccel")
            t.airAccel = io.scalar(-1);
        else if (key == "airBrake")
            t.airBrake = io.scalar(-1);
        else if (key == "gravity")
            t.gravity = io.scalar(-1);
        else if (key == "jump")
            t.jump = io.scalar(-1);
        else if (key == "fall")
            t.fall = io.scalar(-1);
        else if (key == "cut")
            t.cut = io.scalar(-1);
        else if (key == "slope")
            t.slope = io.scalar(-1);
        else if (key == "stepHeight")
            t.stepHeight = io.scalar(-1);
        else if (key == "snap")
            t.snap = io.scalar(-1);
        else if (key == "inherit")
            t.inherit = io.scalar(-1);
        else if (key == "turnWithSupport")
            t.turnWithSupport = io.flag(-1);
        else if (key == "coyote")
            t.coyote = int(io.natural(key, 3600));
        else if (key == "buffer")
            t.buffer = int(io.natural(key, 3600));
        else if (key == "mask")
            t.mask = uint16_t(io.natural(key, 65535));
        else if (key == "ignore")
            ignore = io.str(-1);
        else
            return false;
        return true;
    });
    actor.step(c.collision3D(), input, t, ignore);
    io.beginRecord(18 + (actor.supportInstance ? 4 : 0));
    io.put("feet", actor.feet);
    io.put("velocity", actor.velocity);
    io.put("carried", actor.carried);
    io.put("carriedYaw", actor.carriedYaw);
    io.put("floorId", actor.floorId);
    io.put("wallId", actor.wallId);
    io.put("ceilingId", actor.ceilingId);
    io.put("grounded", actor.grounded());
    io.put("floorNormal", actor.floorNormal);
    io.put("wallNormal", actor.wallNormal);
    io.put("jumped", actor.jumped);
    io.put("landed", actor.landed);
    io.put("stepped", actor.stepped);
    io.put("stuck", actor.stuck);
    io.put("sensors", actor.sensors);
    io.put("grace", actor.grace);
    io.put("queued", actor.queued);
    io.put("cutting", actor.cutting);
    if (!actor.floorMaterial.empty())
        io.put("floorMaterial", actor.floorMaterial);
    if (actor.floorSurface) {
        Json extra = Json::object();
        scene::surfaceLayers(extra, actor.floorSurface, "floorSurface", "floorLayers");
        io.append(extra);
    }
    if (actor.supportInstance) {
        io.put("supportInstance", actor.supportInstance);
        io.put("supportLocal", actor.supportLocal);
        io.put("supportWorld", actor.supportWorld);
        if (const auto& q = actor.supportRotation)
            io.put("supportRotation", Vec4(q->x, q->y, q->z, q->w));
    }
    return 1;
}

// Use the same caller-owned pose records as character3D. Neighbor order matters
// for exact replay when several agents have the same predicted separation.
int steer(auto& io, Navigation& navigation) {
    const auto map = io.str(1), id = io.str(2);
    const auto& defaults = navigation.map(map).settings();
    Character3D actor;
    bool feet = false;
    io.record(3, [&](std::string_view key) {
        if (key == "feet") {
            actor.feet = io.point();
            feet = true;
        } else if (key == "velocity")
            actor.velocity = io.point();
        else
            return false;
        return true;
    });
    if (!feet)
        throw std::invalid_argument("navSteer3D requires feet");
    const auto goal = io.position(4);
    NavOptions3D options;
    io.options(5, [&](std::string_view key) {
        if (key == "speed")
            options.speed = io.scalar(-1);
        else if (key == "stopDistance")
            options.stopDistance = io.scalar(-1);
        else if (key == "repathDistance")
            options.repathDistance = io.scalar(-1);
        else if (key == "horizon")
            options.horizon = io.scalar(-1);
        else
            return false;
        return true;
    });
    const auto neighbors = io.template sequence<NavNeighbor3D>(6, 4096, [&](NavNeighbor3D& other) {
        other.radius = defaults.radius;
        other.height = defaults.height;
        bool hasFeet = false;
        io.record(
            -1,
            [&](std::string_view key) {
                if (key == "feet") {
                    other.feet = io.point(2);
                    hasFeet = true;
                } else if (key == "velocity")
                    other.velocity = io.point(2);
                else if (key == "radius")
                    other.radius = io.scalar(-1);
                else if (key == "height")
                    other.height = io.scalar(-1);
                else
                    return false;
                return true;
            },
            1);
        if (!hasFeet)
            throw std::invalid_argument("navSteer3D requires neighbor feet");
    });
    const auto step = navigation.steer(map, id, actor, goal, options, neighbors);
    io.beginRecord(5);
    io.put("move", step.move);
    io.put("target", step.target);
    io.put("status", std::string_view(navStatus(step.status)));
    io.put("link", step.link);
    io.put("replanned", step.replanned);
    return 1;
}
} // namespace ifscape::script3d

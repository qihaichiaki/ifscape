#pragma once
#include "physics.hpp"
#include <box2d/box2d.h>

namespace ifscape {
struct Physics::Plane {
    struct Item {
        b2Body* handle{};
        uint64_t instance{};
        Body2D definition;
    };
    std::map<std::string,Item> items;
    b2World backend{b2Vec2(0,0)};

    void sync(World& world);
    void simulate(World& world, std::vector<Contact>& contacts);
};
} // namespace ifscape

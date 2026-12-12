#include "plane.hpp"

namespace ifscape {
namespace {
constexpr float pixels = 64;
b2Vec2 metres(Vec2 v) { return {v.x/pixels,v.y/pixels}; }
Vec2 screen(b2Vec2 v) { return {v.x*pixels,v.y*pixels}; }
bool changed(const Body2D& a, const Body2D& b) {
    return a.shape!=b.shape || a.type!=b.type || a.size!=b.size || a.sensor!=b.sensor ||
           a.restitution!=b.restitution || a.friction!=b.friction || a.density!=b.density ||
           a.lockRotation!=b.lockRotation;
}
const std::string& id(b2Body* body) {
    return *reinterpret_cast<const std::string*>(body->GetUserData().pointer);
}
} // namespace

void Physics::Plane::sync(World& world) {
    backend.SetGravity(metres(world.gravity2d));
    for (auto it = items.begin(); it!=items.end();) {
        auto* e = world.find(it->first);
        if (!e || !e->body2d || changed(it->second.definition,*e->body2d)) {
            backend.DestroyBody(it->second.handle);
            it = items.erase(it);
        } else ++it;
    }
    for (const auto& [name,e] : world.entities()) {
        if (!e.body2d) continue;
        const auto& b = *e.body2d;
        auto [it,created] = items.try_emplace(name);
        auto& item = it->second;
        const auto pos = metres(Vec2(e.position)+b.offset);
        const float angle = glm::radians(e.rotation.z);
        if (created) {
            item.definition = b;
            b2BodyDef def;
            def.userData.pointer = reinterpret_cast<uintptr_t>(&it->first);
            def.type = b.type=="dynamic" ? b2_dynamicBody : b.type=="kinematic" ? b2_kinematicBody : b2_staticBody;
            def.position = pos; def.angle = angle;
            def.fixedRotation = b.lockRotation;
            item.handle = backend.CreateBody(&def);
            b2CircleShape circle;
            b2PolygonShape box;
            b2FixtureDef fixture;
            if (b.shape=="circle") {
                circle.m_radius = b.size.x/(2*pixels);
                fixture.shape = &circle;
            } else {
                box.SetAsBox(b.size.x/(2*pixels),b.size.y/(2*pixels));
                fixture.shape = &box;
            }
            fixture.isSensor = b.sensor;
            fixture.restitution = b.restitution; fixture.friction = b.friction; fixture.density = b.density;
            item.handle->CreateFixture(&fixture);
        }
        auto* body = item.handle;
        if (b2DistanceSquared(body->GetPosition(),pos)>1e-12f || std::abs(body->GetAngle()-angle)>1e-6f) {
            body->SetTransform(pos,angle);
            // Box2D skips contact refresh for two sleeping bodies. An explicit
            // teleport (including a moved static trigger) must wake the query.
            if (body->GetType()!=b2_staticBody) body->SetAwake(true);
            else for (const auto& [otherId,other] : items) {
                if (other.handle->GetType()==b2_dynamicBody) other.handle->SetAwake(true);
            }
        }
        body->SetGravityScale(b.gravityScale);
        if (body->GetType()!=b2_staticBody) body->SetLinearVelocity(metres(b.velocity));
    }
}
void Physics::Plane::simulate(World& world,std::vector<Contact>& contacts) {
    backend.Step(dt,8,3);
    for (auto* c=backend.GetContactList(); c; c=c->GetNext()) {
        if (!c->IsTouching() || !c->IsEnabled()) continue;
        auto* a=c->GetFixtureA(); auto* b=c->GetFixtureB();
        contacts.push_back({id(a->GetBody()),id(b->GetBody()),a->IsSensor()||b->IsSensor()});
    }
    for (const auto& [name,item] : items) {
        const auto* body = item.handle;
        if (body->GetType()==b2_staticBody) continue;
        auto& e = world.get(name);
        const auto pos = screen(body->GetPosition())-e.body2d->offset;
        e.position.x = pos.x; e.position.y = pos.y;
        if (!e.body2d->lockRotation) e.rotation.z = glm::degrees(body->GetAngle());
        e.body2d->velocity = screen(body->GetLinearVelocity());
    }
}
} // namespace ifscape

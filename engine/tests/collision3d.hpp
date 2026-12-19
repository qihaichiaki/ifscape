// Included in the core test namespace.
void collision3DTests() {
    Physics physics;
    Collision3D query(physics);
    World world;
    world.name="collision";
    const auto sphere=Capsule3D::sphere;
    const auto upright=Capsule3D::standing;
    const Vec3 dx(1,0,0),dy(0,1,0),dz(0,0,1);
    const auto close=[](float a,float b) { return std::abs(a-b)<.0001f; };
    const auto probe=upright({-10,-1,0},.4f,2);
    check(!query.sweep(probe,dx),"no space without bodies");
    rejects([&]{upright({},1,1.5f);},"short capsule");
    rejects([&]{query.sweep(sphere({},0),dx);},"zero radius");
    rejects([&]{query.sweep(probe,Vec3(std::numeric_limits<float>::infinity()));},"invalid displacement");
    rejects([&]{query.overlap(sphere(Vec3(std::numeric_limits<float>::quiet_NaN()),1));},"invalid pose");
    auto& wall=world.create("wall");
    wall.body3d.emplace().size={.02f,6,6};
    wall.body3d->category=2;
    auto& trigger=world.create("note");
    trigger.position.x=-3;
    auto& t=trigger.body3d.emplace();
    t.category=4; t.sensor=true; t.shape="sphere";
    physics.sync(world);
    auto hit=query.sweep(probe,200.f*dx);
    check(hit && hit->id=="wall" && close(hit->distance,9.59f) && close(hit->point.x,-.01f) &&
          close(hit->normal.x,-1) && !hit->depth && !hit->sensor,"sweep does not tunnel through a thin wall");
    const auto both=query.sweepAll(probe,20.f*dx,{"",6,QueryMode::all});
    check(both.size()==2 && both[0].sensor && both[0].id=="note" && close(both[0].distance,6.1f) &&
          both[1].id=="wall","sensor and solid hits in travel order");
    check(!query.sweep(probe,20.f*dx,{"wall"}) && !query.sweep(probe,20.f*dx,{"",4}) &&
          !query.sweep(probe,20.f*dx,{"",2,QueryMode::sensors}),"ignore, category and sensor filters");
    auto ray=physics.raycast(-10.f*dx,dx,20,"",2);
    check(!physics.raycast(-10.f*dx,dx,20,"",4) && ray && ray->id=="wall",
          "ray mask follows volume queries");
    auto inside=query.overlap(upright({0,-1,0},.4f,2));
    check(inside.size()==1 && close(inside[0].depth,.41f) && close(std::abs(inside[0].normal.x),1),
          "penetrating segment uses shortest separating axis");
    auto touching=sphere({-.41f,0,0},.4f);
    check(query.sweep(touching,dx) && !query.sweep(touching,-dx) && !query.sweep(touching,dz) &&
          query.overlap(touching).size()==1,"flush motion proceeds outward and laterally");
    world.destroy("note");
    wall.rotation.y=45;
    wall.body3d->size={2,2,2};
    physics.sync(world);
    hit=query.sweep(probe,20.f*dx);
    check(hit && close(hit->distance,10-.4f-std::sqrt(2.f)) && close(hit->normal.x,-1),
          "round a rotated box edge");
    wall.position.x=30;
    physics.sync(world);
    check(!query.sweep(probe,20.f*dx) && query.sweep(probe,45.f*dx),"broad phase follows translation");
    wall.position.x=0; wall.rotation.y=0;
    physics.sync(world);
    check(!query.sweep(sphere({-5,1.31f,1.31f},.4f),10.f*dx),"rounded corner is not an expanded AABB");
    hit=query.sweep(sphere({-5,1.24f,1.18f},.4f),10.f*dx);
    check(hit && close(hit->distance,4-std::sqrt(.07f)) && close(hit->normal.y,.6f) &&
          close(hit->normal.z,.45f),"vertex contact and normal");
    wall.rotation.z=90;
    wall.body3d->shape="capsule"; wall.body3d->size={1,5,1};
    physics.sync(world);
    hit=query.sweep(upright({0,-2,-10},.5f,4),20.f*dz);
    check(hit && close(hit->distance,9) && close(hit->normal.z,-1),"crossing capsule interiors");
    hit=query.sweep({{-1,0,-10},{1,0,-10},.5f},dz*20.f);
    check(hit && close(hit->distance,9),"parallel capsule axes");
    hit=query.sweep(sphere({2.6f,0,-10},.5f),20.f*dz);
    check(hit && close(hit->distance,9.2f),"capsule end cap");
    world.destroy("wall");
    for (const auto* name:{"z","a","b"}) world.create(name).body3d.emplace().shape="sphere";
    physics.sync(world);
    const auto ties=query.sweepAll(probe,dx*20.f);
    hit=query.sweep(probe,dx*20.f);
    check(ties.size()==3 && ties[0].id=="a" && ties[1].id=="b" && ties[2].id=="z" &&
          hit && hit->id=="a","stable ordering for equal distances");
    for (const auto* name:{"z","a","b"}) world.destroy(name);
    physics.sync(world);
    check(!query.sweep(probe,dx*20.f),"empty index after destroying every collider");
    auto& platform=world.create("platform");
    auto& moving=platform.body3d.emplace();
    moving.type="kinematic"; moving.velocity=120.f*dy;
    std::vector<Contact> contacts;
    physics.step(world,contacts);
    hit=query.sweep(sphere(6.f*dy,.25f),-8.f*dy);
    check(hit && close(hit->distance,3.25f),"queries see the pose after physics integration");
    moving.type="static"; moving.category=4; moving.mask=8; moving.velocity={};
    platform.position={};
    auto& ball=world.create("ball").body3d.emplace();
    ball.type="dynamic"; ball.sensor=true; ball.category=8; ball.mask=1;
    physics.step(world,contacts);
    check(contacts.empty(),"both body masks must agree");
    ball.mask=4;
    physics.step(world,contacts);
    check(contacts.size()==1 && contacts[0].sensor,"runtime mask change takes effect");
    const auto doc=world.toJson();
    check(World::fromJson(doc).get("ball").body3d->mask==4,"category and mask round trip");
    for (const auto* key:{"category","mask"}) for (const auto& bad:Json::parse("[-1,65536,1.5,true,4294967297]")) {
        auto invalid=doc;
        invalid["entities"][0]["body3d"][key]=bad;
        rejects([&]{World::fromJson(invalid);},"invalid collision bit field");
    }
}

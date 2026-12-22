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
    moving.category=0x8000;
    ball.mask=0x8000;
    physics.step(world,contacts);
    hit=query.sweep(probe,20.f*dx,{"",0x8000});
    const auto topRay=physics.raycast({-10,0,0},dx,20,"",0x8000);
    check(contacts.size()==1 && hit && topRay && topRay->id=="platform" && hit->id=="platform" &&
          !query.sweep(probe,20.f*dx,{"",0x7fff}) && !physics.raycast({-10,0,0},dx,20,"",0x7fff),
          "highest category bit survives body filtering, raycasts and sweeps");
    moving.category=4;
    ball.mask=4;
    const auto doc=world.toJson();
    check(World::fromJson(doc).get("ball").body3d->mask==4,"category and mask round trip");
    for (const auto* key:{"category","mask"}) for (const auto& bad:Json::parse("[-1,65536,1.5,true,4294967297]")) {
        auto invalid=doc;
        invalid["entities"][0]["body3d"][key]=bad;
        rejects([&]{World::fromJson(invalid);},"invalid collision bit field");
    }
    world.destroy("ball");
    moving.type="static";
    moving.size={100,1,100};
    platform.position={0,-.5f,0};
    physics.sync(world);
    for (float x:{-43.0247f,-30.f,17.2f,37.6838f}) for (float z:{-18.123f,0.f,32.68f,43.0247f}) {
        const auto feet=upright({x,0,z},.32f,1.75f);
        check(query.overlap(feet).size()==1 && query.sweep(feet,-.15f*dy) &&
              !query.sweep(feet,.15f*dy) && !query.sweep(feet,.1f*dx+.2f*dz),
              "standing on a large surface remains grounded without lateral blocking");
    }
}

void motionContactTests() {
    const auto sphere=Capsule3D::sphere;
    const auto close=[](float a,float b){ return std::abs(a-b)<.0001f; };
    const auto a=sphere({-2,0,0},.25f),b=sphere({2,0,0},.25f);
    const auto crossing=contact3D(a,b,b,a);
    check(crossing && close(crossing->fraction,.4375f) && crossing->normal.x<-.999f &&
          close(crossing->point.x,0) && !crossing->depth,"opposed velocities and time of contact");
    const auto fixed=sphere({0,0,0},.5f);
    const auto grazing=contact3D(sphere({-2,1,0},.5f),sphere({2,1,0},.5f),fixed,fixed);
    check(grazing && std::abs(grazing->fraction-.5f)<.0002f,"grazing point");
    check(!contact3D(sphere({-2,1.01f,0},.5f),sphere({2,1.01f,0},.5f),fixed,fixed),"grazing miss");
    const auto grow=contact3D(a,sphere(a.a,2.75f),fixed,fixed);
    check(grow && close(grow->fraction,.5f),"expanding radius");
    const auto overlap=contact3D(a,b,a,a);
    check(overlap && !overlap->fraction && close(overlap->depth,.5f),"start overlap when moving away");
    check(!contact3D(a,b,fixed,sphere({4,0,0},.5f)),"constant separation");
    const Capsule3D hinge{{0,0,0},{2,0,-3},.05f},end{{0,0,0},{2,0,3},.05f};
    const auto upright=Capsule3D::standing({1,-1,0},.05f,2);
    auto hit=contact3D(hinge,end,upright,upright);
    check(hit && close(hit->fraction,.5f-.1f/(3*std::sqrt(.99f))) && close(hit->point.y,0),
          "rotating blade crosses the middle of a vertical shaft");
    rejects([&]{contact3D(a,b,fixed,sphere({},-1));},"invalid end radius");

    Physics physics;
    World world; world.name="rotor";
    for (auto id:{"near","far","middle"}) {
        auto& body=world.create(id);
        const char key=id[0];
        body.position=Vec3(1,0,key=='n'?-.51f:key=='f'?.49f:0.f);
        auto& shape=body.body3d.emplace();
        shape.shape=key=='n'?"box":key=='f'?"sphere":"capsule";
        shape.size=Vec3(.1f,key=='f'?.1f:1.f,.1f);
        shape.sensor=key=='m';
        body.rotation.y=32;
    }
    physics.sync(world);
    Collision3D query(physics);
    auto all=query.traceAll(hinge,end,{"",65535,QueryMode::all});
    check(all.size()==3 && all[0].id=="near" && all[1].id=="middle" && all[2].id=="far" &&
          all[1].sensor && close(all[1].fraction,hit->fraction) && close(all[1].distance,3*hit->fraction),
          "trace changing endpoints against box, capsule and sphere");
    auto far=query.trace(hinge,end,{"near"});
    check(far && far->id=="far" && far->fraction>.5f,"trace ignore and sensors");
    auto sweep=query.sweep(hinge,end.b-hinge.b,{"",65535,QueryMode::sensors});
    auto parallel=query.trace(hinge,{hinge.a+end.b-hinge.b,end.b,hinge.radius},{"",65535,QueryMode::sensors});
    check(sweep && parallel && close(sweep->fraction,parallel->fraction) && close(sweep->distance,parallel->distance),
          "linear sweeps and pair trace agree");
    rejects([&]{query.trace(hinge,sphere({},0));},"trace validates end");
    // Plant simultaneous interior crossings rather than trusting a fixed
    // number of time samples to spot a much shorter contact interval.
    uint32_t bits=0x43f5e1;
    auto unit=[&]{ bits=1664525u*bits+1013904223u; return float(bits>>8)/16777216.f; };
    auto random=[&] { return Vec3{unit(),unit(),unit()}*20.f-10.f; };
    for (int i=0;i<8000;++i) {
        float t=unit()*.998f+.001f;
        const auto center=random();
        auto pass=[&] {
            auto dir=random(),va=random(),vb=random();
            const auto a=center-dir*unit(),b=center+dir*unit();
            return std::array<Capsule3D,2>{Capsule3D{a-va*t,b-vb*t,.001f+unit()*.027f},
                                          Capsule3D{a+va*(1-t),b+vb*(1-t),.001f+unit()*.027f}};
        };
        auto m=pass(),n=pass();
        auto h=contact3D(m[0],m[1],n[0],n[1]);
        auto reverse=contact3D(n[0],n[1],m[0],m[1]);
        if (!h || h->fraction>t || !reverse || !close(h->fraction,reverse->fraction)) {
            std::cerr<<"i="<<i<<" planted="<<t<<" a="<<(h?h->fraction:-1)<<" b="<<(reverse?reverse->fraction:-1)<<"\n";
            for (const auto& p:{m[0],m[1],n[0],n[1]})
                std::cerr<<p.a.x<<","<<p.a.y<<","<<p.a.z<<" -> "<<p.b.x<<","<<p.b.y<<","<<p.b.z<<" r="<<p.radius<<"\n";
            throw std::runtime_error("fast crossing lost or time asymmetric");
        }
        check(close(h->fraction,reverse->fraction),"symmetric trace time");
    }
}

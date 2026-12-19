// Included in the core test namespace.
void footing3DTests() {
    Footing3D fit;
    FootPose3D boot{"ankle",{0,.92f,0},{0,.49f,.16f},{0,.08f,0},
                    {0,0,-.068f},{0,0,.135f},{0,0,.208f},{.052f,0,0},{}};
    const auto flat=[](Vec2)->std::optional<float> { return 0.f; };
    const auto solve=[&](const FootPose3D& foot,const Footing3D::Ground& ground,Mat4 model=Mat4(1)) {
        fit.solve(model,std::span(&foot,1),ground);
    };
    const auto target=[&]() {
        check(fit.constraints.size()==1,"expected one foot correction");
        const auto& reach=fit.constraints.front();
        check(reach.type=="reach" && reach.node=="ankle" && reach.preserveRotation,"foot preserves toe roll");
        return reach.target;
    };
    const auto near=[](Vec3 a,Vec3 b) { return glm::length(a-b)<.000025f; };

    auto f=boot;
    solve(f,flat);
    check(fit.constraints.empty() && fit.drop==0,"level contact keeps original animation");
    f.tip.y=-.039f;
    solve(f,flat);
    check(near(target(),f.joint+Vec3(0,.039f,0)),"independent toe can correct a raised heel");
    f=boot;
    f.side.y=-.022f;
    solve(f,flat);
    check(near(target(),f.joint+Vec3(0,.022f,0)),"rolled sole tests both edges");
    f=boot;
    for (auto p:{&f.joint,&f.heel,&f.ball,&f.tip}) p->y+=.17f;
    solve(f,flat);
    check(fit.constraints.empty() && fit.drop==0,"airborne foot retains authored clearance");

    Mat4 m(1);
    m[0]={0,0,-2,0}; m[1]={0,2,0,0}; m[2]={2,0,0,0}; m[3]={3,1,-4,1};
    f=boot;
    for (auto p:{&f.hip,&f.knee,&f.joint,&f.heel,&f.ball,&f.tip}) *p=Vec3(m*Vec4(*p,1));
    f.side=Vec3(m*Vec4(f.side,0));
    solve(f,[](Vec2)->std::optional<float>{ return 1.1f; },m);
    check(near(target(),{0,.13f,0}),"world contact to scaled model target");

    f=boot;
    f.hip.y=.97f; f.knee={0,.514f,.029f};
    const auto lower=[](Vec2)->std::optional<float>{ return -.114f; };
    solve(f,lower);
    check(fit.drop>0 && fit.drop<=.02501f,"visual root has a finite fall rate");
    for (int i=0;i<15;++i) solve(f,lower);
    check(fit.drop>.10f && fit.drop<=.12f,"straight leg lowers the visual, not the physics body");
    solve(f,[](Vec2)->std::optional<float>{ return {}; });
    check(fit.constraints.empty() && fit.drop==0,"missing terrain releases both corrections");

    // The same cut across a rotated stair should produce a rotated placement.
    f=boot;
    f.stride=FootStride3D{{0,.07f},{0,1.44f},0};
    const auto stairs=[](Vec2 p)->std::optional<float>{ return p.y>=.113f?.148f:0; };
    solve(f,stairs);
    const auto stair=target();
    check(stair.z>.181f && stair.z<.22f && std::abs(stair.y-.228f)<.0001f,
          "sole slides onto the next tread before landing");
    for (auto p:{&f.hip,&f.knee,&f.joint,&f.heel,&f.ball,&f.tip,&f.side}) std::swap(p->x,p->z);
    f.stride=FootStride3D{{.07f,0},{1.44f,0},0};
    solve(f,[](Vec2 p)->std::optional<float>{return p.x>=.113f?.148f:0;});
    check(near(target(),{stair.z,stair.y,stair.x}),"the stair has no preferred world axis");
    solve(f,[](Vec2 p)->std::optional<float>{ return .28f*p.x; });
    check(std::abs(target().x)<.00001f,"a continuous ramp does not move the step sideways");

    f=boot;
    f.stride=FootStride3D{{0,-.7f},{0,.9f},.5f};
    const auto next=[](Vec2 p)->std::optional<float>{ return p.y>.295f?.15f:0.f; };
    solve(f,next);
    check(target().y>f.joint.y+.08f,"swing clears a riser before the tip hits it");
    f.stride.reset();
    solve(f,next);
    check(fit.constraints.empty(),"no predicted stride leaves distant obstacles alone");

    const auto above=[](Vec2)->std::optional<float>{ return .48f; };
    solve(f,above);
    check(fit.constraints.empty(),"ignore overhead geometry");
    FootingTuning3D band;
    band.floorOffset=.48f;
    f=boot;
    for (auto p:{&f.hip,&f.knee,&f.joint,&f.heel,&f.ball,&f.tip}) p->y+=.48f;
    fit.solve(Mat4(1),std::span(&f,1),above,band);
    check(fit.constraints.empty(),"offset floor reference");
    f=boot;
    f.tip.y=-.09f;
    band={};
    band.maxLift=.032f;
    fit.solve(Mat4(1),std::span(&f,1),flat,band);
    check(near(target(),f.joint+Vec3(0,.032f,0)),"limit local lift for deeply buried boots");

    f=boot;
    f.stride=FootStride3D{{0,.07f},{0,1.44f},0};
    const auto rejected=[&](auto action) {
        try { action(); }
        catch (const std::invalid_argument&) { return true; }
        return false;
    };
    check(rejected([&] { solve(f,flat,Mat4(0)); }),"reject singular footing frame");
    check(rejected([&] { solve(f,[](Vec2)->std::optional<float>{return INFINITY;}); }),
          "reject non-finite ground heights");
    f.stride->swing=1.01f;
    check(rejected([&] { solve(f,flat); }),"reject invalid step progress");
    check(rejected([&] {
        const std::array both{boot,boot};
        fit.solve(Mat4(1),both,flat);
    }),"two contacts may not fight over an ankle");
}

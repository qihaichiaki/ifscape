void constraintTests() {
    using namespace animation;
    Rig rig;
    rig.nodes.resize(5);
    rig.parents = {1, 3, -1, 2, -1};
    rig.nodeNames={{"fingertip",0},{"hand",1},{"shoulder",2},{"elbow",3},{"other",4}};
    rig.nodes[0].parent=1; rig.nodes[0].translation={.13f,0,0};
    rig.nodes[1].parent=3; rig.nodes[1].translation={1,0,0};
    rig.nodes[3].parent=2; rig.nodes[3].translation={1,0,0};
    rig.nodes[4].translation={-5,3,7};
    rig.skins.push_back({{1,3},{Mat4(1),Mat4(1)}});
    rig.hierarchy.build(rig.nodes);
    check(rig.hierarchy.branch(2).size()==4 && rig.hierarchy.branch(3).size()==3,
          "out-of-order joints resolved to contiguous branches");
    Mesh m;
    m.model="assets/arm.glb";
    auto& reach=m.constraints.emplace_back();
    reach.type="reach";
    reach.node="hand";
    reach.pole=Vec3(0,3,0);
    reach.target={1,0,0};
    const auto near=[](Vec3 a,Vec3 b) { return glm::length(a-b)<.000025f; };
    const auto position=[](const Pose& p,size_t i) { return Vec3(p.matrices[i][3]); };
    auto p=rig.evaluate(m);
    rig.ambiguous[1] = {4};
    rejects([&] { rig.evaluate(m); }, "IK must not silently select the first repeated node");
    reach.node = "#1";
    check(rig.evaluate(m).matrices == p.matrices, "an explicit node index selects a repeated name");
    rig.ambiguous.clear();
    rig.parents[1] = -2;
    reach.node = "hand";
    rejects([&] { rig.evaluate(m); }, "a named constraint outside the default scene is inactive too");
    rig.parents[1] = 3;
    check(near(position(p,1),{1,0,0}) && near(position(p,3),{.5f,std::sqrt(.75f),0}),
          "reach solves a triangle with directed pole");
    check(near(position(p,0),{1.13f,0,0}) && near(position(p,4),{-5,3,7}),
          "end rotation preserved, sibling tree untouched");
    reach.offset={.13f,0,0};
    reach.target={-.3f,-.6f,1.2f};
    p=rig.evaluate(m);
    check(near(position(p,0),reach.target) && near(Vec3(p.palettes[0][0][3]),position(p,1)),
          "tool offset and skin palette follow constrained wrist");
    reach.offset=Vec3(0);
    reach.target=Vec3(-4,0,0);
    p=rig.evaluate(m);
    check(near(position(p,1),{-2,0,0}) && near(position(p,0),{-1.87f,0,0}),"antiparallel unreachable target");
    reach.softness=.5f;
    reach.target=Vec3(2,0,0);
    check(std::abs(position(rig.evaluate(m),1).x-(2-.5f/std::exp(1.f)))<.00001f,
          "soft extension starts before the arm straightens");
    reach.softness=0;
    reach.pole.reset();
    // Split the upper segment around a twist and separate the wrist's
    // translation from its rotation. The visible arm is still the same.
    auto split = rig;
    split.nodes.resize(7);
    split.nodes[5].parent = 2;
    split.nodes[5].translation = {.375f, 0, 0};
    split.nodes[3].parent = 5;
    split.nodes[3].translation = {.625f, 0, 0};
    split.nodes[6].parent = 3;
    split.nodes[6].translation = {1, 0, 0};
    split.nodes[1].parent = 6;
    split.nodes[1].translation = Vec3(0);
    split.parents = {1, 6, -1, 5, -1, 2, 3};
    split.hierarchy.build(split.nodes);
    rejects([&] { split.evaluate(m); }, "a co-located helper cannot be the bend pivot");
    Mesh guided = m;
    auto& mapped = guided.constraints.front();
    mapped.root = "shoulder";
    rejects([&] { split.evaluate(guided); }, "incomplete reach pivots");
    for (const auto* invalid : {"other", "fingertip", "#2", "#1", "absent"}) {
        mapped.joint = invalid;
        rejects([&] { split.evaluate(guided); }, "invalid reach ancestry including index aliases");
    }
    mapped.joint = "#3";
    mapped.type = "aim";
    rejects([&] { split.evaluate(guided); }, "aim does not accept reach pivots");
    mapped.type = "reach";
    for (int i=0;i<2100;++i) {
        const auto t=i*.013f;
        reach.target=Vec3(std::cos(t),std::sin(2*t),std::sin(t))*(std::sin(7*t)*2.19f);
        if ((i%4)==0) reach.pole=reach.target;
        else if (i%4==1) reach.pole=Vec3(0,-1,0);
        else reach.pole.reset();
        reach.weight=1;
        p=rig.evaluate(m);
        const auto d=glm::length(reach.target);
        check(near(position(p,1),d>2?reach.target*(2/d):reach.target),"IK reachable distance and target direction");
        reach.weight=float(i%11)/10;
        p=rig.evaluate(m);
        const auto end=position(p,1), mid=position(p,3);
        check(std::abs(glm::length(mid)-1)<.00001f && std::abs(glm::length(end-mid)-1)<.00001f &&
              near(position(p,0)-end,{.13f,0,0}),"partial reach preserves bone lengths and orientation");
        if (i % 7 == 0) {
            const auto twist = glm::angleAxis(t, Vec3(1, 0, 0));
            split.nodes[5].rotation = twist;
            split.nodes[3].rotation = glm::conjugate(twist);
            mapped.target = reach.target;
            mapped.weight = reach.weight;
            mapped.pole = reach.pole;
            const auto solved = split.evaluate(guided);
            check(near(position(solved, 1), end) && near(position(solved, 3), mid) &&
                      near(position(solved, 0), position(p, 0)) && near(position(solved, 5), mid * .375f),
                  "explicit pivots match the original arm across animated helpers");
            check(near(Vec3(solved.matrices[5][1]), glm::mat3(solved.matrices[2]) * (twist * Vec3(0, 1, 0))),
                  "the twist retains its authored local rotation");
        }
    }
    reach.weight=1;
    reach.target={.1f,0,0};
    rig.nodes[3].translation={1.6f,0,0};
    check(near(position(rig.evaluate(m),1),{.6f,0,0}),"short target clamps to difference in lengths");
    rig.nodes[3].translation={1,0,0};
    reach.target={0,1,0};
    reach.pole=Vec3(1,0,0);
    auto& aim=m.constraints.emplace_back();
    aim.node="hand";
    aim.target={0,2,0};
    aim.axis={1,0,0};
    aim.limit=45;
    const float r=.13f*std::sqrt(.5f);
    check(near(position(rig.evaluate(m),0),{r,1+r,0}),"limited local aim follows reach");
    aim.limit=180;
    aim.weight=.5f;
    check(near(position(rig.evaluate(m),0),{r,1+r,0}),"aim weight is angular");
    aim.weight=1;
    aim.target={-4,1,0};
    check(near(position(rig.evaluate(m),0),{-.13f,1,0}),"exact opposite aim direction is finite");
    aim.axis=Vec3(0);
    rejects([&]{rig.evaluate(m);},"zero aim axis");
    m.constraints.resize(1);
    m.constraints[0].node="shoulder";
    rejects([&]{rig.evaluate(m);},"reach without parent");
    m.constraints[0].node="hand";
    rig.nodes[3].translation=Vec3(0);
    rejects([&]{rig.evaluate(m);},"zero length bone");
    rig.nodes[2].parent=0;
    rejects([&]{rig.hierarchy.build(rig.nodes);},"cyclic joint chain");
    std::vector<Node> deep(25000);
    for (size_t i=1;i<deep.size();++i) deep[i-1].parent=int(i);
    rig.hierarchy.build(deep);
    check(rig.hierarchy.branch(24999).size()==25000,"deep imported hierarchy traversed iteratively");

    const auto example = Json::parse(R"({"name":"point","entities":[{"id":"arm","mesh":{"model":"assets/arm.glb",
        "constraints":[{"type":"reach","root":"shoulder","joint":"#3","node":"arm","target":[0,1,0],"pole":[0,0,1]},
                       {"type":"aim","node":"hand","target":[1,1,1]}]}}]})");
    const auto w=World::fromJson(example);
    check(w.get("arm").mesh->constraints==World::fromJson(w.toJson()).get("arm").mesh->constraints,
          "constraints roundtrip including optional pole");
    auto invalid=example;
    invalid["entities"][0]["mesh"]["constraints"][0]["type"]="reachh";
    rejects([&]{World::fromJson(invalid);},"unknown pose type");
}

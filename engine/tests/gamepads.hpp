// Included by core_tests.cpp inside its test namespace.
void gamepadTests() {
    // Exercise the native adapter using GLFW's exact button/axis layout.
    struct State { unsigned char buttons[15]{}; float axes[6]{0,0,0,0,-1,-1}; };
    State device;
    auto scan=[&] {
        return glfwGamepads<State>([&](int id,State* dest) {
            if (id!=7) return false;
            *dest=device;
            return true;
        });
    };
    Input in;
    Gamepads hardware;
    check(!in.gamepad().connected && in.gamepad(4).left==Vec2(0),"missing controller is neutral");
    rejects([&]{in.gamepad(0);},"player zero");
    rejects([&]{in.gamepad(5);},"player five");
    constexpr std::array labels{"A","B","X","Y","LB","RB","BACK","START","GUIDE","LS","RS",
                                "UP","RIGHT","DOWN","LEFT"};
    for (size_t i=0;i<labels.size();++i) {
        const std::string key="PAD:"+std::string(labels[i]);
        device.buttons[i]=1;
        hardware.poll(in,scan());
        check(in.gamepad().connected && in.held(key) && in.pressed(key) &&
              in.toJson()["keys"]==Json::array({key}),"GLFW button mapping");
        in.endFrame();
        hardware.poll(in,scan());
        check(!in.pressed(key) && in.held(key),"gamepad held without repeat");
        device.buttons[i]=0;
        hardware.poll(in,scan());
        check(in.released(key) && !in.held(key),"gamepad release");
        in.endFrame();
    }
    device.axes[0]=.14f; device.axes[1]=-.14f;
    device.axes[2]=.6f; device.axes[3]=0;
    device.axes[4]=-.87f; device.axes[5]=1;
    hardware.poll(in,scan());
    const auto& p=in.gamepad();
    check(p.left==Vec2(0) && p.right==Vec2(.5f,0) && p.lt==0 && p.rt==1 &&
          in.pressed("PAD:RT"),"radial dead zone, orientation, trigger conversion");
    device.axes[0]=1; device.axes[1]=-1;
    device.axes[2]=std::numeric_limits<float>::quiet_NaN();
    device.axes[3]=-.6f; device.axes[5]=.08f;
    in.endFrame();
    hardware.poll(in,scan());
    check(glm::length(p.left)<=1 && glm::length(p.left)>.998f && p.left.x>.7f && p.left.y<-.7f &&
          p.right==Vec2(0,-.5f) && p.rt==.5f && in.held("PAD:RT"),"diagonal limit and trigger hysteresis");
    device.axes[5]=-.1f;
    hardware.poll(in,scan());
    check(in.released("PAD:RT"),"trigger below release threshold");

    device.buttons[0]=1;
    hardware.poll(in,scan());
    in.endFrame();
    in.key("SPACE",true);
    device.buttons[0]=0;
    hardware.poll(in,scan());
    const auto jump=in.action({"SPACE","PAD:A"});
    check(jump.held && !jump.pressed && !jump.released,"keyboard to pad handoff is one logical hold");
    device.buttons[0]=1;
    hardware.poll(in,scan());
    in.clear();
    hardware.suspend();
    check(in.cancelled() && !in.gamepad().connected && !in.released("PAD:A"),"focus cancels controller");
    in.endFrame();
    hardware.poll(in,scan());
    check(p.connected && p.left==Vec2(0) && !in.held("PAD:A"),"refocus suppresses controls until centered");
    device.buttons[1]=1;
    hardware.poll(in,scan());
    check(in.pressed("PAD:B") && !in.held("PAD:A"),"refocus independent controls");
    device={};
    hardware.poll(in,scan());
    in.endFrame();
    device.buttons[0]=1;
    device.axes[0]=.6f;
    auto devices=scan();
    devices[1].connected=1;
    devices[1].buttons=2;
    hardware.poll(in,devices);
    check(in.pressed("PAD:A") && p.left.x==.5f && in.pressed("PAD2:B"),"hotplug preserves existing player");
    in.endFrame();
    devices[7]={};
    hardware.poll(in,devices);
    check(!p.connected && in.released("PAD:A") && in.held("PAD2:B"),"unplug only clears its assigned player");
    devices[4].connected=1;
    hardware.poll(in,devices);
    check(p.connected && in.gamepad(2).connected,"new pad fills a vacant seat");
    devices[4].buttons=1;
    devices[4].lx=.201f;
    devices[4].rt=.65f;
    Json changes=Json::array();
    hardware.poll(in,devices,&changes);
    check(changes.size()==1 && !in.held("PAD:A") && !in.held("PAD:RT"),"Studio sampling queues one event");
    Gamepads::replay(in,changes.front());
    check(p.left.x>0 && p.left.x<.003f && in.held("PAD:A") && in.held("PAD:RT"),
          "replay preserves controls just above the physical dead zone");
    hardware.poll(in,devices,&changes);
    check(changes.size()==1,"unchanged controller omitted from recording");
    in.endFrame();
    devices[4].buttons=2;
    hardware.poll(in,devices);
    const auto shared=in.action({"PAD:A","PAD:B"});
    check(shared.held && !shared.released && !shared.pressed,"one action spans a simultaneous button handoff");
    in.clear();
    in.endFrame();
    hardware.poll(in,devices);
    check(!in.held("PAD:B") && !in.held("PAD:RT") && p.left==Vec2(0),
          "a frame elapsed while the Studio viewport was unfocused");
    devices[4]={};
    devices[8].connected=1;
    devices[8].buttons=1;
    hardware.poll(in,devices);
    check(in.pressed("PAD:A") && in.gamepad(2).connected,"replace one device without renumbering other players");
    Gamepads::replay(in,{{"op","pad"},{"buttons",{"LT","UP"}}});
    check(in.held("PAD:LT") && in.held("PAD:UP") && p.lt==1 && !in.held("PAD:A") && p.rt==0,
          "normalized samples replace the entire state");
    for (const auto& patch:Json::parse(R"([
        {"player":0},{"player":5},{"player":1.5},{"buttons":["jump"]},{"buttons":["A","A"]},
        {"connected":false,"lt":0},{"connected":1},{"right":[0]},{"left":[true,0]},
        {"lt":-0.1},{"rt":1.1},{"buttons":["RT"],"rt":0.8},{"device":"ignored"}
    ])")) {
        auto bad=patch;
        bad["op"]="pad";
        rejects([&]{Gamepads::replay(in,bad);},"reject malformed pad state");
    }
    check(in.held("PAD:UP") && p.lt==1,"bad controller event is atomic");
}

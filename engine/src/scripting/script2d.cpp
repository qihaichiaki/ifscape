#include "script2d.hpp"
#include <ifscape/platform2d.hpp>
#include <ifscape/menu.hpp>
#include <set>
#include <algorithm>
#include <cmath>
#include <stdexcept>

namespace ifscape::script2d {
namespace {
void object(const Json& value, const char* kind) {
    if (!value.is_object()) throw std::invalid_argument(std::string("expected ")+kind+" object");
}
void fields(const Json& value, const char* kind, std::initializer_list<std::string_view> allowed) {
    object(value,kind);
    for (const auto& [name,v] : value.items())
        if (std::find(allowed.begin(),allowed.end(),name)==allowed.end())
            throw std::invalid_argument(std::string("unknown ")+kind+" field '"+name+"'");
}
void list(const Json& v,const char* name) {
    // Lua's plain {} has no array marker. Accept this spelling of an empty list.
    if (!v.is_array() && !(v.is_object() && v.empty()))
        throw std::invalid_argument(std::string("expected ")+name+" array");
}
int count(const Json& j, const char* key, int fallback=0) {
    if (!j.contains(key)) return fallback;
    const auto& n=j.at(key);
    if (n.is_number()) {
        const double value=n.get<double>();
        if (std::abs(value)<=2147483647 && std::trunc(value)==value) return int(value);
    }
    throw std::invalid_argument(std::string("expected integer '")+key+"'");
}
Bounds2D bounds(const Json& r) {
    object(r,"2D bounds");
    return {r.at("x").get<double>(),r.at("y").get<double>(),r.at("w").get<double>(),r.at("h").get<double>()};
}
std::vector<Platform2D> platforms(const Json& j) {
    list(j,"solids");
    std::vector<Platform2D> result;
    result.reserve(j.size());
    for (const auto& r : j) {
        result.push_back({r.at("id").get<std::string>(),bounds(r),r.value("dx",0.),r.value("dy",0.),
                          r.value("oneWay",false)});
    }
    return result;
}
Json motion(Bounds2D b, const Contacts2D& c, const Impacts2D& hits, bool stuck, double correction) {
    Json out={{"x",b.x},{"y",b.y},{"w",b.w},{"h",b.h},{"grounded",c.grounded()},
            {"left",!c.leftId.empty()},{"right",!c.rightId.empty()},{"ceiling",!c.ceilingId.empty()},
            {"floorId",c.floorId},{"leftId",c.leftId},{"rightId",c.rightId},{"ceilingId",c.ceilingId},
            {"oneWayFloor",c.oneWayFloor},{"stuck",stuck},{"correction",correction}};
    if (!hits.leftId.empty()) out["hitLeftId"]=hits.leftId;
    if (!hits.rightId.empty()) out["hitRightId"]=hits.rightId;
    if (!hits.floorId.empty()) out["hitFloorId"]=hits.floorId;
    if (!hits.ceilingId.empty()) out["hitCeilingId"]=hits.ceilingId;
    if (!c.passing.empty()) out["passing"]=c.passing;
    return out;
}
PlatformTuning tuning(const Json& j) {
    fields(j,"platformer tuning",{"speed","accel","brake","airAccel","airBrake","gravity","fall",
           "jump","cut","coyote","buffer","wallSlide","wallJump","wallLock","dashSpeed","dashSteps",
           "dashEnd","dashBuffer","corner","inherit","wallGrace","wallReach","dropSpeed"});
    PlatformTuning t;
    t.speed=j.value("speed",t.speed);
    t.accel=j.value("accel",t.accel);
    t.brake=j.value("brake",t.brake);
    t.airAccel=j.value("airAccel",t.airAccel);
    t.airBrake=j.value("airBrake",t.airBrake);
    t.gravity=j.value("gravity",t.gravity);
    t.fall=j.value("fall",t.fall);
    t.jump=j.value("jump",t.jump);
    t.cut=j.value("cut",t.cut);
    t.coyote=count(j,"coyote",t.coyote);
    t.buffer=count(j,"buffer",t.buffer);
    t.wallSlide=j.value("wallSlide",t.wallSlide);
    t.wallJump=j.value("wallJump",t.wallJump);
    t.wallLock=count(j,"wallLock",t.wallLock);
    t.wallGrace=count(j,"wallGrace",t.wallGrace);
    t.wallReach=j.value("wallReach",t.wallReach);
    t.dashSpeed=j.value("dashSpeed",t.dashSpeed);
    t.dashSteps=count(j,"dashSteps",t.dashSteps);
    t.dashBuffer=count(j,"dashBuffer",t.dashBuffer);
    t.dashEnd=j.value("dashEnd",t.dashEnd);
    t.dropSpeed=j.value("dropSpeed",t.dropSpeed);
    t.corner=count(j,"corner",t.corner);
    t.inherit=j.value("inherit",t.inherit);
    return t;
}
} // namespace

Json menu(const Input& input,const Json& previous,const Json& rows) {
    list(rows,"menu items");
    MenuCursor cursor;
    if (!previous.is_null()) {
        object(previous,"menu cursor");
        cursor.focus=previous.value("focus","");
        cursor.direction=count(previous,"direction");
        cursor.delay=count(previous,"delay");
    }
    std::set<std::string_view> ids;
    std::vector<MenuItem> list;
    list.reserve(rows.size());
    for (const auto& r:rows) {
        fields(r,"menu item",{"id","x","y","w","h","enabled"});
        const auto& name=r.at("id").get_ref<const std::string&>();
        if (!ids.insert(name).second) throw std::invalid_argument("duplicate menu item "+name);
        const auto b=bounds(r);
        if (b.w<0 || b.h<0) throw std::invalid_argument("expected non-negative menu size");
        list.push_back({name,{float(b.x),float(b.y),float(b.w),float(b.h)},r.value("enabled",true)});
    }
    const auto e=cursor.poll(input,list);
    return {{"focus",cursor.focus},{"direction",cursor.direction},{"delay",cursor.delay},
            {"changed",e.changed},{"accepted",e.accepted},{"clicked",e.clicked},
            {"back",e.back},{"adjust",e.adjust}};
}
Json actions(const Input& input, const Json& bindings, bool cancel) {
    object(bindings,"actions");
    Json result={{"cancelled",cancel || input.cancelled()}};
    for (const auto& [key,buttons] : bindings.items()) {
        if (key.empty() || key=="cancelled") throw std::invalid_argument("invalid or reserved action name");
        if (!buttons.is_array() || buttons.empty())
            throw std::invalid_argument("expected nonempty binding list for action '"+key+"'");
        const auto a=input.action(buttons.get<std::vector<std::string>>(),cancel);
        result[key]={{"pressed",a.pressed},{"held",a.held},{"released",a.released}};
    }
    return result;
}
Json move(const Json& body,double dx,double dy,const Json& solids) {
    auto m=move2D(bounds(body),dx,dy,platforms(solids));
    auto value=motion(m.box,m.contacts,m.hits,m.stuck,m.correction);
    value.update({{"blockedX",m.blockedX},{"blockedY",m.blockedY}});
    return value;
}
Json platformer(const Json& state,const Json& actions,const Json& solids,const Json& options) {
    object(actions,"actions");
    auto active=[&](const char* key,const char* edge="held") {
        return actions.contains(key) && actions.at(key).value(edge,false);
    };
    Controls2D in{active("left"),active("right"),active("up"),active("down"),active("jump","pressed"),
                  active("jump"),active("dash","pressed"),actions.value("cancelled",false),active("drop","pressed")};
    Platformer p;
    p.box=bounds(state);
    p.vx=state.value("vx",0.);
    p.vy=state.value("vy",0.);
    p.face=count(state,"face",1);
    p.grace=count(state,"grace");
    p.queued=count(state,"queued");
    p.dashLeft=count(state,"dashLeft");
    p.dashQueued=count(state,"dashQueued");
    p.queuedDashX=count(state,"queuedDashX");
    p.queuedDashY=count(state,"queuedDashY");
    p.lockLeft=count(state,"lockLeft");
    p.wallLeft=count(state,"wallLeft");
    p.wallSide=count(state,"wallSide");
    p.wallId=state.value("wallId","");
    p.dashReady=state.value("dashReady",true);
    p.cutting=state.value("cutting",false);
    if (state.contains("passing")) {
        list(state.at("passing"),"passing");
        for (const auto& id:state.at("passing")) p.contacts.passing.push_back(id.get<std::string>());
    }
    p.step(in,platforms(solids),tuning(options));
    auto out=motion(p.box,p.contacts,p.hits,p.stuck,p.correction);
    out.update({{"vx",p.vx},{"vy",p.vy},{"face",p.face},{"grace",p.grace},{"queued",p.queued},
                {"dashLeft",p.dashLeft},{"lockLeft",p.lockLeft},{"dashReady",p.dashReady},
                {"dashQueued",p.dashQueued},{"queuedDashX",p.queuedDashX},{"queuedDashY",p.queuedDashY},
                {"dashBuffered",p.dashBuffered},{"dropped",p.dropped},{"dropId",p.dropId},
                {"wallLeft",p.wallLeft},{"wallSide",p.wallSide},{"wallId",p.wallId},{"wallAssisted",p.wallAssisted},
                {"cutting",p.cutting},{"jumped",p.jumped},{"landed",p.landed},{"dashed",p.dashed},
                {"canceled",p.canceled},{"reason",p.reason}});
    return out;
}
Json clip(const Json& previous,const std::string& name,const Json& definition,int advance,bool restart) {
    fields(definition,"clip",{"first","frames","steps","loop","events"});
    Clip2D def;
    def.first=count(definition,"first");
    def.frames=count(definition,"frames",1);
    def.steps=count(definition,"steps",1);
    def.loop=definition.value("loop",true);
    if (definition.contains("events")) {
        const auto& events=definition.at("events");
        list(events,"clip events");
        for (const auto& e : events) {
            fields(e,"clip marker",{"step","name"});
            def.events.push_back({count(e,"step",-1),e.at("name").get<std::string>()});
        }
    }
    ClipPlayer cursor;
    if (!previous.is_null()) {
        object(previous,"previous animation");
        cursor.name=previous.value("name","");
        cursor.step=count(previous,"step");
        const int cycle=count(previous,"cycle");
        if (cycle<0) throw std::invalid_argument("expected nonnegative clip cycle");
        cursor.cycle=uint64_t(cycle);
        cursor.done=previous.value("done",false);
        cursor.pending=previous.value("pending",false);
    }
    cursor.advance(name,def,advance,restart);
    return {{"name",cursor.name},{"frame",cursor.frame},{"step",cursor.step},{"cycle",cursor.cycle},
            {"done",cursor.done},{"pending",cursor.pending},{"events",cursor.events}};
}
void lights(UI& ui,Color ambient,const Json& items) {
    list(items,"lights");
    if (items.size()>UI::maxLights) throw std::invalid_argument("light2D allows up to 12 lights per pass");
    std::vector<Light2D> result;
    result.reserve(items.size());
    for (const auto& l:items) {
        fields(l,"light2D",{"x","y","r","ry","color","strength"});
        const auto radius=l.at("r").get<float>();
        result.push_back({{l.at("x").get<float>(),l.at("y").get<float>()},{radius,l.value("ry",radius)},
                          hex(l.value("color","#ffffff")),l.value("strength",1.f)});
    }
    ui.light2D(ambient,result);
}
Json follow(Context& c,const Json& previous,Vec2 target,const Json& room,const Json& options) {
    fields(options,"follow2D",{"smooth","deadX","deadY","leadX","leadY","zoom","snap"});
    Follow2D o;
    o.smooth=options.value("smooth",o.smooth);
    o.deadX=options.value("deadX",0.);
    o.deadY=options.value("deadY",0.);
    o.leadX=options.value("leadX",0.);
    o.leadY=options.value("leadY",0.);
    o.zoom=options.value("zoom",1.);
    o.snap=options.value("snap",false);
    const Vec2 viewport(c.width,c.height);
    std::optional<Camera2D> prior;
    if (!previous.is_null() && !o.snap) {
        object(previous,"previous camera");
        const float zoom=previous.value("zoom",1.f);
        if (zoom<=0) throw std::invalid_argument("expected positive previous camera zoom");
        Vec2 origin(previous.at("x").get<float>(),previous.at("y").get<float>());
        prior=Camera2D{origin+viewport*(.5f/zoom),zoom};
    }
    const auto next=follow2D(prior,target,viewport,bounds(room),o);
    c.world.camera2d=next;
    const auto origin=next.center-viewport*(.5f/next.zoom);
    return {{"x",origin.x},{"y",origin.y},{"zoom",next.zoom}};
}
} // namespace ifscape::script2d

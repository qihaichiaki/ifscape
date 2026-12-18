#include "vale.hpp"

#include <cstdio>

namespace vale {
namespace {
const auto pearl = hex("fff5d6");
const auto gold = hex("ffcf71");
const auto mist = hex("c7e1de");
const auto dark = hex("10293c");
const auto dusk = hex("112b40",.88f);
const auto aqua = hex("8affe0");

std::string clockText(float seconds) {
    const int t = int(seconds*10);
    char out[32];
    std::snprintf(out,sizeof(out),"%02d:%02d.%d",t/600,(t/10)%60,t%10);
    return out;
}
std::string asset(const std::string& name) { return "assets/ui/"+name+".png"; }
void icon(UI& ui, const std::string& name, Vec2 p, float size, Color tint = pearl, float rotation = 0) {
    ui.image(asset(name),{p.x-size*.5f,p.y-size*.5f,size,size},tint,rotation);
}
void circle(UI& ui, Vec2 p, float r, Color tint) {
    ui.rect({p.x-r,p.y-r,2*r,2*r},tint,r);
}
void text(UI& ui, const std::string& value, float x, float y, float size,
          Color tint=pearl, Align align=Align::Left) {
    ui.text(value,{x,y},size,tint,align);
}
void centered(UI& ui, const std::string& value, float x, float y, float size, Color tint=pearl) {
    text(ui,value,x,y,size,tint,Align::Center);
}
void primary(Context& c, Rect bounds, const std::string& label) {
    const bool lit = bounds.contains(c.input.mouse);
    const float h = bounds.h, x = bounds.x+bounds.w*.5f;
    if (lit) bounds.y -= 2;
    const float y = bounds.y+h*.5f;
    c.ui.image(asset("action"),{bounds.x,bounds.y+4,bounds.w,h},hex("081c2b",.58f));
    c.ui.image(asset("action"),bounds);
    if (lit) c.ui.rect({bounds.x+18,bounds.y+6,bounds.w-36,h-12},hex("fff9c4",.24f),14);
    icon(c.ui,"play",{bounds.x+46,y},18,dark);
    centered(c.ui,label,x-7,y-14,25,dark);
    text(c.ui,"ENTER",bounds.x+bounds.w-34,y-8,13,hex("694425"),Align::Right);
}
void secondary(Context& c, Rect bounds, const std::string& label, const std::string& key) {
    const bool lit = bounds.contains(c.input.mouse);
    auto& ui = c.ui;
    const float y = bounds.y+bounds.h*.5f;
    ui.rect({bounds.x+7,bounds.y,bounds.w-14,bounds.h},lit ? hex("245061") : dusk,13);
    icon(ui,"star",{bounds.x+43,y},13,gold);
    centered(ui,label,bounds.x+bounds.w*.5f-7,y-12,21,pearl);
    text(ui,key,bounds.x+bounds.w-34,y-9,15,gold,Align::Right);
}
void panel(UI& ui, Rect r, const std::string& heading) {
    ui.rect({0,0,1280,720},hex("071c30",.48f));
    ui.rect({r.x,r.y+7,r.w,r.h},hex("071523",.36f),24);
    ui.rect(r,hex("d5b97b"),24);
    ui.rect({r.x+2,r.y+2,r.w-4,r.h-4},hex("15354b"),22);
    centered(ui,heading,640,r.y+39,38);
    ui.image(asset("rule"),{492,r.y+82,296,38},gold);
}
void gameOptions(Context& c, bool muted, bool playing) {
    auto& ui = c.ui;
    auto drawButton = [&](Rect r, const char* symbol) {
        const Vec2 center{r.x+r.w*.5f, r.y+r.h*.5f};
        circle(ui,center,r.w*.5f,r.contains(c.input.mouse) ? hex("38627a") : dusk);
        icon(ui,symbol,center,30,pearl);
    };
    drawButton(layout::mute, muted ? "muted" : "audio");
    if (playing) drawButton(layout::pause,"pause");
}
}

void Vale::title(Context& c) const {
    auto& ui = c.ui;
    ui.image(asset("shade"),{0,0,781,720});
    ui.image(asset("title"),{78,94,432,241});
    text(ui,"穿过云海，把失落的风声带回山谷。",95,344,22);
    primary(c,layout::embark,"启程");
    secondary(c,layout::guide,"旅人手册","H");
    if (bestTime > 0) text(ui,"最快旅程  "+clockText(bestTime),98,581,18,gold);
}

void Vale::guide(Context& c) const {
    auto& ui=c.ui;
    panel(ui,{266,92,748,536},"旅人手册");
    centered(ui,"拜访三座风塔，记下你敲响风铃的顺序。",640,222,23);
    centered(ui,"回到云门，按同样的顺序奏响回声。",640,259,23);
    const auto row = [&](float y,const std::string& left,const std::string& right) {
        text(ui,left,332,y,20,gold);
        text(ui,right,594,y,20,mist);
    };
    row(324,"W A S D  或  方向键","移动。按住空格乘风滑翔");
    row(364,"右键拖动  或  Z / X","环视。滚轮拉近，按 C 回正");
    row(404,"E  或  点击操作提示","敲响风铃，或在云门开启合奏");
    row(444,"金羽","触碰后补满风力，试着集齐全部");
    centered(ui,"Esc 暂停    ·    M 开关声音    ·    Tab 显隐界面",640,494,17,mist);
    primary(c,layout::back,"知道了");
}

void Vale::minimap(Context& c) const {
    auto& ui = c.ui;
    const Vec2 center{1161,596};
    const Vec2 origin = islands.front().center;
    constexpr float scale = 2.61f;
    ui.image(asset("compass"),{1066,501,190,190});
    const auto point = [&](Vec2 p) { return center+rotate(p-origin,-yaw)*scale; };
    const auto line = [&](Vec2 a, Vec2 b, float radius, Color color) {
        const float length = glm::length(a-b);
        for (float t=0; t<=length; t+=radius) circle(ui,glm::mix(a,b,t/length),radius,color);
    };
    for (const auto& island : islands) {
        if (island.center != origin) line(center,point(island.center),3.12f,hex("a89169"));
        circle(ui,point(island.center),island.radius*scale,hex("67977d"));
        circle(ui,point(island.center),island.radius*scale-1,hex("416755"));
    }
    const Vec2 north = center+rotate({0,-81},-yaw);
    circle(ui,north,9.5f,dark);
    centered(ui,"N",north.x,north.y-9,15,gold);
    for (const auto& n : notes) {
        const auto p = point(n.center);
        circle(ui,p,10.1f,dark);
        icon(ui,n.lit ? "done" : "bell",p,15,n.lit ? aqua : n.accent);
    }
    const bool ready = order.size()==notes.size();
    icon(ui,"gate",point(gate),ready ? 20.f : 15.f,ready ? gold : mist);
    for (int i = 0; i < featherCount; ++i) {
        const auto& item = c.world.get(featherId(i));
        if (item.visible) circle(ui,point(ground(item.position)),2.54f,gold);
    }
    const Vec2 player = point(ground(c.world.get("player").position));
    icon(ui,"arrow",player,25,pearl,glm::degrees(yaw)-c.world.get("courier").rotation.y);
}

void Vale::waypoints(Context& c) const {
    if (inReach >= 0 || noticeTime > 0) return;
    const Vec2 pos = ground(c.world.get("player").position);
    auto& ui = c.ui;
    const auto marker = [&](Vec2 center, const std::string& label, Color color, bool portal) {
        const auto dist = glm::length(center-pos);
        if (dist<4.19f) return;
        const auto p = c.project(above(center,portal ? 4.8f : 4.2f));
        if (p.z<0 || p.z>1 || p.x<64 || p.x>1216 || p.y>643 || p.y<0) return;
        const float x = p.x, y = std::clamp(p.y-154.f,21.f,245.f);
        if ((x<379 && y<137) || (x>1080 && y<87)) return;
        ui.rect({x-55,y,110,34},dusk,17);
        icon(ui,portal ? "gate" : "bell",{x-36,y+17},22,color);
        centered(ui,label+" "+std::to_string(int(std::round(dist)))+"m",x+11,y+7,17);
    };
    if (order.size()==notes.size()) marker(gate,"云门",gold,true);
    else for (const auto& n : notes) if (!n.lit) marker(n.center,n.title,n.accent,false);
}

void Vale::hud(Context& c) const {
    auto& ui = c.ui;
    const bool ready = order.size()==notes.size();
    waypoints(c);
    minimap(c);
    ui.rect({25,24,287,100},dusk,19);
    text(ui,ready ? "回云门合奏" : "寻回三道风声",45,39,23);
    text(ui,std::to_string(order.size())+" / 3",288,39,23,gold,Align::Right);
    for (int i = 0; i < int(notes.size()); ++i) {
        const auto& n=notes[i];
        const float x=55.f+i*85;
        icon(ui,n.lit ? "done" : "bell",{x,91},25,n.lit ? aqua : n.accent);
        text(ui,n.title,x+15,81,18,n.lit ? aqua : mist);
    }
    ui.rect({25,595,213,97},dusk,18);
    icon(ui,"plume",{57,622},28,gold);
    text(ui,"金羽  "+std::to_string(feathers)+" / "+std::to_string(featherCount),79,610,20);
    icon(ui,"wind",{57,662},28,aqua);
    ui.bar({79,655,135,11},wind,wind<.23f ? gold : aqua,hex("496575"),6);
    if (fall>.17f) centered(ui,"乘云归来",640,537,25);
    else if (inReach >= 0 || (byGate && ready)) {
        const auto& box = layout::action;
        ui.rect(box,box.contains(c.input.mouse) ? hex("317674") : dark,28);
        circle(ui,{box.x+32,box.y+28},18,gold);
        centered(ui,"E",box.x+32,box.y+16,21,dark);
        const std::string label = inReach < 0 ? "在云门合奏" :
            (notes[inReach].lit ? "再听一次" : "敲响") + notes[inReach].title;
        centered(ui,label,box.x+box.w*.55f,box.y+14,24);
    }
    if (noticeTime>0) {
        ui.rect({25,135,287,40},dusk,16);
        centered(ui,notice,168.5f,145,17,gold);
    }
    if (inReach<0 && !(byGate && ready) && (playTime<7.5f || byGate)) {
        const auto note = byGate && !ready ? "敲响三座风塔的铃，再回到云门" :
            "WASD 移动     空格 滑翔     右键 环视     Esc 暂停";
        ui.rect({392,646,496,45},dusk,22);
        centered(ui,note,640,658,18);
    }
}

void Vale::finale(Context& c) const {
    auto& ui=c.ui;
    if (phase==Phase::Won) {
        ui.image(asset("shade"),{0,0,819,720});
        icon(ui,"bell",{124,146},70,gold);
        text(ui,"风归山谷",89,196,71);
        text(ui,feathers==featherCount ? "每一片金羽，都找到了回家的风。" : "三座风塔，终于又听见了彼此。",93,293,23);
        text(ui,"旅程用时    "+clockText(playTime),95,363,23,gold);
        text(ui,"金羽    "+std::to_string(feathers)+" / "+std::to_string(featherCount)+
                "       云朵救援    "+std::to_string(rescues),95,407,21,mist);
        primary(c,layout::replay,"再次启程");
        secondary(c,layout::menu,"返回标题","Esc");
        return;
    }
    panel(ui,{294,104,692,514},"云门合奏");
    centered(ui,"按敲铃的顺序点击风铃，或按数字键演奏",640,229,21,mist);
    for (int i=0;i<3;++i) {
        const float x = 489.f+151*i;
        const auto& entry = notes[order[i]-1];
        ui.rect({x-65,282,130,52}, i<matched ? hex("235d54") : dark,15);
        icon(ui,i<matched ? "done" : "bell",{x-34,308},28,i<matched ? aqua : entry.accent);
        centered(ui,entry.title,x+14,296,21);
        if (i<2) centered(ui,"›",x+75,290,23,gold);
        const auto key = layout::key(i);
        const auto& n = notes[i];
        ui.rect(key,key.contains(c.input.mouse) ? hex("36576b") : dark,17);
        icon(ui,"bell",{key.x+key.w*.5f,key.y+36},47,n.accent);
        centered(ui,std::to_string(i+1)+"   "+n.title,key.x+key.w*.5f,key.y+75,21);
    }
    if (mistakeTime>0) centered(ui,"音符走散了，跟着上方的顺序再试试",640,344,18,gold);
    secondary(c,layout::cancel,"离开","Esc");
}

void Vale::draw(Context& c) {
    if (phase == Phase::Roam && !hudVisible) return;
    if (phase == Phase::Menu) title(c);
    else if (phase == Phase::Guide) guide(c);
    else if (phase == Phase::Roam) hud(c);
    else if (phase == Phase::Paused) {
        panel(c.ui,{329,126,622,483},"在风中小憩");
        centered(c.ui,"沿木桥敲响三座风铃，再到云门合奏",640,253,22);
        centered(c.ui,"WASD 移动    空格 滑翔    E 敲铃",640,299,20,mist);
        centered(c.ui,"右键环视    滚轮缩放    C 回正    Tab 显隐界面",640,338,20,mist);
        centered(c.ui,"旅程用时  "+clockText(playTime),640,385,20,gold);
        primary(c,layout::resume,"继续旅程");
        secondary(c,layout::restart,"返回标题","R");
    } else finale(c);
    gameOptions(c,muted,phase==Phase::Roam);
}
} // namespace vale

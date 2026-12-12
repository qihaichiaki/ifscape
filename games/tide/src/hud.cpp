#include "tide.hpp"
#include <algorithm>
#include <cmath>
#include <cstdio>

namespace tide {
namespace {
const auto ink = hex("#0e3150");
const auto cream = hex("#fff5cd");
const auto gold = hex("#ffda7e");
const auto mint = hex("#96ffdd");
const auto navy = hex("#092442",.88f);

std::string clockText(int ticks) {
    char label[40];
    std::snprintf(label,sizeof(label),"%02d:%02d.%02d",ticks/3600,ticks/60%60,(ticks%60)*100/60);
    return label;
}

void sign(UI& ui, const std::string& key, Rect bounds, Color tint=Color(1),float rotation=0) {
    ui.image("assets/ui/"+key+".png",bounds,tint,rotation);
}

void center(UI& ui,const std::string& text,float x,float y,float size,Color color=cream) {
    ui.text(text,{x,y},size,color,Align::Center);
}

void action(Context& c,Rect area,const std::string& text) {
    const bool hover = area.contains(c.input.mouse);
    if (hover) {
        area.y -= 3;
        c.ui.image("assets/world/bloom.png",{area.x-28,area.y-61,area.w+56,area.h+122},hex("#ffe675",.45f));
    }
    sign(c.ui,"button",area,hover?Color(1):hex("#fff9e7"));
    center(c.ui,text,area.x+area.w*.5f,area.y+area.h*.5f-15,28,ink);
}

void roundButton(Context& c,Rect area,const std::string& icon) {
    const bool hover = area.contains(c.input.mouse);
    c.ui.rect(area,hover ? hex("#267886") : navy,area.w*.5f);
    sign(c.ui,icon,{area.x+5,area.y+5,area.w-10,area.h-10});
}
} // namespace

void Journey::draw(Context& c) {
    if (phase==Phase::Playing && !showHud) return;
    if (phase==Phase::Menu) menu(c);
    else {
        hud(c);
        if (phase!=Phase::Playing) dialog(c);
    }
    roundButton(c,soundButton,muted?"muted":"sound");
}

void Journey::menu(Context& c) const {
    auto& ui = c.ui;
    const float t = tideTime;
    const float bob = std::sin(t*1.8f)*12.f;
    // The portrait faces the calligraphy. Its UVs are mirrored independently
    // of its screen bounds so it stays centered during the bank.
    sign(ui,"vignette",{0,0,1280,720});
    ui.image("assets/world/bloom.png",{489,44,812,626},hex("#6affda",.39f));
    ui.image("assets/world/bloom.png",{630,84,552,520},hex("#ffed99",.47f));
    const auto& actor = *ray->sprite;
    const float u=1.f/actor.columns,v=1.f/actor.rows;
    const Rect uv{(actor.frame%actor.columns+1)*u,actor.frame/actor.columns*v,-u,v};
    ui.image(actor.texture,{601,127+bob,638,415},Color(1),-8.f+2.3f*std::sin(t*1.45f),uv);
    for (int i=0; i<20; ++i) {
        const float theta = .314159f*i+.081f*t;
        const float radius = 229.f+24.f*std::sin(3.1f*i);
        const float x=897.f+radius*1.29f*std::cos(theta);
        const float y=319.f+radius*.93f*std::sin(theta);
        const float r=10.f+6.f*std::cos(t*2.9f+i*1.23f);
        ui.image("assets/world/star.png",{x-r,y-r,2*r,2*r},gold);
    }
    ui.image("assets/world/frame.png",{0,0,1280,720});
    sign(ui,"title",{58,119,548,222.5f});
    const auto count = levels.size()==3 ? std::string("九") : std::to_string(3*levels.size());
    center(ui,"拾起"+count+"颗汐光珠，唤醒沉睡的海月门",332,343,21,cream);
    action(c,playButton,"开始旅程");
    if (best) center(ui,"最快航程   "+clockText(best),332,479,18,mint);
    else center(ui,"按 Enter 或点击出发",332,479,18,mint);

    ui.rect({264,620,752,61},hex("#081e3d",.89f),30);
    auto key = [&](const std::string& label, float x,float w) {
        ui.rect({x,633,w,35},hex("#245974"),9);
        center(ui,label,x+w/2,639,18,cream);
    };
    key("WASD",288,83);
    center(ui,"或方向键游动",449,637,20);
    key("空格",534,67);
    center(ui,"冲刺",641,637,20);
    key("Esc",689,59);
    center(ui,"暂停",787,637,20);
    sign(ui,"mouse",{834,630,40,40});
    center(ui,"按住跟随",929,637,20);
}

void Journey::hud(Context& c) const {
    auto& ui = c.ui;
    const auto& chapter = levels[level];
    if (knockback>0) ui.rect({0,0,1280,720},hex("#ff5050",knockback*.017f));
    if (travelFlash>0) ui.rect({0,0,1280,720},hex("#e9ffdc",travelFlash*.021f));

    ui.rect({20,19,154,49},navy,24);
    for (int i=0; i<3; ++i) {
        const Rect slot{32.f+44.f*i,23,41,41};
        sign(ui,"heart",slot,i<hearts ? Color(1) : hex("#56698a",.69f));
    }
    ui.rect({469,19,342,49},navy,24);
    sign(ui,"wave",{481,26,34,34});
    center(ui,std::to_string(level+1)+" / "+std::to_string(levels.size()),548,33,17,mint);
    center(ui,chapter.name,623,29,23,cream);
    for (int i=0; i<3; ++i) {
        const Rect socket{676.f+39.f*i,25,38,38};
        sign(ui,"gem",socket,i<lights ? Color(1) : hex("#66758f"));
    }
    ui.rect({1002,19,136,49},navy,24);
    sign(ui,"time",{1009,26,34,34});
    center(ui,clockText(ticks),1084,31,18);
    roundButton(c,pauseButton,"pause");

    const bool ready = cooldown==0;
    const int duration = std::clamp(c.config.value("dashFrames",15),1,90);
    const int recharge = std::clamp(c.config.value("dashCooldown",72),duration,600);
    const float ratio = 1.f-cooldown/float(recharge);
    ui.rect(dashButton,dashButton.contains(c.input.mouse) ? hex("#276079") : navy,20);
    sign(ui,"dash",{1146,633,39,39},ready ? Color(1) : hex("#64859c"));
    center(ui,ready?"冲刺":"蓄力",1215,639,19,ready ? cream : mint);
    ui.bar({1152,674,87,5},ratio,ready ? gold : mint,hex("#244863"),2);

    if (hintTime>0) {
        const float opacity = std::min(1.f,hintTime/18.f);
        ui.rect({371,633,538,45},hex("#092442",opacity*.88f),22);
        center(ui,hint,640,643,20,hex("#fff5cd",opacity));
    }

    const Vec2 p = c.worldToScreen(target().position);
    if (p.x<37.f || p.x>1243.f) {
        const bool left = p.x<37;
        const float x=left ? 51.f : 1229.f;
        const float y=std::clamp(p.y,114.f,572.f);
        const float push = 3.f*std::sin(5*tideTime);
        ui.rect({x-33,y-20,66,40},navy,20);
        sign(ui,lights==3?"wave":"gem",{x+(left?-6.f:-31.f),y-18,37,37});
        sign(ui,"arrow",{x+(left?-31-push:-5+push),y-17,34,34},Color(1),left?180.f:0.f);
    }
}

void Journey::dialog(Context& c) const {
    auto& ui=c.ui;
    const bool paused=phase==Phase::Paused;
    const bool won=phase==Phase::Won;
    ui.rect({0,0,1280,720},hex("#061332",.62f));
    sign(ui,"panel",{328,158,624,406});
    sign(ui,paused ? "pause_title" : won ? "win" : "loss",{487,215,306,93});
    if (paused) {
        center(ui,"游戏已暂停   ·   收齐三颗汐光珠后游进光环",640,316,21);
        center(ui,"空格或右键冲刺可避开水母   ·   R 重新开始",640,353,18,mint);
    } else if (won) {
        center(ui,"汐光珠全部归位，海月门再次亮起",640,315,22);
        const std::string rank = hits==0 ? "无伤通关" : "通关用时";
        center(ui,rank+"   "+clockText(ticks)+(newRecord ? "   ·   新纪录" : "   ·   最快 "+clockText(best)),
               640,352,19,mint);
    } else {
        center(ui,"生命耗尽   ·   已拾取 "+std::to_string(level*3+lights)+" 颗汐光珠",640,315,22);
        center(ui,"从「"+levels[level].name+"」重试保留用时   ·   R 从头开始",640,352,18,mint);
    }
    action(c,actionButton,paused ? "继续游动" : won ? "再游一次" : "重试本章");
    ui.button(menuButton,"返回主菜单",18,menuButton.contains(c.input.mouse),
              hex("#133655"),mint,16);
}
} // namespace tide

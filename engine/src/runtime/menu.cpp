#include <ifscape/menu.hpp>
#include <algorithm>
#include <cmath>
#include <stdexcept>

namespace ifscape {
MenuEvent MenuCursor::poll(const Input& in,std::span<const MenuItem> rows) {
    MenuEvent event;
    const auto n=rows.size();
    size_t current=n, first=n;
    for (size_t i=0;i<n;++i) {
        const auto& row=rows[i];
        if (row.id.empty()) throw std::invalid_argument("empty menu item id");
        if (!row.enabled) continue;
        if (row.id==focus) current=i;
        first=std::min(first,i);
    }
    if (current==n) current=first;
    auto select=[&](size_t index) {
        const std::string_view id=index==n?std::string_view{}:rows[index].id;
        event.changed=focus!=id;
        if (event.changed) focus=id;
        return event;
    };
    event.back=!in.cancelled() && (in.pressed("ESCAPE") || in.pressed("PAD:B"));
    if (current==n || in.cancelled() || event.back) {
        direction=delay=0;
        return select(current);
    }
    // The press location survives a cursor move before the next tick.
    // Last drawn (topmost) enabled row wins for overlapping bounds.
    if (in.mousePressed()) for (size_t i=n;i-->0;) {
        if (rows[i].enabled && in.mousePressedIn(rows[i].bounds)) {
            direction=delay=0;
            event.clicked=event.accepted=true;
            return select(i);
        }
    }
    auto key=[&](const char* arrow,const char* letter,const char* pad,bool edge) {
        return edge ? in.pressed(arrow) || in.pressed(letter) || in.pressed(pad)
                    : in.held(arrow) || in.held(letter) || in.held(pad);
    };
    auto digital=[&](bool edge) {
        const int y=int(key("DOWN","S","PAD:DOWN",edge))-key("UP","W","PAD:UP",edge);
        if (y) return y;
        return 2*(int(key("RIGHT","D","PAD:RIGHT",edge))-key("LEFT","A","PAD:LEFT",edge));
    };
    const int edge=digital(true);
    int axis=edge?edge:digital(false);
    if (!axis) {
        const auto stick=in.gamepad().left;
        const bool vertical=std::abs(stick.y)>=std::abs(stick.x);
        const float v=vertical?stick.y:stick.x;
        const int d=(vertical?1:2)*(v<0?-1:1);
        if (std::abs(v)>=(direction==d?.36f:.6f)) axis=d;
    }
    int step=0;
    if (in.wheel!=0) {
        step=in.wheel>0?-1:1;
        direction=delay=0;
    } else if (axis==0) {
        direction=delay=0;
    } else if (edge || direction!=axis) {
        step=direction=axis;
        delay=22;
    } else if (delay<=1) {
        step=axis;
        delay=6;
    } else --delay;
    if (std::abs(step)==1) {
        do current=step>0?(current+1)%n:(current+n-1)%n;
        while (!rows[current].enabled);
    } else if (step) {
        event.adjust=step/2;
    } else if (!axis && in.delta!=Vec2(0)) {
        for (size_t i=n;i-->0;)
            if (rows[i].enabled && rows[i].bounds.contains(in.mouse)) {current=i;break;}
    }
    event.accepted=in.pressed("ENTER") || in.pressed("SPACE") || in.pressed("PAD:A");
    return select(current);
}
} // namespace ifscape

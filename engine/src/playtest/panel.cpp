#include "panel.hpp"
#include "runtime/runtime.hpp"

#include <algorithm>
#include <cmath>
#include <stdexcept>

namespace ifscape {
namespace {
constexpr auto ink="#eff8fa", dim="#a9c4d5", mint="#66f0cf", dark="#0d2031";
constexpr auto panel="#102638", surface="#142c3e", buttonColor="#1d394e";
constexpr auto amber="#ffcd7c";
Rect scale(Rect r,float k) { return {r.x*k,r.y*k,r.w*k,r.h*k}; }
Rect bounds(Vec2 a,Vec2 b) { return {std::min(a.x,b.x),std::min(a.y,b.y),std::abs(a.x-b.x),std::abs(a.y-b.y)}; }
void frame(UI& ui,Rect r,float d,Color color) {
    ui.rect({r.x,r.y,r.w,d},color);
    ui.rect({r.x,r.y+r.h-d,r.w,d},color);
    ui.rect({r.x,r.y+d,d,r.h-2*d},color);
    ui.rect({r.x+r.w-d,r.y+d,d,r.h-2*d},color);
}
void line(UI& ui,Vec2 a,Vec2 b,float width,Color color) {
    const Vec2 d=b-a, mid=(a+b)*.5f;
    const float length=glm::length(d);
    if (length>.01f)
        ui.image("",{mid.x-length*.5f,mid.y-width*.5f,length,width},color,glm::degrees(std::atan2(d.y,d.x)));
}
} // namespace

Playtest::Playtest(Runtime& rt,std::unique_ptr<PlaytestIO> io):rt_(rt),io_(std::move(io)) {
    sessionChanged();
}

uint64_t Playtest::ticks() const { return rt_.recording_?rt_.recording_->elapsed():0; }

Playtest::Layout Playtest::layout() const {
    const auto& c=rt_.context();
    Layout l;
    const float u=l.scale=std::min(c.width/1280.f,c.height/720.f);
    const float w=c.width/u, h=c.height/u;
    auto button=[&](Action a,Rect r,std::string title,bool selected=false,bool primary=false) {
        l.buttons.push_back({a,scale(r,u),std::move(title),selected,primary});
    };
    if (!open_) {
        button(Action::resume,{16,16,slow_?190.f:148.f,40},slow_?"慢放  ×0.25   F8":"共创   F8");
        return l;
    }
    button(Action::resume,{293,26,122,38},"继续   F8",false,true);
    button(Action::step,{423,26,118,38},"单步   F7");
    button(Action::slow,{549,26,140,38},slow_?"常速   F6":"慢放   F6",slow_);
    if (!review_.is_null() && !showReview_) button(Action::review,{w-535,26,123,38},"回看反馈");
    button(Action::file,{w-402,26,151,38},"打开反馈包");
    button(Action::side,{w-243,26,98,38},"换边");
    button(Action::fold,{w-137,26,109,38},folded_?"展开":"收起",folded_);
    const float tools=left_ && !folded_ ? 386.f : 22.f;
    if (showReview_) {
        const bool has=review_.contains("revision");
        button(Action::back,{tools,h-65,114,42},"返回批注");
        button(Action::before,{tools+124,h-65,110,42},"原图",!after_);
        if (has) button(Action::after,{tools+244,h-65,110,42},"修改后",after_);
        button(Action::tryChange,{tools+(has?364:244),h-65,198,42},"从开局重玩到此刻",false,true);
    } else {
        button(Action::select,{tools,h-65,132,42},"拾取对象",tool_==Action::select);
        button(Action::box,{tools+142,h-65,100,42},"画框",tool_==Action::box);
        button(Action::arrow,{tools+252,h-65,100,42},"箭头",tool_==Action::arrow);
        button(Action::undo,{tools+362,h-65,100,42},"撤销");
    }
    if (!folded_) {
        const float x=left_?18:w-362;
        const float y=93, bottom=h-20;
        l.card=scale({x,y,344,bottom-y},u);
        l.details=scale({x+19,y+74,306,bottom-y-361},u);
        l.note=scale({x+19,bottom-225,306,129},u);
        if (showReview_) {
            if (review_.contains("revision")) {
                button(Action::adjust,{x+18,bottom-67,150,46},"继续调整");
                button(Action::accept,{x+176,bottom-67,150,46},"接受修改",false,verified_);
            } else button(Action::back,{x+18,bottom-67,308,46},"返回当前游戏");
        } else button(Action::save,{x+18,bottom-67,308,46},"保存反馈并继续",false,true);
    }
    return l;
}

void Playtest::fields(const Layout& l,bool focus) {
    if (!open_ || folded_) {
        io_->hide(0); io_->hide(1);
        return;
    }
    const auto& c=rt_.context();
    const auto fit=Viewport::fit(rt_.width_,rt_.height_,c.width,c.height);
    auto normalized=[&](Rect r) {
        const float sx=float(fit.width)/c.width, sy=float(fit.height)/c.height;
        return Rect{(fit.x+r.x*sx)/rt_.width_,(fit.y+r.y*sy)/rt_.height_,r.w*sx/rt_.width_,r.h*sy/rt_.height_};
    };
    const float font=l.scale*fit.height/(float(c.height)*rt_.height_);
    io_->show(1,normalized(l.details),16*font);
    if (!showReview_ || review_.contains("revision")) io_->show(0,normalized(l.note),18*font,focus);
    else io_->hide(0);
}

void Playtest::flash(std::string message,double seconds) {
    status_=std::move(message); statusTime_=seconds;
}

void Playtest::setOpen(bool open) {
    if (open!=open_) {
        auto& input=rt_.context().input;
        if (open) {
            previousInput_=input.toJson();
            tool_=Action::select;
        }
        input.clear();
        open_=open;
        drag_.reset();
        resetClock_=true;
    }
    rt_.paused_=open || !rt_.live_->scriptFault.empty();
    if (open) {
        describe();
    } else {
        if (showReview_) compare(false);
        pick_={}; marks_.clear(); drag_.reset();
        io_->hide(0); io_->hide(1);
    }
}

void Playtest::beforeTick() {
    if (!open_) return;
    if (showReview_) compare(false);
    previousInput_=rt_.context().input.toJson();
    if (!marks_.empty() || !pick_.id.empty()) flash("已前进，原位置标记已清除");
    pick_={}; drag_.reset(); marks_.clear();
    describe();
}

void Playtest::trigger(Action action) {
    try {
        switch (action) {
        case Action::resume: setOpen(!open_); break;
        case Action::step:
            if (!open_) setOpen(true);
            rt_.tick();
            break;
        case Action::slow:
            slow_=!slow_;
            if (open_) setOpen(false);
            flash(slow_?"慢放  ×0.25":"已恢复常速",1.8);
            break;
        case Action::select: case Action::box: case Action::arrow:
            tool_=action; drag_.reset(); break;
        case Action::undo:
            if (!marks_.empty()) marks_.pop_back();
            else { pick_={}; describe(); }
            break;
        case Action::side: left_=!left_; break;
        case Action::fold: folded_=!folded_; break;
        case Action::save: save(); break;
        case Action::file: io_->open(); break;
        case Action::back: compare(false); break;
        case Action::before: after_=false; break;
        case Action::after: after_=true; break;
        case Action::tryChange: tryChange(); break;
        case Action::accept: decision(true); break;
        case Action::adjust: decision(false); break;
        case Action::review: compare(true); break;
        }
    } catch (const std::exception& e) {
        flash(e.what(),6);
    }
}

bool Playtest::key(std::string_view name,bool down) {
    if (name=="F8" || name=="F7" || name=="F6") {
        if (down) trigger(name=="F8"?Action::resume:name=="F7"?Action::step:Action::slow);
        return true;
    }
    if (!open_) return false;
    if (name=="ESCAPE" && down) trigger(showReview_?Action::back:Action::resume);
    return true;
}

bool Playtest::move(Vec2 point) {
    point_=point;
    if (drag_) {
        const auto& c=rt_.context();
        drag_->b=glm::clamp(point,Vec2(0),Vec2(c.width,c.height));
    }
    // A button may resume gameplay on press. The following move and release
    // still belong to that same UI gesture, even though the panel is hidden.
    return open_ || swallow_;
}

bool Playtest::button(std::string_view name,bool down) {
    if (name!="LEFT") return open_;
    if (!down) {
        if (drag_ && glm::length(drag_->b-drag_->a)>3) marks_.push_back(*drag_);
        drag_.reset();
        const bool swallow=swallow_;
        swallow_=false;
        return open_ || swallow;
    }
    const auto l=layout();
    for (const auto& b:l.buttons) if (b.bounds.contains(point_)) {
        swallow_=true;
        trigger(b.action);
        return true;
    }
    if (!open_) return false;
    if (showReview_ || l.card.contains(point_) || !rt_.context().screen().contains(point_) || point_.y<79*l.scale)
        return true;
    if (tool_==Action::select) {
        try { select(point_); }
        catch (const std::exception&) { flash("无法拾取此处，请换一个位置"); }
    } else if (marks_.size()<64) drag_=Mark{tool_,point_,point_};
    else flash("单条反馈最多保留 64 个标记");
    return true;
}

void Playtest::blur() {
    drag_.reset(); swallow_=false;
}

void Playtest::select(Vec2 position) {
    pick_=rt_.live_->graphics->pick(rt_.context(),position,rt_.width_,rt_.height_);
    describe();
    if (pick_.id.empty()) flash("此处没有可拾取的实体",2);
}

double Playtest::service(double seconds) {
    statusTime_=std::max(0.,statusTime_-seconds);
    try {
        auto imported=io_->poll();
        if (!imported.empty()) load(std::move(imported));
    } catch (const std::exception& e) { flash(e.what(),6); }
    if (resetClock_) { resetClock_=false; return 0; }
    return seconds*(slow_?.25:1.);
}

void Playtest::drawMark(const Mark& mark,float u) {
    auto& ui=rt_.context().ui;
    const auto a=mark.a,b=mark.b;
    if (mark.type==Action::box) {
        auto r=bounds(a,b);
        frame(ui,r.inset(-1*u,-1*u),5*u,hex(dark,.80f));
        frame(ui,r,3*u,hex(amber));
    } else if (glm::length(b-a)>1) {
        const auto f=glm::normalize(b-a), n=Vec2(-f.y,f.x);
        const float size=std::min(18*u,glm::length(b-a)*.5f);
        for (int pass=0;pass<2;++pass) {
            auto color=pass?hex(amber):hex(dark,.80f);
            const float thickness=(pass?4:7)*u;
            line(ui,a,b,thickness,color);
            line(ui,b,b-(f+n*.55f)*size,thickness,color);
            line(ui,b,b-(f-n*.55f)*size,thickness,color);
        }
    }
}

void Playtest::draw() {
    auto& c=rt_.context();
    auto& ui=c.ui;
    const Layout l=layout();
    const float u=l.scale, w=c.width/u, h=c.height/u;
    auto label=[&](std::string s,float x,float y,float size,const char* color,Align align=Align::Left) {
        ui.text(s,{x*u,y*u},size*u,hex(color),align);
    };
    if (open_) {
        if (showReview_) {
            reviewTextures();
            ui.rect(c.screen(),hex(dark));
            auto image=c.screen();
            if (!after_) {
                const auto& anchor=review_.at("anchor");
                const auto& size=anchor.at("viewport");
                const auto& fit=anchor.at("fit");
                const float xScale=c.width/fit.at(2).get<float>(), yScale=c.height/fit.at(3).get<float>();
                image={-fit.at(0).get<float>()*xScale,-fit.at(1).get<float>()*yScale,
                       size.at(0).get<float>()*xScale,size.at(1).get<float>()*yScale};
            }
            ui.image(after_?":review-after":":review-before",image);
            if (!after_ && !review_.at("selection").is_null()) {
                const auto& b=review_.at("selection").at("bounds");
                const auto& size=review_.at("anchor").at("design");
                const float sx=c.width/size.at(0).get<float>(), sy=c.height/size.at(1).get<float>();
                const Rect r={b[0].get<float>()*sx,b[1].get<float>()*sy,
                              b[2].get<float>()*sx,b[3].get<float>()*sy};
                frame(ui,r.inset(-5*u,-5*u),3*u,hex(mint));
            }
            for (const auto& item:review_.at("marks")) {
                auto at=[&](const auto& point) {
                    const auto& d=review_.at("anchor").at("design");
                    return Vec2(point[0].template get<float>()*c.width/d[0].get<float>(),
                                point[1].template get<float>()*c.height/d[1].get<float>());
                };
                drawMark({item["kind"]=="arrow"?Action::arrow:Action::box,at(item.at("from")),at(item.at("to"))},u);
            }
        } else {
            if (!pick_.id.empty()) {
                const auto r=pick_.bounds.inset(-5*u,-5*u);
                ui.rect(r,hex(mint,.10f),2*u);
                frame(ui,r,3*u,hex(mint));
            }
            for (const auto& mark:marks_) drawMark(mark,u);
            if (drag_) drawMark(*drag_,u);
        }
        ui.rect(scale({16,14,w-32,62},u),hex(dark,.97f),16*u);
        ui.rect(scale({33,32,5,26},u),hex(mint),2*u);
        ui.rect(scale({42,32,5,26},u),hex(mint),2*u);
        label("共创",61,31,22,ink);
        if (showReview_) {
            const auto& stamp=after_?review_.at("revision").at("snapshot"):review_.at("anchor");
            label("标记帧 "+stamp.at("frame").dump(),124,34,16,dim);
        } else label("帧 "+std::to_string(c.frame)+"   共 "+std::to_string(ticks()),124,34,16,dim);
        const auto x=left_ && !folded_?374.f:10.f;
        ui.rect(scale({x,h-76,showReview_?(review_.contains("revision")?586.f:466.f):486.f,64},u),
                hex(dark,.96f),16*u);
        if (!folded_) {
            ui.rect(l.card,hex(panel,.98f),19*u);
            const float X=l.card.x/u, Y=l.card.y/u, bottom=h-20;
            label(showReview_?(after_?"修改后":"原始反馈"):(pick_.id.empty()?"拾取对象":"已选对象"),X+20,Y+19,22,ink);
            label(showReview_?(verified_?"已重玩":"复验"):"批注",X+319,Y+24,16,mint,Align::Right);
            ui.rect(l.details.inset(-6*u,-7*u),hex(surface),9*u);
            const bool canWrite=!showReview_ || review_.contains("revision");
            label(showReview_?(canWrite?"复验意见":"原始反馈已保留"):"这一刻，你想改什么？",X+20,bottom-268,18,ink);
            if (canWrite) {
                ui.rect(l.note.inset(-7*u,-8*u),hex("#27495b"),9*u);
                ui.rect(l.note.inset(-6*u,-7*u),hex(surface),8*u);
            } else label("在修改版中打开提案后可复验",X+20,bottom-214,16,dim);
        }
        fields(l);
    }
    for (const auto& button:l.buttons) {
        const auto r=button.bounds;
        const bool hover=r.contains(point_), active=button.selected || button.primary;
        auto fill=hex(button.primary?(hover?"#a0ffe0":mint):button.selected?"#265b60":hover?"#2d4c62":open_?buttonColor:dark,
                      open_?1.f:.93f);
        ui.rect(r,fill,(open_?10.f:20.f)*u);
        if (!open_) ui.rect({r.x+15*u,r.y+15*u,10*u,10*u},hex(mint),5*u);
        ui.text(button.label,{r.x+r.w*.5f+(open_?0:6*u),r.y+(r.h-20*u)*.5f},17*u,
                hex(button.primary?dark:active?mint:ink),Align::Center);
    }
    if (statusTime_>0 && !status_.empty()) {
        const float Y=open_?87.f:18.f;
        ui.rect(scale({w*.5f-255,Y,510,40},u),hex(dark,.97f),12*u);
        label(status_,w*.5f,Y+9,17,mint,Align::Center);
    }
}

Json Playtest::inspect() const {
    auto l=layout();
    Json widgets=Json::array();
    for (const auto& b:l.buttons) {
        const auto& r=b.bounds;
        widgets.push_back({{"label",b.label},{"bounds",{r.x,r.y,r.w,r.h}}});
    }
    return {{"open",open_},{"rate",slow_?.25:1.},{"ticks",ticks()},{"selected",pick_.id},{"marks",marks_.size()},
            {"review",showReview_},{"verified",verified_},{"after",after_},{"lastSaved",lastSaved_},
            {"status",status_},{"buttons",widgets},{"folded",folded_}};
}
} // namespace ifscape

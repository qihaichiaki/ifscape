#include <ifscape/ifscape.hpp>
#include "gamepads.hpp"
#ifndef IFSCAPE_RELEASE
#include "replay/recording.hpp"
#endif
#include <algorithm>
#include <cmath>
#include <stdexcept>

namespace ifscape {
Rect Rect::inset(float horizontal,float vertical) const {
    horizontal=std::min(horizontal,w*.5f); vertical=std::min(vertical,h*.5f);
    return {x+horizontal,y+vertical,w-2*horizontal,h-2*vertical};
}
Rect Rect::anchor(Vec2 fraction,Vec2 size,Vec2 offset) const {
    const Vec2 p=at(fraction)-size*fraction+offset;
    return {p.x,p.y,size.x,size.y};
}
Rect Rect::column(int index,int count,float gap) const {
    if (index<0 || index>=count || gap<0 || gap*(count-1)>w)
        throw std::invalid_argument("invalid UI column or gap");
    const float unit=(w-gap*(count-1))/count;
    return {x+index*(unit+gap),y,unit,h};
}
Rect Rect::row(int index,int count,float gap) const {
    if (index<0 || index>=count || gap<0 || gap*(count-1)>h)
        throw std::invalid_argument("invalid UI row or gap");
    const float unit=(h-gap*(count-1))/count;
    return {x,y+index*(unit+gap),w,unit};
}

Input::Key Input::read(const Keys& keys,std::string_view name) {
    const auto it = keys.find(name);
    return it == keys.end() ? Key{} : it->second;
}
Action Input::action(const std::vector<std::string>& bindings,bool cancel) const {
    Action result;
    result.cancelled = cancelled_ || cancel;
    if (result.cancelled) return result;
    std::set<std::string_view> names;
    int heldCount = 0;
    for (const auto& name : bindings) {
        if (name.empty() || name=="MOUSE:") throw std::invalid_argument("empty action binding");
        if (!names.insert(name).second) continue;
        heldCount += name.starts_with("MOUSE:") ? mouseHeld(std::string_view(name).substr(6)) : held(name);
    }
    result.held = heldCount>0;
    // Walk transitions backwards from the final physical state. This also
    // handles two different bindings changing during the same tick.
    for (auto i=edges_.rbegin(); i!=edges_.rend(); ++i) {
        if (!names.contains(i->name)) continue;
        if (i->down) {
            if (--heldCount==0) result.pressed = true;
        } else if (heldCount++==0) result.released = true;
    }
    return result;
}
void Input::set(Keys& keys,std::string_view name,bool down) {
    auto& key = keys[std::string(name)];
    if (down == key.held) return;
    key.held = down;
    (down ? key.pressed : key.released) = true;
}
void Input::key(std::string_view name,bool down) {
    physicalKey(name,0,down);
}
void Input::physicalKey(std::string_view name,int source,bool down) {
    changeKey(name,source,down,true);
}
void Input::changeKey(std::string_view name,int source,bool down,bool record) {
    bool changed;
    if (down) {
        auto& sources=sources_[std::string(name)];
        if (!sources.insert(source).second) return;
        changed=sources.size()==1;
        // A synthetic key/tap may hold PAD:A independently of a physical
        // pad. Preserve both sources in the recording, but one gameplay edge.
        record=record && (changed || (sources.size()==2 && sources.contains(Gamepads::keySource)));
    } else {
        auto it=sources_.find(name);
        if (it==sources_.end() || !it->second.erase(source)) return;
        changed=it->second.empty();
        record=record && (changed || (it->second.size()==1 && it->second.contains(Gamepads::keySource)));
        if (changed) sources_.erase(it);
    }
#ifndef IFSCAPE_RELEASE
    if (record && recording_) recording_->push({{"op","key"},{"key",std::string(name)},{"down",down}});
#else
    (void)record;
#endif
    if (!changed) return;
    edges_.push_back({std::string(name),down});
    set(keys_,name,down);
}
void Input::button(std::string_view name,bool down) {
    if (down==mouseHeld(name)) return;
    if (down) presses_.push_back({std::string(name),mouse});
#ifndef IFSCAPE_RELEASE
    if (recording_)
        recording_->push({{"op","mouse"},{"x",mouse.x},{"y",mouse.y},{"button",std::string(name)},{"down",down}});
#endif
    edges_.push_back({"MOUSE:"+std::string(name),down});
    set(buttons_,name,down);
}
bool Input::held(std::string_view k) const { return read(keys_,k).held; }
bool Input::pressed(std::string_view k) const { return read(keys_,k).pressed; }
bool Input::released(std::string_view k) const { return read(keys_,k).released; }
bool Input::mouseHeld(std::string_view k) const { return read(buttons_,k).held; }
bool Input::mousePressed(std::string_view k) const { return read(buttons_,k).pressed; }
bool Input::mousePressedIn(Rect bounds,std::string_view button) const {
    return std::any_of(presses_.begin(), presses_.end(), [&](const MousePress& press) {
        return press.button == button && bounds.contains(press.position);
    });
}
bool Input::mouseReleased(std::string_view k) const { return read(buttons_,k).released; }
Vec2 Input::drag(std::string_view k) const { return read(buttons_,k).motion; }
void Input::move(Vec2 point) {
#ifndef IFSCAPE_RELEASE
    if (recording_ && point!=mouse) recording_->push({{"op","mouse"},{"x",point.x},{"y",point.y}});
#endif
    const auto movement=point-mouse;
    for (auto& [name,button]:buttons_) if (button.held) button.motion+=movement;
    delta+=movement;
    mouse=point;
}
void Input::scroll(float distance) {
#ifndef IFSCAPE_RELEASE
    if (recording_ && distance!=0) recording_->push({{"op","mouse"},{"x",mouse.x},{"y",mouse.y},{"wheel",distance}});
#endif
    wheel+=distance;
}
Json Input::toJson() const {
    Json result={{"mouse",{mouse.x,mouse.y}},{"delta",{delta.x,delta.y}},{"wheel",wheel},
                 {"keys",Json::array()},{"buttons",Json::array()},{"drag",Json::object()}};
    for (const auto& [name,key]:keys_) if (key.held) result["keys"].push_back(name);
    for (size_t i=0;i<pads_.size();++i)
        if (pads_[i].connected) result["gamepads"][std::to_string(i+1)]=pads_[i].toJson();
    for (const auto& press:presses_)
        result["presses"].push_back({{"button", press.button}, {"position", {press.position.x, press.position.y}}});
    for (const auto& [name,key]:buttons_) {
        if (key.held) result["buttons"].push_back(name);
        if (key.motion!=Vec2(0)) result["drag"][name]={key.motion.x,key.motion.y};
    }
    return result;
}
void Input::endFrame() {
    edges_.clear();
    cancelled_ = false;
    presses_.clear();
    for (auto* source : {&keys_,&buttons_})
        for (auto& [name,key] : *source) {
            key.pressed = key.released = false;
            key.motion=Vec2(0);
        }
    delta = Vec2(0); wheel = 0;
}
void Input::clear() {
#ifndef IFSCAPE_RELEASE
    if (recording_) recording_->push({{"op","clear"}});
#endif
    edges_.clear();
    cancelled_ = true;
    pads_={};
    sources_.clear(); keys_.clear(); buttons_.clear(); presses_.clear(); delta = Vec2(0); wheel = 0;
}

void UI::image(const std::string& file,Rect r,Color tint,float degrees,Rect uv,float flash) {
    if (!(flash>=0 && flash<=1)) throw std::invalid_argument("image flash must be in [0,1]");
    commands_.push_back({Command::Image,file,r,uv,tint,degrees,Align::Left,1,1,flash});
}
void UI::sprite(const std::string& file,Rect bounds,int frame,int columns,int rows,
                bool flipX,Color tint,float degrees,bool flipY,float flash) {
    if (columns<1 || rows<1 || frame<0 || frame/columns>=rows)
        throw std::invalid_argument("sprite frame outside atlas grid");
    const float w=1.f/columns, h=1.f/rows;
    Rect uv{(frame%columns+int(flipX))*w,(frame/columns+int(flipY))*h,flipX?-w:w,flipY?-h:h};
    if (!(flash>=0 && flash<=1)) throw std::invalid_argument("sprite flash must be in [0,1]");
    commands_.push_back({Command::Image,file,bounds,uv,tint,degrees,Align::Left,columns,rows,flash});
}
void UI::rect(Rect r,Color tint,float radius) {
    if (r.w>0 && r.h>0) commands_.push_back({Command::Box,{},r,{},tint,std::clamp(radius,0.f,.5f*std::min(r.w,r.h))});
}
void UI::gradient(Rect r,Color from,Color to,bool horizontal,float radius) {
    if (!(r.w>0 && r.h>0)) return;
    Command cmd{Command::Gradient,{},r,{},from,std::clamp(radius,0.f,.5f*std::min(r.w,r.h))};
    cmd.endTint=to;
    cmd.horizontal=horizontal;
    commands_.push_back(std::move(cmd));
}
void UI::line(Vec2 from,Vec2 to,float thickness,Color tint) {
    if (!(thickness>0)) return;
    const Vec2 center=(from+to)*.5f;
    const float radius=thickness*.5f,length=glm::distance(from,to);
    const float h=thickness+3.f,w=h+length;
    Command cmd{Command::Stroke,{},{center.x-w*.5f,center.y-h*.5f,w,h},{radius,length*.5f,0,0},tint,-6};
    if (length>0) cmd.rotation=glm::degrees(std::atan2(to.y-from.y,to.x-from.x));
    commands_.push_back(std::move(cmd));
}
void UI::arc(Vec2 center,float radius,float start,float sweep,float thickness,Color tint) {
    if (!(thickness>0 && radius>0 && std::abs(sweep)>0)) return;
    sweep=std::clamp(sweep,-360.f,360.f);
    const float half=radius+thickness*.5f+1.5f;
    Command cmd{Command::Stroke,{},{center.x-half,center.y-half,half*2,half*2},
                {thickness*.5f,glm::radians(std::abs(sweep)*.5f),0,0},tint,-5};
    cmd.rotation=start+sweep*.5f;
    commands_.push_back(std::move(cmd));
}
void UI::glow(Rect r,Color tint) {
    if (r.w>0 && r.h>0) commands_.push_back({Command::Box,{},r,{},tint,-2.f});
}
void UI::light2D(Color ambient,const std::vector<Light2D>& lights) {
    auto color=[](Color c) {
        for (int i=0;i<4;++i) if (!(c[i]>=0 && c[i]<=1))
            throw std::invalid_argument("light2D color channels must be in [0,1]");
    };
    if (lights.size()>maxLights) throw std::invalid_argument("light2D allows up to 12 lights per pass");
    color(ambient);
    for (const auto& light:lights) {
        color(light.color);
        if (!(light.strength>=0 && light.strength<=4))
            throw std::invalid_argument("light2D strength must be in [0,4]");
        for (int i=0;i<2;++i) {
            if (!(std::abs(light.center[i])<=1e9f && light.radius[i]>=.001f && light.radius[i]<=1e9f))
                throw std::invalid_argument("light2D needs a finite center and positive radii");
        }
    }
    Command command{Command::Lighting,{},{},{},ambient,0};
    command.firstLight=lights_.size();
    command.lightCount=lights.size();
    lights_.insert(lights_.end(),lights.begin(),lights.end());
    commands_.push_back(std::move(command));
}
void UI::text(const std::string& s,Vec2 p,float size,Color tint,Align align,float tracking) {
    if (s.empty() || !(size>0)) return;
    Command cmd{Command::Text,s,{p.x,p.y,0,0},{},tint,size,align};
    cmd.tracking=tracking;
    commands_.push_back(std::move(cmd));
}
void UI::bar(Rect r,float ratio,Color fill,Color track,float radius) {
    rect(r,track,radius);
    r.w *= glm::clamp(ratio,0.f,1.f);
    rect(r,fill,radius);
}
void UI::button(Rect r,const std::string& label,float size,bool hover,Color fill,Color ink,float radius) {
    if (hover) fill = glm::mix(fill,Color(1,1,1,fill.a),.16f);
    rect(r,fill,radius);
    text(label,{r.x+.5f*r.w,r.y+.5f*(r.h-size)},size,ink,Align::Center);
}

Context::Context(Audio& backend) : audio(backend) {}
void Context::reseed(uint32_t value) { seed = value; rng_ = value ? value : 0xa3335142u; }
float Context::random(float low,float high) {
    // Explicit xorshift32 and 24-bit fraction avoid platform-specific distributions.
    rng_ ^= rng_<<13; rng_ ^= rng_>>17; rng_ ^= rng_<<5;
    return low + (high-low)*(float(rng_>>8)/16777216.f);
}
bool Context::touching(std::string_view a,std::string_view b) const {
    return std::any_of(contacts.begin(),contacts.end(),[&](const Contact& c) {
        return (c.a==a && c.b==b) || (c.a==b && c.b==a);
    });
}
Vec3 Context::project(Vec3 p) const {
    Vec4 v = world.camera3d.matrix(float(width)/height) * Vec4(p,1);
    if (v.w<=0) return {0,0,-1};
    return {(v.x/v.w+1)*width*.5f,(1-v.y/v.w)*height*.5f,(v.z/v.w+1)*.5f};
}
Vec2 Context::screenToWorld(Vec2 p) const {
    return (p-Vec2(width,height)*.5f)/world.camera2d.zoom + world.camera2d.center;
}
Vec2 Context::worldToScreen(Vec2 p) const {
    return (p-world.camera2d.center)*world.camera2d.zoom + Vec2(width,height)*.5f;
}
void Particle::advance(float seconds) {
    const double next = double(age) + ageRemainder + seconds;
    age = float(next);
    ageRemainder = float(next - age);
    velocity+=acceleration*seconds;
    if (drag>0) velocity*=std::exp(-drag*seconds);
    position+=velocity*seconds;
    rotation+=spin*seconds;
    if (!model.empty()) angles+=angularVelocity*seconds;
}
void Context::emit(const Particle& p) {
    if (p.life>0 && particles.size()<16384) particles.push_back(p);
}
static void appendStrip(Context& ctx,std::string id,const TrailSample& sample) {
    const auto finite=[](auto v){return std::isfinite(glm::dot(v,v));};
    if (id.empty() || id.size()>256 || !(sample.width>=0 && sample.width<=10000 && sample.life>0 &&
        sample.life<=30 && sample.glow>=0 && sample.glow<=1024) || !finite(sample.point) ||
        !finite(sample.color) || (sample.base && (!finite(*sample.base) || !finite(sample.baseColor))))
        throw std::invalid_argument("trail or ribbon needs an id, finite vectors, width 0..10000, life (0,30] and glow 0..1024");
    auto& trails=ctx.trails;
    if (trails.size()>=512 && !trails.contains(id)) return;
    auto& points=trails[std::move(id)];
    if (!points.empty() && points.back().base.has_value()!=sample.base.has_value()) points.clear();
    if (!points.empty() && points.back().age==0) points.back()=sample;
    else points.push_back(sample);
}
void Context::trail(std::string id,Vec3 point,Color color,float stripWidth,float life,float glow) {
    appendStrip(*this,std::move(id),{point,color,stripWidth,life,glow});
}
void Context::ribbon(std::string id,Vec3 base,Vec3 tip,Color low,Color high,float life,float glow) {
    appendStrip(*this,std::move(id),{tip,high,glm::length(tip-base),life,glow,0,base,low});
}
void Context::post(std::string type,Json data) { events.push_back({std::move(type),std::move(data)}); }
bool Context::playOnce(std::string group,const std::string& file,float volume,float pan,float rate,AudioMix mix) {
    if (group.empty() || group.size()>256)
        throw std::invalid_argument("playOnce needs a group of 1..256 bytes");
    if (playedThisStep_.contains(group)) return false;
    audio.play(file,volume,pan,rate,mix);
    playedThisStep_.insert(std::move(group));
    return true;
}
float Context::soundOcclusion(Vec3 source,float radius,const std::string& ignore,uint16_t mask) const {
    const auto& camera=world.camera3d;
    const Vec3 path=source-camera.eye;
    const float distance=glm::length(path);
    if (!std::isfinite(distance) || !(radius>=0 && std::isfinite(radius)))
        throw std::invalid_argument("sound occlusion expects finite positions and a nonnegative radius");
    if (distance<=.002f || !mask || !session_) return 0;
    const auto blocked=[&](Vec3 direction) {
        return bool(raycast(camera.eye,direction,glm::length(direction)-.001f,ignore,mask));
    };
    const bool centre=blocked(path);
    if (!radius) return centre ? 1.f : 0.f;
    Vec3 side=glm::cross(path,camera.up);
    if (!(glm::length(side)>1e-6f))
        side=glm::cross(path,std::abs(path.x)<.8f*distance ? Vec3(1,0,0) : Vec3(0,0,1));
    side=glm::normalize(side)*std::min(radius,distance*.5f);
    return (2*int(centre)+int(blocked(path+side))+int(blocked(path-side)))*.25f;
}
void Context::region(std::string id,Rect bounds,int layer) {
    if (id.empty() || id.size()>256 || !(bounds.w>0 && bounds.h>0) ||
        !std::isfinite(bounds.x) || !std::isfinite(bounds.y) ||
        !std::isfinite(bounds.w) || !std::isfinite(bounds.h))
        throw std::invalid_argument("region needs a stable id and a finite positive screen rectangle");
#ifndef IFSCAPE_RELEASE
    const float x=std::max(0.f,bounds.x), y=std::max(0.f,bounds.y);
    const float w=std::min(float(width),bounds.x+bounds.w)-x, h=std::min(float(height),bounds.y+bounds.h)-y;
    if (w<=0 || h<=0) return;
    if (regions_.size()>=4096) throw std::length_error("too many screen regions in one tick");
    if (world.find(id) || regions_.contains(id))
        throw std::invalid_argument("region id must be unique and distinct from scene entities: "+id);
    regions_.emplace(std::move(id),ScreenRegion{{x,y,w,h},layer,int(regions_.size())});
#else
    (void)layer;
#endif
}
} // namespace ifscape

#include <ifscape/platform2d.hpp>
#include <algorithm>
#include <cmath>
#include <limits>
#include <stdexcept>

namespace ifscape {
void ClipPlayer::advance(std::string_view action, const Clip2D& clip, int ticks, bool restart) {
    // Use integer, half-open frame intervals. Never sample the render clock.
    if (action.empty() || clip.first<0 || clip.frames<1 || clip.steps<1 ||
        clip.first>std::numeric_limits<int>::max()-clip.frames ||
        clip.frames>std::numeric_limits<int>::max()/clip.steps)
        throw std::invalid_argument("invalid clip name, first, frames or steps");
    const int duration = clip.frames*clip.steps;
    if (ticks<0 || ticks>4096 || clip.events.size()>4096)
        throw std::invalid_argument("clip advance and event count must be in 0..4096");
    if (!restart && name==action && (step<0 || step>=duration))
        throw std::invalid_argument("clip step outside duration, restart when replacing a clip");
    // Stable order makes simultaneous cues deterministic even for unsorted data.
    std::vector<const ClipMarker*> ordered;
    for (const auto& cue : clip.events) {
        if (cue.name.empty() || cue.step<0 || cue.step>=duration)
            throw std::invalid_argument("clip marker needs a name and a step inside the clip");
        ordered.push_back(&cue);
    }
    std::stable_sort(ordered.begin(),ordered.end(),[](auto a,auto b){ return a->step<b->step; });
    if (restart || name!=action) {
        name = action;
        step = 0;
        cycle = 0;
        done = false;
        pending = true;
    }
    events.clear();
    size_t bytes = 0;
    while (ticks && !done) {
        if (!pending) {
            if (step==duration-1) {
                if (!clip.loop) { done = true; break; }
                step = 0;
                ++cycle;
            } else ++step;
        }
        pending = false;
        const int count = std::min(duration-step,ticks);
        for (const auto* cue : ordered) {
            if (cue->step>=step+count) break;
            if (cue->step<step) continue;
            bytes += cue->name.size();
            if (events.size()>=4096 || bytes>1024*1024)
                throw std::length_error("too many crossed clip markers");
            events.push_back(cue->name);
        }
        step += count-1;
        ticks -= count;
    }
    frame = clip.first + step/clip.steps;
}

Camera2D follow2D(const std::optional<Camera2D>& previous, Vec2 target, Vec2 viewport,
                  Bounds2D room, const Follow2D& o) {
    if (!(o.smooth>=0 && o.smooth<=1 && o.zoom>=.001 && o.zoom<=1000 &&
          o.deadX>=0 && o.deadY>=0 && room.w>0 && room.h>0 && viewport.x>0 && viewport.y>0))
        throw std::invalid_argument("invalid follow2D smoothing, zoom, dead zone, room or viewport");
    for (double v : {o.deadX,o.deadY,o.leadX,o.leadY,room.x,room.y,room.w,room.h,
                     double(target.x),double(target.y),double(viewport.x),double(viewport.y)})
        if (!(std::abs(v)<=1e9)) throw std::invalid_argument("invalid camera coordinate");
    auto axis = [&](int i,double left,double length,double dead,double lead) {
        const double half = viewport[i]*.5/o.zoom;
        if (length<=2*half) return left+length*.5;
        const double min = left+half, max = left+length-half;
        double goal = target[i]+lead;
        if (!previous || o.snap) return std::clamp(goal,min,max);
        const double current = previous->center[i];
        if (!std::isfinite(current)) throw std::invalid_argument("invalid previous camera");
        goal = std::clamp(current,goal-dead,goal+dead);
        return std::clamp(current + (goal-current)*o.smooth,min,max);
    };
    return {{float(axis(0,room.x,room.w,o.deadX,o.leadX)),
             float(axis(1,room.y,room.h,o.deadY,o.leadY))},float(o.zoom)};
}
} // namespace ifscape

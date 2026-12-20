#pragma once

#include "rendering/graphics.hpp"
#include "io.hpp"

namespace ifscape {
class Runtime;

// Constructed only by an interactive development player. There is no global
// event tap. Both platform adapters dispatch here before forwarding gameplay.
class Playtest {
public:
    Playtest(Runtime& runtime, std::unique_ptr<PlaytestIO> io);
    bool key(std::string_view name, bool down);
    bool move(Vec2 point);
    bool button(std::string_view name, bool down);
    bool opened() const { return open_; }
    void blur();
    void sessionChanged();
    void beforeTick();
    void resume() { setOpen(false); }
    void load(std::string file);
    double service(double seconds);
    void draw();
    Json inspect() const;
#ifndef __EMSCRIPTEN__
    using FrameWriter = std::function<bool(const Graphics&, int, int)>;
    using Inspector = std::function<Json(const Runtime&, Json&)>;
    Json session(const Json& request, bool allowPreview, const FrameWriter& writer = {}, const Inspector& inspect = {});
#endif
  private:
    enum class Action { resume, step, slow, select, arrow, box, undo, side, fold,
                        save, file, back, before, after, tryChange, accept, adjust, review };
    struct Button {
        Action action;
        Rect bounds;
        std::string label;
        bool selected{}, primary{};
    };
    struct Layout {
        float scale{};
        Rect card{}, details{}, note{};
        std::vector<Button> buttons;
    };
    struct Mark { Action type; Vec2 a,b; };

    Runtime& rt_;
    std::unique_ptr<PlaytestIO> io_;
    bool open_=false, slow_=false, folded_=false, left_=false, resetClock_=false, swallow_=false;
    bool showReview_=false, after_=false, verified_=false;
    Vec2 point_{};
    Pick pick_{};
    Action tool_=Action::select;
    std::optional<Mark> drag_;
    std::vector<Mark> marks_;
    std::string draft_, reply_, status_, lastSaved_;
    double statusTime_=0;
    Json review_, versions_, history_=Json::array(), previousInput_;
    Json sessionScenes_ = Json::array();
    std::weak_ptr<Graphics> images_;
    uint64_t ticks() const;
    Layout layout() const;
    void setOpen(bool);
    void trigger(Action);
    void flash(std::string message, double seconds=4);
    void fields(const Layout&, bool focus=false);
    void describe();
    void select(Vec2);
    void drawMark(const Mark&, float scale);
    Json selection(const Json& state) const;
    Json snapshot() const;
    Json currentVersions(const Runtime& player) const;
    void save();
    void decision(bool accept);
    void compare(bool show);
    void uploadReview(const Json&);
    void reviewTextures();
    void releaseTextures();
    void tryChange();
#ifndef __EMSCRIPTEN__
    void seek(const Json& recording);
    void capture(Runtime& player, Json& result, const FrameWriter& writer);
    void remount(const Json& request, Json& result, const FrameWriter& writer);
    Json previewControls_;
#endif
    void publish(Json document);
};
} // namespace ifscape

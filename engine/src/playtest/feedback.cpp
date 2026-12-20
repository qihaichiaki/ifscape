#include "panel.hpp"
#include "core/hash.hpp"
#include "runtime/runtime.hpp"
#include "runtime/gamepads.hpp"

#include <algorithm>
#include <array>
#include <chrono>
#include <cmath>
#include <ctime>
#include <stdexcept>

namespace ifscape {
namespace {
#ifdef __EMSCRIPTEN__
constexpr auto platform="web";
#else
constexpr auto platform="windows";
#endif
constexpr auto schema="ifscape.feedback/1";

void require(bool ok,const char* reason="反馈文件不完整，请重新导入") {
    if (!ok) throw std::invalid_argument(reason);
}

std::string utc() {
    std::time_t now=std::time(nullptr);
    auto tm=std::gmtime(&now);
    char stamp[32]{};
    if (!tm || !std::strftime(stamp,sizeof(stamp),"%Y-%m-%dT%H:%M:%SZ",tm))
        throw std::runtime_error("无法读取当前时间");
    return stamp;
}

bool identifier(std::string_view s,std::string_view prefix) {
    return s.starts_with(prefix) && s.size()==prefix.size()+24 &&
           s.find_first_not_of("0123456789abcdef",prefix.size())==std::string_view::npos;
}

Bytes decode(const Json& image,const Json* viewport=nullptr) {
    constexpr std::string_view prefix="data:image/png;base64,";
    constexpr std::string_view alphabet="ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/";
    auto text=std::string_view(image.get_ref<const std::string&>());
    require(text.starts_with(prefix),"缺少原图");
    text.remove_prefix(prefix.size());
    require(text.size()%4==0 && text.size()>32);
    Bytes data;
    data.reserve(text.size()/4*3);
    uint32_t bits=0;
    int count=0;
    for (size_t i=0;i<text.size();++i) {
        if (text[i]=='=') {
            require(i>=text.size()-2 && text.substr(i).find_first_not_of('=')==std::string_view::npos);
            break;
        }
        const auto code=alphabet.find(text[i]);
        require(code!=std::string_view::npos,"图片编码无效");
        bits=bits<<6u|uint32_t(code);
        count+=6;
        if (count>=8) { count-=8; data.push_back(uint8_t(bits>>count)); }
    }
    require(data.size()>=24,"缺少图片尺寸");
    for (size_t i=0;i<2;++i) {
        uint32_t n=0;
        for (size_t j=0;j<4;++j) n=(n<<8)|data[16+i*4+j];
        require(n>0 && n<=4096 && (!viewport || viewport->at(i)==n),"图片尺寸与反馈不符");
    }
    return data;
}

void validateScene(std::string_view path) {
    require(path.starts_with("scenes/") && path.ends_with(".json") &&
            path.find("..")==path.npos && path.find_first_of("\\:")==path.npos);
}

void validateTrace(const Json& doc) {
    const auto& trace=doc.at("recording");
    const auto& steps=trace.at("steps");
    const auto& anchor=doc.at("anchor");
    validateScene(trace.at("scene").get<std::string>());
    require(trace.at("seed").is_number_unsigned() && trace.at("seed")<=UINT32_MAX &&
            trace.at("recordedWith")==doc.at("versions").at("engine"));
    require(steps.is_array() && steps.size()<=250000,"录制过长，请在电脑上查看");
    const auto& recent=doc.at("recent");
    require(recent.is_array() && recent.size()<=std::min<size_t>(48,steps.size()));
    for (size_t i=0;i<recent.size();++i)
        require(recent.at(i)==steps.at(steps.size()-recent.size()+i),"近期输入与录制不一致");
    uint64_t elapsed=0;
    for (const auto& step:steps) {
        const auto name=step.at("op").get<std::string>();
        if (name=="advance") {
            const auto& n=step.at("frames");
            require(n.is_number_unsigned() && n>0 && n<=216000 && (elapsed+=n.get<uint64_t>())<=216000,
                    "录制步数超过上限");
        } else if (name=="key") {
            require(step.at("key").is_string() && step.at("key").get_ref<const std::string&>().size()<=64 &&
                    step.at("down").is_boolean());
        } else if (name=="pad") {
            Gamepads::validate(step);
        } else if (name=="mouse") {
            require(std::isfinite(step.at("x").get<float>()) && std::isfinite(step.at("y").get<float>()));
            if (step.contains("button")) require(step.at("button").is_string() && step.at("down").is_boolean());
        } else if (name=="scene") validateScene(step.at("path").get<std::string>());
        else if (name=="set") {
            auto path=step.at("path").get<std::string>();
            require((path.starts_with("/config/") || path.starts_with("/state/")) &&
                    path.size()<=1024 && step.contains("value"));
            for (size_t begin=1;begin<path.size();) {
                const auto end=path.find('/',begin);
                const auto key=path.substr(begin,end-begin);
                if (!key.empty() && key.find_first_not_of("0123456789")==key.npos)
                    require(key.size()<=5 && std::stoul(key)<=65535);
                if (end==path.npos) break;
                begin=end+1;
            }
        } else require(name=="clear" || name=="reset" || name=="reload" || name=="reloadData",
                       "反馈包含不可播放的指令");
    }
    require(elapsed==anchor.at("ticks") && elapsed==trace.at("recordedTicks"),"缺少从开局到此刻的完整输入");
    const auto& log=doc.at("history");
    require(log.is_array() && !log.empty() && log.size()==anchor.at("generation"),"缺少场景历史");
    const auto hash=sha256(doc.at("versions").dump());
    uint64_t last=0;
    for (size_t i=0;i<log.size();++i) {
        const auto& record=log.at(i);
        const auto at=record.at("ticks").get<uint64_t>();
        require((i || !at) && at>=last && at<=elapsed && record.at("generation")==i+1 && record.at("stamp")==hash,
                "内容已切换，缺少此前版本");
        last=at;
    }
    require(elapsed-last==anchor.at("frame"),"场景帧与累计步数不符");
    std::map<uint64_t,size_t> transitions;
    for (size_t i=1;i<log.size();++i) ++transitions[log.at(i).at("ticks").get<uint64_t>()];
    uint64_t tick=0;
    for (const auto& step:steps) {
        const auto& op=step.at("op");
        if (op=="advance") tick+=step.at("frames").get<uint64_t>();
        else if (op=="reset" || op=="scene" || op=="reload" || op=="reloadData") {
            require(transitions[tick]>0,"缺少切换场景时的记录");
            --transitions[tick];
        }
    }
    const auto& chosen=doc.at("selection");
    if (!chosen.is_null()) {
        const auto id=chosen.at("id").get<std::string>();
        const auto& state=doc.at("snapshot").at("state");
        Json linked=nullptr;
        if (state.contains("entities") && state.at("entities").contains(id)) linked=state.at("entities").at(id);
        require(chosen.at("state")==linked,"所选对象与标记状态不符");
        if (chosen.value("kind","")=="region") {
            const auto& region=doc.at("snapshot").at("regions").at(id);
            require(chosen.at("entity").is_null() && chosen.at("resources")==Json::array() &&
                    region.at("bounds")==chosen.at("bounds") && region.at("layer")==chosen.at("layer") &&
                    region.at("order")==chosen.at("order"), "所选区域与标记状态不符");
        } else require(doc.at("snapshot").at("entities").at(id)==chosen.at("entity"),
                       "所选对象与标记状态不符");
    }
    for (const auto* key:{"frame","scene","seed","camera2d","camera3d"})
        require(doc.at("snapshot").at(key)==anchor.at(key),"现场与快照不一致");
}

Json clean(Json inspected) {
    for (const auto* key:{"performance","resources","audio","logs","generation","version","paused","playtest"})
        inspected.erase(key);
    return inspected;
}

std::string status(const Json& d) {
    if (d.contains("decision")) return d.at("decision").at("status")=="accepted"?"已接受":"继续调整";
    return d.contains("revision")?"等待复验":"等待修改";
}
} // namespace

Json Playtest::currentVersions(const Runtime& player) const {
    // A data reload can change the mounted bundle, never the executing program.
    auto v=readJsonFile(player.paths_.data/"engine/playtest.json");
    if (!versions_.is_null()) {
        for (const auto* field:{"engine","engineSha256","codeSha256"}) v[field]=versions_.at(field);
    }
    player.live_->data->recordHashes(v);
    player.live_->assets->recordHashes(v);
    return v;
}

void Playtest::sessionChanged() {
    pick_={}; marks_.clear(); drag_.reset();
    releaseTextures();
    verified_=false;
    try {
        versions_=currentVersions(rt_);
        sessionScenes_.push_back(rt_.live_->scene);
        history_.push_back({{"generation",rt_.generation_},{"ticks",ticks()},{"stamp",sha256(versions_.dump())}});
        if (open_) describe();
    } catch (const std::exception&) {
        // A missing identity after an external data swap must not convert a
        // committed session change into an apparent rollback.
        flash("无法核对版本，本局仅可查看现场");
    }
}

Json Playtest::snapshot() const { return clean(rt_.inspect()); }

Json Playtest::selection(const Json& state) const {
    if (pick_.id.empty()) return nullptr;
    const auto& s=state.at("state");
    Json linked=nullptr, resources=Json::array();
    if (s.contains("entities") && s.at("entities").contains(pick_.id))
        linked=s.at("entities").at(pick_.id);
    if (!pick_.region.is_null()) {
        const auto& region=state.at("regions").at(pick_.id);
        return {{"id",pick_.id},{"kind","region"},{"entity",nullptr},{"state",std::move(linked)},
                {"resources",std::move(resources)},{"bounds",region.at("bounds")},
                {"layer",region.at("layer")},{"order",region.at("order")}};
    }
    if (!state.at("entities").contains(pick_.id)) return nullptr;
    const auto& e=state.at("entities").at(pick_.id);
    for (const auto* component:{"sprite","mesh"}) if (e.contains(component))
        for (const auto* key:{"texture","model"}) {
            auto path=e.at(component).value(key,"");
            if (!path.empty()) resources.push_back(path);
        }
    const auto& r=pick_.bounds;
    return {{"id",pick_.id},{"entity",e},{"state",std::move(linked)},{"resources",std::move(resources)},
            {"bounds",{r.x,r.y,r.w,r.h}}};
}

void Playtest::describe() {
    std::string text;
    if (showReview_) {
        const auto& a=review_.at("anchor");
        text=status(review_)+" · 第 "+a.at("frame").dump()+" 帧 · 共 "+a.at("ticks").dump()+" 步\n";
        text+=review_.at("id").get<std::string>()+"\n\n原始意见\n"+review_.at("note").get<std::string>();
        if (review_.contains("revision"))
            text+="\n\n修改说明\n"+review_.at("revision").at("note").get<std::string>();
        if (review_.contains("decision"))
            text+="\n\n上次复验\n"+review_.at("decision").at("note").get<std::string>();
        const auto& selected=review_.at("selection");
        if (!selected.is_null()) text+="\n\n选中对象  "+selected.at("id").get<std::string>();
    } else if (!pick_.id.empty()) {
        const auto s=selection(snapshot());
        if (!s.is_null()) {
            text=pick_.id+"\n\n关联状态\n"+s["state"].dump(2);
            if (!pick_.region.is_null()) text+="\n\n屏幕区域\n"+s["bounds"].dump();
            else text+="\n\n相关资源\n"+s["resources"].dump(2)+"\n\n实体属性\n"+s["entity"].dump(2);
        }
    }
    if (text.empty())
        text="点选画面中的对象，查看属性和关联状态。\n\n用下方的画框或箭头标注位置。右上角可换边或收起面板。\n\n保存后继续试玩，意见只留在本机。";
    io_->set(1,text);
}

void Playtest::publish(Json doc) {
    auto name=doc.at("id").get<std::string>();
    if (doc.contains("revision")) name+="."+doc.at("revision").at("id").get<std::string>();
    if (doc.contains("decision")) name+="."+doc.at("decision").at("id").get<std::string>();
    name+=".iffeedback.json";
    io_->save(name,doc.dump());
    lastSaved_=name;
    flash(std::string(std::string_view(platform)=="web"?"已请求下载，请查看下载列表  ":"已保存到本机  ")+name.substr(0,11),5);
}

void Playtest::save() {
    const auto note=io_->text(0);
    if (note.find_first_not_of(" \r\n\t")==note.npos && marks_.empty() && pick_.id.empty()) {
        flash("请写下意见、选中对象或标记位置");
        return;
    }
    require(rt_.width_<=4096 && rt_.height_<=4096,"请先将窗口缩小到 4096 像素以内");
    auto& c=rt_.context();
    const auto v=Viewport::fit(rt_.width_,rt_.height_,c.width,c.height);
    const auto s=snapshot();
    auto trace=rt_.recording();
    const auto& steps=trace.at("steps");
    require(steps.size()<=250000 && ticks()<=216000,"本局录制超过上限，请重新开始一局再标记");
    Json recent=Json::array(), marks=Json::array();
    const size_t count=std::min<size_t>(steps.size(),48);
    for (size_t i=steps.size()-count;i<steps.size();++i) recent.push_back(steps.at(i));
    for (const auto& m:marks_) marks.push_back({{"kind",m.type==Action::box?"rect":"arrow"},
                                               {"from",{m.a.x,m.a.y}},{"to",{m.b.x,m.b.y}}});
    const auto versions=currentVersions(rt_);
    const auto stamp=sha256(versions.dump());
    const bool changed=history_.size()!=rt_.generation_ ||
        std::any_of(history_.begin(),history_.end(),[&](const auto& item){return item.at("stamp")!=stamp;});
    Json anchor{{"scene",s.at("scene")},{"frame",c.frame},{"ticks",ticks()},{"generation",rt_.generation_},
                {"seed",c.seed},{"camera2d",s.at("camera2d")},{"camera3d",s.at("camera3d")},
                {"design",{c.width,c.height}},{"viewport",{rt_.width_,rt_.height_}},
                {"fit",{v.x,v.y,v.width,v.height}},{"inputBeforePause",previousInput_}};
    // Render the exact scene without platform fields, debug controls or marks.
    rt_.submit(false);
    auto& g=*rt_.live_->graphics;
    g.draw(c,rt_.width_,rt_.height_,true);
    auto png=g.capture();
    require(!png.empty(),"未能取得原始画面");
    Json doc{{"schema",schema},{"id","fb-"+io_->nonce()},{"project",rt_.live_->project},{"platform",platform},
             {"createdUtc",utc()},{"note",note},{"snapshot",s},{"versions",versions},{"anchor",std::move(anchor)},
             {"recording",std::move(trace)},{"recent",std::move(recent)},{"selection",selection(s)},
             {"marks",std::move(marks)},{"screenshot",pngUrl(png)},{"history",history_},{"requiresHistory",changed}};
    publish(std::move(doc));
    io_->set(0,""); draft_.clear();
    setOpen(false);
    if (changed) flash("已保存现场，复现还需找回此前版本",6);
}

void Playtest::decision(bool accept) {
    if (!showReview_ || !review_.contains("revision")) return;
    if (accept && !verified_) {
        flash("请先从开局重玩到此刻，再确认修改",5);
        return;
    }
    Json doc=review_;
    doc["decision"]={{"id","dc-"+io_->nonce()},{"createdUtc",utc()},{"note",io_->text(0)},
                     {"status",accept?"accepted":"changes"}};
    publish(doc);
    review_=std::move(doc);
    io_->set(0,""); reply_.clear();
    compare(false);
    setOpen(false);
}

void Playtest::releaseTextures() {
    if (auto renderer=images_.lock()) renderer->reviewImages({},{});
    images_.reset();
}

void Playtest::reviewTextures() {
    if (rt_.live_->graphics!=images_.lock()) uploadReview(review_);
}

void Playtest::uploadReview(const Json& doc) {
    const auto& renderer=rt_.live_->graphics;
    try {
        auto before=decode(doc.at("screenshot"),&doc.at("anchor").at("viewport"));
        auto after=doc.contains("revision")?decode(doc.at("revision").at("screenshot")):Bytes{};
        renderer->reviewImages(before,after);
        images_=renderer;
    } catch (const std::exception&) {
        throw std::invalid_argument("无法读取对照图，请检查文件");
    }
}

void Playtest::load(std::string file) {
    try {
        auto doc=Json::parse(file);
        require(doc.at("schema")==schema && identifier(doc.at("id").get<std::string>(),"fb-"));
        require(doc.at("project")==rt_.live_->project,"反馈来自另一个游戏");
        require(doc.at("note").is_string() && doc.at("versions").is_object());
        const auto& a=doc.at("anchor");
        for (const auto* key:{"design","viewport","fit"}) {
            const auto& dims=a.at(key);
            bool fit=std::string_view(key)=="fit";
            require(dims.is_array() && dims.size()==(fit?4:2));
            for (size_t i=0;i<dims.size();++i)
                require(dims[i].is_number_unsigned() && dims[i]<=16384 && (dims[i]>0 || (fit && i<2)));
        }
        const auto& viewport=a.at("viewport");
        const auto& design=a.at("design");
        const auto fit=Viewport::fit(viewport.at(0),viewport.at(1),design.at(0),design.at(1));
        require(a.at("fit")==Json::array({fit.x,fit.y,fit.width,fit.height}),"标记坐标系与画面不符");
        require(a.at("frame").is_number_unsigned() && a.at("ticks").is_number_unsigned());
        require(doc.at("selection").is_null() || doc.at("selection").at("id").is_string());
        if (!doc.at("selection").is_null()) {
            const auto& r=doc.at("selection").at("bounds");
            require(r.is_array() && r.size()==4);
            for (int i=0;i<4;++i) require(r.at(i).is_number() && r.at(i)>=0 && r.at(i)<=design.at(i%2));
            require(r.at(2)>0 && r.at(3)>0);
        }
        require(doc.at("marks").is_array() && doc.at("marks").size()<=64);
        for (const auto& mark:doc.at("marks")) {
            require(mark.at("kind")=="rect" || mark.at("kind")=="arrow");
            for (const auto* field:{"from","to"}) {
                const auto& p=mark.at(field);
                require(p.is_array() && p.size()==2);
                for (int i=0;i<2;++i)
                    require(p.at(i).is_number() && p.at(i)>=0 && p.at(i)<=a.at("design").at(i));
            }
        }
        if (doc.contains("revision")) {
            const auto& v=doc.at("revision");
            require(identifier(v.at("id").get<std::string>(),"rv-") && v.at("note").is_string() &&
                    v.at("versions").is_object() && v.at("status")=="proposed" &&
                    v.at("snapshot").at("frame").is_number_unsigned());
        }
        if (doc.contains("decision")) {
            const auto& v=doc.at("decision");
            require(doc.contains("revision") && identifier(v.at("id").get<std::string>(),"dc-") &&
                    v.at("note").is_string() && (v.at("status")=="accepted" || v.at("status")=="changes"));
        }
        // Keep the current review and its unsaved reply until the incoming
        // document and both of its textures are ready for presentation.
        uploadReview(doc);
        review_=std::move(doc); verified_=false;
        reply_.clear();
        if (showReview_) {
            io_->set(0,reply_);
            after_=review_.contains("revision");
            folded_=false;
            describe();
        } else {
            setOpen(true);
            compare(true);
        }
        flash("");
    } catch (const std::invalid_argument& e) { flash(e.what(),6); }
      catch (const std::exception&) { flash("无法识别文件，请打开完整反馈包",6); }
}

void Playtest::compare(bool show) {
    if (show==showReview_) return;
    if (show) {
        if (review_.is_null()) return;
        reviewTextures();
        draft_=io_->text(0);
        io_->set(0,reply_);
        after_=review_.contains("revision");
        folded_=false;
    } else {
        reply_=io_->text(0);
        io_->set(0,draft_);
        releaseTextures();
    }
    showReview_=show;
    describe();
}

void Playtest::tryChange() {
    if (!showReview_) return;
    verified_=false;
    try {
        const auto& wanted=review_.contains("revision")?review_.at("revision"):review_;
        require(!review_.at("requiresHistory").get<bool>(),"缺少此前版本，仅可查看对照图");
        require(wanted.at("versions")==currentVersions(rt_),"当前工程版本不符，仅可查看对照图");
        validateTrace(review_);
        const auto& trace=review_.at("recording");
        // Replay once in a fully rendered candidate. Only promote it after
        // checking the actual modules, mounted assets, transitions and state.
        Runtime probe(rt_.paths_,rt_.renderer_,true);
        probe.setViewport(rt_.width_,rt_.height_);
        Json history = Json::array(), scenes = Json::array();
        probe.sessionObserver_=[&] {
            if (!probe.recording_) probe.beginRecording();
            const auto content=currentVersions(probe);
            require(content==wanted.at("versions"),"重玩时加载了不同的内容");
            scenes.push_back(probe.live_->scene);
            history.push_back({{"generation",probe.generation_},{"ticks",probe.recording_->elapsed()},
                               {"stamp",sha256(content.dump())}});
        };
        const auto trial=probe.replay(trace,{});
        require(trial.at("ok").get<bool>() && probe.active() && clean(trial.at("final"))==wanted.at("snapshot")
                && probe.recording_->elapsed()==review_.at("anchor").at("ticks"),"回放现场发生偏差，本局已保留");
        if (!review_.contains("revision")) {
            const auto& c=probe.context();
            require(history==review_.at("history") &&
                    review_.at("anchor").at("design")==Json::array({c.width,c.height}),"场景历史与标记不符");
        } else require(probe.generation_==wanted.at("generation"),"修改版本的场景代次不符");
        probe.present(true);
        auto loaded=currentVersions(probe);
        require(loaded==wanted.at("versions"),"复验期间内容已改变");
        for (const auto* group:{"scripts","resources"}) {
            for (const auto& [path,hash]:loaded.at(group).items()) {
                const auto raw=readBytes(probe.paths_.resolve(path,true));
                require(sha256({reinterpret_cast<const char*>(raw.data()),raw.size()})==hash.get<std::string>(),
                        "文件内容与记录不同，本局已保留");
            }
        }
        compare(false);
        rt_.adoptReplay(probe);
        versions_=std::move(loaded);
        history_=std::move(history);
        sessionScenes_ = std::move(scenes);
        pick_={}; marks_.clear(); drag_.reset(); resetClock_=true;
        previousInput_=rt_.context().input.toJson();
        verified_=true;
        describe();
        flash("已到标记帧，可继续试玩或回看反馈",5);
    } catch (const std::invalid_argument&) { throw; }
      catch (const std::exception&) { throw std::invalid_argument("无法复验，请检查输入与对应版本"); }
}
} // namespace ifscape

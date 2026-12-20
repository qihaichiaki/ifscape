#include "step_trace.hpp"
#include "runtime/runtime.hpp"
#include <set>
#include <stdexcept>

namespace ifscape {
namespace {
int positive(const Json& spec, const char* name, int fallback, int maximum=2147483647) {
    if (!spec.contains(name)) return fallback;
    const auto& value=spec.at(name);
    if (!value.is_number_integer() || value<1 || value>maximum)
        throw std::invalid_argument(std::string("invalid trace ")+name);
    return value.get<int>();
}
} // namespace

StepTrace::StepTrace(const Json& request, Json& report) {
    if (!request.contains("trace")) return;
    const auto& spec=request.at("trace");
    if (!spec.is_object())
        throw std::invalid_argument("trace requires an object");
    if (spec.contains("pose"))
        pose_.emplace(spec.at("pose"));
    if (spec.contains("clothFit"))
        fit_.emplace(spec.at("clothFit").get<std::string>());
    const auto paths = spec.value("paths", Json::array());
    if (!paths.is_array() || (paths.empty() && !pose_ && !fit_) || paths.size() > 32)
        throw std::invalid_argument("trace needs pose, clothFit or 1 to 32 JSON pointers");
    first_=positive(spec,"start",first_);
    last_=positive(spec,"end",last_);
    every_=positive(spec,"every",every_);
    limit_=positive(spec,"limit",limit_,8192);
    changes_ = !pose_ && !fit_ && spec.value("changes", true);
    if (last_<first_) throw std::invalid_argument("trace end precedes start");
    std::set<std::string> unique;
    for (const auto& key : paths) {
        const auto name=key.get<std::string>();
        if (!name.starts_with("/") || name.size()>1024 || !unique.insert(name).second)
            throw std::invalid_argument("invalid or duplicate trace path");
        const auto slash=name.find('/',1);
        const auto root=name.substr(0,slash);
        const auto source=root=="/state"?Source::state:root=="/config"?Source::config:
                          root=="/events"?Source::events:root=="/input"?Source::input:Source::snapshot;
        const auto local=source==Source::snapshot?name:slash==std::string::npos?"":name.substr(slash);
        fields_.push_back({name,source,Json::json_pointer(local)});
    }
    const auto check=[](const Json& op) {
        if (op.is_object() && op.value("op","")=="benchmark")
            throw std::invalid_argument("cannot collect a trace during a benchmark");
    };
    if (request.contains("steps")) {
        for (const auto& step:request.at("steps")) check(step);
    } else check(request);
    output_=&report["trace"];
    *output_ = {{"paths", paths},     {"start", first_},      {"end", last_}, {"every", every_},
                {"limit", limit_},    {"changes", changes_},  {"ticks", 0},   {"sampled", 0},
                {"truncated", false}, {"rows", Json::array()}};
    if (pose_)
        (*output_)["pose"] = spec.at("pose");
    if (fit_)
        (*output_)["clothFit"] = spec.at("clothFit");
    auto& coverage=(*output_)["coverage"]=Json::object();
    for (const auto& f:fields_)
        coverage[f.name]={{"seen",0},{"missing",0},{"status","noSamples"}};
}

void StepTrace::sample(const Runtime& runtime, uint32_t generation) {
    auto& out=*output_;
    out["ticks"]=++tick_;
    if (truncated_ || tick_<uint64_t(first_) || tick_>uint64_t(last_) || (tick_-first_)%every_) return;
    const auto& c=runtime.context();
    const int sampled=out.at("sampled").get<int>()+1;
    out["sampled"]=sampled;
    auto& coverage=out.at("coverage");
    Json values=Json::object(), snapshot, events, input;
    bool event=false;
    for (const auto& f:fields_) {
        // Most movement watches only touch state. Avoid copying the world or
        // querying graphics and memory statistics on every sampled tick.
        const Json* value=nullptr;
        switch (f.source) {
        case Source::state: value=&c.state; break;
        case Source::config: value=&c.config; break;
        case Source::events:
            if (events.is_null()) {
                events=Json::array();
                for (const auto& e:c.events) events.push_back({{"type",e.type},{"data",e.data}});
            }
            value=&events;
            break;
        case Source::input:
            if (input.is_null()) input=c.input.toJson();
            value=&input;
            break;
        case Source::snapshot:
            if (snapshot.is_null()) snapshot=runtime.inspect();
            value=&snapshot;
            break;
        }
        // Count observations before compacting equal rows or checking the
        // output budget. A present null is evidence, an absent key is not.
        const bool present=value->contains(f.pointer);
        auto& field=coverage.at(f.name);
        auto& counter=field.at(present?"seen":"missing");
        const int count=counter.get<int>()+1;
        counter=count;
        if (count==1) {
            // The first observation sets the status. The first occurrence
            // of its opposite makes the path partial for this whole trace.
            if (sampled==1) field["status"]=present?"complete":"neverFound";
            else field["status"]="partial";
        }
        if (present) {
            values[f.name]=value->at(f.pointer);
            if (f.source==Source::events && !events.empty()) event=true;
        }
    }
    auto& rows=out.at("rows");
    // Preserve consecutive identical event pulses and session boundaries.
    if (changes_ && !event && !rows.empty() && generation==rows.back().at("generation") &&
        values==rows.back().at("values")) return;
    Json row={{"tick",tick_},{"generation",generation},{"frame",c.frame},{"values",std::move(values)}};
    if (pose_) {
        const bool held =
            !rows.empty() && generation == rows.back().at("generation") && c.frame == rows.back().at("frame");
        row["pose"] = pose_->sample(c, held);
    }
    if (fit_)
        row["clothFit"] = fit_->sample(c, *runtime.live_->assets, generation);
    if (rows.size()>=size_t(limit_) || (bytes_+=row.dump().size()+1)>4*1024*1024) {
        truncated_=true;
        out["truncated"]=true;
        out["firstOmitted"]=tick_;
        return;
    }
    rows.push_back(std::move(row));
}
} // namespace ifscape

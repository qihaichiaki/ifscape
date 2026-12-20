#pragma once
#include "ifscape/ifscape.hpp"
#include "pose_trace.hpp"
#include "cloth_fit.hpp"

namespace ifscape {
class Runtime;

// Lifetime is one request. The ordinary player never builds this class.
class StepTrace {
public:
    StepTrace(const Json& request, Json& report);
    bool enabled() const { return output_!=nullptr; }
    void sample(const Runtime& runtime, uint32_t generation);

private:
    enum class Source { state, config, events, input, snapshot };
    struct Field {
        std::string name;
        Source source;
        Json::json_pointer pointer;
    };
    std::vector<Field> fields_;
    std::optional<PoseTrace> pose_;
    std::optional<ClothFit> fit_;
    Json* output_{};
    uint64_t tick_=0;
    int first_=1, last_=2147483647, every_=1, limit_=2048;
    size_t bytes_{};
    bool changes_=true, truncated_=false;
};
} // namespace ifscape

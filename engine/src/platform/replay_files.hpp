#pragma once
#include "assets/assets.hpp"
#include <windows.h>
#include <stdexcept>

namespace ifscape {
// Native hosts can be launched directly, bypassing the Python CLI. Check files
// before creating a window or writing even an error report.
inline Json readReplay(const fs::path& source,const fs::path& report,const fs::path& output) {
    auto script=readJsonFile(source);
    const auto check=[&](const fs::path& file) {
        if (fs::is_symlink(file) || (fs::exists(file) &&
            (!fs::is_regular_file(file) || fs::hard_link_count(file)>1 || fs::equivalent(source,file))))
            throw std::invalid_argument("replay output overlaps an input, link or directory: "+utf8(file));
    };
    if (!report.empty()) check(report);
    if (output.empty() || !script.contains("steps") || !script["steps"].is_array()) return script;

    const auto dest=report.empty()?fs::path{}:fs::weakly_canonical(fs::absolute(report));
    const auto matchesReport=[&](const fs::path& path) {
        return !dest.empty() && CompareStringOrdinal(dest.c_str(),-1,path.c_str(),-1,TRUE)==CSTR_EQUAL;
    };
    const auto folder=fs::weakly_canonical(fs::absolute(output));
    if (script.contains("_probe")) {
        const auto file =
            folder / (script.at("_probe").contains("grid") ? "ifscape-probe.irradiance" : "ifscape-probe.rgba16f");
        check(file);
        if (fs::exists(file) || matchesReport(file)) throw std::invalid_argument("probe needs a new output file");
    }
    for (const auto& step:script.at("steps")) {
        if (!step.is_object() || !step.contains("op") || step["op"]!="capture") continue;
        const auto file=pathFromUtf8(step.at("name").get<std::string>()+".png");
        if (file.has_parent_path()) throw std::invalid_argument("invalid capture name");
        const auto target=folder/file;
        check(target);
        if (matchesReport(target)) throw std::invalid_argument("capture overlaps report: "+utf8(target));
        for (auto parent=folder; !parent.empty(); parent=parent.parent_path()) {
            if (matchesReport(parent)) throw std::invalid_argument("report overlaps capture directory");
            if (parent==parent.root_path()) break;
        }
    }
    return script;
}
} // namespace ifscape

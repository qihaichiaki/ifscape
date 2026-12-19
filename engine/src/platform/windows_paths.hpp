#pragma once
#include "assets/assets.hpp"
#include <windows.h>
#include <shlobj.h>

namespace ifscape {
struct LocalPaths {
    fs::path saves;
    fs::path photos;
#ifdef IFSCAPE_DEV
    fs::path feedback;
#endif
};

// A portable installation is self-contained. A local build has a marker one
// level above bin. No engine files, environment variables or cwd are required.
inline LocalPaths localPaths(const fs::path& module) {
    fs::path root;
    if (auto home=_wgetenv(L"IFSCAPE_HOME"); home && *home) root=home;
    if (root.empty()) {
        auto link=module/".ifscape-engine.json";
        if (module.filename()==L"bin" && !fs::exists(link)) link=module.parent_path()/".ifscape-engine.json";
        if (fs::is_regular_file(link)) root=pathFromUtf8(readJsonFile(link).at("home").get<std::string>());
    }
    if (root.empty()) {
        // Local releases remain associated across version/directory changes.
        // An explicit portable configuration next to the player takes priority.
        root=module;
        if (!fs::exists(module/".ifscape.local.json")) {
            for (auto p=module; p.has_parent_path() && p!=p.parent_path(); p=p.parent_path()) {
                if (fs::is_regular_file(p/"ifscape.py") &&
                    (fs::is_regular_file(p/"toolchain/workspace/locations.py") ||
                     fs::is_regular_file(p/"tools/cli/locations.py"))) {
                    root=p;
                    break;
                }
            }
        }
    }
    if (!root.is_absolute() || !fs::is_directory(root))
        throw std::runtime_error("关联目录不可用，请重新连接或调整关联文件  "+utf8(root));
    const auto config=root/".ifscape.local.json";
    Json paths=Json::object();
    if (fs::exists(config)) {
        auto doc=readJsonFile(config);
        if (doc.value("schema","")!="ifscape.paths/1" || !doc.at("paths").is_object())
            throw std::runtime_error("请检查本机路径设置  "+utf8(config));
        paths=doc.at("paths");
    }
    auto get=[&](const char* name,const fs::path& fallback) {
        if (!paths.contains(name)) return fallback;
        auto path=pathFromUtf8(paths.at(name).get<std::string>());
        if (!path.is_absolute()) throw std::runtime_error("需要绝对路径  "+utf8(path));
        return path;
    };
    const auto data=get("data",root/"userdata");
#ifdef IFSCAPE_DEV
    return {get("saves",data/"saves"),data/"photos",get("feedback",data/"feedback")};
#else
    return {get("saves",data/"saves"),data/"photos"};
#endif
}

inline fs::path chooseSaveFolder(HWND parent,const wchar_t* message) {
    if (!parent || !IsWindowVisible(parent)) return {};
    BROWSEINFOW options{};
    options.hwndOwner=parent;
    options.lpszTitle=message;
    options.ulFlags=BIF_RETURNONLYFSDIRS | BIF_NEWDIALOGSTYLE;
    auto init=CoInitializeEx(nullptr,COINIT_APARTMENTTHREADED);
    auto item=SHBrowseForFolderW(&options);
    wchar_t path[MAX_PATH]{};
    if (item) {
        SHGetPathFromIDListW(item,path);
        CoTaskMemFree(item);
    }
    if (SUCCEEDED(init)) CoUninitialize();
    return path;
}
} // namespace ifscape

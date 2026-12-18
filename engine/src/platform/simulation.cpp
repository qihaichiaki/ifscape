#include "runtime/runtime.hpp"
#include "replay_files.hpp"
#include <iostream>

// Minimal host for engine CI, also useful before windowing dependencies are ready.
int main(int argc,char** argv) {
    using namespace ifscape;
    if (argc!=4) {
        std::cerr<<"Usage: ifscape_sim DATA_DIR REPLAY.json REPORT.json\n";
        return 2;
    }
    try {
        const auto report=pathFromUtf8(argv[3]);
        const auto script=readReplay(pathFromUtf8(argv[2]),report,{});
        Runtime engine({pathFromUtf8(argv[1])},GraphicsFactory{},true);
        auto result=engine.replay(script,{});
        engine.stop();
        result["released"]=engine.released();
        writeJsonFile(report,result);
        return result.at("ok").get<bool>() ? 0 : 1;
    } catch (const std::exception& e) {
        std::cerr<<e.what()<<'\n';
        return 2;
    }
}

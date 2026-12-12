#include "core/runtime.hpp"
#include <iostream>

// Minimal host for engine CI, also useful before windowing dependencies are ready.
int main(int argc,char** argv) {
    using namespace ifscape;
    if (argc!=4) {
        std::cerr<<"Usage: ifscape_sim DATA_DIR REPLAY.json REPORT.json\n";
        return 2;
    }
    try {
        Runtime engine({pathFromUtf8(argv[1])},GraphicsFactory{},true);
        auto result=engine.replay(readJsonFile(pathFromUtf8(argv[2])),{});
        engine.stop();
        result["released"]=engine.released();
        writeJsonFile(pathFromUtf8(argv[3]),result);
        return result.at("ok").get<bool>() ? 0 : 1;
    } catch (const std::exception& e) {
        std::cerr<<e.what()<<'\n';
        return 2;
    }
}

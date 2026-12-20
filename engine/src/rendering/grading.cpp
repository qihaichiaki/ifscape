#include "grading.hpp"
#include <algorithm>
#include <cmath>
#include <cstring>
#include <stdexcept>

namespace ifscape::render {
namespace {
constexpr int unit = 4;
void bind(GLuint id) {
    glActiveTexture(GL_TEXTURE0 + unit);
    glBindTexture(GL_TEXTURE_3D, id);
}
void write(GLuint id, int side, const void* data) {
    bind(id);
    glTexParameteri(GL_TEXTURE_3D, GL_TEXTURE_MIN_FILTER, GL_NEAREST);
    glTexParameteri(GL_TEXTURE_3D, GL_TEXTURE_MAG_FILTER, GL_NEAREST);
    glTexParameteri(GL_TEXTURE_3D, GL_TEXTURE_WRAP_S, GL_CLAMP_TO_EDGE);
    glTexParameteri(GL_TEXTURE_3D, GL_TEXTURE_WRAP_T, GL_CLAMP_TO_EDGE);
    glTexParameteri(GL_TEXTURE_3D, GL_TEXTURE_WRAP_R, GL_CLAMP_TO_EDGE);
    glTexImage3D(GL_TEXTURE_3D, 0, GL_RGBA16F, side, side, side, 0, GL_RGBA, GL_HALF_FLOAT, data);
    checkGL("color volume");
    glActiveTexture(GL_TEXTURE0);
}
} // namespace

Grading::Grading(Assets& assets) : assets_(assets) {
    // Keep a complete texture for the inactive sampler on WebGL too.
    const uint16_t zero[4]{};
    write(blank_.id(), 1, zero);
}
const Grading::Volume& Grading::load(const std::string& file) {
    if (const auto it = cache_.find(file); it != cache_.end())
        return it->second;
    Volume v;
    auto data = v.read(assets_, file);
    write(v.texture.id(), v.side, data.data());
    return cache_.emplace(file, std::move(v)).first->second;
}
void Grading::trim(const Assets::Names& keep) {
    std::erase_if(cache_, [&](const auto& item) { return !keep.contains(item.first); });
    if (!keep.contains(current_))
        current_.clear();
}
void Grading::apply(Program& program, const Environment& env) {
    program.set("balance", colorBalance(env));
    filmic_ = env.filmic;
    program.set("filmic", int(filmic_));
    program.set("lookMap", unit);
    current_ = env.look;
    if (current_.empty() || env.lookStrength == 0) {
        bind(blank_.id());
        program.set("lookAmount", 0.f);
    } else {
        const auto& volume = load(current_);
        bind(volume.texture.id());
        program.set("lookLow", volume.low);
        program.set("lookScale", Vec3(1) / (volume.high - volume.low));
        program.set("lookAmount", volume.linear ? -env.lookStrength : env.lookStrength);
    }
    glActiveTexture(GL_TEXTURE0);
}
Json Grading::stats() const {
    size_t bytes{};
    for (const auto& [name, v] : cache_)
        bytes += v.bytes();
    Json result{{"volumes", cache_.size()}, {"bytes", bytes}, {"filmic", filmic_}};
    if (auto found = cache_.find(current_); found != cache_.end()) {
        const auto& v = found->second;
        result["look"] = current_;
        result["edge"] = v.side;
        result["space"] = v.linear ? "linear" : "srgb";
    }
    return result;
}
} // namespace ifscape::render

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
    constexpr size_t header = 40;
    const auto& data = assets_.bytes(file, header + 65 * 65 * 65 * 8);
    const auto require = [&](bool valid) {
        if (!valid)
            throw std::runtime_error(file + ": invalid Ifscape look");
    };
    require(data.size() >= header && !std::memcmp(data.data(), "IFLOOK01", 8));
    uint32_t side, space;
    float bounds[6];
    std::memcpy(&side, data.data() + 8, 4);
    std::memcpy(&space, data.data() + 12, 4);
    std::memcpy(bounds, data.data() + 16, sizeof(bounds));
    require(side >= 2 && side <= 65 && space <= 1 && data.size() == header + side * side * side * 8);
    for (int i = 0; i < 3; ++i)
        require(std::abs(bounds[i]) <= 65504 && std::abs(bounds[i + 3]) <= 65504 &&
                double(bounds[i + 3]) - bounds[i] >= 1.e-6);
    for (size_t i = header + 1; i < data.size(); i += 2)
        require((data[i] & 0x7c) != 0x7c);
    Volume v;
    v.low = {bounds[0], bounds[1], bounds[2]};
    v.high = {bounds[3], bounds[4], bounds[5]};
    v.side = int(side);
    v.linear = space == 1;
    write(v.texture.id(), v.side, data.data() + header);
    return cache_.emplace(file, std::move(v)).first->second;
}
void Grading::trim(const Assets::Names& keep) {
    std::erase_if(cache_, [&](const auto& item) { return !keep.contains(item.first); });
    if (!keep.contains(current_))
        current_.clear();
}
void Grading::apply(Program& program, const Environment& env) {
    // The two axes act in stops. Normalize a neutral patch to keep its
    // luminance stable as the color of the white point changes.
    Vec3 gains(1);
    if (env.warmth != 0 || env.tint != 0) {
        gains =
            glm::exp2(Vec3(.65f * env.warmth + .2f * env.tint, -.45f * env.tint, -.7f * env.warmth + .2f * env.tint));
        gains /= glm::dot(gains, Vec3(.2126f, .7152f, .0722f));
    }
    program.set("balance", Vec4(gains, env.contrast));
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

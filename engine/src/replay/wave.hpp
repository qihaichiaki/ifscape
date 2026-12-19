#pragma once
#include <algorithm>
#include <array>
#include <bit>
#include <cmath>
#include <cstdint>
#include <filesystem>
#include <fstream>
#include <stdexcept>

namespace ifscape::replay {
// Native study uses a private staging directory. Stream one fixed step at
// a time so a long route does not retain its entire mix in the player.
class WaveWriter {
    std::ofstream stream_;
    uint32_t bytes_=0;
    void word(uint16_t v) { stream_.put(char(v)); stream_.put(char(v>>8)); }
    void dword(uint32_t v) { word(uint16_t(v)); word(uint16_t(v>>16)); }
public:
    void open(const std::filesystem::path& directory) {
        auto path=directory/"ifscape-mix.wav";
        if (directory.empty() || std::filesystem::exists(path) || std::filesystem::is_symlink(path))
            throw std::invalid_argument("wave capture requires an unused staging path");
        stream_.exceptions(std::ios_base::badbit | std::ios_base::failbit);
        stream_.open(path,std::ios::binary);
        stream_.seekp(44);
    }
    template<size_t Count> void append(const std::array<float,Count>& stereo) {
        static_assert(Count%2==0 && std::endian::native==std::endian::little);
        if (!stream_.is_open()) return;
        std::array<int16_t,Count> pcm;
        if (bytes_>UINT32_MAX-36-sizeof(pcm)) throw std::length_error("wave capture exceeds RIFF limit");
        for (size_t i=0;i<Count;++i) {
            if (!std::isfinite(stereo[i])) throw std::runtime_error("non-finite sample in offline mix");
            const float sample=std::clamp(stereo[i],-1.f,1.f);
            pcm[i]=int16_t(std::clamp(std::lround(sample*32768.f),-32768L,32767L));
        }
        stream_.write(reinterpret_cast<const char*>(pcm.data()),sizeof(pcm));
        bytes_+=uint32_t(sizeof(pcm));
    }
    void finish(uint32_t rate) {
        if (!stream_.is_open()) return;
        stream_.seekp(0);
        stream_.write("RIFF",4); dword(36+bytes_);
        stream_.write("WAVEfmt ",8); dword(16); word(1); word(2);
        dword(rate); dword(rate*4); word(4); word(16);
        stream_.write("data",4); dword(bytes_);
        stream_.close();
    }
};
} // namespace ifscape::replay

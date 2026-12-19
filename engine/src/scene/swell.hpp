#pragma once
#include <ifscape/ifscape.hpp>
#include <cmath>

namespace ifscape::scene {
struct Wave {
    // phase = dot(p.xz, field.xy) + field.z; field.w is the vertical amplitude
    Vec4 field;
    float phaseRate;
};
inline std::array<Wave,4> spectrum(const Ocean& ocean,double worldTime) {
    const auto wave=[&](Vec2 direction,float length,float amplitude,float offset) {
        constexpr double tau=6.283185307179586;
        const double k=tau/length;
        const double rate=-std::sqrt(9.81*k)*ocean.speed;
        const auto phase=float(std::remainder(offset+worldTime*rate,tau));
        return Wave{Vec4(direction*float(k/ocean.waveScale),phase,amplitude*ocean.waveHeight),float(rate)};
    };
    return {wave({.28f,-.96f},21,.50f,0),wave({.8f,.6f},13,.29f,2.2f),
            wave({-.62f,-.78f},8.3f,.17f,4.2f),wave({-.2f,-.98f},4.1f,.10f,1.2f)};
}
} // namespace ifscape::scene

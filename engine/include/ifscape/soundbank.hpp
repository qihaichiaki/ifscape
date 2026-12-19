#pragma once
#include <ifscape/ifscape.hpp>
#include <memory>
#include <optional>

namespace ifscape {
struct SoundOptions {
    std::string surface;          // Overrides the floor's properties.surface.
    std::string floor;            // Usually Character3D::floorId.
    std::string emitter;          // Independent cooldown key within the cue.
    std::optional<Vec3> position; // Empty for interface and screen-space sounds.
    float gain = 1, pan = 0, rate = 1, occlusion = 0;
};

// One independent variation history per bank. Call stop before discarding
// a bank within a running session. Only its active loop slots are affected.
class SoundBank {
public:
    SoundBank();
    ~SoundBank();
    SoundBank(SoundBank&&) noexcept;
    SoundBank& operator=(SoundBank&&) noexcept;
    SoundBank(const SoundBank&) = delete;
    SoundBank& operator=(const SoundBank&) = delete;

    // Replace the library only after checking all definitions and media.
    void load(Context& c, const std::string& file);
    void define(Context& c, const Json& manifest);
    // False if muted, out of range, cooling down, or over the emitter budget.
    bool play(Context& c, std::string_view cue, const SoundOptions& options = {});
    // Pre-bus level requested by the latest play. Skipped cues return zero.
    float lastGain() const;
    // A negative default selects the scene's entry fade, or 80 ms for an
    // intensity change. Retargeting the same loop keeps its sample position.
    void scene(Context& c, std::string_view name, float intensity = 0, float fade = -1);
    void layer(Context& c, std::string_view name, float gain, float fade = .08f);
    void stop(Context& c, float fade = .18f);
    void prepare(Context& c, std::string_view name) const;
    Json inspect() const;
private:
    struct Impl;
    std::unique_ptr<Impl> impl_;
    void replace(Context& c, const Json& manifest, const std::string& file);
};
} // namespace ifscape

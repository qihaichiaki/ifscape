#pragma once
#include "assets/assets.hpp"

namespace ifscape::audio {
// Shared by authored scene emitters and sound bank media.
void validateClipPath(std::string_view file);
// Append unique dependencies before the runtime compares preload lists.
// Gameplay documents and decoded media stay in their respective caches.
void expandSoundBanks(Assets& documents, Json& preload);
} // namespace ifscape::audio

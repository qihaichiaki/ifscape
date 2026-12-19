#pragma once
#include "assets/assets.hpp"

namespace ifscape::audio {
// Append unique dependencies before the runtime compares preload lists.
// Gameplay documents and decoded media stay in their respective caches.
void expandSoundBanks(Assets& documents, Json& preload);
} // namespace ifscape::audio

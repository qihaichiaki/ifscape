#pragma once
#define MA_NO_RESOURCE_MANAGER
#define MA_NO_NODE_GRAPH
#define MA_NO_ENGINE
#define MA_NO_ENCODING
#define MA_NO_GENERATION
#define MA_NO_MP3
#define MA_NO_FLAC
#define MA_NO_STDIO
#ifdef __EMSCRIPTEN__
#define MA_NO_DEVICE_IO
#endif
#include <miniaudio.h>

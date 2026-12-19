#define STB_VORBIS_NO_STDIO
#define STB_VORBIS_NO_PUSHDATA_API
#define STB_VORBIS_NO_INTEGER_CONVERSION
#define STB_VORBIS_NO_COMMENTS
#define STB_VORBIS_MAX_CHANNELS 2
#ifndef STB_VORBIS_HEADER_ONLY
#include <stdint.h>
extern const uint32_t* const ifscape_ogg_crc;
#define IFSCAPE_VORBIS_CRC ifscape_ogg_crc
#endif
#include <stb_vorbis.c>

#include "audio.hpp"
#include "miniaudio_config.h"
#define STB_VORBIS_HEADER_ONLY
#include "vorbis.c"
#include <algorithm>
#include <array>
#include <cmath>
#include <cstring>
#include <stdexcept>

namespace ifscape {
namespace {
using Data = std::span<const uint8_t>;
constexpr size_t pageFrames = 2048, pageCount = 4;
constexpr size_t pageBytes = pageCount*pageFrames*2*sizeof(float);
constexpr size_t maxFrames = 16*1024*1024; // One Web Audio buffer, 128 MiB stereo.
constexpr size_t maxResident = 192*1024*1024;
constexpr size_t maxDecoder = 2*1024*1024;
size_t livePcm{};

uint16_t u16(const uint8_t* p) {
    return uint16_t(unsigned(p[0]) | (unsigned(p[1])<<8));
}
uint32_t u32(const uint8_t* p) {
    return u16(p) | (uint32_t(u16(p+2))<<16);
}
void require(bool condition,const char* message) {
    if (!condition) throw std::runtime_error(message);
}

struct Source {
    Data data;
    size_t frames{};
    unsigned frequency{}, channels{};
    bool vorbis{};
};

constexpr auto table=[] {
    std::array<uint32_t,256> lut{};
    for (unsigned i=0;i<256;++i) {
        uint32_t n=i<<24;
        for (unsigned j=0;j<8;++j) n=(n<<1)^((n>>31) ? 0x04c11db7u : 0u);
        lut[i]=n;
    }
    return lut;
}();

// The pull decoder seeks by page and intentionally tolerates some broken
// streams. Reject bad page sizes, truncation and chained files at load time.
uint32_t checksum(Data page) {
    uint32_t crc=0;
    for (size_t i=0;i<page.size();++i) {
        const uint8_t b=i>=22 && i<26 ? 0 : page[i];
        crc=(crc<<8)^table[(crc>>24)^b];
    }
    return crc;
}

Source ogg(Data bytes) {
    Source s{bytes,0,0,0,true};
    uint32_t serial=0, sequence=0;
    bool ended=false, continued=false;
    while (!bytes.empty()) {
        const auto* p=bytes.data();
        require(!ended && bytes.size()>=27 && !std::memcmp(p,"OggS",4) && !p[4],
                "invalid Ogg page or chained stream");
        const unsigned flags=p[5], segments=p[26];
        require(flags<=7 && bool(flags&1)==continued && bool(flags&2)==!sequence &&
                u32(p+18)==sequence, "discontinuous Ogg stream");
        const size_t header=27+segments;
        require(header<=bytes.size(), "truncated Ogg segment table");
        size_t size=header;
        for (unsigned i=0;i<segments;++i) size+=p[27+i];
        require(size<=bytes.size() && checksum(bytes.first(size))==u32(p+22),
                "incomplete or corrupt Ogg page");
        if (!sequence) {
            serial=u32(p+14);
            const auto* id=p+header;
            require(size-header==30 && !std::memcmp(id,"\x01vorbis",7) && !u32(id+7),
                    "expected an Ogg Vorbis stream");
            s.channels=id[11];
            s.frequency=u32(id+12);
            require((s.channels==1 || s.channels==2) && s.frequency>=8000 && s.frequency<=48000,
                    "expected mono or stereo Vorbis at 8–48 kHz");
        }
        require(u32(p+14)==serial, "multiplexed Ogg streams are unsupported");
        continued=segments && p[header-1]==255;
        ended=(flags&4)!=0;
        const auto position=u32(p+6) | (uint64_t(u32(p+10))<<32);
        if (position!=UINT64_MAX || ended) {
            require(position>=s.frames && position<=maxFrames, "invalid or oversized Ogg granule position");
            s.frames=size_t(position);
        }
        ++sequence;
        bytes=bytes.subspan(size);
    }
    require(ended && !continued && s.frames, "missing Vorbis end page");
    return s;
}

// Large PCM16 tracks need no decoded copy. Other WAV variants retain
// miniaudio's format conversion, subject to a checked allocation budget.
Source longWave(Data bytes) {
    require(bytes.size()>=12 && !std::memcmp(bytes.data(),"RIFF",4) &&
            !std::memcmp(bytes.data()+8,"WAVE",4), "invalid WAV header");
    const size_t size=u32(bytes.data()+4);
    require(size>=4 && size<=bytes.size()-8,"truncated WAV container");
    bytes=bytes.subspan(12,size-4);
    Source s;
    while (bytes.size()>=8) {
        const auto* p=bytes.data();
        const size_t count=u32(p+4);
        require(count<=bytes.size()-8,"truncated WAV chunk");
        if (!std::memcmp(p,"fmt ",4)) {
            require(count>=16, "incomplete WAV format");
            if (u16(p+8)!=1 || u16(p+22)!=16) return {};
            s.channels=u16(p+10);
            s.frequency=u32(p+12);
            if ((s.channels!=1 && s.channels!=2) || s.frequency<8000 || s.frequency>48000) return {};
            require(u16(p+20)==2*s.channels, "invalid WAV block alignment");
        } else if (!std::memcmp(p,"data",4)) {
            s.data=bytes.subspan(8,count);
        }
        bytes=bytes.subspan(std::min(bytes.size(),8+count+(count&1)));
    }
    if (!s.channels || !s.frequency) return {};
    require(!s.data.empty() && s.data.size()%(2*s.channels)==0,"invalid WAV sample count");
    s.frames=s.data.size()/(2*s.channels);
    if (s.frames<8*s.frequency) return {};
    require(s.frames<=maxFrames,"WAV track exceeds the source frame budget");
    return s;
}

struct CloseStream {
    void operator()(stb_vorbis* v) const noexcept { stb_vorbis_close(v); }
};
using Decoder=std::unique_ptr<stb_vorbis,CloseStream>;

Decoder openVorbis(Data bytes,std::span<char> storage) {
    stb_vorbis_alloc arena{storage.data(),int(storage.size())};
    int error=0;
    Decoder decoder(stb_vorbis_open_memory(bytes.data(),int(bytes.size()),&error,&arena));
    require(bool(decoder),"invalid or oversized Vorbis setup");
    return decoder;
}
} // namespace

extern "C" const uint32_t* const ifscape_ogg_crc=table.data();

// A session owns each mutable decoder. Its source refers to immutable bytes
// held by the enclosing Assets for at least as long as the Sound. All pages
// and decoder workspace are allocated on the game thread before playback.
struct Sound::Pages {
    struct Page {
        size_t first{}, count{};
        uint64_t stamp{};
        std::array<float,2*pageFrames> pcm;
    };
    Source source;
    std::array<Page,pageCount> cache;
    std::vector<char> arena;
    Decoder decoder;
    size_t next{};
    uint64_t clock{}, seeks{}, faults{};
    bool counted{};

    explicit Pages(Source s) : source(s) {
        if (s.vorbis) {
            size_t bytes=0;
            {
                auto scratch=std::make_unique_for_overwrite<char[]>(maxDecoder);
                const auto probe=openVorbis(s.data,{scratch.get(),maxDecoder});
                const auto info=stb_vorbis_get_info(probe.get());
                require(info.sample_rate==s.frequency && unsigned(info.channels)==s.channels &&
                        stb_vorbis_stream_length_in_samples(probe.get())==s.frames,
                        "inconsistent Vorbis stream length");
                bytes=size_t(info.setup_memory_required)+std::max(info.setup_temp_memory_required,
                                                                 info.temp_memory_required)+2048;
                require(bytes<=maxDecoder,"Vorbis setup exceeds decoder memory budget");
            }
            arena.resize(bytes);
            decoder=openVorbis(s.data,arena);
            if (s.frames>pageFrames) block(s.frames-1);
        }
        block(0);
        require(!faults,"cannot read the first or last audio page");
        livePcm+=pageBytes;
        counted=true;
    }
    ~Pages() {
        if (counted) livePcm-=pageBytes;
    }

    bool read(Page& page) noexcept {
        const auto count=page.count;
        float* out=page.pcm.data();
        if (!decoder) {
            const auto* p=source.data.data()+page.first*source.channels*2;
            for (size_t i=0;i<count;++i,p+=source.channels*2) {
                const float left=int16_t(u16(p))/32768.f;
                out[2*i]=left;
                out[2*i+1]=source.channels==1 ? left : int16_t(u16(p+2))/32768.f;
            }
            return true;
        }
        if (next!=page.first) {
            ++seeks;
            if (!stb_vorbis_seek(decoder.get(),unsigned(page.first))) return false;
        }
        const int got=stb_vorbis_get_samples_float_interleaved(decoder.get(),2,out,int(2*count));
        if (got!=int(count)) return false;
        next=page.first+count;
        for (size_t i=0;i<count;++i) {
            if (source.channels==1) out[2*i+1]=out[2*i];
            if (!std::isfinite(out[2*i]) || !std::isfinite(out[2*i+1])) return false;
        }
        return true;
    }
    Block block(size_t index) noexcept {
        const auto first=index/pageFrames*pageFrames;
        auto* entry=&cache[0];
        for (auto& p:cache) {
            if (p.count && p.first==first) {
                p.stamp=++clock;
                return {p.pcm.data(),p.first,p.count};
            }
            if (p.stamp<entry->stamp) entry=&p;
        }
        entry->first=first;
        entry->count=std::min(pageFrames,source.frames-first);
        entry->stamp=++clock;
        if (!read(*entry)) {
            // Never throw into a device callback. Report any decoder failure
            // that escaped the integrity checks, and silence the damaged page.
            next=SIZE_MAX;
            ++faults;
            entry->pcm.fill(0);
        }
        return {entry->pcm.data(),first,entry->count};
    }
};

Sound::Block Sound::Clip::block(size_t frame) const noexcept {
    return pages ? pages->block(frame) : Block{pcm.get(),0,frames};
}

// Caller holds the mixer lock. Peeking must never evict a music page, move
// the streaming decoder or wait for a seek just to prime a point source.
Sound::Block Sound::Clip::cachedStart() const noexcept {
    if (!pages)
        return {pcm.get(), 0, frames};
    for (const auto& page : pages->cache)
        if (!page.first && page.count)
            return {page.pcm.data(), 0, page.count};
    return {};
}

#ifdef __EMSCRIPTEN__
// A hot edit may replace the contents without changing the name, length or
// time stamp. Only share a browser buffer when the underlying data match.
bool Sound::Clip::equivalent(const Clip& other) const {
    if (frames!=other.frames || frequency!=other.frequency || bool(pages)!=bool(other.pages)) return false;
    if (!pages) return pcm==other.pcm || !std::memcmp(pcm.get(),other.pcm.get(),frames*2*sizeof(float));
    const auto& a=pages->source;
    const auto& b=other.pages->source;
    return a.vorbis==b.vorbis && a.channels==b.channels && a.data.size()==b.data.size() &&
           (a.data.data()==b.data.data() || !std::memcmp(a.data.data(),b.data.data(),a.data.size()));
}
#endif

size_t Sound::liveDecodedBytes() { return livePcm; }

void Sound::preload(const std::string& file) {
    if (clips_.contains(file)) return;
    const bool compressed=assetExtension(file)==".ogg";
    const auto& raw=assets_.bytes(file,(compressed ? 64u : 128u)*1024*1024);
    Clip clip;
    try {
        const auto src=compressed ? ogg(raw) : longWave(raw);
        const size_t remaining=maxResident-decodedBytes_-decoderBytes_;
        if (src.frames) {
            require(remaining>=pageBytes, "insufficient audio page budget");
            clip.pages=std::make_shared<Pages>(src);
            clip.frames=src.frames;
            clip.frequency=src.frequency;
            const auto ticks=(uint64_t(src.frames)*rate+src.frequency/2)/src.frequency;
            clip.samples=2*size_t(ticks);
            clip.ratio=double(src.frames)/double(ticks);
            clip.decoded=pageBytes;
            clip.decoder=clip.pages->arena.size();
            require(clip.decoded+clip.decoder<=remaining, "insufficient audio decoder budget");
        } else {
            ma_decoder_config config=ma_decoder_config_init(ma_format_f32,2,rate);
            ma_decoder reader{};
            require(ma_decoder_init_memory(raw.data(),raw.size(),&config,&reader)==MA_SUCCESS,
                    "cannot open WAV");
            ma_uint64 count=0;
            const auto result=ma_decoder_get_length_in_pcm_frames(&reader,&count);
            ma_decoder_uninit(&reader);
            require(result==MA_SUCCESS && count && count<=maxFrames && count<=remaining/8,
                    "unsupported or oversized WAV");
            void* pcm=nullptr;
            if (ma_decode_memory(raw.data(),raw.size(),&config,&count,&pcm)!=MA_SUCCESS ||
                !pcm || !count || count>maxFrames || count>remaining/8) {
                if (pcm) ma_free(pcm,nullptr);
                throw std::runtime_error("cannot decode WAV");
            }
            clip.frames=size_t(count);
            clip.samples=2*clip.frames;
            clip.decoded=clip.samples*sizeof(float);
            livePcm+=clip.decoded;
            clip.pcm={static_cast<float*>(pcm),[bytes=clip.decoded](float* p){
                ma_free(p,nullptr);
                livePcm-=bytes;
            }};
        }
    } catch (const std::runtime_error& e) {
        throw std::runtime_error(file+": "+e.what());
    }
    const auto& stored=clips_.emplace(file,std::move(clip)).first->second;
    decodedBytes_+=stored.decoded;
    decoderBytes_+=stored.decoder;
}

void Sound::streamStats(Json& status) const {
    uint64_t streams=0, frames=0, faults=0, seeks=0;
    for (const auto& [name,c]:clips_) if (c.pages) {
        ++streams;
        frames+=c.samples/2;
        faults+=c.pages->faults;
        seeks+=c.pages->seeks;
    }
    status["pagedClips"]=streams;
    status["pagedFrames"]=frames;
    status["decoderBytes"]=decoderBytes_;
    status["pageFaults"]=faults;
    status["pageSeeks"]=seeks;
}
} // namespace ifscape

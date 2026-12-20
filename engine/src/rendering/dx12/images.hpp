#pragma once
#include "device.hpp"
#include "rendering/bc7.hpp"
#include "rendering/mesh_source.hpp"
#include "rendering/mesh_packet.hpp"
#include "rendering/quad_list.hpp"

namespace ifscape::render::dx12 {
struct Texture {
    explicit Texture(Device& d) : view(d) {}
    Resource data;
    View view;
    int width{}, height{}, levels{};
    size_t bytes{};
    bool compressed{};
    unsigned id() const { return view.id(); }
};
using Image = std::shared_ptr<Texture>;
struct Model;
struct RawBuffer;
class RayScene;
class Images {
    using Key = std::pair<std::string, bool>;
    Device& d_;
    Assets& assets_;
    Pipeline reduce_;
    std::map<Key, Image> names_;
    std::map<uint64_t, std::weak_ptr<Texture>> sources_;
    std::map<std::string, std::weak_ptr<Texture>> encoded_;
    std::map<std::string, std::weak_ptr<RawBuffer>> geometry_;
    std::shared_ptr<const bc7::Index> index_;
    std::set<std::string> failed_;
    std::string error_;
    struct Stream;
    std::unique_ptr<Stream> stream_;
    void index();
    Image claim(const std::string&, bool);
    void describeStream(Json&) const;
    const std::string* encoded(const std::string&);
    Image allocate(int w, int h, int count, bool compressed);
    Image load(const std::string&, bool material, std::span<const uint8_t> bytes);
    Image decode(const std::string&, std::span<const uint8_t>, const ImagePixels& prepared = {});
    Image bc7Image(const std::string&);
    Image rgba(int w, int h, const uint8_t* raw);
    void mips(Texture&);
    void copy(Texture&, unsigned level, const uint8_t* bytes, size_t size);

  public:
    bool pixelArt{};
    bool streamedMeshes{}, streamedAlpha{};
    Images(Device&, Assets&);
    ~Images();
    void prefetch(const std::vector<MediaHint>&, size_t);
    bool pump(RayScene*);
    std::shared_ptr<Model> claimModel(const std::string&);
    std::shared_ptr<RawBuffer> upload(const PackedGeometry&);
    Image get(const std::string& key, bool material = false);
    Image map(const ImageSource& src) { return src ? load(src.key, true, src.encoded) : Image{}; }
    QuadSheet sheet(const std::string& key);
    void trim(const Assets::Names&);
    void stats(Json&) const;
#ifdef IFSCAPE_DEV
    void review(const Bytes& before, const Bytes& after);
#endif
};
} // namespace ifscape::render::dx12

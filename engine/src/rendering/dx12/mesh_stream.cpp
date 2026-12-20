#include "scene.hpp"
#include "rays.hpp"
#include "pipeline.hpp"
#include "rendering/image_stream.hpp"
#include "rendering/mesh_packet.hpp"
#include "ReduceCS.dxil.hpp"
#include <bit>
#include <algorithm>

namespace ifscape::render::dx12 {
namespace {
struct Transfer;
using Transfers = ImageStream<Image, std::unique_ptr<Transfer>>;
struct Transfer {
    std::shared_ptr<Model> model;
    RayScene::Preparation preparation;
    std::vector<Image> images;
    std::optional<Transfers::Upload> next;
    // The published metadata is small. Large source arrays stay on the worker.
    Assets::Names dependencies;
    std::vector<SurfaceMaps<std::string>> bindings;
    std::vector<std::pair<std::string, std::string>> links;
};
} // namespace
struct Images::Stream final : Transfers {
    explicit Stream(Images& owner) : Transfers(owner.assets_), owner(owner) {}
    Images& owner;
    RayScene* rays{};
    bool allocate(Upload& next, bool) override {
        next.texture = owner.allocate(next.width, next.height, next.mipCount, !next.levels.empty());
        return true;
    }
    void copy(Upload& next, int, int rows, const uint8_t* data, size_t bytes) override {
        // A camera cut can cancel the plan between two stripes. Keep the
        // destination and its heap slot alive through this submission.
        auto& device = owner.d_;
        device.retire(next.texture);
        device.copyImage(next.texture->data.Get(), unsigned(next.level), data, bytes, next.row, rows);
        next.texture->bytes += bytes;
    }
    void complete(Upload& next) override {
        auto& image = *next.texture;
        owner.d_.barrier(image.data.Get(), D3D12_RESOURCE_STATE_COPY_DEST, shaderRead,
                         image.compressed ? D3D12_RESOURCE_BARRIER_ALL_SUBRESOURCES : 0);
        if (!image.compressed && image.levels > 1)
            owner.mips(image);
    }
    bool allocateGeometry(Upload& out, const MeshPacket& src, size_t room) override {
        if (src.allocation > room)
            return false;
        out.bytes = src.allocation;
        for (const auto& part : src.parts)
            owner.streamedAlpha |= part.material.blend;
        out.geometry = std::make_unique<Transfer>();
        auto& item = *out.geometry;
        item.model = std::make_shared<Model>();
        item.model->page = owner.geometry_[src.geometry.key].lock();
        if (!item.model->page) {
            item.model->page = std::make_shared<RawBuffer>(owner.d_, src.geometry.data.size());
            if (rays) {
                item.preparation = rays->quote(*item.model->page, src, room - out.bytes);
                out.bytes += item.preparation.charge;
            }
        }
        item.images.reserve(src.maps.size());
        return true;
    }
    void transferGeometry(Upload& out, const MeshPacket& src, size_t allowance) override {
        auto& item = *out.geometry;
        auto& page = *item.model->page;
        auto& device = owner.d_;
        if (page.used < src.geometry.data.size()) {
            const auto count = std::min(allowance, src.geometry.data.size() - page.used);
            device.retire(item.model);
            page.append(device, src.geometry.data.data() + page.used, count);
            transferred(count);
            if (page.used < src.geometry.data.size())
                return;
            page.finish(device);
            // Publish only a complete immutable upload. A visible sibling
            // may have filled the same page during an earlier stripe.
            auto& link = owner.geometry_[src.geometry.key];
            if (auto prior = link.lock()) {
                device.retire(std::move(item.model->page));
                item.model->page = std::move(prior);
            } else {
                link = item.model->page;
                if (rays && !item.preparation.pieces.empty())
                    rays->prepare(item.model->page, item.preparation);
            }
            item.preparation = {};
            allowance -= count;
        }
        while (item.images.size() < src.maps.size()) {
            if (!allowance)
                return;
            const auto& map = src.maps[item.images.size()];
            if (!item.next) {
                if (!map.hash.empty()) {
                    if (auto known = owner.encoded_[map.hash].lock()) {
                        item.images.emplace_back(std::move(known));
                        continue;
                    }
                }
                auto& piece = item.next.emplace();
                piece.levels = map.levels;
                if (piece.levels.empty()) {
                    piece.width = map.pixels.width;
                    piece.height = map.pixels.height;
                    piece.mipCount = int(std::bit_width(unsigned(std::max(piece.width, piece.height))));
                } else {
                    piece.width = piece.levels.front().width;
                    piece.height = piece.levels.front().height;
                    piece.mipCount = int(piece.levels.size());
                }
                allocate(piece, true);
            }
            auto& piece = *item.next;
            uploadRows(piece, map.levels.empty() ? map.pixels.rgba.get() : map.encoded.data(), allowance);
            if (!piece.ready)
                return;
            owner.encoded_[map.hash] = piece.texture;
            item.images.emplace_back(std::move(piece.texture));
            item.next.reset();
        }
        out.ready = true;
    }
    void publish(Upload& out, MeshPacket& src) override {
        // This is the only point where the render thread takes ownership
        // from a ready job. Neither file caches nor shared samplers have
        // been touched if the camera leaves the cell before this point.
        auto& item = *out.geometry;
        item.dependencies = std::move(src.dependencies);
        auto& model = *item.model;
        static_cast<animation::Rig&>(model) = std::move(src.rig);
        model.sections.reserve(src.parts.size());
        item.bindings.reserve(src.parts.size());
        for (auto& part : src.parts) {
            auto& section = model.sections.emplace_back();
            static_cast<MeshPart&>(section) = std::move(part);
            item.bindings.emplace_back(std::move(part.material));
        }
        model.bind(src.geometry);
        for (auto& map : src.maps)
            item.links.emplace_back(std::move(map.key), std::move(map.hash));
    }
};
Images::~Images() = default;
void Images::prefetch(const std::vector<MediaHint>& hints, size_t limit) {
    if (!streamedMeshes && limit)
        streamedMeshes = std::any_of(hints.begin(), hints.end(), [](const MediaHint& hint) {
            const auto ext = assetExtension(hint.path);
            return ext == ".glb" || ext == ".gltf";
        });
    if (!stream_ && !hints.empty())
        stream_ = std::make_unique<Stream>(*this);
    if (stream_) {
        index();
        stream_->plan(
            hints, limit,
            [&](const MediaHint& hint) -> std::string {
                if (names_.contains({hint.path, hint.repeat}))
                    return {};
                if (hint.repeat)
                    if (const auto* key = encoded(hint.path)) {
                        auto found = encoded_.find(*key);
                        if (found != encoded_.end() && !found->second.expired())
                            return {};
                        return std::string(bc7::folder) + *key + ".dds";
                    }
                return hint.path;
            },
            [catalog = index_](const Paths& paths, const std::string& key, std::span<const uint8_t> bytes,
                               size_t room) { return prepareMesh(paths, key, bytes, room, catalog.get()); });
    }
}
bool Images::pump(RayScene* rays) {
    if (!stream_)
        return false;
    // Never build on the immediate claim path. That draw may use a
    // different ray scene, or already have jobs queued on its scratch.
    stream_->rays = rays;
    const bool copied = stream_->pump(false);
    stream_->rays = nullptr;
    return copied;
}
Images::Images(Device& d, Assets& a) : d_(d), assets_(a), reduce_(compute(d, shader(dxil_ReduceCS))) {
    constexpr uint8_t white[]{255, 255, 255, 255};
    names_[{"", false}] = rgba(1, 1, white);
}

void Images::describeStream(Json& result) const {
    if (stream_)
        result["stream"] = stream_->stats();
}
Image Images::claim(const std::string& file, bool repeat) {
    if (stream_) {
        if (auto claimed = stream_->claim(file, repeat))
            return std::move(claimed->texture);
    }
    return {};
}
std::shared_ptr<Model> Images::claimModel(const std::string& file) {
    if (!stream_)
        return {};
    auto claimed = stream_->claim(file, false, true);
    if (!claimed || !claimed->geometry)
        return {};
    auto& item = *claimed->geometry;
    auto& model = *item.model;
#ifdef IFSCAPE_DEV
    model.file = file;
#endif
    assets_.bytes(file);
    assets_.dependencies(file, std::move(item.dependencies));
    if (model.library)
        model.library = assets_.animations(file, {}, [&] { return model.library; });
    for (size_t i = 0; i < item.links.size(); ++i) {
        auto& image = item.images[i];
        const auto& [key, hash] = item.links[i];
        if (!hash.empty()) {
            auto& link = encoded_[hash];
            if (auto prior = link.lock())
                image = std::move(prior);
            else
                link = image;
        }
        names_.try_emplace({key, true}, image);
    }
    auto map = [this](const std::string& key) { return key.empty() ? Image{} : get(key, true); };
    for (size_t i = 0; i < model.sections.size(); ++i) {
        auto& src = item.bindings[i];
        auto& dst = model.sections[i].material;
        static_cast<Surface&>(dst) = std::move(src);
        dst.base = map(src.base);
        dst.metalRough = map(src.metalRough);
        dst.normal = map(src.normal);
        dst.occlusion = map(src.occlusion);
        dst.glow = map(src.glow);
        dst.coatWeight = map(src.coatWeight);
        dst.coatRoughness = map(src.coatRoughness);
        dst.coatNormal = map(src.coatNormal);
        dst.brush = map(src.brush);
        dst.refractWeight = map(src.refractWeight);
        dst.fiberColor = map(src.fiberColor);
        dst.fiberRoughness = map(src.fiberRoughness);
#ifdef IFSCAPE_DEV
        model.sections[i].sources = {
            std::move(src.base),          std::move(src.metalRough), std::move(src.normal),
            std::move(src.occlusion),     std::move(src.glow),       std::move(src.coatWeight),
            std::move(src.coatRoughness), std::move(src.coatNormal), std::move(src.brush),
            std::move(src.refractWeight), std::move(src.fiberColor), std::move(src.fiberRoughness)};
#endif
    }
    return std::move(item.model);
}
} // namespace ifscape::render::dx12

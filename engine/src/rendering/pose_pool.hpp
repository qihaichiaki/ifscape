#pragma once
#include "animation/graph_state.hpp"
#include <algorithm>
#include <deque>
#include <functional>

namespace ifscape::render {
// One gather owns all evaluations. Identical clip players can share even
// when instances have different transforms, colours or node visibility.
// Never hold a Mesh reference across simulation steps or quantize its time.
class PosePool {
    struct Entry {
        const animation::Rig* rig;
        const Mesh* player;
        size_t hash, next; // one-based bucket links
        bool lod;
    };
    std::vector<Entry> entries_;
    std::vector<size_t> heads_;
    std::deque<animation::Pose> poses_; // stable addresses for all passes
    animation::PoseWorkspace workspace_;
    size_t shared_{}, private_{}, far_{}, sharedFar_{}, uploads_{}, bytes_{}, draws_{}, saved_{};

    static size_t signature(const animation::Rig& rig, const Mesh& m, bool lod) {
        size_t h = std::hash<const void*>{}(&rig);
        const auto mix = [&]<class T>(const T& value) {
            h ^= std::hash<T>{}(value) + 0x9e3779b9u + (h << 6) + (h >> 2);
        };
        mix(lod);
        mix(m.animation);
        mix(m.time);
        mix(m.loop);
        mix(m.blendAnimation);
        mix(m.blendTime);
        mix(m.blendWeight);
        mix(m.blendLoop);
        return h;
    }
    static bool same(const Mesh& a, const Mesh& b) {
        return a.time == b.time && a.loop == b.loop && a.animation == b.animation && a.blendTime == b.blendTime &&
               a.blendWeight == b.blendWeight && a.blendLoop == b.blendLoop && a.blendAnimation == b.blendAnimation;
    }
    void index(size_t i) {
        auto& entry = entries_[i];
        auto& head = heads_[entry.hash % heads_.size()];
        entry.next = head;
        head = i + 1;
    }

  public:
    void clear() {
        // Shrink after a crowd leaves. trim() releases everything when
        // resources retire, even if a new frame hasn't started.
        if (poses_.size() > entries_.size() * 2 + 8)
            poses_.resize(entries_.size());
        entries_.clear();
        std::fill(heads_.begin(), heads_.end(), 0);
        shared_ = private_ = far_ = sharedFar_ = uploads_ = bytes_ = draws_ = saved_ = 0;
    }
    const animation::Pose& get(const animation::Rig& rig, const Mesh& mesh, bool lod) {
        far_ += size_t(lod);
        // Explicit edits, captured transitions and foot anchors retain their
        // own result. Sharing only plain players keeps the key small and exact.
        const bool share = mesh.layers.empty() && mesh.constraints.empty() && mesh.morphs.empty() && !mesh.springs && !mesh.inertia &&
                           !(mesh.graph && (mesh.graph->transition || mesh.graph->correction));
        size_t hash = 0;
        if (share) {
            hash = signature(rig, mesh, lod);
            if (heads_.size() <= entries_.size()) {
                heads_.assign(std::max<size_t>(32, heads_.size() * 2), 0);
                for (size_t i = 0; i < entries_.size(); ++i)
                    if (entries_[i].player)
                        index(i);
            }
            for (size_t p = heads_[hash % heads_.size()]; p; p = entries_[p - 1].next) {
                const auto& candidate = entries_[p - 1];
                if (candidate.hash == hash && candidate.rig == &rig && candidate.lod == lod &&
                    same(*candidate.player, mesh)) {
                    ++shared_;
                    sharedFar_ += size_t(lod);
                    return poses_[p - 1];
                }
            }
        } else
            ++private_;
        const auto i = entries_.size();
        if (i == poses_.size())
            poses_.emplace_back();
        rig.evaluate(mesh, lod, poses_[i], workspace_, animation::PoseOutput::Skin);
        entries_.push_back({&rig, share ? &mesh : nullptr, hash, 0, lod});
        if (share)
            index(i);
        return poses_[i];
    }
    void upload(size_t bytes) {
        ++uploads_;
        bytes_ += bytes;
    }
    void draw(size_t actors) {
        ++draws_;
        saved_ += actors - 1;
    }
    void describe(Json& result) const {
        if (!entries_.empty() || draws_)
            result["skinning"] = {{"requests", entries_.size() + shared_},
                                  {"evaluated", entries_.size()},
                                  {"shared", shared_},
                                  {"independent", private_},
                                  {"lodRequests", far_},
                                  {"lodShared", sharedFar_},
                                  {"paletteUploads", uploads_},
                                  {"paletteBytes", bytes_},
                                  {"draws", draws_},
                                  {"savedDraws", saved_}};
    }
};
} // namespace ifscape::render

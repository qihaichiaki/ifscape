#pragma once
#include "transport.hpp"

namespace ifscape::render::dx12 {
class LiveField {
  public:
    explicit LiveField(Device& d) : d_(d) {}
    bool plan(const Context&, SceneData&, bool continuous);
    void render(SceneData, const TransportBindings&);
    size_t bytes() const;
    void stats(Json&) const;
#ifdef IFSCAPE_DEV
    void layout(Json&) const;
#endif

  private:
    static constexpr uint patterns = 16;
    struct Pair {
        Pair(Device&, size_t count);
        FieldBuffer buffers[2];
        Resource seeds;
    };
    Device& d_;
    std::unique_ptr<Transport> transport_;
    std::shared_ptr<Pair> pair_;
    FieldGrid grid_;
    FieldUpdate update_;
    Vec3 priorOrigin_{};
    std::string name_, scroll_;
    const Context* context_{};
    uint64_t tick_{};
    std::array<double, 8> times_{};
    uint count_{}, age_{}, slot_{}, period_{1}, phase_{};
    float memory_{};
    bool requested_{}, active_{};
    uint refreshed(uint& retained) const;
};
} // namespace ifscape::render::dx12

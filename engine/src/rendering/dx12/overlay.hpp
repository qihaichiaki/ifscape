#pragma once
#include "images.hpp"

namespace ifscape::render::dx12 {
class Overlay {
    Device& d_;
    QuadList list_;
    Pipeline normal_, lit_;

  public:
    Overlay(Device&, Assets&, Images&);
    int draw(const Context&, CpuView target);
    size_t glyphs() const { return list_.glyphCount(); }
#ifdef IFSCAPE_DEV
    QuadList& pickList() { return list_; }
#endif
};
} // namespace ifscape::render::dx12

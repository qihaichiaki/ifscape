#pragma once
#include "ifscape/ifscape.hpp"

namespace ifscape {
class Assets;
class ClothFit {
  public:
    explicit ClothFit(std::string id);
    ~ClothFit();
    Json sample(const Context& c, Assets& assets, uint32_t generation);

  private:
    struct Body;
    std::unique_ptr<Body> body_;
    std::string id_;
};
} // namespace ifscape

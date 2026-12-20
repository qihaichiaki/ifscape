#pragma once

#include <ifscape/ifscape.hpp>

namespace ifscape::scene {
struct Cell {
    std::string id, scene;
    Vec3 origin{0}, low{0}, high{0};
};
class CellIndex {
  public:
    explicit CellIndex(const Json& description);
    // Stable lexical order is also the tie break for coincident cells.
    std::map<std::string, size_t, std::less<>> byName;
    std::vector<Cell> cells;
    std::string follow;
    float load{}, keep{}, prepare{};
    size_t prefetchBytes{};
    struct Neighbors {
        std::map<size_t, double> distance;
        size_t checked{};
    };
    Neighbors nearPoints(const std::vector<Vec3>& points) const;

  private:
    struct Node {
        Vec3 low, high;
        size_t begin, end, children{};
    };
    std::vector<Node> nodes_;
    std::vector<size_t> indices_;
    void split(size_t index, size_t begin, size_t end);
};
} // namespace ifscape::scene

#pragma once
#include <cstddef>
#include <span>
#include <stdexcept>
#include <vector>

namespace ifscape::animation {
// Parents first, each subtree contiguous. This single table serves both the
// base pose and any number of procedural joint rotations. No recursion even
// for files authored with a very deep chain or reversed node indices.
struct Hierarchy {
    std::vector<size_t> order, first, end;
    void build(const auto& nodes) {
        const size_t total=nodes.size();
        std::vector<std::vector<size_t>> children(total+1);
        for (size_t i=0;i<total;++i) {
            const int parent=nodes[i].parent;
            if (parent>=0 && size_t(parent)>=total) throw std::runtime_error("unknown glTF parent");
            children[parent<0?total:size_t(parent)].push_back(i);
        }
        order.clear();
        order.reserve(total);
        first.resize(total);
        end.resize(total);
        struct Cursor { size_t node, next; };
        std::vector<Cursor> stack{{total,0}};
        while (!stack.empty()) {
            auto& cursor=stack.back();
            const auto& row=children[cursor.node];
            if (cursor.next==row.size()) {
                if (cursor.node<total) end[cursor.node]=order.size();
                stack.pop_back();
                continue;
            }
            const auto i=row[cursor.next++];
            first[i]=order.size();
            order.push_back(i);
            stack.push_back({i,0});
        }
        if (order.size()!=total) throw std::runtime_error("cyclic glTF transform");
    }
    std::span<const size_t> branch(size_t node) const {
        return std::span(order).subspan(first.at(node),end.at(node)-first.at(node));
    }
    bool ancestor(size_t parent, size_t child) const {
        return first.at(parent) < first.at(child) && first[child] < end.at(parent);
    }
};
} // namespace ifscape::animation

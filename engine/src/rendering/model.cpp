#include "model.hpp"

namespace ifscape::render {
Model Model::load(Assets& assets, Textures& textures, const std::string& name) {
    Model model;
    const auto image = [&](const ImageSource& ref) -> const Texture* {
        if (!ref)
            return nullptr;
        return ref.encoded.data() ? &textures.embedded(ref.key, ref.encoded) : &textures.get(ref.key, true);
    };
    decodeModel(assets, name, model,
                [&](MeshPart&& part, MaterialSource&& src, std::span<const MeshVertex> v,
                    std::span<const uint32_t> indices, std::span<const uint8_t>) {
                    auto& dst = model.geometry.emplace_back();
                    static_cast<MeshPart&>(dst) = std::move(part);
                    auto& mat = dst.material;
                    static_cast<Surface&>(mat) = std::move(src);
                    mat.base = image(src.base);
                    mat.metalRough = image(src.metalRough);
                    mat.glow = image(src.glow);
                    mat.normal = image(src.normal);
                    mat.occlusion = image(src.occlusion);
                    dst.upload(v, indices);
                });
    return model;
}

void Primitive::upload(std::span<const MeshVertex> v, std::span<const uint32_t> indices) {
    glBindVertexArray(vao.id());
    glBindBuffer(GL_ARRAY_BUFFER, vertexBuffer.id());
    glBufferData(GL_ARRAY_BUFFER, GLsizeiptr(v.size_bytes()), v.data(), GL_STATIC_DRAW);
    glBindBuffer(GL_ELEMENT_ARRAY_BUFFER, indexBuffer.id());
    glBufferData(GL_ELEMENT_ARRAY_BUFFER, GLsizeiptr(indices.size_bytes()), indices.data(), GL_STATIC_DRAW);
    attributes();
    glBindVertexArray(0);
    checkGL("mesh upload");
}
void Primitive::attributes() const {
    auto attrib = [](GLuint location, int components, size_t offset) {
        glEnableVertexAttribArray(location);
        glVertexAttribPointer(location, components, GL_FLOAT, GL_FALSE, sizeof(MeshVertex),
                              reinterpret_cast<void*>(offset));
    };
    attrib(0, 3, offsetof(MeshVertex, position));
    attrib(1, 3, offsetof(MeshVertex, normal));
    attrib(2, 2, offsetof(MeshVertex, uv));
    attrib(3, 4, offsetof(MeshVertex, color));
    attrib(4, 4, offsetof(MeshVertex, joints));
    attrib(5, 4, offsetof(MeshVertex, weights));
    attrib(6, 4, offsetof(MeshVertex, tangent));
}

} // namespace ifscape::render

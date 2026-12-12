#include "gl.hpp"
#include <stb_image.h>
#include <stb_image_write.h>
#include <algorithm>
#include <stdexcept>

namespace ifscape::render {
namespace {
void upload(Texture& texture,int w,int h,const uint8_t* rgba,bool repeat,bool mips) {
    texture.width=w; texture.height=h;
    texture.bytes=size_t(w)*h*4;
    texture.bind();
    glPixelStorei(GL_UNPACK_ALIGNMENT,1);
    glTexImage2D(GL_TEXTURE_2D,0,GL_RGBA8,w,h,0,GL_RGBA,GL_UNSIGNED_BYTE,rgba);
    glTexParameteri(GL_TEXTURE_2D,GL_TEXTURE_MIN_FILTER,mips?GL_LINEAR_MIPMAP_LINEAR:GL_LINEAR);
    glTexParameteri(GL_TEXTURE_2D,GL_TEXTURE_MAG_FILTER,GL_LINEAR);
    glTexParameteri(GL_TEXTURE_2D,GL_TEXTURE_WRAP_S,repeat?GL_REPEAT:GL_CLAMP_TO_EDGE);
    glTexParameteri(GL_TEXTURE_2D,GL_TEXTURE_WRAP_T,repeat?GL_REPEAT:GL_CLAMP_TO_EDGE);
    if (mips) {
        glGenerateMipmap(GL_TEXTURE_2D);
        texture.bytes+=texture.bytes/3;
    }
    checkGL("texture upload");
}
void pngWrite(void* user,void* pixels,int length) {
    auto& result=*static_cast<Bytes*>(user);
    auto* p=static_cast<uint8_t*>(pixels);
    result.insert(result.end(),p,p+length);
}
} // namespace

void Texture::bind(int unit) const {
    glActiveTexture(GL_TEXTURE0+unit);
    glBindTexture(GL_TEXTURE_2D,id());
}
Textures::Textures(Assets& store) : assets_(store) {
    constexpr uint8_t solid[]{255,255,255,255};
    upload(white_,1,1,solid,false,false);
}
const Texture& Textures::get(const std::string& name,bool repeat) {
    if (name.empty()) return white_;
    if (auto it=cache_.find({name,repeat});it!=cache_.end()) return it->second;
    return embedded(name,assets_.bytes(name),repeat);
}
const Texture& Textures::embedded(const std::string& key,std::span<const uint8_t> bytes,bool repeat) {
    if (auto it=cache_.find({key,repeat});it!=cache_.end()) return it->second;
    int w{},h{},n{};
    std::unique_ptr<uint8_t,void(*)(void*)> image(
        stbi_load_from_memory(bytes.data(),int(bytes.size()),&w,&h,&n,4),stbi_image_free);
    if (!image) throw std::runtime_error("texture "+key+": "+stbi_failure_reason());
    Texture t;
    upload(t,w,h,image.get(),repeat,true);
    return cache_.emplace(std::make_pair(key,repeat),std::move(t)).first->second;
}
size_t Textures::bytes() const {
    size_t total=white_.bytes;
    for (const auto& [key,t]:cache_) total+=t.bytes;
    return total;
}
Bytes readPng(int width,int height) {
    const size_t row=size_t(width)*4;
    Bytes raw(row*height);
    glPixelStorei(GL_PACK_ALIGNMENT,1);
    glReadPixels(0,0,width,height,GL_RGBA,GL_UNSIGNED_BYTE,raw.data());
    checkGL("capture");
    for (size_t y=0;y<size_t(height)/2;++y)
        std::swap_ranges(raw.data()+row*y,raw.data()+row*(y+1),raw.data()+row*(height-1-y));
    Bytes png;
    if (!stbi_write_png_to_func(pngWrite,&png,width,height,4,raw.data(),int(row)))
        throw std::runtime_error("PNG encoding failed");
    return png;
}
} // namespace ifscape::render

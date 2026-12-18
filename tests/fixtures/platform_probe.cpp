#include <cstdint>
#include <cstdio>
#include <cstdlib>
#ifdef __EMSCRIPTEN__
#include <emscripten.h>
#include <emscripten/html5.h>
#include <GLES3/gl3.h>
#else
#include <glad/gl.h>
#include <GLFW/glfw3.h>
#endif

// A tiny deterministic simulation separate from the game runtime. Both targets
// must advance the same ticks, submit actual GL work and read back its result.
struct Probe {
    int x = 4;
    void update(int axis) { x += 3 * axis; }
    void draw() const {
        glClearColor(.05f,.12f,.2f,1);
        glClear(GL_COLOR_BUFFER_BIT);
        glEnable(GL_SCISSOR_TEST);
        glScissor(x-2,10,5,5);
        glClearColor(.25f,.75f,1,1);
        glClear(GL_COLOR_BUFFER_BIT);
        glDisable(GL_SCISSOR_TEST);
    }
};
int main() {
#ifdef __EMSCRIPTEN__
    EmscriptenWebGLContextAttributes attributes;
    emscripten_webgl_init_context_attributes(&attributes);
    attributes.majorVersion = 2;
    attributes.antialias = false;
    const auto context = emscripten_webgl_create_context("#canvas",&attributes);
    if (context <= 0 || emscripten_webgl_make_context_current(context) != EMSCRIPTEN_RESULT_SUCCESS) return 2;
#else
    if (!glfwInit()) return 2;
    glfwWindowHint(GLFW_CONTEXT_VERSION_MAJOR,3);
    glfwWindowHint(GLFW_CONTEXT_VERSION_MINOR,3);
    glfwWindowHint(GLFW_OPENGL_PROFILE,GLFW_OPENGL_CORE_PROFILE);
    glfwWindowHint(GLFW_VISIBLE,GLFW_FALSE);
    GLFWwindow* window = glfwCreateWindow(96,64,"Ifscape Probe",nullptr,nullptr);
    if (!window) return 3;
    glfwMakeContextCurrent(window);
    if (!gladLoadGL(glfwGetProcAddress)) return 4;
#endif
    Probe probe;
    for (int tick=0;tick<20;++tick) {
        probe.update(tick < 16 ? 1 : -1);
        probe.draw();
    }
    uint8_t rgba[4]{};
    glReadPixels(40,12,1,1,GL_RGBA,GL_UNSIGNED_BYTE,rgba);
    bool ok = probe.x == 40 && std::abs(int(rgba[0])-64) <= 1 && std::abs(int(rgba[1])-191) <= 1
           && rgba[2] == 255 && rgba[3] == 255 && glGetError() == GL_NO_ERROR;
    std::printf("{\"ok\":%s,\"x\":%d,\"rgba\":[%u,%u,%u,%u],\"renderer\":\"%s\",\"version\":\"%s\"}\n",
        ok?"true":"false",probe.x,rgba[0],rgba[1],rgba[2],rgba[3],glGetString(GL_RENDERER),glGetString(GL_VERSION));
#ifndef __EMSCRIPTEN__
    glfwSwapBuffers(window);
    glfwPollEvents();
    glfwDestroyWindow(window);
    glfwTerminate();
#endif
    return ok ? 0 : 5;
}

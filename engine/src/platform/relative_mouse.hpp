#pragma once
#include <ifscape/ifscape.hpp>
#include <GLFW/glfw3.h>

namespace ifscape {
// Only a visible, focused native player can acquire the pointer. POINTER_LOCK
// records the result as an ordinary input edge, never a request from a replay.
class RelativeMouse {
    bool enabled_{}, requested_{true}, captured_{};
    double lastX_{}, lastY_{};

public:
    void setup(GLFWwindow* window, bool enabled) {
        enabled_ = enabled;
        if (enabled && glfwRawMouseMotionSupported())
            glfwSetInputMode(window, GLFW_RAW_MOUSE_MOTION, GLFW_TRUE);
    }
    bool captured() const { return captured_; }

    // Keep the OS cursor and the virtual position separate. A high-rate mouse
    // produces one recorded motion per poll, plus the points at button edges.
    void sample(GLFWwindow* window, Input& input) {
        if (!captured_)
            return;
        double x, y;
        glfwGetCursorPos(window, &x, &y);
        if (x != lastX_ || y != lastY_)
            input.move(input.mouse + Vec2(x - lastX_, y - lastY_));
        lastX_ = x;
        lastY_ = y;
    }

    void poll(GLFWwindow* window, Input& input, bool playing) {
        if (!enabled_)
            return;
        const bool capture = requested_ && playing && glfwGetWindowAttrib(window, GLFW_FOCUSED);
        if (capture != captured_) {
            // End active drags before GLFW restores the pre-capture cursor.
            // Its canvas position has no relation to the virtual coordinates.
            if (!capture) {
                for (const auto* name : {"LEFT", "RIGHT", "MIDDLE"})
                    input.button(name, false);
                input.key("POINTER_LOCK", false);
            }
            captured_ = capture;
            glfwSetInputMode(window, GLFW_CURSOR, capture ? GLFW_CURSOR_DISABLED : GLFW_CURSOR_NORMAL);
            if (capture)
                glfwGetCursorPos(window, &lastX_, &lastY_);
        }
        if (capture) {
            // A scene replacement may have reset Input while still focused.
            if (!input.held("POINTER_LOCK"))
                input.key("POINTER_LOCK", true);
            sample(window, input);
        }
    }

    void release() { requested_ = false; }
    bool resumeOnClick() {
        if (!enabled_ || requested_)
            return false;
        requested_ = true;
        return true;
    }
};
} // namespace ifscape

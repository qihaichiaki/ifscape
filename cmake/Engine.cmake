set(CMAKE_POLICY_VERSION_MINIMUM 3.10)
set(BOX2D_BUILD_UNIT_TESTS OFF CACHE BOOL "" FORCE)
set(BOX2D_BUILD_TESTBED OFF CACHE BOOL "" FORCE)
add_subdirectory(third_party/box2d EXCLUDE_FROM_ALL)
add_subdirectory(third_party/reactphysics3d EXCLUDE_FROM_ALL)
set_target_properties(box2d reactphysics3d PROPERTIES UNITY_BUILD ON UNITY_BUILD_BATCH_SIZE 10)
set_property(TARGET box2d reactphysics3d PROPERTY SYSTEM TRUE)
add_library(ifscape_audio STATIC engine/src/audio/miniaudio.c)
target_include_directories(ifscape_audio PRIVATE third_party/include)
target_compile_definitions(ifscape_audio PRIVATE _CRT_SECURE_NO_WARNINGS)
add_library(ifscape_core STATIC
  engine/src/audio/audio.cpp
  engine/src/core/assets.cpp
  engine/src/core/runtime.cpp
  engine/src/core/replay.cpp
  engine/src/core/world.cpp
  engine/src/core/interaction.cpp
  engine/src/physics/physics.cpp
  engine/src/physics/plane.cpp
  engine/src/physics/space.cpp
)
target_include_directories(ifscape_core PUBLIC engine/include PRIVATE engine/src)
target_include_directories(ifscape_core SYSTEM PUBLIC third_party/glm third_party/include)
target_compile_features(ifscape_core PUBLIC cxx_std_20)
if(MSVC)
  target_precompile_headers(ifscape_core PRIVATE <ifscape/ifscape.hpp>)
endif()
target_link_libraries(ifscape_core PRIVATE box2d reactphysics3d ifscape_audio)
add_library(ifscape_codecs STATIC engine/src/render/codecs.c)
target_include_directories(ifscape_codecs PRIVATE third_party/include)
target_compile_definitions(ifscape_codecs PRIVATE _CRT_SECURE_NO_WARNINGS)
add_library(ifscape_render STATIC
  engine/src/render/gl.cpp
  engine/src/render/images.cpp
  engine/src/render/canvas.cpp
  engine/src/render/renderer.cpp
  engine/src/render/animation.cpp
  engine/src/render/gltf.cpp
  engine/src/render/primitives.cpp
  engine/src/render/stage.cpp
)
target_include_directories(ifscape_render PRIVATE engine/src)
target_link_libraries(ifscape_render PUBLIC ifscape_core ifscape_platform PRIVATE ifscape_codecs)
if(MSVC)
  target_precompile_headers(ifscape_render PRIVATE <ifscape/ifscape.hpp>)
  target_compile_options(ifscape_render PRIVATE /W4 /permissive- /bigobj /wd4244 /wd4267)
endif()
if(MSVC)
  target_compile_options(ifscape_core PRIVATE /W4 /permissive- /bigobj /wd4244 /wd4267)
endif()

if(IFSCAPE_EXPORT_ENGINE)
  set(public_targets ifscape_core ifscape_render ifscape_platform ifscape_audio ifscape_codecs box2d reactphysics3d)
  if(NOT EMSCRIPTEN)
    list(APPEND public_targets glad glfw)
  endif()
  export(TARGETS ${public_targets} FILE "${CMAKE_CURRENT_BINARY_DIR}/IfscapeTargets.cmake")
endif()

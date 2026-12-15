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
# Lua's native C++ error path unwinds the C++ bindings on both hosts. Keep
# the same limited libraries in every build. No system Lua or dynamic loader.
set(lua_sources
  lapi.c lcode.c lctype.c ldebug.c ldo.c ldump.c lfunc.c lgc.c llex.c lmem.c
  lobject.c lopcodes.c lparser.c lstate.c lstring.c ltable.c ltm.c lundump.c lvm.c lzio.c
  lauxlib.c lbaselib.c lmathlib.c lstrlib.c ltablib.c lutf8lib.c)
list(TRANSFORM lua_sources PREPEND "third_party/lua/")
set_source_files_properties(${lua_sources} PROPERTIES LANGUAGE CXX)
add_library(ifscape_lua STATIC ${lua_sources})
target_include_directories(ifscape_lua SYSTEM PUBLIC third_party/lua)
target_compile_definitions(ifscape_lua PRIVATE _CRT_SECURE_NO_WARNINGS)
add_library(ifscape_core STATIC
  engine/src/audio/audio.cpp
  engine/src/core/assets.cpp
  engine/src/core/hash.cpp
  engine/src/core/runtime.cpp
  engine/src/core/script.cpp
  engine/src/core/script2d.cpp
  engine/src/core/world.cpp
  engine/src/core/interaction.cpp
  engine/src/core/sequence2d.cpp
  engine/src/physics/platform2d.cpp
  engine/src/physics/physics.cpp
  engine/src/physics/plane.cpp
  engine/src/physics/space.cpp
)
target_include_directories(ifscape_core PUBLIC engine/include PRIVATE engine/src)
if(NOT IFSCAPE_RELEASE)
  target_sources(ifscape_core PRIVATE engine/src/core/replay.cpp engine/src/core/step_trace.cpp)
endif()
if(IFSCAPE_DEV)
  target_sources(ifscape_core PRIVATE engine/src/playtest/panel.cpp engine/src/playtest/feedback.cpp
                                     engine/src/playtest/observe.cpp)
endif()
target_include_directories(ifscape_core SYSTEM PUBLIC third_party/glm third_party/include)
target_compile_features(ifscape_core PUBLIC cxx_std_20)
if(MSVC)
  target_precompile_headers(ifscape_core PRIVATE <ifscape/ifscape.hpp>)
endif()
target_link_libraries(ifscape_core PRIVATE box2d reactphysics3d ifscape_audio ifscape_lua)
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
  set(public_targets ifscape_core ifscape_render ifscape_platform ifscape_audio ifscape_codecs ifscape_lua box2d reactphysics3d)
  if(NOT EMSCRIPTEN)
    list(APPEND public_targets glad glfw)
  endif()
  export(TARGETS ${public_targets} FILE "${CMAKE_CURRENT_BINARY_DIR}/IfscapeTargets.cmake")
endif()

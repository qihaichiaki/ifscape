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
if(IFSCAPE_TESTS)
  enable_testing()
  add_executable(core_tests tests/core_tests.cpp)
  target_compile_definitions(core_tests PRIVATE TEST_OUTPUT="${CMAKE_CURRENT_BINARY_DIR}/test-output")
  target_link_libraries(core_tests PRIVATE ifscape_core)
  target_include_directories(core_tests PRIVATE engine/src)
  add_test(NAME core COMMAND core_tests)
endif()

if(IFSCAPE_PROJECT)
  file(READ "${IFSCAPE_PROJECT}/game.json" IFSCAPE_MANIFEST)
  string(JSON IFSCAPE_ID GET "${IFSCAPE_MANIFEST}" id)
  file(GLOB_RECURSE GAME_SOURCES CONFIGURE_DEPENDS "${IFSCAPE_PROJECT}/src/*.cpp")
  if(NOT GAME_SOURCES)
    message(FATAL_ERROR "No C++ files under ${IFSCAPE_PROJECT}/src")
  endif()
  add_library(ifscape_game OBJECT ${GAME_SOURCES})
  target_link_libraries(ifscape_game PUBLIC ifscape_core)
  target_include_directories(ifscape_game PRIVATE "${IFSCAPE_PROJECT}/src")
  if(NOT EMSCRIPTEN)
    add_executable(ifscape_sim EXCLUDE_FROM_ALL engine/src/platform/simulation.cpp)
    target_include_directories(ifscape_sim PRIVATE engine/src)
    target_link_libraries(ifscape_sim PRIVATE ifscape_game)
    add_executable(ifscape_player WIN32 engine/src/platform/windows.cpp)
    ifscape_metadata(ifscape_player "${IFSCAPE_ID}")
    target_compile_definitions(ifscape_player PRIVATE _CRT_SECURE_NO_WARNINGS)
    target_include_directories(ifscape_player PRIVATE engine/src)
    target_link_libraries(ifscape_player PRIVATE ifscape_game ifscape_render shell32 psapi comctl32)
    set_target_properties(ifscape_player PROPERTIES OUTPUT_NAME "${IFSCAPE_ID}"
                          RUNTIME_OUTPUT_DIRECTORY "${CMAKE_CURRENT_BINARY_DIR}/bin")
  else()
    add_executable(ifscape_player engine/src/platform/web.cpp)
    target_include_directories(ifscape_player PRIVATE engine/src)
    target_link_libraries(ifscape_player PRIVATE ifscape_game ifscape_render)
    set_target_properties(ifscape_player PROPERTIES OUTPUT_NAME game SUFFIX ".js"
                          RUNTIME_OUTPUT_DIRECTORY "${CMAKE_CURRENT_BINARY_DIR}/bin"
                          LINK_DEPENDS "${CMAKE_CURRENT_BINARY_DIR}/data.sha256")
    # Ninja must relink even if only one sidecar was removed.
    add_custom_command(TARGET ifscape_player POST_BUILD
      BYPRODUCTS "${CMAKE_CURRENT_BINARY_DIR}/bin/game.wasm" "${CMAKE_CURRENT_BINARY_DIR}/bin/game.data"
      COMMAND "${CMAKE_COMMAND}" -E true)
    target_link_options(ifscape_player PRIVATE
      "-sEXPORTED_RUNTIME_METHODS=ccall,FS" "-sFORCE_FILESYSTEM=1"
      "--preload-file" "${CMAKE_CURRENT_BINARY_DIR}/staging/data@/data")
  endif()
endif()

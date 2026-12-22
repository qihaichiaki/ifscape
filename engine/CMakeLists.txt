set(third_party "${PROJECT_SOURCE_DIR}/third_party")
set(CMAKE_POLICY_VERSION_MINIMUM 3.10)
set(BOX2D_BUILD_UNIT_TESTS OFF CACHE BOOL "" FORCE)
set(BOX2D_BUILD_TESTBED OFF CACHE BOOL "" FORCE)
add_subdirectory("${third_party}/box2d" "${PROJECT_BINARY_DIR}/third_party/box2d" EXCLUDE_FROM_ALL)
set_target_properties(box2d PROPERTIES UNITY_BUILD ON UNITY_BUILD_BATCH_SIZE 10)
set_property(TARGET box2d PROPERTY SYSTEM TRUE)

add_library(ifscape_audio STATIC src/audio/miniaudio.c src/audio/vorbis.c)
target_include_directories(ifscape_audio PRIVATE "${third_party}/include")
target_compile_definitions(ifscape_audio PRIVATE _CRT_SECURE_NO_WARNINGS)

# Lua's native C++ error path unwinds the C++ bindings on both hosts. Keep
# the same limited libraries in every build. No system Lua or dynamic loader.
set(lua_sources
  lapi.c lcode.c lctype.c ldebug.c ldo.c ldump.c lfunc.c lgc.c llex.c lmem.c
  lobject.c lopcodes.c lparser.c lstate.c lstring.c ltable.c ltm.c lundump.c lvm.c lzio.c
  lauxlib.c lbaselib.c lmathlib.c lstrlib.c ltablib.c lutf8lib.c)
list(TRANSFORM lua_sources PREPEND "${third_party}/lua/")
set_source_files_properties(${lua_sources} PROPERTIES LANGUAGE CXX)
add_library(ifscape_lua STATIC ${lua_sources})
target_include_directories(ifscape_lua SYSTEM PUBLIC "${third_party}/lua")
target_compile_definitions(ifscape_lua PRIVATE _CRT_SECURE_NO_WARNINGS)

add_library(ifscape_codecs STATIC src/animation/cgltf.c src/rendering/codecs.c)
target_include_directories(ifscape_codecs PRIVATE "${third_party}/include")
target_compile_definitions(ifscape_codecs PRIVATE _CRT_SECURE_NO_WARNINGS)

add_library(ifscape_core STATIC
  src/animation/animation.cpp
  src/animation/animation3d.cpp
  src/animation/motion_warp3d.cpp
  src/animation/animation_graph3d.cpp
  src/animation/graph.cpp
  src/animation/linear_keys.cpp
  src/animation/clip_library.cpp
  src/animation/inertial.cpp
  src/animation/inertia3d.cpp
  src/animation/motion_database.cpp
  src/animation/motion_search.cpp
  src/animation/motion_matching3d.cpp
  src/animation/motion_contacts.cpp
  src/animation/constraints.cpp
  src/animation/append.cpp
  src/animation/spring_profile.cpp
  src/animation/spring_mount.cpp
  src/animation/spring_contact.cpp
  src/animation/spring_skin.cpp
  src/animation/spring.cpp
  src/animation/rigid_rig.cpp
  src/animation/rigid_skin.cpp
  src/animation/rigid_pressure.cpp
  src/animation/rigid_drive.cpp
  src/physics/articulation.cpp
  src/physics/drive_mass.cpp
  src/physics/skin_shape.cpp
  src/physics/skin_constraint.cpp
  src/animation/footing3d.cpp
  src/animation/contact_fit3d.cpp
  src/animation/contact_pair3d.cpp
  src/animation/reaction3d.cpp
  src/animation/ragdoll3d.cpp
  src/animation/ragdoll_blend.cpp
  src/animation/ragdoll_layout.cpp
  src/animation/ragdoll_recovery.cpp
  src/animation/document.cpp
  src/animation/nodes.cpp
  src/animation/morph.cpp
  src/animation/root_motion.cpp
  src/animation/sequence2d.cpp
  src/assets/assets.cpp
  src/assets/prefetch.cpp
  src/audio/acoustics.cpp
  src/audio/audio.cpp
  src/audio/clips.cpp
  src/audio/scene.cpp
  src/audio/soundbank.cpp
  src/core/hash.cpp
  src/rendering/gltf.cpp
  src/rendering/morph_source.cpp
  src/rendering/primitives.cpp
  src/rendering/presentation.cpp
  src/physics/cloth/solver.cpp
  src/physics/cloth/hull.cpp
  src/physics/cloth/hull_source.cpp
  src/physics/cloth/proxy.cpp
  src/physics/cloth/surface.cpp
  src/physics/buoyancy3d.cpp
  src/physics/capsule_motion.cpp
  src/physics/character3d.cpp
  src/physics/collision3d.cpp
  src/physics/dynamics3d.cpp
  src/physics/joints3d.cpp
  src/physics/mesh3d.cpp
  src/physics/physics.cpp
  src/physics/plane.cpp
  src/physics/platform2d.cpp
  src/physics/space.cpp
  src/physics/surface3d.cpp
  src/physics/terrain.cpp
  src/runtime/gamepads.cpp
  src/runtime/input_track.cpp
  src/runtime/interaction.cpp
  src/runtime/menu.cpp
  src/runtime/residency.cpp
  src/runtime/runtime.cpp
  src/scene/cell_index.cpp
  src/scene/cell_library.cpp
  src/scene/cell_stream.cpp
  src/scene/motion3d.cpp
  src/scene/prefabs.cpp
  src/scene/sequence3d.cpp
  src/scene/weather.cpp
  src/scene/world.cpp
  src/scene/attachments.cpp
  src/scene/joints3d.cpp
  src/scripting/script.cpp
  src/scripting/script2d.cpp
  src/scripting/script3d.cpp
  src/scripting/script_audio.cpp
)
target_include_directories(ifscape_core PUBLIC include PRIVATE src)
if(NOT IFSCAPE_RELEASE)
  target_sources(ifscape_core PRIVATE src/replay/replay.cpp src/replay/step_trace.cpp src/replay/pose_trace.cpp
    src/replay/cloth_fit.cpp)
endif()
if(IFSCAPE_DEV)
  target_sources(ifscape_core PRIVATE src/playtest/panel.cpp src/playtest/feedback.cpp src/playtest/observe.cpp)
  if(NOT EMSCRIPTEN)
    target_sources(ifscape_core PRIVATE src/playtest/session.cpp)
  endif()
endif()
target_include_directories(ifscape_core SYSTEM PUBLIC "${third_party}/glm" "${third_party}/include")
target_compile_features(ifscape_core PUBLIC cxx_std_20)
target_link_libraries(ifscape_core PRIVATE box2d ifscape_audio ifscape_lua ifscape_codecs)
include(src/physics/Jolt.cmake)
if(WIN32)
  target_sources(ifscape_core PRIVATE src/audio/headphones.cpp src/animation/spring_fabric.cpp src/physics/fabric/jolt.cpp)
  target_link_libraries(ifscape_core PRIVATE hrtfapo)
endif()

include(src/navigation/Navigation.cmake)

add_library(ifscape_render STATIC
  src/rendering/canvas.cpp
  src/rendering/quad_list.cpp
  src/rendering/clouds.cpp
  src/rendering/cooked.cpp
  src/rendering/effects.cpp
  src/rendering/gl.cpp
  src/rendering/horizon.cpp
  src/rendering/reflections.cpp
  src/rendering/images.cpp
  src/rendering/grading.cpp
  src/rendering/texture_stream.cpp
  src/rendering/lens.cpp
  src/rendering/lighting.cpp
  src/rendering/light_grid.cpp
  src/rendering/instances.cpp
  src/rendering/placements.cpp
  src/rendering/frame_data.cpp
  src/rendering/irradiance.cpp
  src/rendering/field_grid.cpp
  src/rendering/model.cpp
  src/rendering/morph.cpp
  src/rendering/projectors.cpp
  src/rendering/pipeline.cpp
  src/rendering/renderer.cpp
  src/rendering/sea.cpp
  src/rendering/shadow_cache.cpp
  src/rendering/stage.cpp
  src/rendering/temporal.cpp
  src/rendering/ibl.cpp
  src/rendering/probes.cpp
)
if(NOT EMSCRIPTEN)
  target_sources(ifscape_render PRIVATE src/rendering/native_device.cpp src/rendering/bc7.cpp)
  include(src/rendering/dx12/Direct3D.cmake)
endif()
if(NOT IFSCAPE_RELEASE AND NOT EMSCRIPTEN)
  target_sources(ifscape_render PRIVATE src/rendering/capture.cpp src/rendering/bake_field.cpp src/rendering/probe_request.cpp)
endif()
target_include_directories(ifscape_render PRIVATE src)
target_link_libraries(ifscape_render PUBLIC ifscape_core ifscape_platform PRIVATE ifscape_codecs)
if(MSVC)
  foreach(target IN ITEMS ifscape_core ifscape_render)
    target_precompile_headers(${target} PRIVATE <ifscape/ifscape.hpp>)
    target_compile_options(${target} PRIVATE /W4 /permissive- /bigobj /wd4244 /wd4267)
  endforeach()
endif()

if(IFSCAPE_EXPORT_ENGINE)
  set(public_targets ifscape_navigation ifscape_core ifscape_render ifscape_platform ifscape_audio ifscape_codecs ifscape_lua box2d Jolt)
  if(NOT EMSCRIPTEN)
    # A shared tree holds one platform and profile. WinMain and the Lua
    # adapter never read project headers or depend on a game's ID. Export
    # the objects directly so every player still owns its resource and link.
    add_library(ifscape_windows_entry OBJECT src/platform/windows.cpp)
    target_include_directories(ifscape_windows_entry PRIVATE src)
    target_compile_definitions(ifscape_windows_entry PRIVATE _CRT_SECURE_NO_WARNINGS)
    target_link_libraries(ifscape_windows_entry PRIVATE ifscape_render)
    if(IFSCAPE_DEV)
      target_sources(ifscape_windows_entry PRIVATE src/playtest/windows_io.cpp)
    endif()
    add_library(ifscape_script_entry OBJECT src/scripting/script_game.cpp)
    target_link_libraries(ifscape_script_entry PUBLIC ifscape_core)
    list(APPEND public_targets glad glfw ifscape_windows_entry ifscape_script_entry)
  endif()
  # Player builds import the cache from the build root.
  export(TARGETS ${public_targets} FILE "${PROJECT_BINARY_DIR}/IfscapeTargets.cmake")
endif()

set(BOX2D_BUILD_UNIT_TESTS OFF CACHE BOOL "" FORCE)
set(BOX2D_BUILD_TESTBED OFF CACHE BOOL "" FORCE)
add_subdirectory(third_party/box2d EXCLUDE_FROM_ALL)
add_subdirectory(third_party/reactphysics3d EXCLUDE_FROM_ALL)
set_target_properties(box2d reactphysics3d PROPERTIES UNITY_BUILD ON UNITY_BUILD_BATCH_SIZE 10)
set_property(TARGET box2d reactphysics3d PROPERTY SYSTEM TRUE)
add_library(ifscape_core STATIC
  engine/src/core/world.cpp
  engine/src/core/interaction.cpp
  engine/src/physics/physics.cpp
  engine/src/physics/plane.cpp
  engine/src/physics/space.cpp
)
target_include_directories(ifscape_core PUBLIC engine/include PRIVATE engine/src)
target_include_directories(ifscape_core SYSTEM PUBLIC third_party/glm third_party/include)
target_compile_features(ifscape_core PUBLIC cxx_std_20)
target_link_libraries(ifscape_core PRIVATE box2d reactphysics3d)
if(MSVC)
  target_compile_options(ifscape_core PRIVATE /W4 /permissive- /bigobj /wd4244 /wd4267)
endif()
if(IFSCAPE_TESTS)
  enable_testing()
  add_executable(core_tests tests/core_tests.cpp)
  target_link_libraries(core_tests PRIVATE ifscape_core)
  target_include_directories(core_tests PRIVATE engine/src)
  add_test(NAME core COMMAND core_tests)
endif()

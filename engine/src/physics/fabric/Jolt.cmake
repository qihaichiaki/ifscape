# Isolate Jolt's CPU configuration and compilation flags from gameplay and
# other physics systems. Retain the Windows x64 CPU baseline (SSE2).
function(ifscape_jolt)
  foreach(option IN ITEMS INTERPROCEDURAL_OPTIMIZATION GENERATE_DEBUG_SYMBOLS OVERRIDE_CXX_FLAGS
      ENABLE_ALL_WARNINGS USE_STATIC_MSVC_RUNTIME_LIBRARY ENABLE_OBJECT_STREAM ENABLE_INSTALL
      PROFILER_IN_DEBUG_AND_RELEASE DEBUG_RENDERER_IN_DEBUG_AND_RELEASE JPH_USE_DX12 JPH_USE_VK
      JPH_USE_MTL USE_SSE4_1 USE_SSE4_2 USE_AVX USE_AVX2 USE_AVX512 USE_LZCNT USE_TZCNT USE_F16C USE_FMADD)
    set(${option} OFF)
  endforeach()
  add_subdirectory("${third_party}/jolt/Build" "${PROJECT_BINARY_DIR}/third_party/jolt" EXCLUDE_FROM_ALL)
  set_property(TARGET Jolt PROPERTY SYSTEM TRUE)
endfunction()
ifscape_jolt()
add_library(ifscape_fabric STATIC src/physics/fabric/jolt.cpp)
target_compile_features(ifscape_fabric PRIVATE cxx_std_20)
target_include_directories(ifscape_fabric SYSTEM PRIVATE "${third_party}/glm")
target_link_libraries(ifscape_fabric PRIVATE Jolt)
target_link_libraries(ifscape_core PRIVATE ifscape_fabric)
if(MSVC)
  target_compile_options(ifscape_fabric PRIVATE /W4 /permissive- /bigobj /wd4244 /wd4267)
endif()

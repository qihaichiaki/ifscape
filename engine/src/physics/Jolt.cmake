# One CPU backend for all worlds. Jolt propagates its layout and instruction
# set definitions to the engine, never to gameplay. Keep the x64 SSE2 baseline.
function(ifscape_jolt)
  foreach(option IN ITEMS INTERPROCEDURAL_OPTIMIZATION GENERATE_DEBUG_SYMBOLS OVERRIDE_CXX_FLAGS
      ENABLE_ALL_WARNINGS USE_STATIC_MSVC_RUNTIME_LIBRARY ENABLE_OBJECT_STREAM ENABLE_INSTALL
      PROFILER_IN_DEBUG_AND_RELEASE DEBUG_RENDERER_IN_DEBUG_AND_RELEASE JPH_USE_DX12 JPH_USE_VK
      JPH_USE_MTL USE_SSE4_1 USE_SSE4_2 USE_AVX USE_AVX2 USE_AVX512 USE_LZCNT USE_TZCNT USE_F16C USE_FMADD)
    set(${option} OFF)
  endforeach()
  # 16 category bits, 16 mask bits and a separate broad-phase mobility tag.
  set(OBJECT_LAYER_BITS 64 CACHE STRING "Jolt object layer width" FORCE)
  set(CPP_RTTI_ENABLED ON)
  set(CPP_EXCEPTIONS_ENABLED ON)
  set(CROSS_PLATFORM_DETERMINISTIC ON) # /fp:precise on MSVC, as in the host
  add_subdirectory("${third_party}/jolt/Build" "${PROJECT_BINARY_DIR}/third_party/jolt" EXCLUDE_FROM_ALL)
  set_property(TARGET Jolt PROPERTY SYSTEM TRUE)
endfunction()
ifscape_jolt()
target_sources(ifscape_core PRIVATE src/physics/jolt.cpp)
target_link_libraries(ifscape_core PRIVATE Jolt)

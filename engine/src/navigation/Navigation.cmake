# Recast Navigation 1.6.0, only the rasterizer, Detour queries, layer
# remeshing and the velocity sampler. No demo, crowd simulator or tools.
set(recast "${third_party}/recastnavigation")
add_library(ifscape_navigation STATIC
  "${recast}/Recast/Source/Recast.cpp"
  "${recast}/Recast/Source/RecastAlloc.cpp"
  "${recast}/Recast/Source/RecastArea.cpp"
  "${recast}/Recast/Source/RecastAssert.cpp"
  "${recast}/Recast/Source/RecastFilter.cpp"
  "${recast}/Recast/Source/RecastLayers.cpp"
  "${recast}/Recast/Source/RecastRasterization.cpp"
  "${recast}/Detour/Source/DetourAlloc.cpp"
  "${recast}/Detour/Source/DetourAssert.cpp"
  "${recast}/Detour/Source/DetourCommon.cpp"
  "${recast}/Detour/Source/DetourNavMesh.cpp"
  "${recast}/Detour/Source/DetourNavMeshBuilder.cpp"
  "${recast}/Detour/Source/DetourNavMeshQuery.cpp"
  "${recast}/Detour/Source/DetourNode.cpp"
  "${recast}/DetourTileCache/Source/DetourTileCacheBuilder.cpp"
  "${recast}/DetourCrowd/Source/DetourObstacleAvoidance.cpp"
)
target_include_directories(ifscape_navigation SYSTEM PUBLIC
  "${recast}/Recast/Include" "${recast}/Detour/Include"
  "${recast}/DetourTileCache/Include" "${recast}/DetourCrowd/Include")
target_link_libraries(ifscape_core PRIVATE ifscape_navigation)
target_sources(ifscape_core PRIVATE
  src/navigation/bake.cpp
  src/navigation/crowd.cpp
  src/navigation/data.cpp
  src/navigation/map.cpp
  src/navigation/route.cpp
  src/navigation/steer.cpp
  src/scripting/navigation.cpp
)
if(NOT IFSCAPE_RELEASE)
  target_sources(ifscape_core PRIVATE src/navigation/offline.cpp)
endif()

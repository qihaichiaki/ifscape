# DXIL is part of the renderer library. A player never ships the compiler
# and never reads arbitrary shader text from a game directory.
if(NOT IFSCAPE_DXC)
  find_program(IFSCAPE_DXC NAMES dxc.exe
    HINTS "$ENV{WindowsSdkVerBinPath}/x64" "$ENV{WindowsSdkDir}/bin/$ENV{WindowsSDKVersion}/x64")
endif()
if(NOT EXISTS "${IFSCAPE_DXC}")
  message(FATAL_ERROR "The native renderer needs dxc.exe from the Windows SDK. Set IFSCAPE_DXC to its x64 executable.")
endif()

set(dx_dir "${CMAKE_CURRENT_LIST_DIR}")
set(dx_out "${CMAKE_CURRENT_BINARY_DIR}/dxil")
file(MAKE_DIRECTORY "${dx_out}")
target_include_directories(ifscape_render PRIVATE "${dx_out}")
# Keep the preintegrated fabric response in the native player. Rebuild it
# offline with toolchain/assets/sheen_table.py, never on a game launch.
set_property(DIRECTORY APPEND PROPERTY CMAKE_CONFIGURE_DEPENDS "${dx_dir}/sheen.bin")
file(READ "${dx_dir}/sheen.bin" sheen_hex HEX)
string(REGEX REPLACE "(..)" "0x\\1," sheen_bytes "${sheen_hex}")
file(CONFIGURE OUTPUT "${dx_out}/sheen.hpp"
  CONTENT "static constexpr unsigned char sheenLut[] = {@sheen_bytes@};\n" @ONLY)
unset(sheen_bytes)
unset(sheen_hex)
target_sources(ifscape_codecs PRIVATE "${third_party}/meshoptimizer/src/indexcodec.cpp")
target_include_directories(ifscape_render SYSTEM PRIVATE "${third_party}/meshoptimizer/src")
target_sources(ifscape_render PRIVATE
  "${dx_dir}/../mesh_packet.cpp"
  "${dx_dir}/../mesh_clusters.cpp"
  "${dx_dir}/device.cpp"
  "${dx_dir}/queue.cpp"
  "${dx_dir}/display.cpp"
  "${dx_dir}/pipeline.cpp"
  "${dx_dir}/images.cpp"
  "${dx_dir}/mesh_stream.cpp"
  "${dx_dir}/overlay.cpp"
  "${dx_dir}/renderer.cpp"
  "${dx_dir}/geometry.cpp"
  "${dx_dir}/scene.cpp"
  "${dx_dir}/decals.cpp"
  "${dx_dir}/probes.cpp"
  "${dx_dir}/indirect.cpp"
  "${dx_dir}/occlusion.cpp"
  "${dx_dir}/rays.cpp"
  "${dx_dir}/temporal.cpp"
  "${dx_dir}/shutter.cpp"
  "${dx_dir}/meter.cpp"
  "${dx_dir}/coverage.cpp"
  "${dx_dir}/light_grid.cpp"
  "${dx_dir}/ambient.cpp"
  "${dx_dir}/reflections.cpp"
  "${dx_dir}/effects.cpp"
  "${dx_dir}/particle_field.cpp"
  "${dx_dir}/water.cpp"
  "${dx_dir}/clouds.cpp"
  "${dx_dir}/atmosphere.cpp"
  "${dx_dir}/post.cpp"
  "${dx_dir}/lens.cpp"
  "${dx_dir}/stage.cpp"
)
target_link_libraries(ifscape_render PRIVATE d3d12 dxgi bcrypt)

function(ifscape_dxil shader entry stage)
  cmake_parse_arguments(PARSE_ARGV 3 dx "BASIC;SOLID" "" "")
  set(symbol "${entry}")
  if(dx_BASIC)
    set(symbol "Basic${entry}")
    set(options -DIFSCAPE_BASIC=1)
  elseif(dx_SOLID)
    set(symbol "Solid${entry}")
    set(options -DIFSCAPE_SOLID=1)
  endif()
  set(source "${dx_dir}/shaders/${shader}.hlsl")
  set(out "${dx_out}/${symbol}.dxil.hpp")
  add_custom_command(OUTPUT "${out}"
    COMMAND "${IFSCAPE_DXC}" -nologo -O3 -WX -Ges -HV 2021 -Qstrip_debug -Qstrip_reflect
      -T "${stage}_6_6" -E "${entry}" ${options} -Vn "dxil_${symbol}" -Fh "${out}" "${source}"
    DEPENDS "${IFSCAPE_DXC}" "${source}" ${dx_UNPARSED_ARGUMENTS}
    COMMENT "Compiling ${symbol} (${stage}_6_6)" VERBATIM)
  target_sources(ifscape_render PRIVATE "${out}")
endfunction()
ifscape_dxil(overlay QuadVS vs)
ifscape_dxil(overlay QuadPS ps)
ifscape_dxil(overlay LightPS ps)
ifscape_dxil(reduce ReduceCS cs)
set(scene_headers "${dx_dir}/shaders/scene.hlsli" "${dx_dir}/shaders/objects.hlsli")
ifscape_dxil(culling PrepareCS cs ${scene_headers} "${dx_dir}/shaders/hierarchy.hlsli")
ifscape_dxil(culling PlaceCS cs ${scene_headers} "${dx_dir}/shaders/hierarchy.hlsli")
ifscape_dxil(culling SelectClustersCS cs ${scene_headers} "${dx_dir}/shaders/hierarchy.hlsli")
ifscape_dxil(pyramid PyramidCS cs "${dx_dir}/shaders/hierarchy.hlsli")
ifscape_dxil(pyramid CoarseCS cs "${dx_dir}/shaders/hierarchy.hlsli")
ifscape_dxil(lightGrid MarkLightsCS cs ${scene_headers})
ifscape_dxil(build DeformCS cs ${scene_headers} "${dx_dir}/shaders/vertex.hlsli")
ifscape_dxil(build DescriptorsCS cs ${scene_headers} "${dx_dir}/shaders/vertex.hlsli")
list(APPEND scene_headers "${dx_dir}/shaders/lighting.hlsli" "${dx_dir}/shaders/ibl.hlsli" "${dx_dir}/shaders/lightLists.hlsli" "${dx_dir}/shaders/field.hlsli")
list(APPEND scene_headers "${dx_dir}/shaders/air.hlsli" "${dx_dir}/shaders/air_sizes.hlsli" "${dx_dir}/shaders/sheen.hlsli")
foreach(kernel AirSunCS AirMultiCS AirViewCS AirDiffuseCS)
  ifscape_dxil(atmosphere ${kernel} cs ${scene_headers})
endforeach()
set(mesh_headers ${scene_headers} "${dx_dir}/shaders/vertex.hlsli" "${dx_dir}/shaders/material.hlsli" "${dx_dir}/shaders/normal.hlsli" "${dx_dir}/shaders/finish.hlsli")
list(APPEND mesh_headers "${dx_dir}/shaders/decals.hlsli")
set(screen_headers ${scene_headers} "${dx_dir}/shaders/fullscreen.hlsli")
ifscape_dxil(cells CellsCS cs)
set(cloud_headers "${dx_dir}/shaders/sky.hlsli" "${dx_dir}/shaders/cloud_trace.hlsli")
ifscape_dxil(clouds CloudPS ps ${screen_headers} ${cloud_headers})
ifscape_dxil(clouds ShadowCloudPS ps ${screen_headers} ${cloud_headers})
set(particle_headers ${scene_headers} "${dx_dir}/shaders/particle_data.hlsli")
foreach(kernel EmitCS RankCS ScanCS ScatterCS)
  ifscape_dxil(particles ${kernel} cs ${particle_headers})
endforeach()
ifscape_dxil(effects BillboardVS vs ${particle_headers})
ifscape_dxil(effects StreamVS vs ${particle_headers})
ifscape_dxil(effects RibbonVS vs ${particle_headers})
ifscape_dxil(effects EffectsPS ps ${particle_headers})
ifscape_dxil(effects EffectsFocusPS ps ${particle_headers})
list(APPEND mesh_headers "${dx_dir}/shaders/reflector.hlsli" "${dx_dir}/shaders/flux.hlsli")
set(reflection_headers ${mesh_headers} "${dx_dir}/shaders/rays.hlsli" "${dx_dir}/shaders/hit.hlsli" "${dx_dir}/shaders/radiance.hlsli" "${dx_dir}/shaders/fullscreen.hlsli")
list(APPEND reflection_headers "${dx_dir}/shaders/sky.hlsli" "${dx_dir}/shaders/path.hlsli")
set(water_headers ${reflection_headers} "${dx_dir}/shaders/cloud_trace.hlsli")
if(NOT IFSCAPE_RELEASE)
  target_sources(ifscape_render PRIVATE "${dx_dir}/capture.cpp")
  ifscape_dxil(bake CaptureCS cs ${water_headers})
endif()
target_sources(ifscape_render PRIVATE "${dx_dir}/live_field.cpp" "${dx_dir}/transport.cpp" "${dx_dir}/caustics.cpp")
ifscape_dxil(caustics ClearFluxCS cs ${water_headers})
ifscape_dxil(caustics PhotonsCS cs ${water_headers})
ifscape_dxil(transport TransportCS cs ${water_headers} "${dx_dir}/shaders/transport.hlsli")
ifscape_dxil(transport TransportCS cs SOLID ${water_headers} "${dx_dir}/shaders/transport.hlsli")
ifscape_dxil(water SeaVS vs ${water_headers})
ifscape_dxil(water SeaShadePS ps ${water_headers})
ifscape_dxil(water SeaPS ps ${water_headers})
ifscape_dxil(water SeaMotionPS ps ${water_headers})
ifscape_dxil(water SeaPS ps SOLID ${water_headers})
ifscape_dxil(water SeaMotionPS ps SOLID ${water_headers})
ifscape_dxil(water SeaSkyPS ps ${water_headers})
ifscape_dxil(water SeaSkyMotionPS ps ${water_headers})
ifscape_dxil(reflections ReflectionsPS ps ${reflection_headers})
ifscape_dxil(reflections ReflectionsPS ps SOLID ${reflection_headers})
ifscape_dxil(reflections ReflectionFilterPS ps ${reflection_headers})
ifscape_dxil(reflections RefractionsPS ps ${reflection_headers})
ifscape_dxil(reflections RefractionFilterPS ps ${reflection_headers})
list(APPEND mesh_headers ${cloud_headers})
list(APPEND mesh_headers "${dx_dir}/shaders/illustration.hlsli")
ifscape_dxil(world MeshVS vs ${mesh_headers})
ifscape_dxil(world MeshPS ps ${mesh_headers})
ifscape_dxil(world FocusPS ps ${mesh_headers})
ifscape_dxil(world DepthPS ps ${mesh_headers})
ifscape_dxil(world NormalsPS ps ${mesh_headers})
set(ambient_headers ${screen_headers} "${dx_dir}/shaders/normal.hlsli" "${dx_dir}/shaders/rays.hlsli")
ifscape_dxil(ambient AmbientPS ps ${ambient_headers})
ifscape_dxil(ambient SmoothPS ps ${ambient_headers})
list(APPEND mesh_headers "${dx_dir}/shaders/world.hlsl")
if(IFSCAPE_DEV)
  target_sources(ifscape_render PRIVATE "${dx_dir}/picking.cpp" "${dx_dir}/surfaces.cpp")
  ifscape_dxil(surfaces SurfacesVS vs ${mesh_headers})
  ifscape_dxil(surfaces SurfacesPS ps ${mesh_headers})
  ifscape_dxil(raySurfaces RaySurfacesPS ps ${mesh_headers} "${dx_dir}/shaders/rays.hlsli")
  ifscape_dxil(picking PickMeshPS ps ${mesh_headers})
  ifscape_dxil(pickSprite PickSpritePS ps "${dx_dir}/shaders/overlay.hlsl")
  ifscape_dxil(pickReduce PickPointCS cs)
  ifscape_dxil(pickReduce PickBoundsCS cs)
endif()
ifscape_dxil(motion MotionVS vs ${mesh_headers})
ifscape_dxil(motion MotionPS ps ${mesh_headers})
ifscape_dxil(rayWorld RayMeshPS ps ${mesh_headers} "${dx_dir}/shaders/rays.hlsli")
ifscape_dxil(rayMotion RayMotionPS ps ${mesh_headers} "${dx_dir}/shaders/rays.hlsli")
ifscape_dxil(world MeshPS ps BASIC ${mesh_headers})
ifscape_dxil(motion MotionPS ps BASIC ${mesh_headers})
ifscape_dxil(rayWorld RayMeshPS ps BASIC ${mesh_headers} "${dx_dir}/shaders/rays.hlsli")
ifscape_dxil(rayMotion RayMotionPS ps BASIC ${mesh_headers} "${dx_dir}/shaders/rays.hlsli")
ifscape_dxil(temporal TemporalPS ps ${screen_headers})
ifscape_dxil(shutter TileVelocityCS cs ${screen_headers})
ifscape_dxil(shutter ShutterPS ps ${screen_headers})
ifscape_dxil(meter HistogramCS cs)
ifscape_dxil(meter AdaptCS cs)
ifscape_dxil(upscale UpscalePS ps ${screen_headers} "${dx_dir}/shaders/temporal.hlsl")
ifscape_dxil(coverage AveragePS ps "${dx_dir}/shaders/fullscreen.hlsli")
ifscape_dxil(coverage AverageMotionPS ps "${dx_dir}/shaders/fullscreen.hlsli")
ifscape_dxil(coverage CompositePS ps "${dx_dir}/shaders/fullscreen.hlsli")
ifscape_dxil(screen ScreenVS vs ${screen_headers})
ifscape_dxil(screen SkyPS ps ${screen_headers} "${dx_dir}/shaders/sky.hlsli")
set(lens_headers ${screen_headers} "${dx_dir}/shaders/optics.hlsli")
ifscape_dxil(screen ResolvePS ps ${lens_headers} "${dx_dir}/shaders/exposure.hlsli")
ifscape_dxil(lens SplitPS ps ${lens_headers})
ifscape_dxil(lens SupportPS ps ${lens_headers})
ifscape_dxil(lens DiscsPS ps ${lens_headers})
ifscape_dxil(scattering ScatterPS ps ${lens_headers})
ifscape_dxil(rayScattering RayScatterPS ps ${lens_headers} "${dx_dir}/shaders/scattering.hlsl" "${dx_dir}/shaders/rays.hlsli")
ifscape_dxil(post DownPS ps ${screen_headers} "${dx_dir}/shaders/exposure.hlsli")
ifscape_dxil(post UpPS ps ${screen_headers})
ifscape_dxil(post PresentPS ps ${screen_headers})

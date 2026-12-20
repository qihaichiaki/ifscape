// Shared by the DX12 allocator and the atmosphere kernels.
static const int AirSunWidth = 256, AirSunHeight = 80;
static const int AirMultiWidth = 48, AirMultiHeight = 32;
static const int AirAngles = 64, AirRows = 96, AirGroundRows = 32;
static const int AirSteps = 32, AirDepth = AirSteps + 2;
static const int AirDiffuseWidth = 32, AirDiffuseHeight = 24;
static const float EarthKm = 6360.f, AtmosphereKm = 100.f;

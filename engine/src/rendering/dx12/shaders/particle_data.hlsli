// Shared with particle_field.hpp. Raster and GPU-generated billboards use
// exactly the same HDR, flipbook, soft intersection and focus functions.
struct Billboard {
    float4 centerSize;
    float4 color;
    float4 streakAngle;
    float4 metadata;
    float4 region;
};
struct ParticleLayer {
    float4 rowX, rowY, rowZ;
    float4 box;          // half extents, radial speed
    float4 velocity;     // mean, drag
    float4 variation;    // Cartesian half range, angular frequency
    float4 gravity;      // acceleration, shutter time for streak
    float4 sway;         // displacement, scale for sprite diameter
    float4 color, endColor;
    float4 size;         // start, end, spread, life spread
    float4 time;         // youngest continuous age, period, max life, burst age
    float4 spin;         // rotation, angular rate, emission, soft distance
    float4 fade;         // in/out (lifetime fraction), random roll, frames/s
    uint4 range;         // first output, burst count, first birth index, seed
    uint4 sheet;         // image, columns, rows, frames
};

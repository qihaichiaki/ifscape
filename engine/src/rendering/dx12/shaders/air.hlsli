// A radially symmetric atmosphere. At a given altitude the solution
// depends on elevation and relative azimuth, never camera orientation.
// All integrals use kilometres and unit solar irradiance.
#include "air_sizes.hlsli"

float airHeight(float y) {
    return clamp((y-frame.airScale.y)*frame.airScale.x,0,AtmosphereKm-.001);
}
float airTangent(float h) {
    return -sqrt(h*(2*EarthKm+h))/(EarthKm+h);
}
float airToSpace(float h, float mu) {
    float q = (EarthKm+h)*mu;
    float c = (AtmosphereKm-h)*(2*EarthKm+AtmosphereKm+h);
    float root = sqrt(q*q+c);
    return q > 0 ? c/(root+q) : root-q;
}
float airToGround(float h, float mu) {
    // Rationalized near root. Subtracting two planet radii here would
    // lose ground distances of a few centimetres.
    float q = -(EarthKm+h)*mu;
    float c = h*(2*EarthKm+h);
    return c/max(.00001,q+sqrt(max(0,q*q-c)));
}
float2 airUv(float2 fraction, float2 size) {
    return (.5+saturate(fraction)*(size-1))/size;
}
float solarRadius() {
    return max(.0001,frame.sunDir.w*(frame.airLUT.x ? .00465 : .02));
}
float3 solarTransmission(float h, float mu) {
    float limb = airTangent(h);
    float rho = sqrt(h*(2*EarthKm+h));
    float edge = sqrt(AtmosphereKm*(2*EarthKm+AtmosphereKm));
    float nearest = AtmosphereKm-h;
    float d = airToSpace(h,max(mu,limb));
    float2 fraction = float2((d-nearest)/(rho+edge-nearest),rho/edge);
    Texture2D<float4> table = ResourceDescriptorHeap[frame.airLUT.x];
    return table.SampleLevel(linearClamp,airUv(fraction,float2(AirSunWidth,AirSunHeight)),0).rgb;
}
float3 airSun(float h, float mu) {
    // Integrate an Earth-sized source for the secondary scattering field.
    return smoothstep(-.00465,.00465,mu-airTangent(h))*solarTransmission(h,mu);
}
float3 sunIrradiance(float y) {
    if (!frame.airLUT.x) return frame.sunLight.rgb;
    float h=airHeight(y), r=solarRadius();
    return frame.sunLight.rgb*solarTransmission(h,frame.sunDir.y)*smoothstep(-r,r,frame.sunDir.y-airTangent(h));
}
float airAzimuth(float3 ray) {
    float m = dot(ray.xz,ray.xz)*dot(frame.sunDir.xz,frame.sunDir.xz);
    float c = dot(ray.xz,frame.sunDir.xz)*rsqrt(max(m,1e-18));
    return acos(clamp(c,-1,1))/Pi;
}
// The two texel rows at the limb approach it from opposite sides. Do
// not interpolate the ground radiance into sky just above the tangent.
float airRow(float mu) {
    float angle = asin(clamp(mu,-1,1));
    float limb = frame.airView.z;
    if (mu<frame.airView.y)
        return .5+(AirGroundRows-1)*(1-sqrt(saturate((limb-angle)/(.5*Pi+limb))));
    return .5+AirGroundRows+(AirRows-AirGroundRows-1)*sqrt(saturate((angle-limb)/(.5*Pi-limb)));
}
float3 airUnitSky(float mu, float azimuth) {
    Texture3D<float4> view = ResourceDescriptorHeap[frame.airLUT.z];
    return view.SampleLevel(linearClamp,float3((.5+azimuth*(AirAngles-1))/AirAngles,airRow(mu)/AirRows,
                                             (AirDepth-.5)/AirDepth),0).rgb;
}
float3 airSky(float3 ray) {
    return frame.sunLight.rgb*airUnitSky(ray.y,airAzimuth(ray));
}
float3 airAmbient(float3 n) {
    Texture2D<float4> light = ResourceDescriptorHeap[(uint)frame.airView.w];
    float2 fraction = float2(airAzimuth(n),.5+asin(clamp(n.y,-1,1))/Pi);
    return frame.sunLight.rgb*frame.airScale.w*
        light.SampleLevel(linearClamp,airUv(fraction,float2(AirDiffuseWidth,AirDiffuseHeight)),0).rgb;
}
float2 airPath(float mu, float distanceToEye) {
    float h = frame.airView.x;
    float end = mu<frame.airView.y ? airToGround(h,mu) : airToSpace(h,mu);
    float t = saturate(distanceToEye*frame.airScale.x/max(end,1e-6));
    // Texel i stores the integral to end*(i/N)^2. Interpolate in
    // distance rather than index so the first interval has finite slope.
    float q = t*AirSteps*AirSteps, i = floor(sqrt(q));
    float slice = i+(q-i*i)/(2*i+1);
    return float2(airRow(mu),slice+.5);
}
float3 airTransmission(float2 path) {
    Texture2D<float4> table = ResourceDescriptorHeap[frame.airLUT.w];
    return table.SampleLevel(linearClamp,path/float2(AirRows,AirSteps+1),0).rgb;
}
float3 airPerspective(float3 color, float3 ray, float distanceToEye) {
    float2 path = airPath(ray.y,distanceToEye);
    float3 coord = float3(.5+airAzimuth(ray)*(AirAngles-1),path)/float3(AirAngles,AirRows,AirDepth);
    Texture3D<float4> view = ResourceDescriptorHeap[frame.airLUT.z];
    float3 light = view.SampleLevel(linearClamp,coord,0).rgb;
    return color*airTransmission(path)+frame.sunLight.rgb*light;
}

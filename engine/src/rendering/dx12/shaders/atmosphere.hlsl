#include "objects.hlsli"
SamplerState linearClamp : register(s0);
static const float Pi = 3.14159265;
#include "air.hlsli"

cbuffer AirOutput : register(b1) { uint target; uint second; };

// Three wavelength approximation to terrestrial molecular and aerosol
// scattering and an ozone layer centred at 25 km. Coefficients in km^-1.
struct Medium { float3 molecular; float aerosol; float3 extinction; };
Medium mediumAt(float h) {
    Medium gas;
    gas.molecular = float3(.005802,.013558,.033100)*frame.airGas.x*exp(-h/8);
    gas.aerosol = .003996*frame.airGas.y*exp(-h/1.2);
    float ozone = saturate(1-abs(h-25)/15)*frame.airGas.z;
    gas.extinction = gas.molecular + gas.aerosol/.9 + float3(.000650,.001881,.000085)*ozone;
    return gas;
}
float altitudeAt(float h, float mu, float d) {
    float c = h*(2*EarthKm+h)+d*(d+2*(EarthKm+h)*mu);
    return max(0,c/(sqrt(EarthKm*EarthKm+c)+EarthKm));
}
float3 segmentWeight(float3 extinction, float ds, inout float3 throughput) {
    float3 mass = extinction*ds;
    float3 trans = exp(-mass);
    float3 weight = throughput*select(mass<.001,ds*(1-.5*mass),(1-trans)/max(extinction,1e-12));
    throughput *= trans;
    return weight;
}

// The secant distance parameterization resolves long, nearly horizontal
// rays in the dense lower layers without wasting most of the table at noon.
[numthreads(8,8,1)]
void AirSunCS(uint2 id : SV_DispatchThreadID) {
    float edge = sqrt(AtmosphereKm*(2*EarthKm+AtmosphereKm));
    float rho = edge*id.y/(AirSunHeight-1);
    float h = min(AtmosphereKm-.001,rho*rho/(sqrt(EarthKm*EarthKm+rho*rho)+EarthKm));
    float d = lerp(AtmosphereKm-h,edge+rho,float(id.x)/(AirSunWidth-1));
    float mu = ((AtmosphereKm-h)*(2*EarthKm+h+AtmosphereKm)-d*d)/(2*d*(EarthKm+h));
    const uint count = 96;
    float3 extinction = 0;
    [loop]
    for (uint k=0;k<count;k++)
        extinction += mediumAt(altitudeAt(h,mu,(k+.5)*d/count)).extinction;
    RWTexture2D<float4> output = ResourceDescriptorHeap[target];
    output[id] = float4(exp(-extinction*(d/count)),1);
}

float3 albedo() { return clamp(frame.ground.rgb,0,.95); }
groupshared float3 scattered[64], returned[64];
// Integrate the isotropic second scatter and the response to unit incident
// radiance, then close higher orders with a geometric series (Hillaire 2020).
[numthreads(64,1,1)]
void AirMultiCS(uint2 id : SV_GroupID, uint lane : SV_GroupIndex) {
    float h = AtmosphereKm*pow(id.y/float(AirMultiHeight-1),2);
    float f = id.x*2.f/(AirMultiWidth-1)-1;
    float sun = f*abs(f);
    float limb = airTangent(h);
    bool down = lane<32;
    float width = 1+(down ? limb : -limb);
    float u = float((lane&31)+.5)/32;
    float mu = down ? -1+u*width : limb+u*width;
    float cosine = sun*mu+sqrt(saturate(1-sun*sun)*saturate(1-mu*mu))*cos(2*Pi*.61803398875*(lane+.5));
    float end = down ? airToGround(h,mu) : airToSpace(h,mu);
    float3 light = 0, transfer = 0, throughput = 1;
    const uint steps = 24;
    [loop]
    for (uint k=0;k<steps;k++) {
        // Concentrate samples toward the end nearest the ground.
        float x = (k+.5)/steps;
        float d = down ? end*(1-(1-x)*(1-x)) : end*x*x;
        float ds = end*(2.f/steps)*(down ? 1-x : x);
        float y = altitudeAt(h,mu,d);
        float solar = ((EarthKm+h)*sun+d*cosine)/(EarthKm+y);
        Medium gas = mediumAt(y);
        float3 w = segmentWeight(gas.extinction,ds,throughput)*(gas.molecular+gas.aerosol);
        light += w*airSun(y,solar)*(.25/Pi);
        transfer += w;
    }
    if (down) {
        float solar = ((EarthKm+h)*sun+end*cosine)/EarthKm;
        light += throughput*albedo()*airSun(0,solar)*(max(0,solar)/Pi);
        transfer += throughput*albedo();
    }
    scattered[lane] = light*width;
    returned[lane] = transfer*width;
    [unroll]
    for(uint s=32;s>0;s>>=1) {
        GroupMemoryBarrierWithGroupSync();
        if (lane<s) {
            scattered[lane] += scattered[lane+s];
            returned[lane] += returned[lane+s];
        }
    }
    if (!lane) {
        RWTexture2D<float4> output = ResourceDescriptorHeap[target];
        output[id] = float4(scattered[0]/max(1.28,64-returned[0]),1);
    }
}
float3 multiLight(float h,float mu) {
    float f = sign(mu)*sqrt(abs(mu));
    float2 coords = float2(.5+.5*f,sqrt(h/AtmosphereKm));
    Texture2D<float4> table = ResourceDescriptorHeap[frame.airLUT.y];
    return table.SampleLevel(linearClamp,airUv(coords,float2(AirMultiWidth,AirMultiHeight)),0).rgb*
           frame.airScale.z;
}

// Each column contains the integral from the eye to 33 distances, plus
// the complete sky or planetary ground. Extinction is azimuth-independent.
[numthreads(8,8,1)]
void AirViewCS(uint2 id : SV_DispatchThreadID) {
    float h = frame.airView.x;
    bool down = id.y<AirGroundRows;
    float u = down ? 1-float(id.y)/(AirGroundRows-1) : float(id.y-AirGroundRows)/(AirRows-AirGroundRows-1);
    float mu = sin(lerp(frame.airView.z,down ? -.5*Pi : .5*Pi,u*u));
    float sun = frame.sunDir.y;
    float phi = Pi*id.x/(AirAngles-1);
    float c = clamp(mu*sun+sqrt(saturate(1-mu*mu)*saturate(1-sun*sun))*cos(phi),-1,1);
    float g = frame.airGas.w;
    float rayleigh = (3/(16*Pi))*(1+c*c);
    float mie = 2*rayleigh*(1-g*g)/((2+g*g)*pow(max(1+g*g-2*g*c,1e-4),1.5));
    float end = down ? airToGround(h,mu) : airToSpace(h,mu);
    RWTexture3D<float4> output = ResourceDescriptorHeap[target];
    RWTexture2D<float4> attenuation = ResourceDescriptorHeap[second];
    output[uint3(id,0)]=0;
    if (!id.x) attenuation[uint2(id.y,0)]=1;
    float3 throughput = 1, light = 0;
    float start = 0;
    [loop]
    for (uint k=1;k<=AirSteps;k++) {
        float stop = end*k*k/(AirSteps*AirSteps);
        float ds = (stop-start)*.5;
        [unroll]
        for (uint j=0;j<2;j++) {
            float d = start+ds*(j+.5);
            float y = altitudeAt(h,mu,d);
            float solar = ((EarthKm+h)*sun+d*c)/(EarthKm+y);
            Medium gas = mediumAt(y);
            float3 direct = (rayleigh*gas.molecular+mie*gas.aerosol)*airSun(y,solar);
            float3 indirect = (gas.molecular+gas.aerosol)*multiLight(y,solar);
            light += (direct+indirect)*segmentWeight(gas.extinction,ds,throughput);
        }
        output[uint3(id,k)] = float4(light,0);
        if (!id.x) attenuation[uint2(id.y,k)] = float4(throughput,1);
        start = stop;
    }
    if (down) {
        float solar = ((EarthKm+h)*sun+end*c)/EarthKm;
        light += throughput*albedo()*(airSun(0,solar)*(max(0,solar)/Pi)+multiLight(0,solar));
    }
    output[uint3(id,AirDepth-1)] = float4(light,1);
}

// Lambertian sky irradiance divided by pi. Integrate in a fixed sun frame
// so rotating or orbiting a camera cannot rotate the quadrature error.
[numthreads(8,8,1)]
void AirDiffuseCS(uint2 id : SV_DispatchThreadID) {
    float theta = Pi*(float(id.y)/(AirDiffuseHeight-1)-.5);
    float phi = Pi*id.x/(AirDiffuseWidth-1);
    float3 n = float3(cos(theta)*cos(phi),sin(theta),cos(theta)*sin(phi));
    float3 light = 0;
    float mass = 0;
    const uint count = 384;
    [loop]
    for(uint k=0;k<count;k++) {
        float y = 1-(2*k+1)/float(count);
        float r = sqrt(1-y*y);
        float f = frac(k*.61803398875);
        float3 dir = float3(r*cos(2*Pi*f),y,r*sin(2*Pi*f));
        float w = saturate(dot(dir,n));
        light += w*airUnitSky(y,1-abs(2*f-1));
        mass += w;
    }
    RWTexture2D<float4> output = ResourceDescriptorHeap[target];
    output[id] = float4(light/mass,1);
}

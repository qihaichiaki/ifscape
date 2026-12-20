float3 airPoint(float3 p) {
    return (p - frame.eyeTime.w*frame.clouds.z*float3(8.7,0,2.3))/frame.clouds.y;
}
float4 vapour(float3 p) {
    Texture3D<float4> field = ResourceDescriptorHeap[frame.weather.x];
    return field.SampleLevel(tiled,p,0);
}
// Heights in metres after weather scaling. Empty columns and light
// samples avoid evaluating the two fine erosion frequencies.
float density(float3 p, bool detail) {
    float h = (p.y-460)/920;
    if (h <= 0 || h >= 1) return 0;
    // Rotate the coarse humidity field away from the erosion grid.
    // Repeating tiles then have different neighbours along a flight path.
    float2 column = float2(.856*p.x+.518*p.z,-.518*p.x+.856*p.z)*.00019;
    float4 weather = vapour(float3(column.x,.135,column.y));
    float wet = weather.r;
    float style = frame.cloudInk.w;
    float cap = clamp(.57+2.32*(wet-.43),.16,1);
    // A common flat condensation level and taller crowns give the painted
    // cloud banks a clean, readable silhouette even near the horizon.
    cap = lerp(cap, clamp(.46 + 3.15*(wet-.48), .21, 1), style);
    float base = .052*weather.g + style*(.20*weather.b + .16*weather.a);
    float body = smoothstep(base,base+lerp(.124,.10,style),h)*(1-smoothstep(.24*cap,cap,h));
    if (body < .001) return 0;
    float3 q = (p + float3(122*h,0,26*h))*lerp(float3(.00041,.00022,.00041),
                                                   float3(.00042,.00018,.00042),style);
    q.xz += (weather.gb-.52) * .065;
    float4 layer = vapour(q);
    float billow = dot(layer.gba,float3(.53,.31,.16));
    float volume = .67*wet + .33*layer.r + (frame.clouds.x-.55)*.63;
    volume += (billow-.53)*.35 - (1-body)*.34 - .425;
    float puffs = dot(layer.gba,float3(.54,.31,.15));
    float towers = .47*wet + .17*layer.r + .36*puffs + (frame.clouds.x-.52)*.46
                 - (1-body)*.176 - .421;
    volume = lerp(volume, towers, style);
    if (volume <= 0) return 0;
    if (detail) {
        float t = frame.eyeTime.w * frame.clouds.z;
        float4 edge = vapour(q*4.87+float3(0,.24,t*.005));
        float erosion = 1-dot(edge.gba,float3(.54,.29,.17));
        volume -= erosion*lerp(.128,.095,style);
        volume += (vapour(q*13.3).g-.53)*lerp(.046,.032,style);
    } else {
        volume -= .045;
    }
    return saturate(volume * lerp(7.4, 14, style));
}
float optical(float3 p, float3 sun) {
    float mass = .55*density(p + 37*sun,false);
    mass += 1.13*density(p + 96*sun,false);
    mass += 1.56*density(p + 219*sun,false);
    mass += 2.18*density(p + 443*sun,false);
    mass += 2.62*density(p + 738*sun,false);
    return mass;
}

// Integrate the same weather column for the sky, a reflected ray or a
// surface inside the layer. The limit is in unscaled weather metres.
float4 cloudPath(float3 eye, float3 ray, float limit, float rate) {
    float3 origin = airPoint(eye);
    float slope = (ray.y < 0 ? -1 : 1) * max(abs(ray.y),1e-8);
    float2 bounds = (float2(460,1380)-origin.y)/slope;
    float enter = max(0,min(bounds.x,bounds.y));
    float leave = min(limit,max(bounds.x,bounds.y));
    if (enter >= leave) return 0;
    float3 sun = frame.sunDir.xyz;
    float angle = saturate(dot(ray,sun));
    float silver = .41*pow(angle,26) + 1.14*pow(angle,170);
    float3 air = airLight(ray);
    float3 lowSun = sunIrradiance(475*frame.clouds.y);
    float3 highSun = sunIrradiance(1230*frame.clouds.y);
    float3 lowFill = frame.ambient.rgb*.31+frame.horizon.rgb*.11+frame.sky.rgb*.18;
    float3 highFill = frame.ambient.rgb*.89+frame.sky.rgb*.25;
    float art = frame.cloudInk.w;
    if (frame.airLUT.x) {
        lowFill = airAmbient(float3(0,-1,0))*.65;
        highFill = airAmbient(float3(0,1,0));
    }
    float trans = 1;
    float3 radiance = 0;
    // Keep a continuous sample spacing as the ray crosses the horizon.
    // Two ordered extinction samples share one lighting evaluation at
    // their absorption-weighted centre. Empty intervals sample no light.
    [loop]
    for (float u=enter; u<leave && trans>.008;) {
        float ds = min(min(12+u*.008,48) * rate,leave-u);
        float2 rhoPair = float2(density(origin+(u+.25*ds)*ray,true),
                                density(origin+(u+.75*ds)*ray,true));
        float centre = u + .25*ds;
        u += ds;
        if (max(rhoPair.x,rhoPair.y)<.002) continue;
        float2 hit = 1-exp(-rhoPair*(ds*lerp(.0085,.0175,art)));
        hit.y *= 1-hit.x;
        float weight = hit.x+hit.y;
        float fraction = hit.y/max(weight,1e-7);
        float d = centre + .5*ds*fraction;
        float rho = lerp(rhoPair.x,rhoPair.y,fraction);
        float3 p = origin + d*ray;
        float h = smoothstep(475,1230,p.y);
        float mass = optical(p,sun);
        float3 indirect = lerp(lowFill,highFill,h);
        // Approximate further scattering orders with wider phase
        // functions and progressively less effective extinction.
        float primary = (.31+silver)*exp(-mass*1.44);
        float bounce = (.102+.068*angle)*exp(-mass*.43) + .021*exp(-mass*.12);
        float3 direct = lerp(lowSun,highSun,h) * (primary + bounce);
        float3 lit = indirect + direct*(1+.44*(1-rho)*(1-rho));
        if (art > 0) {
            // Select bands by optical thickness towards the sun. The
            // chisel of light at the perimeter stays with the wind field.
            float key = exp(-mass*.92);
            float3 daylight = lerp(lowSun,highSun,h);
            float3 shade = frame.cloudInk.rgb * (.315 + .94*dot(frame.ambient.rgb,luma) + .29*h);
            float3 mid = shade + daylight * .074 + highFill * .19;
            float3 highlight = shade*.76 + daylight*(.236 + .076*h + silver*.48);
            float3 painted = lerp(shade,mid,smoothstep(.064,.285,key+.024*h));
            painted = lerp(painted,highlight,smoothstep(.324,.636,key+.04*h));
            painted += daylight * (.14+silver) * smoothstep(.8,.96,key)*(1-.52*rho);
            lit = lerp(lit, painted, art);
        }
        float mist = 1-exp(-d*.000044*frame.sky.w);
        if (frame.airLUT.x) lit = airPerspective(lit,ray,d*frame.clouds.y);
        else lit = lerp(lit,air,mist);
        radiance += trans*weight*lit;
        trans *= 1-weight;
    }
    float fade = 1-smoothstep(5200,13700,enter);
    float opacity = 1-trans;
    float banded = lerp(opacity,smoothstep(.09,.82,opacity),art*.84);
    return float4(radiance * (banded / max(.0001,opacity)),banded)*fade;
}

// The full layer is already integrated in view space. Only fragments
// inside it require a shorter path. No depth bleeding across silhouettes.
float3 cloudSurface(float3 color, float3 world, float2 pixel) {
    if (!frame.weather.y || frame.ground.w) return color;
    float2 elevations = float2(frame.eyeTime.y,world.y)/frame.clouds.y;
    if (max(elevations.x,elevations.y)<=460 || min(elevations.x,elevations.y)>=1380) return color;
    float2 uv = (pixel-frame.raster.xy)*frame.screen.zw;
    float3 delta = world-frame.eyeTime.xyz;
    float depth = length(delta)/frame.clouds.y;
    [branch]
    if (elevations.y <= 460 || elevations.y >= 1380 || depth >= 13800)
        return cloudLayer(color,frame.weather.y,uv,1);
    float3 ray = normalize(delta);
    float4 veil = cloudPath(frame.eyeTime.xyz, ray, depth, 1);
    float3 inside = color*(1-veil.a)+veil.rgb;
    // Match the filtered full layer as a surface leaves the volume.
    float remaining = (ray.y > 0 ? 1380-elevations.y : elevations.y-460)/max(abs(ray.y),1e-8);
    float blend = min(smoothstep(0,42,remaining),1-smoothstep(13200,13800,depth));
    return blend < 1 ? lerp(cloudLayer(color,frame.weather.y,uv,1),inside,blend) : inside;
}

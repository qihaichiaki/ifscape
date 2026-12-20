// A 2x2 atlas keeps the number of samplers fixed, including on WebGL 2.
// control.rgb holds layers 1..3 at vertex centers. Never repeat or mip
// this field across opposite ends of a tile.
uniform vec4 groundScale;
uniform vec4 groundExtent;
uniform float groundHeightBlend;

void terrainSurface(out vec3 base,out vec3 bump,out vec3 orm) {
    vec2 size=vec2(textureSize(occlusionMap,0));
    vec2 mask=(clamp(uv,0.0,1.0)*(size-1.0)+.5)/size;
    vec3 overlays=textureLod(occlusionMap,mask,0.0).rgb;
    vec4 weight=vec4(max(0.0,1.0-dot(overlays,vec3(1))),overlays);
    vec2 field=groundExtent.xy+uv*groundExtent.zw;
    vec2 dx=dFdx(uv)*groundExtent.zw;
    vec2 dy=dFdy(uv)*groundExtent.zw;
    base=vec3(0);
    bump=vec3(0);
    orm=vec3(0);
    float total=0.0;
    for (int i=0;i<4;++i) {
        float f=groundScale[i];
        if (f==0.0 || weight[i]==0.0) continue;
        vec2 quadrant=vec2(i&1,i>>1);
        // Derivatives are from the unwrapped coordinate. A wrapped 1/16
        // border covers nearby footprints. Constrain wider trilinear taps
        // to the same layer down to the last independent 1x1 quadrant mip.
        vec2 gx=dx*(f*.4375),gy=dy*(f*.4375);
        float rho=max(length(gx),length(gy));
        float limit=min(1.0,.5/max(rho,.00001));
        float margin=clamp(2.0*rho,.0625,.5);
        vec2 tile=clamp(fract(field*f)*.875+.0625,margin,1.0-margin);
        vec2 at=(quadrant+tile)*.5;
        gx*=limit;
        gy*=limit;
        vec4 normalHeight=textureGrad(normalMap,at,gx,gy);
        float w=weight[i]*exp2((normalHeight.a-.5)*groundHeightBlend*8.0);
        base+=w*linearColor(textureGrad(albedoMap,at,gx,gy).rgb);
        bump+=w*normalHeight.rgb;
        orm+=w*textureGrad(metalRoughMap,at,gx,gy).rgb;
        total+=w;
    }
    float scale=1.0/max(total,.000001);
    base*=scale;
    bump*=scale;
    orm*=scale;
}

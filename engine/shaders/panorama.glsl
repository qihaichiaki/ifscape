uniform samplerCube panorama;
uniform vec4 distant; // cos(yaw), sin(yaw), intensity (-1 if absent), background mix

vec3 skyDirection(vec3 ray) {
    return vec3(distant.x*ray.x-distant.y*ray.z,ray.y,distant.y*ray.x+distant.x*ray.z);
}

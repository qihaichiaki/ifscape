-- A collision-aware orbit. The camera looks over a stable pivot, independent
-- of the pelvis bob, the skin's facing direction and the foot solver.
local camera = {}

function camera.start(c, s)
    local cfg = c.config.view
    s.view = {yaw=cfg.yaw or 0, pitch=cfg.pitch, distance=cfg.distance, fov=cfg.fov}
end

function camera.input(c, s, a, pad, dt)
    local v, cfg = s.view, c.config.view
    local drag = c.drag()
    local keys = (a.orbitRight.held and 1 or 0) - (a.orbitLeft.held and 1 or 0)
    v.yaw = (v.yaw - (keys+pad.right[1])*cfg.turn*dt - drag[1]*cfg.drag) % 360
    v.pitch = math.max(-10, math.min(66, v.pitch + pad.right[2]*cfg.turn*dt + drag[2]*cfg.drag))
    v.distance = math.max(2.3, math.min(7, v.distance - c.wheel*0.35))
    if a.center.pressed then
        v.yaw, v.pitch, v.distance = (s.yaw-180)%360, cfg.pitch, cfg.distance
    end
end

function camera.follow(c, s)
    local cfg, v, p = c.config.view, s.view, s.actor.feet
    local yaw, pitch = math.rad(v.yaw), math.rad(v.pitch)
    local y = p[2] + cfg.height
    local response = s.actor.grounded and 0.24 or 0.43
    v.y = v.y and v.y + (y-v.y)*response or y
    local pivot = {p[1],v.y,p[3]}
    local reach = v.distance * math.cos(pitch)
    local goal = {
        p[1]+reach*math.sin(yaw), v.y+v.distance*math.sin(pitch), p[3]+reach*math.cos(yaw)
    }
    local boom = c.cameraBoom(pivot, goal, {
        length=v.length, radius=cfg.radius, recovery=cfg.recovery, mask=cfg.mask
    })
    v.length = boom.length
    -- Even at zero reach the viewing direction stays defined. The actor's
    -- nearFade handles lens clearance per pixel without hiding its shadow.
    local eye = boom.eye
    local aim = {eye[1]+pivot[1]-goal[1], eye[2]+pivot[2]-goal[2], eye[3]+pivot[3]-goal[3]}
    local sprint = math.max(0, math.min(1, (s.speed-s.jogSpeed)/3))
    v.fov = v.fov + (cfg.fov + cfg.sprintFov*sprint - v.fov)*0.11
    c.camera3D({eye=eye, target=aim, fov=v.fov})
end

return camera

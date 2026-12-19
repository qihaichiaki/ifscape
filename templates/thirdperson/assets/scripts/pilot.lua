-- Movement is relative to the camera. Only simulation state belongs in c.state.
local M = {}

function M.input(c, actions)
    local s, settings = c.state, c.config.view
    local view, pad, drag = s.view, c.gamepad(), c.drag()
    local function held(name, other)
        return (c.held(name) or c.held(other)) and 1 or 0
    end
    local x = held("D", "RIGHT") - held("A", "LEFT")
    local z = held("S", "DOWN") - held("W", "UP")
    local turn = held("E", "PAD:RB") - held("Q", "PAD:LB")
    if not pad.connected or x ~= 0 or z ~= 0 or c.mouseHeld() or c.pressed("SPACE") or c.pressed("F") then
        s.pad = false
    elseif pad.left[1] ~= 0 or pad.left[2] ~= 0 or pad.right[1] ~= 0 or pad.right[2] ~= 0
        or c.pressed("PAD:A") or c.pressed("PAD:X") then
        s.pad = true
    end
    if s.phase == "won" then return end
    local speed = settings.turnSpeed / 60
    view.yaw = (view.yaw - (pad.right[1]+turn)*speed - drag[1]*settings.dragScale) % 360
    view.pitch = math.max(4, math.min(63, view.pitch + pad.right[2]*speed + drag[2]*settings.dragScale))
    local align = c.pressed("C") or c.pressed("PAD:RS")
    if align then view.yaw, view.pitch = 0, settings.pitch end

    x, z = x + pad.left[1], z + pad.left[2]
    local orbit = align or turn ~= 0 or c.mouseHeld() or pad.right[1] ~= 0 or pad.right[2] ~= 0
    if s.intro < 1 or x ~= 0 or z ~= 0 or actions.jump.pressed or orbit then
        s.intro = math.max(0, s.intro - 1/32)
    end
    if orbit then view.manual = true end
    if align then view.manual = false end
    local angle = math.rad(view.yaw)
    local sn, cs = math.sin(angle), math.cos(angle)
    s.input = {
        move={x*cs + z*sn, z*cs - x*sn}, jump=actions.jump.pressed,
        jumpHeld=actions.jump.held, cancelled=actions.cancelled
    }
    s.use = actions.interact.pressed
    -- Let go after a rescue. Holding forward through a ferry crossing is safe.
    if s.mustRelease and x*x+z*z < .01 and not actions.jump.held then s.mustRelease = false end
    if s.mustRelease or s.stage == "sailing" then s.input = {move={0,0}, cancelled=true} end
end

-- Joint-local measurements in metres, including the curled lip of the boot.
local function boot(side)
    return {hip="thigh"..side, knee="shin"..side, ankle="boot"..side, halfWidth=.08,
            heel={0,-.134,.073}, ball={0,-.134,-.12}, tip={0,-.126,-.203}}
end

local function landFeet(c)
    local s = c.state
    -- Reserve slots 1 and 2 for feet. Sample the authored pose every tick.
    for i = s.footCount or 0, 1, -1 do c.constraint3D("courier", i, false) end
    s.footCount = 0
    if s.airborne then s.drop=0; return end
    local fit = c.footing3D("courier", {boot("L"),boot("R")},
                           {drop=s.drop or 0, maxDrop=.068, mask=c.config.motion.mask})
    local p = s.actor.feet
    s.drop, s.footCount = fit.drop, #fit.constraints
    if s.drop > 0 then c.set("courier", {position={p[1],p[2]-s.drop,p[3]}}) end
    for index, rule in ipairs(fit.constraints) do c.constraint3D("courier", index, rule) end
end

local function animate(c)
    local s, actor = c.state, c.state.actor
    local vx, vz = actor.velocity[1], actor.velocity[3]
    local speed = math.sqrt(vx*vx + vz*vz)
    local pose, rate, facing = "idle", 1, s.yaw
    if actor.landed and s.airborne then
        s.landUntil = c.frame + 7
        c.play("assets/sound/step.wav", .31, 0, .82)
    end
    s.airborne = not actor.grounded
    if s.phase == "won" then
        pose, facing = "wave", 252
    elseif s.intro == 1 and c.frame < 97 then
        pose = "wave"
    elseif s.airborne then
        pose = actor.velocity[2] > 0 and "jump" or "fall"
        if actor.jumped then c.play("assets/sound/hop.wav", .28) end
    elseif c.frame < (s.landUntil or 0) then
        pose = "land"
    elseif speed > .2 then
        pose, rate = "run", math.max(.36, speed/6)
        s.stride = (s.stride or 0) + speed/60
        if s.stride > 1.14 then
            s.stride = s.stride - 1.14
            c.play("assets/sound/step.wav", .13, 0, c.random(.96, 1.13))
        end
    end
    if speed > .2 and s.phase == "play" then facing = math.deg(math.atan(-vx, -vz)) end
    s.yaw = (s.yaw + ((facing - s.yaw + 180) % 360 - 180)*.235) % 360
    s.pose = pose
    c.set("courier", {position=actor.feet, rotation={0,s.yaw,0}})
    c.animate("courier", pose, {fade=.085, speed=rate, loop=pose ~= "jump" and pose ~= "land"})
    landFeet(c)
    if s.airborne then
        for _, hand in ipairs({"mittL","mittR"}) do
            c.trail(hand, c.socket("courier", hand).position, "#ffda75", .056, .17, 1.8)
        end
    end
end

local function ease(t) return t*t*(3-2*t) end

local function follow(c)
    local s, cfg = c.state, c.config.view
    local view, feet = s.view, s.actor.feet
    -- Frame the courier to one side on departure and on delivery.
    local intro = ease(s.intro)
    local win = s.delivered and ease(math.min(1,(c.frame-s.delivered)/42)) or 0
    -- Arc over the crossing once. Manual orbit takes priority.
    local sway = s.stage == "sailing" and math.sin(math.pi*s.voyage)^2 or 0
    if view.manual then sway = (view.arc or 0)*.85 end
    view.arc = sway
    -- Smooth only the vertical component. Turning and braking stay responsive.
    local y = feet[2] + 1.4 - .2*intro - .33*win
    view.y = view.y and view.y + (y-view.y)*.27 or y
    local pivot = {feet[1],view.y,feet[3]}
    local heading = math.rad(view.yaw + 34*intro - 43*sway + ((72-view.yaw+180)%360 - 180)*win)
    local pitch = math.rad(view.pitch + (9-view.pitch)*intro + (8-view.pitch)*win - 8*sway)
    local distance = cfg.distance + (4.33-cfg.distance)*intro + (3.75-cfg.distance)*win + 1.28*sway
    local reach = distance * math.cos(pitch)
    local eye = {
        pivot[1] + reach*math.sin(heading), pivot[2] + distance*math.sin(pitch),
        pivot[3] + reach*math.cos(heading)
    }
    local boom = c.cameraBoom(pivot, eye, {
        radius=cfg.radius, length=view.length, recovery=cfg.recovery, mask=cfg.mask
    })
    view.length = boom.length
    c.set("courier", {visible=boom.length > .75})
    local offset = (1.2*intro - 1.03*win - .86*sway)*boom.length/distance
    local aim = {pivot[1]+offset*math.cos(heading), pivot[2], pivot[3]-offset*math.sin(heading)}
    c.camera3D({eye=boom.eye, target=aim})
end

function M.present(c)
    animate(c)
    follow(c)
end

return M

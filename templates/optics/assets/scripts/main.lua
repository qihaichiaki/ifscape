-- The three rings are ordinary entities with a common pivot. The scene
-- defines the optical materials, light and receiving region.
local function bound(x, lo, hi)
    return math.max(lo, math.min(hi, x))
end

local function look(c, index)
    local s, v = c.state, c.config.views[index]
    s.view = index
    s.goal = {v.target[1],v.target[2],v.target[3],v.yaw,v.pitch,v.radius,v.fov,v.focus,v.aperture}
    s.time = 0
end

local function start(c)
    local s, env = c.state, c.environment()
    s.region, s.sun = env.caustics, env.direction
    s.focused, s.sweep = s.region ~= nil and s.region ~= false, 0
    s.frosted, s.paused, s.tour, s.help = false, false, false, true
    local coating = c.material3D("Cobalt", "blue")
    s.glass = coating and coating.roughness or .062
    s.phase, s.notice = 0, 6
    look(c, 1)
    s.current = {table.unpack(s.goal)}
end

local function camera(c, dt, pad)
    local s, drag = c.state, c.drag()
    local horizontal = (c.held("RIGHT") and 1 or 0) - (c.held("LEFT") and 1 or 0)
    local vertical = (c.held("UP") and 1 or 0) - (c.held("DOWN") and 1 or 0)
    horizontal = horizontal+pad.right[1]
    vertical = vertical-pad.right[2]
    if horizontal~=0 or vertical~=0 or drag[1]~=0 or drag[2]~=0 or c.wheel~=0 or pad.left[2]~=0 then
        s.tour = false
        local g = s.goal
        g[4] = bound(g[4] + horizontal*dt*27 - drag[1]*.12, -25, 32)
        g[5] = bound(g[5] + vertical*dt*20 + drag[2]*.11, 4, 36)
        g[7] = bound(g[7] - c.wheel*1.6 + pad.left[2]*dt*14, 11, 34)
    end
    local p = s.current
    local a = 1 - math.exp(-7.8*dt)
    for i=1,#p do
        local gap = s.goal[i] - p[i]
        p[i] = math.abs(gap) < .00001 and s.goal[i] or p[i]+a*gap
    end
    local yaw, pitch = math.rad(p[4]), math.rad(p[5])
    local r = p[6]*math.cos(pitch)
    c.camera3D({
        eye={p[1]+r*math.sin(yaw), p[2]+p[6]*math.sin(pitch), p[3]+r*math.cos(yaw)},
        target={p[1],p[2],p[3]}, fov=p[7], focus=p[8], aperture=p[9]
    })
end

local function update(c,dt)
    local s = c.state
    local pad = c.gamepad()
    local function pressed(key,button)
        if c.pressed(key) then s.pad=false; return true end
        if c.pressed("PAD:"..button) then s.pad=true; return true end
        return false
    end
    if pressed("R","B") then c.reset() return end
    s.time, s.notice = s.time+dt, math.max(0,s.notice-dt)
    if pressed("H","BACK") then s.help=not s.help or s.notice==0; s.notice=6 end
    if pressed("T","START") then s.tour=not s.tour; s.time=0; s.notice=3 end
    if s.tour and s.time>=6 then look(c,s.view % #c.config.views+1) end
    local change = (pressed("E","RB") and 1 or 0) - (pressed("Q","LB") and 1 or 0)
    if change~=0 then
        look(c,(s.view-1+change) % #c.config.views+1)
        s.tour,s.notice = false,3
    end
    for i=1,#c.config.views do
        if c.pressed(tostring(i)) then
            look(c,i)
            s.pad=false
            s.tour,s.notice = false,3
        end
    end
    if pressed("SPACE","A") then s.paused=not s.paused; s.notice=3 end
    if pressed("C","X") and s.region then
        s.focused=not s.focused
        c.environment({caustics=s.focused and s.region or false})
        s.notice=3
    end
    if pressed("F","Y") then
        s.frosted=not s.frosted
        c.material3D("Cobalt", "blue", {roughness=s.frosted and .52 or s.glass})
        s.notice=3
    end
    local light=(c.held("L") and 1 or 0) - (c.held("J") and 1 or 0)
    light = light+pad.rt-pad.lt
    if light~=0 then
        s.sweep=(s.sweep+light*dt*.72)%(2*math.pi)
        local x,z,co,si=s.sun[1],s.sun[3],math.cos(s.sweep),math.sin(s.sweep)
        c.environment({direction={x*co+z*si,s.sun[2],z*co-x*si}})
    end
    if not s.paused then
        s.phase = (s.phase+dt*4) % 360
        c.set("Meridian",{rotation={0,s.phase,0}})
        c.set("Equator",{rotation={0,-s.phase*2,0}})
        c.set("Ecliptic",{rotation={0,s.phase*3,0}})
    end
    camera(c,dt,pad)
end

local function draw(c)
    local s = c.state
    if not s.help or s.notice<=0 then return end
    local a=math.min(1,s.notice*2)
    local gold,white="#ffdb99","#fff5dc"
    c.rect(38,39,292,104,"#0c191c",8,a*.84)
    c.rect(58,59,24,2,gold,1,a)
    c.text("0"..s.view.."   /   04",92,52,14,gold,"left",a,1.7)
    c.text(s.tour and "巡展" or "星仪陈列室",309,52,15,white,"right",a,1.5)
    c.text(c.config.views[s.view].name,57,87,26,white,"left",a,3)
    c.text((s.focused and "焦散" or "直透").."    "..(s.frosted and "磨砂" or "抛光"),309,97,15,gold,"right",a)
    c.rect(232,793,976,49,"#0c191c",8,a*.88)
    local hint = s.pad and "LB / RB  取景      右摇杆  环视      左摇杆  变焦      扳机  日照      X  焦散      Y  蓝球      A  星仪      START  巡展"
        or "1–4  取景      拖动  环视      滚轮  变焦      J / L  日照      C  焦散      F  蓝球      空格  星仪      T  巡展      H  帮助"
    c.text(hint,720,808,17,white,"center",a)
end

return {start=start, update=update, draw=draw}

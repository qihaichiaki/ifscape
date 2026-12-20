-- Short formation benchmark. Each column is a lane.
-- Freeze the formation before steering to keep the solve independent of actor order.
local actors = {}

local function start(c)
    local cfg = c.config
    if cfg.nav and not cfg.idle then c.navBake3D("field", {cell=.25}) end
    for i=1,cfg.count do
        local id = "actor"..i
        local feet = c.entity(id).position
        actors[i] = {
            id=id, actor={feet=feet,velocity={0,0,0}}, goal={feet[1],0,-28}, yaw=180,
            speed=1.4+((i*97)%151)*.01, phase=(i*.6180339887)%1
        }
    end
end

local function steer(c, avoid)
    local snapshot = {}
    if c.config.group then
        for i,a in ipairs(actors) do
            snapshot[i] = {id=a.id,feet=a.actor.feet,velocity=a.actor.velocity,goal=a.goal,
                speed=a.speed,stopDistance=.7}
        end
        local steps = c.navSteer3D("field",snapshot)
        for i,a in ipairs(actors) do
            if steps[i].status=="arrived" then a.goal[3] = -a.goal[3] end
            a.move = steps[i].move
        end
        return
    end
    if avoid then
        for i,a in ipairs(actors) do
            snapshot[i] = {feet=a.actor.feet, velocity=a.actor.velocity}
        end
    end
    for i,a in ipairs(actors) do
        local state = a.actor
        local neighbors = {}
        if avoid then
            for _,j in ipairs({i-16,i-1,i+1,i+16}) do
                if snapshot[j] and math.abs((j-1)%16-(i-1)%16)<=1 then
                    neighbors[#neighbors+1] = snapshot[j]
                end
            end
        end
        local step = c.navSteer3D("field",a.id,{feet=state.feet,velocity=state.velocity},a.goal,
            {speed=a.speed,stopDistance=.7},neighbors)
        if step.status=="arrived" then a.goal[3] = -a.goal[3] end
        a.move = step.move
    end
end

local function updateCrowd(c, dt)
    local cfg = c.config
    if cfg.idle then return end
    if cfg.nav then steer(c, cfg.neighbors) end
    local checksum, grounded, hand = 0, 0, 0
    for i,a in ipairs(actors) do
        local state = a.actor
        local move = a.move or {0,-1}
        local travel, speed = a.speed*dt, a.speed
        if cfg.character then
            local nextState = c.character3D(state,{move=move},{speed=a.speed})
            local dx,dz = nextState.feet[1]-state.feet[1], nextState.feet[3]-state.feet[3]
            travel = math.sqrt(dx*dx+dz*dz)
            speed = travel/dt
            a.actor = nextState
            if nextState.grounded then grounded = grounded+1 end
        else
            state.feet = {state.feet[1]+move[1]*travel,0,state.feet[3]+move[2]*travel}
            state.velocity = {move[1]*speed,0,move[2]*speed}
        end
        if cfg.set then
            if math.abs(move[1])+math.abs(move[2])>.01 then a.yaw = math.deg(math.atan(move[1],move[2])) end
            c.set(a.id,{position=a.actor.feet,rotation={0,a.yaw,0}})
        end
        if cfg.graph then
            c.animationGraph3D(a.id,"assets/actor.graph.json",
                {grounded=true,rest=false,speed=speed,travel=travel,plant=a.phase},{output="pose"})
        end
        if cfg.socket then hand = hand+c.socket(a.id,"hand_r").position[1] end
        checksum = checksum+i*a.actor.feet[3]
    end
    c.state.grounded, c.state.check, c.state.hand = grounded, checksum, hand
end

return {start=start,update=function() end,afterPhysics=updateCrowd}

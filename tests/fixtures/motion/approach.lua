local motion="assets/take.motion.json"
local hand={actor="buyer",node="hand_l",point="index_04_leaf_l",motion=motion,event="pass"}
local p,button,controller,plan,yaw,phase,gait
local tuning={speed=1.28,accel=14,brake=15,height=1.8,radius=.35}
local function distance(a,b)
    return math.sqrt((a[1]-b[1])^2+(a[2]-b[2])^2+(a[3]-b[3])^2)
end

local function tip(c)
    return c.socket("buyer",hand.point).position
end

local function start(c)
    local actor=c.entity("buyer")
    controller={feet=actor.position}
    yaw=actor.rotation[2]
    local point=c.entity("button").position
    button={point[1],point[2],point[3]-.0625}
    local before=tip(c)
    local stance={yaw=c.config.yaw,height=0,reserve=.018}
    plan=c.contactApproach3D(hand,button,stance)
    local clip={actor=hand.actor,node=hand.node,point=hand.point,animation="Interact",time=22/30}
    local direct=c.contactApproach3D(clip,button,stance)
    assert(distance(plan.position,direct.position)<1e-5)
    assert(distance(tip(c),before)<1e-7 and c.entity("buyer").animation==actor.animation)
    p=plan[c.config.choice]
    c.state.plan=plan
    c.state.presses,c.state.travel=0,0
end

local function afterPhysics(c,dt)
    local s=c.state
    if c.frozen or plan.limited or s.done or s.wall then return end
    -- Do not snap the model to the plan. The controller can be stopped by a wall.
    if not phase then
        local b=controller.feet
        local x,z=p[1]-b[1],p[3]-b[3]
        local d=math.sqrt(x*x+z*z)
        local run=math.min(tuning.speed, math.sqrt(20*d), d/dt)
        local k=run/(tuning.speed*math.max(.000001,d))
        controller=c.character3D(controller,{move={x*k,z*k}},tuning)
        local q=controller.feet
        local travel=math.sqrt((b[1]-q[1])^2+(b[3]-q[3])^2)
        s.travel=s.travel+travel
        yaw=yaw+math.max(-240*dt,math.min(240*dt,(plan.yaw-yaw+180)%360-180))
        c.set("buyer",{position=q,rotation={0,yaw,0}})
        local step=c.animation3D("buyer","assets/gait.motion.json",{phase=gait or 0,speed=travel/dt,distance=travel})
        gait=step.phase
        if controller.wallId and controller.wallId~="" then s.wall=controller.wallId end
        if d>.003 or travel>.001 then return end
        s.arrive=c.frame
        local current=c.contactApproach3D(hand,button,{yaw=yaw})
        s.gap=current.initialGap
        if s.gap>.001 then s.done=true return end
        phase=0
    end
    -- Resolve against the actual position after braking, never the forecast.
    local f=c.animation3D("buyer",motion,{phase=phase,seconds=dt})
    phase=f.phase
    local w=math.max(0,math.min(1,(.18-math.abs(phase-22/60))/.12))
    c.constraint3D("buyer",1,false)
    local point=tip(c)
    local fit=c.contactFit3D("buyer",{{node=hand.node,point=hand.point,target=button,weight=w,drive=0}},{maxShift=0})
    c.constraint3D("buyer",1,fit.constraints[1])
    for _,e in ipairs(f.events) do
        if e.name=="pass" then
            s.presses=s.presses+1
            s.at=c.frame
            s.before=distance(point,button)
            s.after=distance(tip(c),button)
            local a=c.socket("buyer","upperarm_l").position
            local b=c.socket("buyer","lowerarm_l").position
            local d=c.socket("buyer","hand_l").position
            s.extension=distance(a,d)/(distance(a,b)+distance(b,d))
        end
    end
    s.done=f.finished
end
return {start=start,afterPhysics=afterPhysics,update=function() end}

-- Two actors, one accepted route. Neither root recommendation nor IK
-- feeds back into the driver, so the two animation systems see identical input.
local function length(x,z) return math.sqrt(x*x+z*z) end
local function localXZ(x,z,yaw)
    local r=math.rad(yaw)
    local c,s=math.cos(r),math.sin(r)
    return {c*x-s*z,c*z+s*x}
end

local directions={{0,1},{1,0},{0,-1},{-1,0},{0,1},{-1,0},{0,-1},{1,0}}
local angles={0,90,180,270,360,270,180,90}
local routes={"walk","jog","starts","brake","turn","redirect","strafe"}
local function drive(s,i)
    local stage=1+math.floor(i/60)
    local x,z,yaw,turn=0,0.98172,0,240
    if s.route=="jog" then z=5.862572 end
    if s.route=="starts" then z=i%120<44 and 0 or (i%240<120 and 5.862572 or 8.830779) end
    if s.route=="brake" then z=i%120<78 and 5.862572 or 0 end
    if s.route=="turn" then z,yaw,turn=0,angles[stage],115 end
    if s.route=="redirect" or s.route=="strafe" then
        local d=directions[stage]
        local speed=d[1]==0 and 5 or 2.25
        if s.route=="redirect" then speed,yaw=4.8,angles[stage] end
        x,z=d[1]*speed,d[2]*speed
    end

    local acceleration=length(x,z)>0 and 32 or 44
    local dx,dz=x-s.vx,z-s.vz
    local distance=length(dx,dz)
    if s.route=="brake" and z==0 then
        s.vx,s.vz=0,0 -- simulate the controller colliding with a wall
    elseif distance>acceleration/60 then
        s.vx,s.vz=s.vx+dx*acceleration/(60*distance),s.vz+dz*acceleration/(60*distance)
    else
        s.vx,s.vz=x,z
    end
    local delta=math.max(-turn/60,math.min(turn/60,yaw-s.yaw))
    s.yaw=s.yaw+delta
    s.x,s.z=s.x+s.vx/60,s.z+s.vz/60
    return {
        velocity=localXZ(s.vx,s.vz,s.yaw), turnRate=delta*60,
        goal={velocity=localXZ(x,z,s.yaw),yaw=yaw-s.yaw,turnSpeed=turn,acceleration=acceleration}
    }
end

local function stats()
    return {contacts=0,slide=0,peak=0,root=0,turn=0,knee=0,angle=0}
end
local function leg(c,id,r,side)
    local foot=c.socket(id,"ball_"..side).position
    local knee=c.socket(id,"calf_"..side).position
    local x,y,z=foot[1]-knee[1],foot[2]-knee[2],foot[3]-knee[3]
    local size=math.sqrt(x*x+y*y+z*z)
    local prev=r[side]
    if prev then
        if foot[2]<0.026 and prev[2]<0.026 then
            local amount=length(foot[1]-prev[1],foot[3]-prev[3])*1000
            r.slide=r.slide+amount
            r.peak=math.max(r.peak,amount)
            r.contacts=r.contacts+1
        end
        local dot=(prev[4]*x+prev[5]*y+prev[6]*z)/size
        local angle=math.deg(math.acos(math.min(1,math.max(-1,dot))))
        r.knee=r.knee+angle*angle
        r.angle=math.max(r.angle,angle)
    end
    r[side]={foot[1],foot[2],foot[3],x/size,y/size,z/size}
end
local function measure(c,id,r,frame,query)
    local v=query.velocity
    r.root=r.root+length(frame.rootDelta[1]*60-v[1],frame.rootDelta[3]*60-v[2])
    r.turn=r.turn+math.abs(frame.yawDelta*60-query.turnRate)
    leg(c,id,r,"l")
    leg(c,id,r,"r")
end

-- The optional headless timing run uses identical control input for all
-- actors to expose the tail cost when all searches land on the same tick.
local function benchmark(c)
    local s=c.state
    if c.frame==1 then
        s.vx,s.vz,s.x,s.z,s.yaw,s.speed=0,0,0,0,0,0
        s.route,s.actors="redirect",{}
        for i=1,128 do
            local id="probe"..i
            c.create(id,"probe",{})
            s.actors[i]=id
        end
    end
    local query=drive(s,(c.frame-1)%480)
    local speed=length(s.vx,s.vz)
    s.speed=math.max(speed,s.speed-0.8)
    local input={speed=s.speed,travel=speed/60,grounded=true}
    local matching,pose=c.held("M"),c.held("K")
    local output={output="pose"}
    local sum=0
    for _,id in ipairs(s.actors) do
        if matching then
            c.motionMatch3D(id,"assets/moves.match.json",query,output)
        else
            c.animationGraph3D(id,"assets/actor.graph.json",input,output)
        end
        if pose then sum=sum+c.socket(id,"ball_l").position[2] end
    end
    s.probe=sum
end

local function update(c)
    if c.frozen then return end
    if c.held("B") then return benchmark(c) end
    local s=c.state
    local i=(c.frame-1)%480
    if i==0 then
        s.route=routes[1+math.floor((c.frame-1)/480)%#routes]
        s.vx,s.vz,s.x,s.z,s.yaw,s.speed=0,0,0,0,0,0
        s.graph,s.match,s.clips,s.changes=stats(),stats(),{},{}
        s.queries,s.switches,s.evaluated,s.pruned=0,0,0,0
        c.animationGraph3D("graph",false)
        c.motionMatch3D("match",false)
    end
    local q=drive(s,i)
    local speed=length(s.vx,s.vz)
    s.speed=math.max(speed,s.speed-0.8)
    c.camera3D({eye={s.x+0.6,1.45,s.z+4.3},target={s.x,0.94,s.z}})
    c.set("graph",{position={s.x-1,0,s.z},rotation={0,s.yaw,0}})
    c.set("match",{position={s.x+1,0,s.z},rotation={0,s.yaw,0}})
    local graph=c.animationGraph3D("graph","assets/actor.graph.json",{speed=s.speed,travel=speed/60,grounded=true})
    local match=c.motionMatch3D("match","assets/moves.match.json",q,{output="motion"})
    s.clip=match.clip
    s.clips[match.clip]=(s.clips[match.clip] or 0)+1
    if match.searched then
        local decision=c.motionMatch3D("match").decision
        if match.changed then
            s.switches=s.switches+1
            s.changes[s.switches]={tick=i,clip=match.clip,phase=match.phase,row=decision.row,
                                   reason=decision.reason,cost=decision.selected.total}
        end
        s.queries=s.queries+1
        s.evaluated=s.evaluated+decision.evaluated
        s.pruned=s.pruned+decision.pruned
    end
    measure(c,"graph",s.graph,graph,q)
    measure(c,"match",s.match,match,q)
end

return {update=update}

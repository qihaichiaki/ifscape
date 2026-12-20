-- Four actors, one accepted route. Neither root recommendation nor IK
-- feeds back into the driver, so the two animation systems see identical input.
local function length(x,z) return math.sqrt(x*x+z*z) end
local function localXZ(x,z,yaw)
    local r=math.rad(yaw)
    local c,s=math.cos(r),math.sin(r)
    return {c*x-s*z,c*z+s*x}
end

local directions={{0,1},{1,0},{0,-1},{-1,0},{0,1},{-1,0},{0,-1},{1,0}}
local angles={0,90,180,270,360,270,180,90}
local routes={"walk","jog","starts","brake","turn","redirect","spin","strafe"}
local function drive(s,i)
    local stage=1+math.floor(i/60)
    local x,z,yaw,turn=0,0.98172,0,240
    if s.route=="jog" then z=5.862572 end
    if s.route=="starts" then z=i%120<44 and 0 or (i%240<120 and 5.862572 or 8.830779) end
    local v=s.variant
    if s.route=="brake" then z=i%120<(v and 55+v or 78) and 5.862572 or 0 end
    if s.route=="pace" then
        -- Walk out of idle twice, collide with a wall while jogging, then
        -- walk out again. Different final stride phases make a large
        -- difference when the leading foot is opposite to the idle clip.
        local n,cycle=i%120,1+math.floor(i/120)
        z=n>=15 and n<(cycle==1 and 58 or 76) and (cycle==3 and 5.862572 or 0.98172) or 0
        if cycle==3 and z==0 then s.vx,s.vz=0,0 end
    end
    if s.route=="creep" then
        local n=i%240
        z=n>=23 and n<174 and .98172*(i<240 and .1 or .4) or 0
    end
    if s.route=="reverse" then
        -- Three direct reversals, then brake through zero before changing
        -- direction. Only the final zero is a real stop.
        z=i<420 and .98172*(i<240 and .5 or 1.25)*(i%120<60 and 1 or -1) or 0
        if i>=420 then s.vz=0 end
    end
    if s.route=="native" then
        -- Both directions have an authored jog. Miss the regular five-
        -- tick search boundary on every reversal.
        z=i<420 and (i%122<61 and 5 or -5) or 0
    end
    if s.route=="turn" then z,yaw,turn=0,angles[stage],v and 75+(v%11)*10 or 115 end
    if s.route=="spin" then z,yaw,turn=0,s.yaw+(i>=30 and i<430 and 115 or 0),115 end
    if s.route=="redirect" or s.route=="strafe" then
        local d=directions[stage]
        local speed=d[1]==0 and 5 or 2.25
        if s.route=="redirect" then
            speed,yaw=4.8,angles[stage]
            if v then speed,turn=3.8+(v%13)*0.2,120+(v%11)*23 end
        end
        x,z=d[1]*speed,d[2]*speed
    end

    local acceleration=length(x,z)>0 and 32 or 44
    if s.route=="creep" then acceleration=4*.98172 end
    if s.route=="reverse" then acceleration=60 end
    if s.route=="native" then acceleration=600 end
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
    return {contacts=0,slide=0,peak=0,root=0,turn=0,knee=0,angle=0,samples={},low=1,near=0,
            turning=0,stalled=0,hold=0,longest=0}
end
local function leg(c,id,r,side)
    local foot=c.socket(id,"ball_"..side).position
    local height=foot[2]-foot[3]*c.state.grade
    r.low=math.min(r.low,height)
    if height<0.05 then r.near=r.near+1 end
    local knee=c.socket(id,"calf_"..side).position
    local x,y,z=foot[1]-knee[1],foot[2]-knee[2],foot[3]-knee[3]
    local size=math.sqrt(x*x+y*y+z*z)
    local prev=r[side]
    if prev then
        if height<0.026 and prev[2]<0.026 then
            local amount=length(foot[1]-prev[1],foot[3]-prev[3])*1000
            r.slide=r.slide+amount
            if amount>r.peak then
                r.peak,r.tick,r.side=amount,(c.frame-1)%480,side
            end
            r.contacts=r.contacts+1
            r.samples[r.contacts]=amount
        end
        local dot=(prev[4]*x+prev[5]*y+prev[6]*z)/size
        local angle=math.deg(math.acos(math.min(1,math.max(-1,dot))))
        r.knee=r.knee+angle*angle
        r.angle=math.max(r.angle,angle)
    end
    r[side]={foot[1],height,foot[3],x/size,y/size,z/size}
end
local function measure(c,id,r,frame,query)
    local v=query.velocity
    r.root=r.root+length(frame.rootDelta[1]*60-v[1],frame.rootDelta[3]*60-v[2])
    r.turn=r.turn+math.abs(frame.yawDelta*60-query.turnRate)
    if math.abs(query.turnRate)>1 and length(v[1],v[2])<.001 then
        r.turning=r.turning+1
        if frame.yawDelta*query.turnRate<=0 or math.abs(frame.yawDelta*60)<1 then
            r.stalled,r.hold=r.stalled+1,r.hold+1
            r.longest=math.max(r.longest,r.hold)
        else r.hold=0 end
    else r.hold=0 end
    leg(c,id,r,"l")
    leg(c,id,r,"r")
end

-- The third lane uses animation-only correction. The fourth samples that
-- corrected pose, then adds physical ground contacts as a separate pass.
local function foot(side)
    return {hip="thigh_"..side,knee="calf_"..side,ankle="foot_"..side,toe="ball_"..side,
            heel={0,0.006,0.117},ball={0,0.181,0.013},tip={0,0.064,-0.015},halfWidth=0.049}
end
local feet={foot("l"),foot("r")}
local function clear(c,id,t)
    for n=t.count or 0,1,-1 do c.constraint3D(id,n,false) end
end
local function ground(c,id,t,frame,x,z)
    local grade=c.state.grade or 0
    for i=1,2 do
        feet[i].plant=frame.support[i]
        feet[i].align=grade==0 and 0 or frame.support[i]
    end
    local fit=c.footing3D(id,feet,{drop=t.drop,locks=t.locks,
              maxDrop=0.09,maxLift=0.26,maxShift=0.11,nearPlant=1})
    t.drop,t.locks,t.count=fit.placed and fit.drop or nil,fit.locks,#fit.constraints
    if fit.drop>0 then c.set(id,{position={x,grade*z-fit.drop,z}}) end
    for i,control in ipairs(fit.constraints) do c.constraint3D(id,i,control) end
end

local function observe(c,id,previous)
    local pose={}
    for i,bone in ipairs({"ball_l","ball_r","pelvis"}) do
        local p=c.localPoint(id,c.socket(id,bone).position)
        local a=previous and previous[i].position or p
        pose[i]={position=p,velocity={(p[1]-a[1])*60,(p[2]-a[2])*60,(p[3]-a[3])*60}}
    end
    return pose
end

-- A low slip count alone could reward lifting both feet. Sample the two
-- sole markers on each shoe independently of the toe joint used by search.
local function supportGap(c,id)
    local low,tip=math.huge,math.huge
    for _,foot in ipairs(feet) do
        local a=c.socket(id,foot.ankle)
        for _,p in ipairs({foot.heel,foot.ball}) do
            local y=a.position[2]+p[2]*a.y[2]+p[3]*a.z[2]
            local z=a.position[3]+p[2]*a.y[3]+p[3]*a.z[3]
            low=math.min(low,y-c.state.grade*z)
        end
        -- While descending backwards, the independent toe can be the
        -- only point carrying weight. Keep the heel/ball metric separately.
        local t=c.socket(id,foot.toe)
        local y=t.position[2]+foot.tip[2]*t.y[2]+foot.tip[3]*t.z[2]
        local z=t.position[3]+foot.tip[2]*t.y[3]+foot.tip[3]*t.z[3]
        tip=math.min(tip,y-c.state.grade*z)
    end
    return low*1000,math.min(low,tip)*1000
end

-- Alternate two drivers on one mesh. Measure local positions to exclude
-- actual root movement, and separately inspect the locked sole in the world.
local function handoff(c)
    local s=c.state
    local i=(c.frame-1)%96
    local pass=1+math.floor((c.frame-1)/96)
    local speed=({0,.4,.98172,5.862572,8.830779})[pass]
    local first=({36,40,43,48,53})[pass]
    local last=first+({22,1,30,28,8})[pass]
    local air=i>=first and i<last
    local prep=air and last-i<=7 and i>first
    local actors={"graph","match","adjusted","locked"}
    if s.feet then clear(c,"locked",s.feet) end
    if i==0 then
        s.feet={}
        for _,id in ipairs(actors) do
            c.animationGraph3D(id,false)
            c.motionMatch3D(id,false)
            if pass==1 then s[id]={count=0,foot=0,hand=0,land=0,peak=0} end
        end
    end
    local y=air and 1.4*(i-first)*(last-i)/(last-first)^2 or 0
    local z=i*speed/60
    c.camera3D({eye={0,1.4,z+4.6},target={0,1,z}})
    for n,id in ipairs(actors) do
        local x=(n-2.5)*1.6
        local row=s[id]
        c.set(id,{position={x,y,z},rotation={0,0,0}})
        if n==1 or air then
            if n==4 then s.feet={} end
            local lead=prep and n==4
            local start=lead and last-i==7
            local frame=c.animationGraph3D(id,"assets/actor.graph.json",{
                speed=speed,grounded=not air,rest=speed==0,approach=lead,
                plant=.5,seek=start and -1 or 1,travel=speed/60*(start and 6 or 1)})
            if i==first and n>1 then
                assert(frame.lastTransition.from==row.clip and frame.lastTransition.rule=="takeoff")
            end
        else
            local frame=c.motionMatch3D(id,"assets/moves.match.json",{
                velocity={0,speed},contactWeight=n==2 and 0 or 1},{output="full"})
            if i==last then
                assert(frame.decision.observed and frame.fadeWeight>0 and frame.fadeWeight<1)
            end
            row.clip=frame.clip
            if n==4 then
                ground(c,id,s.feet,frame,x,z)
                local _,gap=supportGap(c,id)
                if i>=last and i<last+10 then row.low=math.min(row.low or gap,gap) end
            end
        end
        if (i>=first-1 and i<first+10) or (i>=last-1 and i<last+10) then
            local current={}
            for k,bone in ipairs({"ball_l","ball_r","hand_l","hand_r"}) do
                local p=c.localPoint(id,c.socket(id,bone).position)
                current[k]=p
                if row.previous then
                    local before=row.previous[k]
                    local d=0
                    for axis=1,3 do d=d+(p[axis]-before[axis])^2 end
                    d=1000*math.sqrt(d)
                    row.peak=math.max(row.peak,d)
                    if i==first or i==last then
                        local key=k<=2 and "foot" or "hand"
                        row[key]=math.max(row[key],d)
                        if i==last and k<=2 then row.land=math.max(row.land,d) end
                    end
                end
            end
            row.previous=current
            if i==first or i==last then row.count=row.count+1 end
        else
            row.previous=nil
        end
    end
end

local function walking(c,s,i)
    local ids={"match","adjusted","locked"}
    local slow=c.held("S")
    local reverse=c.held("R")
    local native=c.held("N")
    if i==0 then
        s.route=reverse and "reverse" or (slow and "creep" or "pace")
        if native then s.route="native" end
        s.vx,s.vz,s.x,s.z,s.yaw,s.feet=0,0,0,0,0,{}
        for _,id in ipairs(ids) do
            c.motionMatch3D(id,false)
            local r=stats()
            r.stationary,r.frozen,r.moving,r.delay,r.lag,r.switches=0,0,0,0,0,0
            r.lift,r.sink=-1000,1000
            r.short,r.left,r.right=0,0,0
            r.flips,r.gap,r.minGap=0,-1000,1000
            if id=="locked" then r.steps={} end
            s[id]=r
        end
    end
    local q=drive(s,i)
    for n,id in ipairs(ids) do
        local r=s[id]
        local x=(n-2)*1.6
        c.set(id,{position={x,s.grade*s.z,s.z}})
        q.pose=r.pose
        local f=c.motionMatch3D(id,"assets/moves.match.json",q,{output="full"})
        if n==3 then
            ground(c,id,s.feet,f,x,s.z)
            for _,event in ipairs(f.events) do
                if event.name=="step" then
                    local foot=feet[event.tag==feet[1].toe and 1 or 2]
                    assert(event.tag==foot.toe)
                    local hit=c.footContact3D(id,foot)
                    r.steps[#r.steps+1]={tick=c.frame,tag=event.tag,contact=hit}
                end
            end
        end
        if n>1 then r.pose=observe(c,id,r.pose) end
        measure(c,id,r,f,q)
        if slow or reverse or native or (i>=58 and i<100) then
            local h,gap=supportGap(c,id)
            if i==0 then r.spawn=gap end
            r.gap,r.minGap=math.max(r.gap,gap),math.min(r.minGap,gap)
            r.lift,r.sink=math.max(r.lift,h),math.min(r.sink,h)
        end
        if f.changed then r.switches=r.switches+1 end
        if native and i<420 then
            local clip=s.vz>0 and "Jog_Fwd_Loop" or "Jog_Bwd_Loop"
            assert(f.clip==clip and f.rate>0 and math.abs(f.rootDelta[3]*60-s.vz)<.001,
                   id.." failed to use the authored jog at "..i.." ("..f.clip..")")
            if r.clip and clip~=r.clip then
                assert(f.searched and f.changed and f.from==r.clip and f.fadeWeight<1)
                r.flips=r.flips+1
            end
            r.clip=clip
        end
        if reverse and i<420 then
            assert(f.rate*s.vz>0 and math.abs(f.rootDelta[3]*60-s.vz)<.0001,id.." lost direction at "..i)
            if r.time then
                local delta=(f.time-r.time-f.rate/60+f.duration/2)%f.duration-f.duration/2
                assert(math.abs(delta)<.00001 and not f.changed,id.." lost phase at "..i)
                if r.rate*f.rate<0 then
                    assert(f.searched and f.decision.reason=="reverse")
                    r.flips=r.flips+1
                end
            end
            r.time,r.rate=f.time,f.rate
        end
        if slow and i%240>=40 and i%240<174 then
            local ratio=i<240 and .1 or .4
            assert(math.abs(f.strideScale*.6-ratio)<.001 and math.abs(f.rate-.6)<.001)
            assert(math.abs(f.rootDelta[3]*60-s.vz)<.0001)
            r.short=r.short+1
            if r.l[2]>.05 then r.left=r.left+1 end
            if r.r[2]>.05 then r.right=r.right+1 end
        end
        if math.abs(s.vz)>=(slow and .09 or .6) then
            r.moving=r.moving+1
            r.lag=f.rootDelta[3]*s.vz<=0 and r.lag+1 or 0
            r.delay=math.max(r.delay,r.lag)
        else r.lag=0 end
        if s.vz==0 then
            if f.rate==0 then r.frozen=r.frozen+1 end
            if (slow and i%240>=210) or (not slow and i%120>=100) then
                assert(f.clip=="Idle_Loop")
                -- The lower body may finish a transfer after the torso
                -- reaches idle. Allow the two steps up to 0.48 seconds.
                if i%120>=110 and (s.grade==0 or n==3) then
                    assert(r.l[2]<.035 and r.r[2]<.035,id.." did not plant both feet at "..i)
                end
                r.stationary=r.stationary+1
            end
        end
    end
end

-- The optional headless timing run uses identical control input for all
-- actors to expose the tail cost when all searches land on the same tick.
local function benchmark(c)
    local s=c.state
    if c.frame==1 then
        s.vx,s.vz,s.x,s.z,s.yaw,s.speed=0,0,0,0,0,0
        s.route,s.actors="redirect",{}
        s.locks={}
        for i=1,128 do
            local id="probe"..i
            c.create(id,"probe",{})
            s.actors[i]=id
            s.locks[i]={}
        end
    end
    local query=drive(s,(c.frame-1)%480)
    local speed=length(s.vx,s.vz)
    s.speed=math.max(speed,s.speed-0.8)
    local input={speed=s.speed,travel=speed/60,grounded=true}
    local matching,pose=c.held("M"),c.held("K")
    local locking=c.held("L")
    query.contactWeight=c.held("A") and 1 or 0
    local output={output=locking and "motion" or "pose"}
    local sum=0
    for i,id in ipairs(s.actors) do
        c.set(id,{position={s.x,0,s.z},rotation={0,s.yaw,0}})
        if matching then
            if locking then clear(c,id,s.locks[i]) end
            local f=c.motionMatch3D(id,"assets/moves.match.json",query,output)
            if locking then ground(c,id,s.locks[i],f,s.x,s.z) end
        else
            c.animationGraph3D(id,"assets/actor.graph.json",input,output)
        end
        if pose then sum=sum+c.socket(id,"ball_l").position[2] end
    end
    s.probe=sum
end

local function update(c)
    if c.frozen or c.frame~=1 then return end
    local grade=c.held("U") and 0.24 or (c.held("D") and -0.24 or 0)
    c.state.grade=grade
    if c.held("V") then c.state.stride=c.held("T") and 2 or (c.held("Y") and 3 or 1) end
    local lift=0.08/math.sqrt(1+grade*grade)
    c.set("ground",{position={0,-lift,lift*grade},rotation={-math.deg(math.atan(grade)),0,0}})
end
local function afterPhysics(c)
    if c.frozen then return end
    if c.held("B") then return benchmark(c) end
    if c.held("H") then return handoff(c) end
    local s=c.state
    if s.feet then clear(c,"locked",s.feet) end
    local i=(c.frame-1)%480
    if c.held("W") then return walking(c,s,i) end
    if i==0 then
        local block=math.floor((c.frame-1)/480)
        s.route=routes[1+block%#routes]
        if s.stride then
            s.route=routes[4+block%3]
            s.variant=math.floor(block/3)*4
            s.px,s.pz,s.face=0,0,0
        end
        s.vx,s.vz,s.x,s.z,s.yaw,s.speed=0,0,0,0,0,0
        s.graph,s.match,s.clips,s.changes=stats(),stats(),{},{}
        s.adjusted,s.locked,s.feet=stats(),stats(),{}
        s.queries,s.switches,s.evaluated,s.pruned=0,0,0,0
        c.animationGraph3D("graph",false)
        c.motionMatch3D("match",false)
        c.motionMatch3D("adjusted",false)
        c.motionMatch3D("locked",false)
    end
    local q=drive(s,i)
    -- Sparse animation consumes the complete controller motion between
    -- observations. Grounding and the graph remain fixed-step systems.
    if s.stride and s.stride>1 then
        if (i+1)%s.stride~=0 then return end
        local rate=60/s.stride
        q.velocity=localXZ((s.x-s.px)*rate,(s.z-s.pz)*rate,s.yaw)
        q.turnRate=(s.yaw-s.face)*rate
        s.px,s.pz,s.face=s.x,s.z,s.yaw
        for n,id in ipairs({"match","adjusted"}) do
            c.set(id,{position={s.x,0,s.z},rotation={0,s.yaw,0}})
            q.contactWeight=n-1
            c.motionMatch3D(id,"assets/moves.match.json",q,{output="pose",seconds=1/rate})
            leg(c,id,s[id],"l")
            leg(c,id,s[id],"r")
        end
        return
    end
    local speed=length(s.vx,s.vz)
    s.speed=math.max(speed,s.speed-0.8)
    local y=s.grade*s.z
    c.camera3D({eye={s.x,y+1.45+math.max(0,s.grade*4),s.z+4.3},target={s.x,y+0.94,s.z}})
    for n,id in ipairs({"graph","match","adjusted","locked"}) do
        c.set(id,{position={s.x+(n-2.5)*1.6,y,s.z},rotation={0,s.yaw,0}})
    end
    local graph=c.animationGraph3D("graph","assets/actor.graph.json",{speed=s.speed,travel=speed/60,grounded=true})
    q.contactWeight=0
    local match=c.motionMatch3D("match","assets/moves.match.json",q,{output="motion"})
    q.contactWeight=1
    local adjusted=c.motionMatch3D("adjusted","assets/moves.match.json",q,{output="motion"})
    local locked=c.motionMatch3D("locked","assets/moves.match.json",q,{output="motion"})
    assert(adjusted.contactWeight==1 and locked.contactWeight==1 and match.contactWeight==0)
    assert(match.clip==adjusted.clip and adjusted.clip==locked.clip)
    assert(match.phase==adjusted.phase and adjusted.phase==locked.phase)
    ground(c,"locked",s.feet,locked,s.x+2.4,s.z)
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
    measure(c,"adjusted",s.adjusted,adjusted,q)
    measure(c,"locked",s.locked,locked,q)
end

local function draw(c)
    for i,label in ipairs({"Graph","Match","Match + contacts","Contacts + footing"}) do
        c.text(label,576+(i-2.5)*264,22,19,"#0d2135","center")
    end
end

return {update=update,afterPhysics=afterPhysics,draw=draw}

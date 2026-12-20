-- Real Quaternius profiles and grips for the paired-contact regression.
local h=require("handoff")
local a={motion="assets/give.motion.json",grip={actor="seller",node="hand_r",offset={-.078,.116,0}}}
local b={motion="assets/take.motion.json",grip={actor="buyer",node="hand_l",offset={.078,.116,0},
                                               root="upperarm_l",joint="lowerarm_l"}}
local function distance(p,q)
    return math.sqrt((p[1]-q[1])^2+(p[2]-q[2])^2+(p[3]-q[3])^2)
end

local function point(c,id,node,e)
    local m=c.socket(id,node)
    local p=m.position
    for i=1,3 do p[i]=p[i]+e[1]*m.x[i]+e[2]*m.y[i]+e[3]*m.z[i] end
    return p
end

local s,legs,observed
-- The two platforms are known planes. Compute signed vertical sole gaps
-- independently from the grounding solver and retain the ball position.
local function surface(c,id,foot)
    local low=math.huge
    local receiver=id=="buyer"
    local base=legs[id].position
    local slope=receiver and math.tan(math.rad(c.config.slope)) or 0
    local function probe(node,e)
        local p=point(c,id,node,e)
        low=math.min(low,p[2]-base[2]-(p[1]-base[1])*slope)
        return p
    end
    probe(foot.ankle,foot.heel)
    probe(foot.toe,foot.tip)
    local p=probe(foot.ankle,foot.ball)
    return {p[1],p[3],low}
end

local function grip(c,r)
    local g=r.grip
    return point(c,g.actor,g.point or g.node,g.offset)
end

local function start(c)
    -- Probe both future poses without advancing the actors or losing the prop.
    local before=c.worldPoint("cargo",{0,0,0})
    local offer={actor=a.grip.actor,node=a.grip.node,offset=a.grip.offset,motion=a.motion,event="pass",
        constraints={{type="rotate",node="hand_r",target={-6,-34,34}}}}
    local take={actor=b.grip.actor,node=b.grip.node,offset=b.grip.offset,motion=b.motion,event="pass",
        root=b.grip.root,joint=b.grip.joint,
        layers={{animation="Counter_Give",root="index_01_l",time=2.3}},
        constraints={{type="rotate",node="hand_l",target={-35,-6,51}}}}
    c.state.approach=c.contactApproach3D(offer,take,{yaw=0})
    assert(distance(before,c.worldPoint("cargo",{0,0,0}))<1e-6)
    s=h.begin(c,a,b,"pass")
    legs={}
    for _,id in ipairs({"seller","buyer"}) do
        local x=c.entity(id)
        legs[id]={position=x.position,feet=x.properties.locomotion.feet,count=0}
    end
    observed={}
    c.state.transfers,c.state.crossings=0,0
end

local function feet(c,id)
    local d=legs[id]
    local base=d.position
    c.set(id,{position=base})
    for i=d.count,1,-1 do c.constraint3D(id,i,false) end
    -- The giver steps back and returns with the right foot.
    for j,f in ipairs(d.feet) do
        f.align=1
        f.plant=(id=="buyer" or j==1 or (s.time>-.85 and s.time<.12)) and 1 or 0
    end
    local fit=c.footing3D(id,d.feet,{drop=d.drop,locks=d.locks,nearPlant=1,softness=0})
    d.count,d.drop,d.locks=#fit.constraints,fit.drop,fit.locks
    if d.drop>0 then c.set(id,{position={base[1],base[2]-d.drop,base[3]}}) end
    for i,rule in ipairs(fit.constraints) do c.constraint3D(id,i,rule) end
    return d.count+1
end

local function afterPhysics(c,dt)
    if c.frozen then return end
    c.state.done=h.advance(c,s,dt*c.config.rate)
    h.steady(c,s,1,1)
    if s.crossed then
        c.state.crossings=c.state.crossings+1
        c.state.give=c.entity("seller").time
        c.state.take=c.entity("buyer").time
    end
    local i,j=feet(c,"seller"),feet(c,"buyer")
    local w=math.max(0,math.min(1,(s.time+.55)/.28))
    w=w*w*(3-2*w)
    -- Interact points one finger. Open the hand using the existing giving pose.
    for k,finger in ipairs({"index","middle","ring","pinky","thumb"}) do
        c.layer3D("buyer",k+1,{animation="Counter_Give",loop=false,speed=0,time=2.3,weight=w,root=finger.."_01_l"})
    end
    -- Oppose the palms without bending the legs or moving the shoulders.
    c.constraint3D("buyer",j,{type="rotate",node="hand_l",target={-35,-6,51},weight=w})
    c.constraint3D("seller",i,{type="rotate",node="hand_r",target={-6,-34,34},weight=1})
    legs.seller.count,legs.buyer.count=i,j
    i,j=i+1,j+1
    local p,q=grip(c,a),grip(c,b)
    local fit=h.fit(c,s,i,j,c.config.softness)
    if fit then legs.seller.count,legs.buyer.count=i,j end
    local item=c.worldPoint("cargo",{0,0,0})
    local edge=c.worldPoint("cargo",{1,0,0})
    if c.config.allow and h.transfer(c,s,"cargo",fit) then
        c.state.transfers=c.state.transfers+1
        assert(not h.transfer(c,s,"cargo",fit))
        c.state.transfer=s.time
        c.state.jump=distance(item,c.worldPoint("cargo",{0,0,0}))
        c.state.turn=distance(edge,c.worldPoint("cargo",{1,0,0}))
    end
    local x,y=grip(c,a),grip(c,b)
    if math.abs(s.time)<.36 then
        local feet={}
        for _,id in ipairs({"seller","buyer"}) do
            for _,foot in ipairs(legs[id].feet) do
                feet[#feet+1]=surface(c,id,foot)
            end
        end
        observed[#observed+1]={time=s.time,feet=feet,gap=distance(x,y),raw=distance(p,q),item=item,edge=edge,up=c.worldPoint("cargo",{0,1,0}),
            limited=fit and fit.limited or false,weight=fit and fit.first.weight or 0,
            miss=fit and fit.gap or 0,attach=distance(item,s.transferred and y or x)}
    elseif s.time>.36 and not c.state.rows then
        c.state.rows=observed
    end
end
return {start=start,update=function() end,afterPhysics=afterPhysics}

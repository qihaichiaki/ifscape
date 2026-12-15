-- One fixed step per update. The room, surfaces and tuning live in game.json.
local keys={left={"LEFT","A"},right={"RIGHT","D"},up={"UP","W"},down={"DOWN","S"},
            jump={"SPACE","MOUSE:LEFT"},dash={"X","MOUSE:RIGHT"}}
local clips={
    idle={frames=4,steps=9}, run={frames=4,steps=4}, fall={first=2},
    jump={frames=4,steps=3,loop=false,events={{step=0,name="launch"}}},
    dash={frames=4,steps=2,events={{step=0,name="burst"}},loop=false}
}
local function locate(c)
    local s=c.state
    local p,g=s.entities.pilot,c.config.goal
    s.view=c.follow2D(s.view,p.x+23,p.y+25,c.config.room,{deadX=32,leadX=96})
    c.region("pilot",p.x-s.view.x,p.y,p.w,p.h,2)
    c.region("beacon",g.x-25-s.view.x,g.y-98,50,98)
end

local function reset(c,wait)
    local spawn=c.config.spawn
    c.state={phase="play",jumps=0,wait=wait or false,pose=c.clip(nil,"idle",clips.idle),
             entities={pilot={x=spawn.x,y=spawn.y,w=46,h=50,face=1,dashReady=true},beacon={lit=false}}}
    locate(c)
end

local function update(c)
    local s=c.state
    local a=c.actions(keys)
    local held=a.left.held or a.right.held or a.jump.held or a.dash.held
    if c.pressed("R") then reset(c,held) return end
    if s.wait then s.wait=held end
    if s.wait or s.phase~="play" then locate(c) return end

    s.input=a
    local p=c.platformer(s.entities.pilot,a,c.config.platforms,c.config.motion)
    s.entities.pilot=p
    if p.jumped then s.jumps=s.jumps+1 end
    local name=p.dashLeft>0 and "dash" or p.vy<0 and "jump" or not p.grounded and "fall"
               or math.abs(p.vx)>1 and "run" or "idle"
    s.pose=c.clip(s.pose,name,clips[name],1,p.jumped or p.dashed)
    for _,event in ipairs(s.pose.events) do c.post(event,{id="pilot"}) end
    local g=c.config.goal
    if p.y>c.config.room.h then s.phase="fell"
    elseif p.grounded and math.abs(p.x+23-g.x)<38 and math.abs(p.y+p.h-g.y)<1 then
        s.phase="won"
        s.litAt=c.frame
        s.entities.beacon.lit=true
        c.post("lit",{id="beacon"})
    end
    locate(c)
end

-- Draw from the snapshot. F8 selection uses the same camera as these images.
local function draw(c)
    local s=c.state
    local p,g=s.entities.pilot,c.config.goal
    local cx=s.view.x
    local gold,mint,white="#ffcc76","#89f3df","#f4fcff"
    c.image("assets/night.png",-cx*.18,-70,1120,630)
    local moon=720-cx*.08
    c.glow(moon-163,-42,326,326,"#ffcf8c",.31)
    c.rect(moon-36,85,72,72,"#ffe9be",36)
    for _,r in ipairs(c.config.platforms) do
        local x=r.x-cx
        c.rect(x,r.y,r.w,r.h,"#0c1f35",8)
        c.rect(x,r.y,r.w,14,r.oneWay and "#db9654" or "#257b89",6)
        c.rect(x+4,r.y,r.w-8,4,r.oneWay and gold or mint,2)
        for i=12,r.w-10,32 do c.rect(x+i,r.y+17,10,3,"#49829b",1) end
    end
    local beacon=g.x-cx
    c.rect(beacon-4,g.y-62,8,62,"#dea969",3)
    c.glow(beacon-105,g.y-173,210,210,gold,s.entities.beacon.lit and 1 or .52)
    c.rect(beacon-20,g.y-92,40,46,"#f49a50",14)
    c.rect(beacon-14,g.y-86,28,34,s.litAt and white or "#392f41",10)
    if s.litAt then
        local age=math.min(1,(c.frame-s.litAt)/42)
        for i=1,12 do
            local a=i*math.pi/6
            c.rect(beacon+108*age*math.cos(a)-3,g.y-72+108*age*math.sin(a),6,6,gold,3,1-age)
        end
    end
    local x,y=p.x-cx+23,p.y+24
    if p.dashReady then c.glow(x-58,y-58,116,116,mint,.4) end
    if s.pose.name=="dash" then
        for i=3,1,-1 do
            c.sprite("assets/pilot.png",x-33-i*p.vx/30,y-32-i*p.vy/30,66,66,s.pose.frame,4,1,
                     p.face<0,mint,.45-i*.1)
        end
    end
    c.sprite("assets/pilot.png",x-33,y-32,66,66,s.pose.frame,4,1,p.face<0)
    c.light2D("#b8c9ef",{{x=x,y=y,r=210},{x=beacon,y=g.y-70,r=180},{x=moon,y=121,r=158}})
    c.rect(32,26,146,41,"#0a1c35",11,.88)
    c.rect(46,39,15,15,p.dashReady and mint or "#425372",7)
    c.text(p.dashReady and "冲刺就绪" or "落地充能",73,34,20,white)
    local tip=s.wait and "松开方向键和动作键，再出发" or s.phase=="won" and "灯已点亮    R 再来一次"
              or s.phase=="fell" and "落空了    R 返回起点"
              or p.x<650 and "方向键移动    按住空格跳得更高    R 重来"
              or p.x>1110 and "靠近灯台，把它点亮"
              or "在跳跃最高处按 X 向前冲刺"
    c.rect(218,455,524,54,"#08172c",15,.92)
    c.text(tip,480,468,22,s.phase=="won" and gold or white,"center")
end
return {start=function(c) reset(c,false) end,update=update,draw=draw}

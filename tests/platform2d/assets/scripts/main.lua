-- A minimal working example. Run right to leave the ledge on tick 4.
local keys = {left={"LEFT","A"}, right={"RIGHT","D"}, up={"UP","W"}, down={"DOWN","S"},
              jump={"SPACE","MOUSE:LEFT"}, dash={"X"}}
local terrain = {
    {id="lip", x=0, y=60, w=32, h=8, oneWay=true},
    {id="shelf", x=0, y=82, w=32, h=4, oneWay=true},
    {id="pane", x=96, y=24, w=1, h=95},
    {id="floor", x=0, y=136, w=640, h=44}
}
local clips = {
    rest={frames=2,steps=4},
    fall={first=4},
    hop={first=2,frames=3,steps=2,loop=false,
         events={{step=0,name="takeoff"},{step=3,name="trail"}}}
}
local room = {x=0,y=0,w=640,h=180}

return {
    start=function(c)
        c.state={hero={x=24,y=48,w=8,h=12},jumps=0,cues=0}
    end,
    update=function(c)
        local s=c.state
        local a=c.actions(keys)
        a.drop={pressed=a.down.held and a.jump.pressed}
        s.jumpInput=a.jump
        local p=c.platformer(s.hero,a,s.platforms or terrain,c.config)
        s.hero=p
        if a.jump.pressed then s.pressedAt=c.frame end
        if p.jumped then
            s.firedAt=c.frame
            s.jumps=s.jumps+1
        end
        local action="fall"
        if p.grounded or p.canceled then action="rest"
        elseif p.jumped or (s.clip and s.clip.name=="hop") then action="hop" end
        s.clip=c.clip(s.clip,action,clips[action],1,p.jumped)
        for _,name in ipairs(s.clip.events) do
            s.cues=s.cues+1
            c.post(name,{id="hero",tick=c.frame})
        end
        s.cam=c.follow2D(s.cam,p.x+4,p.y+6,room,{leadX=20,deadX=4})
        s.sweep=c.move2D({x=0,y=80,w=6,h=10},256,0,terrain)
        s.entities={hero={action=action,frame=s.clip.frame}}
        c.region("hero",p.x-s.cam.x,p.y-s.cam.y,p.w,p.h,5)
        c.region("strip",144,48,64,32)
        c.region("green",176,48,32,32,2)
        if p.jumped then c.region("edge",-6,48,10,12) end
    end,
    draw=function(c)
        if c.config.seamCheck then
            -- Nested diagonals and art clipped on all four sides.
            c.rect(0,0,960,540,"#5e80a3")
            c.glow(280,-50,400,400,"#9adce6",.37)
            c.rect(434,104,92,92,"#f9ffe2",46,.87)
            c.sprite("assets/strip.png",-48,-48,96,96,0,2,1)
            c.sprite("assets/strip.png",912,492,96,96,0,2,1,true)
            return
        end
        local s=c.state
        local left=s.cam and s.cam.x or 0
        c.rect(0,0,320,180,"#102131")
        for _,r in ipairs(terrain) do c.rect(r.x-left,r.y,r.w,r.h,"#7fa3b0") end
        local p=s.hero
        c.glow(p.x-left-12,p.y-10,32,32,"#ffd485",.36)
        c.rect(p.x-left,p.y,p.w,p.h,"#ffd485",2)
        -- Two 2x2 cells: red/green, solid blue. Also exercise a negative UV.
        local tile="assets/strip.png"
        c.sprite(tile,144,48,64,32,0,2,1)
        c.sprite(tile,144,88,64,32,0,2,1,true)
        c.sprite(tile,216,48,64,32,1,2,1)
        c.image(tile,216,88,64,32,nil,0,1,{.5,0,-.5,1})
        -- Black tint deliberately removes source RGB. A flash still has to
        -- produce mid-gray, or white through the original half opacity.
        c.sprite(tile,112,48,24,24,1,2,1,false,"#000000",1,0,false,.5)
        c.sprite(tile,112,88,24,24,0,2,1,true,"#000000",.5,0,false,1)
        c.image(tile,112,116,24,12,"#000000",0,1,nil,1)
        if c.config.lightCheck then
            c.rect(0,136,320,44,"#ffffff")
            c.rect(55,136,20,44,"#804020")
            c.light2D("#406080",{
                {x=64.5,y=158.5,r=26,ry=16},
                {x=144.5,y=158.5,r=24,color="#ff0000"},
                {x=220.5,y=158.5,r=26,color="#ff0000"},
                {x=220.5,y=158.5,r=26,color="#00ff00"}
            })
            -- Draw the HUD after lighting, with normal straight alpha.
            c.rect(284,144,24,24,"#ffffff",0,.5)
        end
        c.text(p.reason or "RIGHT / SPACE / X",12,8,12,"#ffffff")
    end
}

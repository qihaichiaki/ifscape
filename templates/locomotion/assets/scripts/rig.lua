-- Resolve the active prefab once per scene. Only changing runtime data
-- goes in c.state, keeping snapshots and replays small.
local rig = {}

function rig.bind(c)
    local actor = c.entity("actor")
    local cfg = actor.properties.locomotion
    assert(cfg and cfg.schema=="ifscape.locomotion/1", "actor needs properties.locomotion")
    local graph = c.readJson(cfg.graph)
    local gait = c.readJson(graph.states[graph.initial].motion)
    local clips = gait.clips
    assert(clips[1].speed==0 and #clips>=3, "actor needs an idle and two or more gait speeds")
    if cfg.feet then
        assert(#cfg.feet==2 and #cfg.support==#clips-1, "actor needs two feet and one support pair per gait")
    end
    rig.config, rig.clips = cfg, clips
    rig.idle, rig.left = clips[1].clip, gait.events[1].tag
    rig.sprint = clips[#clips].speed
    return actor
end

return rig

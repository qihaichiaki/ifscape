"""Static component checks and voice estimates for a single scene."""

from toolchain.projects.soundbank import check_audio_file

MIB = 1024*1024
BUFFER_LIMIT = 48*MIB
EMITTER = {"file", "gain", "range", "rate", "send", "radius", "priority", "mask", "enabled"}
ZONE = {"size", "fade", "dry", "priority", "enabled", "reverb"}
REVERB = {"gain": (0, 1), "decay": (.2, 6), "hfRatio": (.1, 1), "preDelay": (0, .12)}


class AcousticCheck:
    def __init__(self, check):
        self.check = check
        self.emitters = 0
        self.zones = 0
        self.media = {}
        self.files = set()

    def component(self, path, entity, prefab=False):
        if "emitter3d" in entity:
            source = self.check.obj(path, entity, "emitter3d")
            loc = path + "/emitter3d"
            self.common(loc, source, EMITTER)
            self.check.fields(loc, source, numbers="gain range rate send radius")
            self.check.ranges(loc, source, unit="gain send", positive="range", nonnegative="radius")
            self.bound(loc, source, "rate", .25, 4)
            mask = source.get("mask", 65535)
            if type(mask) is not int or not 0 <= mask <= 65535:
                self.check.issue(loc + "/mask", "expected an integer in 0..65535")
            name = source.get("file")
            if not isinstance(name, str) or name not in self.media:
                info = check_audio_file(self.check, loc + "/file", name)
                if info is not None:
                    self.media[name] = info
                    if info.get("webBufferBytes", 0) > BUFFER_LIMIT:
                        self.check.issue(loc + "/file", "emitter clip exceeds 48 MiB decoded, shorten the loop")
            if not prefab:
                self.emitters += 1
                if isinstance(name, str) and name in self.media:
                    self.files.add(name)
                if self.emitters == 257:
                    self.check.issue(loc, "at most 256 3D emitters per scene")
        if "acousticZone" in entity:
            zone = self.check.obj(path, entity, "acousticZone")
            loc = path + "/acousticZone"
            self.common(loc, zone, ZONE)
            self.check.fields(loc, zone, numbers="fade dry", vectors={"size": 3})
            self.check.ranges(loc, zone, nonnegative="fade", unit="dry")
            size = zone.get("size")
            if isinstance(size, list) and any(type(v) in (int, float) and v <= 0 for v in size):
                self.check.issue(loc + "/size", "expected positive dimensions")
            room = self.check.obj(loc, zone, "reverb")
            for key in room.keys() - REVERB.keys():
                self.check.issue(loc + "/reverb/" + key, "unknown reverb field")
            for key, limits in REVERB.items():
                self.bound(loc + "/reverb", room, key, *limits)
            if not prefab:
                self.zones += 1
                if self.zones == 65:
                    self.check.issue(loc, "at most 64 acoustic zones per scene")

    def common(self, path, obj, allowed):
        for key in obj.keys() - allowed:
            self.check.issue(path + "/" + key, "unknown acoustic field")
        self.check.fields(path, obj, flags="enabled")
        p = obj.get("priority", 0)
        if type(p) is not int or not -32768 <= p <= 32767:
            self.check.issue(path + "/priority", "expected an integer in -32768..32767")

    def bound(self, path, obj, key, low, high):
        if key in obj and (type(obj[key]) not in (int, float) or not low <= obj[key] <= high):
            self.check.issue(path + "/" + key, f"expected a number in [{low}, {high}]")

    def summary(self):
        sizes = [self.media[name].get("webBufferBytes") for name in self.files]
        resident = sum(65536 if self.media[name]["paged"] else self.media[name].get("webBufferBytes", 0)
                       for name in self.files)
        if resident > 192*MIB:
            self.check.issue("/entities", "emitter PCM and page caches alone exceed 192 MiB")
        return {"file": self.check.file, "emitters": self.emitters, "zones": self.zones,
                "media": len(sizes), "voiceLimit": 8, "bufferLimit": BUFFER_LIMIT,
                "maxEightBytes": None if None in sizes else sum(sorted(sizes, reverse=True)[:8])}

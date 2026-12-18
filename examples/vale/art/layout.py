"""Shared world-space landmarks for the landscape, colliders and navigation."""

from dataclasses import dataclass
from math import hypot

ORCHARD = (0, 2)
RADIUS = 10.4
GATE = (0, -4.5)
SPAWN = (0, 9)
BRIDGE_WIDTH = 3.2
RING_RADIUS = 6.45


@dataclass(frozen=True)
class Island:
    id: str
    name: str
    x: float
    z: float
    radius: float
    yaw: int
    cloth: str
    gold: str
    foliage: str
    grass: tuple[str, str, str]
    note: int


# The bell numbers are stable pitches, while their discovery order forms the finale.
HOME = Island(
    "home", "风栖原", *ORCHARD, RADIUS, 0, "dd5539", "fca93c", "leaf", ("80b774", "baca65", "ddcd66"), 0
)
WEST = Island(
    "maple", "枫铃", -22, 2, RING_RADIUS, 90, "dc433c", "ff934c", "maple", ("c2be62", "e3bc62", "dd9859"), 1
)
NORTH = Island(
    "snow", "雪铃", 0, -20, RING_RADIUS, 0, "8a67d7", "e0abff", "snow", ("70bab1", "a4d3a7", "d6edcc"), 2
)
EAST = Island(
    "tide", "潮铃", 22, 2, RING_RADIUS, -90, "1ea599", "51e4cf", "jade", ("5dbe94", "7bc777", "b4dc7a"), 3
)
BELLS = (WEST, NORTH, EAST)
ISLANDS = (HOME, *BELLS)

# Each bridge uses local +Z toward the centre, starting at the outer island.
BRIDGES = ((-13, 2, 90), (0, -11, 0), (13, 2, -90))
BRIDGE_LENGTH = 6.4

# x,z,scale,foliage. Trunks near the paths get actual physics bodies.
TREES = [
    (-5.4, 8, 1.17, "maple"),
    (-6.56, 9.54, 0.82, "leaf"),
    (4.1, 11.17, 0.86, "pine"),
    (5.6, 10.26, 1.27, "leaf"),
    (8.88, -2.19, 0.75, "pine"),
    (6, -1.77, 1.04, "leaf"),
    (-6.26, -3.48, 0.96, "leaf"),
    (-7.97, -1.41, 0.95, "pine"),
    (-5.16, -5.88, 0.68, "pine"),
    (5.09, -5.66, 0.89, "pine"),
    (-26.31, 4.21, 0.86, "maple"),
    (-24.93, -2.37, 1.17, "maple"),
    (-20.1, -2.63, 0.82, "maple"),
    (-17.74, -2.55, 0.6, "pine"),
    (-24.61, 6.83, 0.75, "leaf"),
    (-4.6, -22.18, 1.12, "frost"),
    (-3.36, -23.72, 0.86, "frost"),
    (2.23, -24.54, 1.46, "frost"),
    (3.8, -23.01, 0.89, "frost"),
    (4.33, -17.83, 0.78, "frost"),
    (-4.82, -18.35, 0.8, "frost"),
    (17.89, -0.82, 0.72, "pine"),
    (20.93, -2.62, 0.98, "jade"),
    (25.7, -1.18, 0.91, "pine"),
    (26.58, 4.38, 1.2, "jade"),
    (24.62, 6.31, 0.79, "pine"),
    (23.57, 7.57, 0.58, "pine"),
]

# Four are on the main route. The remaining five invite detours.
FEATHERS = [
    (0.57, 5.7),
    (-13, 2),
    (13, 2),
    (0, -11),
    (-22.8, -1.47),
    (3.32, -20.53),
    (22.74, 5.44),
    (-4.3, 5.28),
    (4.21, 0.31),
]


def local(land, x, z):
    return (x - land.x, z - land.z)


def pavement_distance(land, x, z):
    """Distance to the closest path centreline, in local island coordinates."""
    if land == HOME:
        return min(abs(x), abs(z))
    if land == WEST:
        return hypot(min(x, 0), z)
    if land == EAST:
        return hypot(max(x, 0), z)
    return hypot(min(z, 0), x)

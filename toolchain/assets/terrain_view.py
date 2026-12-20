"""Frame an un-authored terrain entry inside its spherical streaming budget."""

import numpy as np


def camera(surface, distance, aspect):
    """Compare small sets of ground-level, oblique and survey shots.

    The collision mesh is not yet installed. Use a bilinear proxy only for
    ranking sight lines. Each focus point is an actual heightfield vertex.
    """
    s = surface
    width, _, depth = s.size
    radius = min(distance, width / max(aspect, 1), depth)
    # Zero-radius streaming is meaningful for authored player anchors. Give
    # even a small flat tile a finite preview pose.
    radius = max(0.005, radius)
    centers = np.array([(u, v) for u in (0.5, 0.3, 0.7) for v in (0.5, 0.3, 0.7)])
    x, z = np.rint(centers * [s.cols, s.rows]).astype(int).T
    targets = np.stack((s.x[x], s.height[z, x], s.z[z]), axis=-1).astype(float)
    seeds = np.array(
        [
            (pitch, azimuth, reach)
            for pitch, reach in ((23, 0.49), (37, 0.44), (50, 0.4), (64, 0.31), (80, 0.2))
            for azimuth in (17, 56, 91, 126, 162, 214, 269, 323)
        ]
    )
    pitch, yaw, reach = np.repeat(seeds, len(targets), axis=0).T
    target = np.tile(targets, (len(seeds), 1))
    sy, cy = np.sin(np.radians(yaw)), np.cos(np.radians(yaw))
    cp, sp = np.cos(np.radians(pitch)), np.sin(np.radians(pitch))
    back = np.stack((sy * cp, sp, cy * cp), axis=-1)
    right = np.stack((cy, np.zeros_like(cy), -sy), axis=-1)
    up = np.cross(back, right)
    eye = target + back * (radius * reach[:, None])

    def delta(points):
        u = (points[..., 0] - s.origin[0]) / s.step[0]
        v = (points[..., 2] - s.origin[2]) / s.step[1]
        inside = (u >= 0) & (u <= s.cols) & (v >= 0) & (v <= s.rows)
        i = np.clip(u.astype(int), 0, s.cols - 1)
        j = np.clip(v.astype(int), 0, s.rows - 1)
        a, b = u - i, v - j
        h = s.height
        y = (h[j, i] * (1 - a) + h[j, i + 1] * a) * (1 - b) + (h[j + 1, i] * (1 - a) + h[j + 1, i + 1] * a) * b
        return np.where(inside, points[..., 1] - y, np.inf)

    # Do not let hilltops between camera and target dominate the frame.
    line = eye[:, None, :] + (target - eye)[:, None, :] * np.array([0, 0.25, 0.5, 0.75, 0.9])[None, :, None]
    blocked = np.any(delta(line) <= radius * 0.005, axis=1) | ~np.isfinite(delta(eye))
    sy, sx = np.mgrid[-1:1:5j, -1:1:9j].reshape(2, -1)
    rays = -back[:, None, :] + np.tan(np.radians(25)) * (
        right[:, None, :] * (aspect * sx[:, None]) + up[:, None, :] * sy[:, None]
    )
    rays /= np.linalg.norm(rays, axis=2, keepdims=True)
    # Score coverage before 96 percent of the loading sphere. A view of
    # unloaded space loses even when the center alone hits a valid tile.
    samples = eye[:, None, None, :] + rays[:, :, None, :] * (np.linspace(0.06, 0.96, 12) * radius)[:, None]
    crossings = delta(samples) <= 0
    visible = np.any(crossings, axis=2)
    coverage = visible.mean(axis=1)
    # Prefer a readable foreground and a longer sight line into the scene.
    # A single vertical wall may cover every ray at nearly identical depth.
    hit = np.where(visible, np.argmax(crossings, axis=2), 12)
    floor, horizon = np.percentile(hit, (10, 90), axis=1)
    first = np.take_along_axis(samples, np.minimum(11, hit)[:, :, None, None], axis=2)[:, :, 0]
    ix = np.clip(np.rint((first[:, :, 0] - s.origin[0]) / s.step[0]).astype(int), 0, s.cols)
    iz = np.clip(np.rint((first[:, :, 2] - s.origin[2]) / s.step[1]).astype(int), 0, s.rows)
    relief = np.linalg.norm(s.normal[iz, ix].std(axis=1), axis=1)
    variety = np.linalg.norm(s.weights[iz, ix].std(axis=1), axis=1) / 255
    offset = np.tile(np.linalg.norm(centers - 0.5, axis=1), len(seeds))
    score = (
        coverage * 320
        + (horizon - floor) * 0.85
        - np.maximum(3 - floor, 0) * 2.8
        + relief * 12
        + variety * 8
        - pitch * 0.10
        - offset * 5
        - blocked * 400
    )
    which = int(np.argmax(score))
    if blocked[which]:
        # An almost vertical wall may rule out every angled view.
        focus = targets[int(np.argmin(targets[:, 1]))]
        origin = focus + np.array([0, radius * 0.28, 0])
        direction = [0, 0, -1]
    else:
        origin, focus = eye[which], target[which]
        direction = [0, 1, 0]
    return dict(
        eye=origin.tolist(),
        target=focus.tolist(),
        up=direction,
        fov=50,
        near=max(0.0001, min(radius * 0.001, 0.15)),
        far=max(1.0, min(distance * 2, max(s.size) * 4)),
    )

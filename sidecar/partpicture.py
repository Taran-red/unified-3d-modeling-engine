"""A picture of a finished part for the agent to look at: front right, back left, front and above, shaded, with its edges. Plain numpy and zlib: no graphics
card, no Blender and no other packages."""
import struct
import zlib

import numpy as np

WIDE, HIGH, FINE = 520, 390, 2  # a view in pixels, and how much finer it is worked out
VIEWS = [((1, -1, 0.8), (0, 0, 1)), ((-1, 1, 0.8), (0, 0, 1)), ((0, -1, 0), (0, 0, 1)), ((0, 0, 1), (0, 1, 0))]  # where one stands, and what is up
PAPER, BODY, LINE = np.array([255, 255, 255.0]), np.array([150, 172, 196.0]), np.array([28, 34, 42.0])
SHARP = np.cos(np.radians(25))


def mesh(solid):
    """(triangles n x 3 x 3, their normals, edges m x 2 x 3 that can show, the normals on both sides of them)"""
    size = max(solid.bounding_box().size)
    at, faces = solid.tessellate(size / 1500, 0.15)
    at = np.array([tuple(p) for p in at], float)
    tri = at[np.array(faces, int)]
    n = np.cross(tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0])
    long = np.linalg.norm(n, axis=1)
    tri, n = tri[long > 1e-12], n[long > 1e-12] / long[long > 1e-12][:, None]
    names = np.unique(np.round(tri.reshape(-1, 3) / size, 6), axis=0, return_inverse=True)[1].reshape(-1, 3)
    pairs = np.sort(names[:, [[0, 1], [1, 2], [2, 0]]].reshape(-1, 2), 1)
    order = np.lexsort(pairs.T)
    same = np.flatnonzero((pairs[order][1:] == pairs[order][:-1]).all(1))
    a, b = order[same], order[same + 1]
    ends = tri[:, [[0, 1], [1, 2], [2, 0]]].reshape(-1, 2, 3)
    return tri, n, ends[a], np.stack([n[a // 3], n[b // 3]], 1)


def view(shape, stand, up, body=BODY):
    """body: the colour of the part, or one for each triangle."""
    tri, n, ends, sides = shape
    to = np.asarray(stand, float) / np.linalg.norm(stand)
    right = np.cross(up, to)
    right /= np.linalg.norm(right)
    turn = np.stack([right, np.cross(to, right), to], 1)
    w, h = WIDE * FINE, HIGH * FINE
    flat = tri @ turn
    lo, hi = flat.reshape(-1, 3).min(0), flat.reshape(-1, 3).max(0)
    scale = 0.86 * min(w / max(hi[0] - lo[0], 1e-9), h / max(hi[1] - lo[1], 1e-9))

    def put(p):
        q = (p - (lo + hi) / 2) * scale
        return np.stack([w / 2 + q[..., 0], h / 2 - q[..., 1], q[..., 2]], -1)
    near, colour = np.full((h, w), -np.inf), np.broadcast_to(PAPER, (h, w, 3)).copy()
    light = np.array([-0.35, 0.55, 0.76])
    front = n @ to > 1e-6
    shade = 0.45 + 0.62 * np.clip(n[front] @ turn @ light, 0, 1)
    body = np.broadcast_to(body, (len(tri), 3))[front]
    for (a, b, c), s, own in zip(put(flat[front]), shade, body):
        x0, x1 = max(int(min(a[0], b[0], c[0])), 0), min(int(max(a[0], b[0], c[0])) + 1, w - 1)
        y0, y1 = max(int(min(a[1], b[1], c[1])), 0), min(int(max(a[1], b[1], c[1])) + 1, h - 1)
        whole = (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])
        if abs(whole) < 1e-9:
            continue
        x, y = np.arange(x0, x1 + 1) + 0.5, (np.arange(y0, y1 + 1) + 0.5)[:, None]
        v = ((x - a[0]) * (c[1] - a[1]) - (y - a[1]) * (c[0] - a[0])) / whole
        t = ((b[0] - a[0]) * (y - a[1]) - (b[1] - a[1]) * (x - a[0])) / whole
        z = a[2] + v * (b[2] - a[2]) + t * (c[2] - a[2])
        spot = near[y0:y1 + 1, x0:x1 + 1]
        seen = (v >= -1e-9) & (t >= -1e-9) & (v + t <= 1 + 1e-9) & (z > spot)
        spot[seen] = z[seen]
        colour[y0:y1 + 1, x0:x1 + 1][seen] = np.minimum(own * s, 255)
    faced = sides @ to > 1e-6
    show = ((sides[:, 0] * sides[:, 1]).sum(1) < SHARP) & faced.any(1) | (faced[:, 0] != faced[:, 1])
    lines = put(ends[show] @ turn)
    steps = np.ceil(np.abs(lines[:, 1, :2] - lines[:, 0, :2]).max(1) / 0.7).astype(int) + 1
    which = np.repeat(np.arange(len(lines)), steps)
    part = (np.arange(len(which)) - np.repeat(np.cumsum(steps) - steps, steps)) / np.maximum(steps[which] - 1, 1)
    p = lines[which, 0] + (lines[which, 1] - lines[which, 0]) * part[:, None]
    x, y = np.clip(p[:, 0].astype(int), 0, w - 1), np.clip(p[:, 1].astype(int), 0, h - 1)
    seen = p[:, 2] > near[y, x] - 4
    colour[y[seen], x[seen]] = LINE
    return colour.reshape(HIGH, FINE, WIDE, FINE, 3).mean((1, 3))


def png(pixels):
    rows = np.concatenate([np.zeros((len(pixels), 1), np.uint8), np.round(pixels).astype(np.uint8).reshape(len(pixels), -1)], 1)
    chunk = lambda kind, body: struct.pack(">I", len(body)) + kind + body + struct.pack(">I", zlib.crc32(kind + body))  # noqa: E731
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", pixels.shape[1], pixels.shape[0], 8, 2, 0, 0, 0)) \
        + chunk(b"IDAT", zlib.compress(rows.tobytes(), 6)) + chunk(b"IEND", b"")


def sheet(solid, shape=None, body=BODY):
    """The four views on one picture, as the bytes of a PNG file."""
    shape = shape or mesh(solid)
    a, b, c, d = (view(shape, *v, body) for v in VIEWS)
    return png(np.concatenate([np.concatenate([a, b], 1), np.concatenate([c, d], 1)]))

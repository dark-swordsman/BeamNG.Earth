"""Finished block photos held small in the server's process (fork experiment BNGE_PHOTO_LEAN, off by default).

A block's photo is 2048 x 2048 x 3 bytes, 12.6 MB. Once it is written and packed, two things still read it:
- surface.photo_lawns, one photo pixel per terrain sample (LawnPixels: those pixels alone), up to minutes later when the
  block's heights are still being built;
- the stand-in photos of the blocks after it (earthd recent_full), which also read its canopy version: equal to the photo
  but for the forests' pixels (CanopyDiff: those pixels alone, put back over the photo when a stand-in needs them).
Both give back exactly the values the whole arrays held."""
import os

import numpy as np

ON = os.environ.get("BNGE_PHOTO_LEAN", "0") == "1"


def sample_at(px, n):
    """(rows, cols): the photo pixel (px a side, row 0 = north) of each terrain sample (n a side, row 0 = south)."""
    rows = np.clip(((n - 1 - np.arange(n)) + 0.5) * px / n, 0, px - 1).astype(np.int64)
    cols = np.clip((np.arange(n) + 0.5) * px / n, 0, px - 1).astype(np.int64)
    return rows, cols


class LawnPixels:
    """The photo rgb's pixels at the samples of an n x n terrain, (n, n, 3) uint8."""
    __slots__ = ("n", "rgb")

    def __init__(self, rgb, n):
        rows, cols = sample_at(rgb.shape[0], n)
        self.n = n
        self.rgb = rgb[rows[:, None], cols[None, :]]

    def at(self, n):
        if n != self.n:
            raise ValueError(f"photo sampled for {self.n} terrain samples a side, not {n}")
        return self.rgb


def lawn(photo, n):
    """A photo job's photo list ([rgb] or []) as it is handed on: its pixels at the terrain's samples alone."""
    return [LawnPixels(photo[0], n)] if ON and photo else photo


class CanopyDiff:
    """A photo's canopy version as its difference from the photo: a bit a pixel, and the canopy's pixels there."""
    __slots__ = ("bits", "pixels")

    def __init__(self, rgb, canopy):
        diff = (canopy != rgb).any(axis=2)
        self.bits = np.packbits(diff)
        self.pixels = canopy[diff]

    def whole(self, rgb):
        h, w = rgb.shape[:2]
        out = rgb.copy()
        out[np.unpackbits(self.bits, count=h * w).reshape(h, w).view(bool)] = self.pixels
        return out


def canopy(rgb, can):
    """A canopy version as recent_full holds it."""
    if not ON or can is None or np.shape(can) != np.shape(rgb):
        return can
    return CanopyDiff(rgb, can)


def recent(entries, aid, cx, cy, size):
    """recent_full's entries (aid, cx, cy, rgb, canopy) for a stand-in of block (cx, cy), size m wide: the canopy
    versions of those that overlap it whole again (the others' are not read: BlockPhotoOverlap skips them)."""
    if not ON:
        return entries
    out = []
    for e in entries:
        if isinstance(e[4], CanopyDiff):
            if e[0] != aid or abs(e[1] - cx) >= size + 1.0 or abs(e[2] - cy) >= size + 1.0:
                continue
            e = (*e[:4], e[4].whole(e[3]))
        out.append(e)
    return out

"""Exact RGBA damage, independent of widget bounds and transparent alpha."""
import numpy as np


class PixelDamageTracker:
    def __init__(self, width, height, tile=16):
        if tile not in (8, 16):
            raise ValueError("tile must be 8 or 16")
        self.width, self.height, self.tile = width, height, tile
        self.previous = None

    def observe(self, buffer):
        current = np.frombuffer(buffer, dtype=np.uint32).reshape(self.height, self.width)
        if self.previous is None:
            self.previous = current.copy()
            return [(0, 0, self.width, self.height)]
        changed = current != self.previous
        self.previous[:] = current
        # Four horizontal bands keep the native API bounded without a costly
        # pairwise merge of thousands of tiles. Every differing byte is covered.
        boxes = []
        rows = (self.height + self.tile - 1) // self.tile
        for band in np.array_split(np.arange(rows), min(4, rows)):
            top = int(band[0]) * self.tile
            bottom = min(self.height, (int(band[-1]) + 1) * self.tile)
            region = changed[top:bottom]
            ys = np.flatnonzero(np.any(region, axis=1))
            xs = np.flatnonzero(np.any(region, axis=0))
            if xs.size:
                boxes.append((int(xs.min()) // self.tile * self.tile,
                              (top + int(ys.min())) // self.tile * self.tile,
                              min(self.width, (int(xs.max()) // self.tile + 1) * self.tile),
                              min(self.height, ((top + int(ys.max())) // self.tile + 1) * self.tile)))
        return boxes

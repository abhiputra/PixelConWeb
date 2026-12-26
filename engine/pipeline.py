"""
engine/pipeline.py
------------------
Connects the stages and remembers their results.

Caching works because every stage says which settings it `uses`. A result is
stored under "image + every setting used so far". Move the bloom slider and all
stages before Bloom still have the same key, so they don't run again.
"""

from __future__ import annotations

import hashlib
import threading
from collections import OrderedDict
from dataclasses import dataclass
from typing import Callable

import numpy as np

from engine import stages
from engine.settings import Settings
from engine.stages import Skipped, Work


@dataclass(frozen=True)
class Stage:
    key: str
    uses: tuple[str, ...]                   # names of Settings fields
    run: Callable[[Work, Settings], Work]
    on: Callable[[Settings], bool] = lambda s: True


def _effect(key: str, run, *uses: str) -> Stage:
    """An FX stage. `uses` starts with its on/off switch."""
    return Stage(key, uses, run, on=lambda s: getattr(s, uses[0]))


AFTER_ENLARGING = (
    "vhs_enabled", "scanlines_enabled", "bloom_enabled", "glitch_enabled", "chroma_ab_enabled",
    "ghost_enabled", "vignette_enabled", "noise_enabled", "grade_enabled", "shader_enabled", "vn_enabled",
)

STAGES = [
    Stage("fit", (), stages.fit),
    Stage("lines", ("line_weight",), stages.lines, on=lambda s: s.line_weight > 0),
    Stage("sample", ("pixel_size", "sampling"), stages.sample),
    # Before the palette, so the result still only has palette colors.
    Stage(
        "adjust", ("brightness", "contrast", "saturation"), stages.adjust,
        on=lambda s: (s.brightness, s.contrast, s.saturation) != (0, 1, 1),
    ),
    Stage("palette", ("palette", "colors", "method", "custom_palette"), stages.choose_palette),
    Stage("dither", ("dither", "strength"), stages.dither, on=lambda s: s.dither != "none" and s.strength > 0),
    # Floyd-Steinberg draws with single blocks, cleaning would erase it.
    Stage(
        "clean", ("clean",), stages.clean,
        on=lambda s: s.clean and not (s.dither == "floyd_steinberg" and s.strength > 0),
    ),
    # These two keep one pixel per block, so they come before enlarging.
    _effect("cycle", stages.palette_cycle, "palette_cycle_enabled", "palette_cycle_shift"),
    _effect("fade", stages.dither_fade, "dither_fade_enabled", "dither_fade_amount"),
    Stage("enlarge", (), stages.enlarge, on=lambda s: any(getattr(s, name) for name in AFTER_ENLARGING)),
    # First the tape, then the TV that shows it, then the camera that films the TV.
    _effect("vhs", stages.vhs, "vhs_enabled", "vhs_intensity"),
    _effect("scanlines", stages.scanlines, "scanlines_enabled", "scanlines_intensity", "scanlines_spacing"),
    _effect("bloom", stages.bloom, "bloom_enabled", "bloom_radius", "bloom_intensity"),
    _effect("glitch", stages.glitch, "glitch_enabled", "glitch_h_offset", "glitch_intensity"),
    _effect("chroma", stages.chroma, "chroma_ab_enabled", "chroma_ab_offset"),
    _effect("ghost", stages.ghost, "ghost_enabled", "ghost_offset_x", "ghost_offset_y", "ghost_alpha"),
    _effect("vignette", stages.vignette, "vignette_enabled", "vignette_intensity"),
    _effect("grain", stages.grain, "noise_enabled", "noise_intensity"),
    _effect("grade", stages.grade, "grade_enabled", "grade_saturation", "grade_contrast"),
    _effect("shader", stages.shader, "shader_enabled", "shader_source", "shader_params"),
    # Last, so no effect makes the text unreadable.
    _effect("dialog", stages.dialog, "vn_enabled", "vn"),
]
POSITION = {stage.key: i for i, stage in enumerate(STAGES)}


@dataclass(frozen=True)
class Result:
    id: str                 # same input + same settings = same id
    work: Work
    note: str = ""          # why a stage was skipped

    @property
    def nbytes(self) -> int:
        arrays = (self.work.pixels, self.work.index, self.work.image)
        return sum(a.nbytes for a in arrays if a is not None)


class Cache:
    """
    The last results, oldest thrown away first once they take too much memory.
    The server answers requests in several threads, so every access takes the lock.
    """

    def __init__(self, megabytes: int):
        self._room = megabytes * 1024 * 1024
        self._items: OrderedDict = OrderedDict()    # key -> (value, bytes)
        self._used = 0
        self._lock = threading.Lock()

    def get(self, key):
        with self._lock:
            if key not in self._items:
                return None
            self._items.move_to_end(key)
            return self._items[key][0]

    def put(self, key, value, nbytes: int) -> None:
        with self._lock:
            if key in self._items:
                self._used -= self._items.pop(key)[1]
            self._items[key] = value, nbytes
            self._used += nbytes
            while self._used > self._room and len(self._items) > 1:
                self._used -= self._items.popitem(last=False)[1][1]


def run(
    image_id: str, image: np.ndarray, settings: Settings, cache: Cache, until: str = STAGES[-1].key
) -> list[tuple[Stage, Result, bool]]:
    """
    Run every stage that is switched on, up to and including `until`.
    Returns (stage, result, came from the cache) for each.
    """
    before = Result(image_id, Work(image))
    used: list = [image_id]
    results = []
    for stage in STAGES[:POSITION[until] + 1]:
        if not stage.on(settings):
            continue
        used += [stage.key, *(getattr(settings, name) for name in stage.uses)]
        id = hashlib.sha256(repr(used).encode()).hexdigest()[:20]
        result = cache.get(id)
        cached = result is not None
        if not cached:
            try:
                result = Result(id, stage.run(before.work, settings))
            except Skipped as reason:
                result = Result(id, before.work, str(reason))
            cache.put(id, result, result.nbytes)
        results.append((stage, result, cached))
        before = result
    return results


def count_colors(picture: np.ndarray) -> int:
    """One tick per possible color. Much faster than sorting millions of pixels."""
    seen = np.zeros(1 << 24, dtype=bool)
    r, g, b = (picture[..., c].astype(np.uint32) for c in range(3))
    seen[r << 16 | g << 8 | b] = True
    return int(np.count_nonzero(seen))

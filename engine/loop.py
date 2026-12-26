"""
engine/loop.py
--------------
The ANIMATE half: turns the finished block grid into a loop.

The work itself is done by core/animation.py and pixelmotion/. This file only
connects them to the web: it takes the grid from the stages that already ran
and packs the frames as PNG.
"""

from __future__ import annotations

import base64
import binascii
import io
import tempfile
import threading
import warnings
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, replace
from pathlib import Path

import numpy as np
from PIL import Image

from core.animation import AnimationBase, animate, build_base
from core.vn_dialog import animate_vn
from engine.settings import CANVASES, Motion, Settings
from engine.stages import Work
from pixelmotion import Animation, Selection, Settings as LoopSettings, save_gif, save_mp4


@dataclass(frozen=True)
class Loop:
    """Everything the browser needs to play it."""
    frames: list[bytes]         # PNG per frame of one motion loop, without the dialog
    dialog: list[bytes]         # PNG per state of the dialog box
    shown: list[int]            # which dialog state every frame shows, [] without dialog
    length: int                 # frames until motion AND dialog start over together

    @property
    def nbytes(self) -> int:
        return sum(map(len, self.frames)) + sum(map(len, self.dialog))


def make_base(
    source: np.ndarray, flat: Work, settings: Settings,
    character: "Image.Image | None", cancelled,
) -> AnimationBase:
    """
    source: the picture after Fit. flat: the work after Clean.
    With a character PNG everything has to be sampled again, with the character on it.
    """
    if character is not None:
        return build_base(Image.fromarray(source), settings.config(), character, cancelled)
    return AnimationBase(flat.picture(), flat.palette, settings.config())


def make_animation(base, mask, motion: Motion, settings: Settings, cancelled) -> Animation:
    loop = LoopSettings(
        bob=motion.bob, ghosting=motion.ghosting, echo=motion.echo,
        fps=motion.fps, frames=motion.frames, seed=motion.seed,
    )
    anim = animate(base, mask, loop, motion.fx_motion, cancelled)
    if settings.vn_enabled:
        repeats, overlay = animate_vn(settings.vn, loop.fps, loop.frames)
        anim = replace(anim, overlay=overlay, repeats=repeats)
    return anim


def render_loop(anim: Animation, scale: int) -> Loop:
    """
    The dialog travels separately: typed text gives a hundred box pictures, but
    the motion under it repeats. The browser puts the two on top of each other.
    """
    with ThreadPoolExecutor(4) as pool:
        frames = list(pool.map(encode, replace(anim, overlay=None, repeats=1).at_scale(scale)))
        states, shown = [], []
        if anim.overlay:
            draw = anim.overlay((anim.size[0] * scale, anim.size[1] * scale))
            last = None
            for i in range(anim.length):
                picture = draw(i)
                if picture is not last:
                    states.append(pool.submit(encode, picture))
                    last = picture
                shown.append(len(states) - 1)
        dialog = [state.result() for state in states]
    return Loop(frames, dialog, shown, anim.length)


_exporting = threading.Lock()


def export_loop(anim: Animation, kind: str, canvas: str, report) -> tuple[bytes, str]:
    """(file, warnings). One at a time: encoding video already uses every core."""
    with _exporting, tempfile.TemporaryDirectory() as folder, warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always", UserWarning)
        path = Path(folder) / f"loop.{kind}"
        if kind == "gif":
            save_gif(anim, path, on_progress=report)
        else:
            save_mp4(anim, path, CANVASES[canvas], on_progress=report)
        return path.read_bytes(), " ".join(str(w.message) for w in caught)


# ─── Selecting the character ─────────────────────────────────────────────────

def edit_selection(flat: np.ndarray, mask: "np.ndarray | None", op: dict) -> np.ndarray:
    """
    One tool, applied to the selection the browser sent along. The server keeps
    nothing between calls, so undo is simply "send the previous mask".
    """
    selection = Selection(flat)
    if mask is not None:
        selection.mask = mask
    tool, mode = op.get("tool"), "subtract" if op.get("erase") is True else "add"
    points = [(_whole(x), _whole(y)) for x, y in op.get("points", [])[:4000]]
    if tool in ("wand", "brush", "box") and not points:
        raise ValueError("Titiknya kosong.")
    if tool == "wand":
        selection.wand(*points[0], min(255, max(0, _whole(op.get("tolerance", 24)))), mode)
    elif tool == "brush":
        selection.brush(points, min(40, max(0, _whole(op.get("radius", 2)))), mode)
    elif tool == "box":
        selection.rectangle(*points[0], *points[-1], mode=mode)
    elif tool == "invert":
        selection.invert()
    else:
        raise ValueError("Alat seleksi tidak dikenal.")
    return selection.mask


def _whole(value) -> int:
    if type(value) is not int or abs(value) > 10_000:
        raise ValueError("Titik seleksi tidak valid.")
    return value


def pack_mask(mask: np.ndarray) -> str:
    """8 blocks per byte, as text: 200x150 blocks are 5 KB."""
    return base64.b64encode(np.packbits(mask).tobytes()).decode()


def unpack_mask(text, shape: tuple[int, int]) -> "np.ndarray | None":
    if not text:
        return None
    try:
        bits = np.unpackbits(np.frombuffer(base64.b64decode(text, validate=True), np.uint8))
    except (TypeError, ValueError, binascii.Error):
        raise ValueError("Seleksi tidak valid.") from None
    count = shape[0] * shape[1]
    if len(bits) != -(-count // 8) * 8:
        raise ValueError("Seleksi tidak cocok dengan jumlah blok. Pilih ulang karakternya.")
    return bits[:count].reshape(shape).astype(bool)


def encode(picture) -> bytes:
    image = picture if isinstance(picture, Image.Image) else Image.fromarray(picture)
    buffer = io.BytesIO()
    image.save(buffer, "PNG", compress_level=1)     # localhost: speed matters, size doesn't
    return buffer.getvalue()

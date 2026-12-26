"""
app.py
------
The web half. Knows about HTTP, files and JSON, and nothing about pixels.

  GET  /                          the page
  GET  /api/about                 palettes, shaders, limits, defaults
  POST /api/image                 upload a picture (or none: the sample) -> its id
  POST /api/cutout                upload a transparent PNG (character, portrait) -> its id
  POST /api/render                id + settings -> ids of the pictures
  GET  /api/picture/<id>          one of those pictures
  POST /api/export                the finished picture, 1x 2x or 4x
  POST /api/shader                check shader code -> its sliders
  POST /api/palette/open|save     palette files (GPL, HEX, ASE)
  POST /api/palette/tidy          sort or remove lookalikes
  POST /api/select                one selection tool -> the new selection
  POST /api/loop                  render an animation -> facts, then:
  GET  /api/loop/<id>/<part>/<n>  one frame, or one state of the dialog
  POST /api/loop/export           GIF or MP4
  GET  /api/progress/<tab>        how far that is

A picture is uploaded ONCE. After that every slider move sends about 1 KB, and
only pictures that really changed are downloaded again.

Run:  python app.py      opens the browser by itself (not with --no-browser)
"""

from __future__ import annotations

import hashlib
import io
import struct
import sys
import tempfile
import threading
import webbrowser
from dataclasses import asdict
from pathlib import Path
from urllib.request import urlopen

import numpy as np
from flask import Flask, Response, abort, jsonify, request
from PIL import Image, ImageOps, UnidentifiedImageError
from waitress import serve

from core.palette import PRESET_PALETTES
from core.palette_io import deduplicate_palette, load_palette_file, save_palette_file, sort_palette
from core.pipeline import PipelineCancelled
from core.shader_engine import BUILTIN_SHADERS, compile_shader
from core.vn_dialog import render_vn_dialog
from engine import loop as loops
from engine.pipeline import POSITION, Cache, count_colors, run
from engine.sample import draw_sample
from engine.settings import (
    CANVASES, CHOICES, LIMITS, Motion, Settings, defaults, read_motion, read_palette, read_settings,
)

PORT = 5001                     # PixelForge-Web uses 5000, so both can run
MAX_UPLOAD = 25 * 1024 * 1024
MAX_PIXELS = 50_000_000         # a tiny PNG can unpack to gigabytes

app = Flask(__name__, static_folder="static", static_url_path="/static")
app.config["MAX_CONTENT_LENGTH"] = MAX_UPLOAD
# Shaders are Python code, so only pages from this very app may send requests.
# JSON requests from other sites are already stopped by the browser; this line
# stops sites that point their own name at 127.0.0.1.
app.config["TRUSTED_HOSTS"] = ["127.0.0.1", "localhost"]
app.json.sort_keys = False      # palettes keep their order

# In memory only, nothing is written to disk.
images = Cache(400)             # image id -> pixels
cutouts = Cache(200)            # image id -> PIL picture with transparency
results = Cache(800)            # stage id -> Result
bases = Cache(100)              # character + settings -> AnimationBase
rendered = Cache(500)           # loop id -> Loop

newest: dict = {}               # (browser tab, job) -> the latest request, see _job()
progress: dict = {}             # browser tab -> [step, total]


@app.get("/")
def page():
    return app.send_static_file("index.html")


@app.get("/api/about")
def about():
    return jsonify(
        palettes=PRESET_PALETTES,
        shaders=BUILTIN_SHADERS,
        defaults=defaults(Settings),
        motion=asdict(Motion()),
        limits=LIMITS,
        choices={**CHOICES, "canvas": tuple(CANVASES)},
    )


# ─── Still picture ───────────────────────────────────────────────────────────

@app.post("/api/image")
def upload():
    file = request.files.get("image")
    image = draw_sample()
    if file:
        opened = _open(file.read())
        image = Image.alpha_composite(Image.new("RGBA", opened.size, "white"), opened).convert("RGB")
    pixels = np.asarray(image)
    id = _content_id(pixels)
    images.put(id, pixels, pixels.nbytes)
    return jsonify(id=id, width=image.width, height=image.height)


@app.post("/api/cutout")
def upload_cutout():
    file = request.files.get("image")
    if not file:
        abort(400, "Tidak ada file.")
    image = _open(file.read())
    if max(image.size) > 2048:
        image.thumbnail((2048, 2048), Image.Resampling.LANCZOS)
    pixels = np.asarray(image)
    id = _content_id(pixels)
    cutouts.put(id, image, pixels.nbytes)
    return jsonify(id=id, width=image.width, height=image.height)


@app.post("/api/render")
def render():
    id, pixels, settings, _ = _body()
    done = run(id, pixels, settings, results)
    flat, result = _after(done, "clean"), done[-1][1]
    return jsonify(
        original=done[0][1].id, flat=flat.id, result=result.id,
        grid=flat.work.pixels.shape[1::-1],
        palette=flat.work.palette,
        colors=count_colors(result.work.picture()),
        note=" ".join(r.note for _, r, _ in done if r.note),
    )


@app.get("/api/picture/<id>")
def picture(id: str):
    result = results.get(id)
    if result is None:
        abort(404, "Gambar ini sudah dibuang dari memori server.")
    return _forever(loops.encode(result.work.picture()))


@app.post("/api/export")
def export():
    """
    Like the desktop app: enlarge first, then draw the dialog. Its text is
    drawn at the final size, so it stays sharp.
    """
    id, pixels, settings, body = _body()
    scale = body.get("scale")
    if scale not in (1, 2, 4):
        abort(400, "Export Scale harus 1, 2, atau 4.")
    work = _after(run(id, pixels, settings, results, until="shader"), "shader").work
    out = work.picture()
    if work.image is None or out.shape == work.pixels.shape:    # nothing enlarged it yet
        scale *= settings.pixel_size
    image = Image.fromarray(out.repeat(scale, axis=0).repeat(scale, axis=1))
    if settings.vn_enabled:
        image = render_vn_dialog(image, settings.vn)
    return Response(loops.encode(image), mimetype="image/png")


# ─── Editors ─────────────────────────────────────────────────────────────────

@app.post("/api/shader")
def check_shader():
    source = _json().get("source")
    if not isinstance(source, str) or len(source) > 20_000:
        abort(400, "Kode shader maksimal 20.000 huruf.")
    shader = compile_shader(source)
    return jsonify(
        description=shader.description,
        params=[
            {"name": p.name, "label": p.label, "type": p.ptype, "default": p.default_dict_value(),
             "min": p.minimum, "max": p.maximum, "options": p.options}
            for p in shader.params
        ],
    )


@app.post("/api/palette/open")
def open_palette():
    file = request.files.get("file")
    ending = Path(file.filename or "").suffix.lower() if file else ""
    if ending not in (".gpl", ".hex", ".txt", ".ase"):
        abort(400, "Pakai file palet .gpl, .hex, .txt, atau .ase.")
    # core/palette_io.py reads from a path, so the upload gets one for a moment.
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / f"palette{ending}"
        file.save(path)
        try:
            colors = load_palette_file(str(path))
        except struct.error:
            abort(400, "File ASE ini rusak atau terpotong.")
    return jsonify(colors=read_palette([list(c) for c in colors]))


@app.post("/api/palette/save")
def save_palette():
    body = _json()
    kind = body.get("kind")
    if kind not in ("gpl", "hex", "ase"):
        abort(400, "Format palet harus gpl, hex, atau ase.")
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / f"palette.{kind}"
        save_palette_file(read_palette(body.get("colors")), str(path))
        return Response(path.read_bytes(), mimetype="application/octet-stream")


@app.post("/api/palette/tidy")
def tidy_palette():
    body = _json()
    colors, how = read_palette(body.get("colors")), body.get("how")
    if how == "dedupe":
        return jsonify(colors=deduplicate_palette(colors))
    if how not in ("hue", "brightness", "saturation"):
        abort(400, "Urutan tidak dikenal.")
    return jsonify(colors=sort_palette(colors, how))


# ─── Animation ───────────────────────────────────────────────────────────────

@app.post("/api/select")
def select():
    id, pixels, settings, body = _body()
    flat = _after(run(id, pixels, settings, results, until="clean"), "clean").work.picture()
    op = body.get("op")
    if not isinstance(op, dict):
        abort(400, "Alat seleksi tidak valid.")
    mask = loops.edit_selection(flat, loops.unpack_mask(body.get("mask"), flat.shape[:2]), op)
    return jsonify(mask=loops.pack_mask(mask) if mask.any() else "", count=int(mask.sum()))


@app.post("/api/loop")
def loop():
    anim, has_character, body = _animation("preview")
    scale = body.get("scale")
    if type(scale) is not int or not 1 <= scale <= 16 or max(anim.size) * scale > 2048:
        abort(400, "Ukuran preview tidak valid.")
    result = loops.render_loop(anim, scale)
    id = hashlib.sha256(b"".join(result.frames + result.dialog)).hexdigest()[:20]
    rendered.put(id, result, result.nbytes)
    return jsonify(
        id=id, frames=len(result.frames), dialog=len(result.dialog), shown=result.shown,
        length=result.length, fps=anim.settings.fps, has_character=has_character,
    )


@app.get("/api/loop/<id>/<part>/<int:number>")
def loop_part(id: str, part: str, number: int):
    result = rendered.get(id)
    pictures = {"frame": result.frames, "dialog": result.dialog}.get(part, []) if result else []
    if number >= len(pictures):
        abort(404, "Frame ini sudah dibuang dari memori server.")
    return _forever(pictures[number])


@app.post("/api/loop/export")
def export_loop():
    anim, _, body = _animation("export")
    kind, canvas = body.get("kind"), body.get("canvas", "story")
    if kind not in ("gif", "mp4") or canvas not in CANVASES:
        abort(400, "Format export tidak dikenal.")
    tab, cancelled = _job(body, "encode")

    def report(step: int, total: int):
        if cancelled():
            raise PipelineCancelled("export")
        progress[tab] = [step, total]

    try:
        data, note = loops.export_loop(anim, kind, canvas, report)
    finally:
        progress.pop(tab, None)
    response = Response(data, mimetype="image/gif" if kind == "gif" else "video/mp4")
    response.headers["X-Note"] = note.encode("ascii", "replace").decode()
    return response


@app.get("/api/progress/<tab>")
def export_progress(tab: str):
    return jsonify(progress.get(tab))


def _animation(job: str):
    id, pixels, settings, body = _body()
    motion = read_motion(body.get("motion", {}))
    _, cancelled = _job(body, job)
    done = run(id, pixels, settings, results, until="clean")
    flat = _after(done, "clean").work

    character = None
    if body.get("character"):
        character = _cutout(body["character"])
        key = repr([done[-1][1].id, body["character"], settings.config()])
        base = bases.get(key)
        if base is None:
            source = next(r.work for stage, r, _ in done if stage.key == "fit").pixels
            base = loops.make_base(source, flat, settings, character, cancelled)
            bases.put(key, base, base.flat.nbytes * 3)
    else:
        base = loops.make_base(pixels, flat, settings, None, cancelled)
    mask = loops.unpack_mask(body.get("mask"), flat.pixels.shape[:2])
    anim = loops.make_animation(base, mask, motion, settings, cancelled)
    has_character = character is not None or (mask is not None and bool(mask.any()))
    return anim, has_character, body


def _job(body: dict, name: str):
    """
    Dragging a slider asks for a new loop before the last one is finished. Every
    tab gets one running job per kind: an older one notices and stops.
    """
    tab = str(body.get("tab"))[:40]
    ticket = newest[tab, name] = object()
    while len(newest) > 200:
        newest.pop(next(iter(newest)), None)
    return tab, lambda: newest.get((tab, name)) is not ticket


# ─── Reading requests, answering problems ────────────────────────────────────

def _json() -> dict:
    body = request.get_json()
    if not isinstance(body, dict):
        abort(400, "Isi request harus berupa objek JSON.")
    return body


def _body():
    """(image id, its pixels, settings, the whole request)"""
    body = _json()
    id = str(body.get("image"))
    pixels = images.get(id)
    if pixels is None:
        abort(404, "Gambarnya sudah tidak ada di memori server. Import lagi, ya.")
    settings = read_settings(body.get("settings", {}))
    if settings.vn_enabled and settings.vn["portrait"]:
        settings.vn["portrait_img"] = _cutout(settings.vn["portrait"])
    return id, pixels, settings, body


def _cutout(id) -> Image.Image:
    image = cutouts.get(str(id))
    if image is None:
        abort(410, "PNG karakter atau portrait sudah tidak ada di memori server. Pilih lagi, ya.")
    return image


def _after(done, key: str):
    """The result of stage `key`, or of the last one before it that ran."""
    return [r for stage, r, _ in done if POSITION[stage.key] <= POSITION[key]][-1]


def _open(data: bytes) -> Image.Image:
    try:
        image = Image.open(io.BytesIO(data))
        if image.width * image.height > MAX_PIXELS:     # known before unpacking
            abort(400, "Gambar terlalu besar, maksimal 50 megapixel.")
        return ImageOps.exif_transpose(image).convert("RGBA")       # phones store "turn me" flags
    except (UnidentifiedImageError, OSError, SyntaxError, ValueError, Image.DecompressionBombError):
        abort(400, "File ini tidak bisa dibaca sebagai gambar.")


def _content_id(pixels: np.ndarray) -> str:
    """The same picture twice gets the same id, and the cache still knows it."""
    return hashlib.sha256(repr(pixels.shape).encode() + pixels.tobytes()).hexdigest()[:20]


def _forever(png: bytes) -> Response:
    """An id always means the same bytes, so the browser never has to ask twice."""
    return Response(png, mimetype="image/png",
                    headers={"Cache-Control": "private, max-age=31536000, immutable"})


@app.errorhandler(400)
@app.errorhandler(404)
@app.errorhandler(410)
@app.errorhandler(413)
@app.errorhandler(415)
def problem(error):
    text = "File terlalu besar, maksimal 25 MB." if error.code == 413 else error.description
    return jsonify(error=text), error.code


@app.errorhandler(ValueError)
def bad_value(error):
    return jsonify(error=str(error)), 400       # core/ raises these as messages for the user


@app.errorhandler(PipelineCancelled)
def cancelled(error):
    return jsonify(error="Dibatalkan, ada permintaan yang lebih baru."), 409


def main():
    address = f"http://127.0.0.1:{PORT}"
    show = "--no-browser" not in sys.argv
    if _already_running(address):
        print("PixelForge Studio sudah jalan.")
        if show:
            webbrowser.open(address)
        return
    print(f"\n  PixelForge Studio jalan di {address}\n  Tutup jendela ini untuk mematikannya.\n")
    if show:
        threading.Timer(1, webbrowser.open, [address]).start()
    serve(app, host="127.0.0.1", port=PORT, threads=8)


def _already_running(address: str) -> bool:
    """Someone double-clicked twice. A second server would only fail on the port."""
    try:
        with urlopen(address, timeout=2) as page:
            return b"PixelForge Studio" in page.read()
    except OSError:
        return False


if __name__ == "__main__":
    main()

"""Tests for the web half and the cache. Run: python -m pytest"""

import io
import struct

import numpy as np
import pytest
from PIL import Image

import app as web
from core.shader_engine import BUILTIN_SHADERS
from engine.pipeline import STAGES, Cache, run
from engine.sample import draw_sample
from engine.settings import Settings

SMALL = {"pixel_size": 4, "sampling": "crisp"}


@pytest.fixture(scope="module")
def picture():
    return np.asarray(draw_sample(320, 240))


@pytest.fixture
def client():
    return web.app.test_client()


@pytest.fixture
def image(client):
    data = io.BytesIO()
    draw_sample(320, 240).save(data, "PNG")
    data.seek(0)
    return client.post("/api/image", data={"image": (data, "a.png")}).json["id"]


def png(width=64, height=48, mode="RGB", color=(200, 40, 40)) -> io.BytesIO:
    data = io.BytesIO()
    Image.new(mode, (width, height), color).save(data, "PNG")
    data.seek(0)
    return data


def opened(response) -> Image.Image:
    assert response.status_code == 200, response.data[:300]
    return Image.open(io.BytesIO(response.data))


# ─── Cache ───────────────────────────────────────────────────────────────────

CHANGES = {
    "brightness": 10, "colors": 8, "strength": 0.9, "clean": False, "bloom_enabled": True,
    "vn_enabled": True, "palette": "Mono", "dither_fade_enabled": True, "grade_enabled": True,
}


@pytest.mark.parametrize("name", CHANGES)
def test_a_change_only_reruns_what_depends_on_it_and_gives_the_same_result(picture, name):
    base = {**SMALL, "noise_enabled": True}
    cache = Cache(200)
    run("x", picture, Settings(**base), cache)
    changed = Settings(**{**base, name: CHANGES[name]})
    warm = run("x", picture, changed, cache)
    cold = run("x", picture, changed, Cache(200))
    owner = next(i for i, s in enumerate(STAGES) if name in s.uses)
    for stage, _, cached in warm:
        assert cached == (STAGES.index(stage) < owner), stage.key
    assert np.array_equal(warm[-1][1].work.picture(), cold[-1][1].work.picture())


def test_stages_do_not_modify_their_input(picture):
    settings = Settings(**SMALL, line_weight=1, brightness=5, **{
        n: True for n in vars(Settings()) if n.endswith("_enabled")
    })
    settings.shader_source = BUILTIN_SHADERS["Neon Glow"]
    results = [r for _, r, _ in run("x", picture, settings, Cache(200))]
    assert len(results) == len(STAGES)
    before = [r.work.picture().copy() for r in results]
    run("x", picture, settings, Cache(200))
    for result, copy in zip(results, before):
        assert np.array_equal(result.work.picture(), copy)


def test_cache_forgets_the_oldest_when_full():
    cache = Cache(1)
    for i in range(4):
        cache.put(i, str(i), 400_000)
    assert [cache.get(i) for i in range(4)] == [None, None, "2", "3"]


# ─── Still ───────────────────────────────────────────────────────────────────

def test_render_and_download(client, image):
    answer = client.post("/api/render", json={"image": image, "settings": SMALL}).json
    assert answer["grid"] == [80, 60]
    response = client.get(f"/api/picture/{answer['result']}")
    assert opened(response).size == (80, 60)
    assert answer["colors"] == len(np.unique(np.asarray(opened(response)).reshape(-1, 3), axis=0))
    assert opened(client.get(f"/api/picture/{answer['original']}")).size == (320, 240)
    assert "immutable" in response.headers["Cache-Control"]


@pytest.mark.parametrize("extra", [
    {}, {"bloom_enabled": True}, {"dither_fade_enabled": True}, {"vn_enabled": True},
    {"vn_enabled": True, "noise_enabled": True},
])
@pytest.mark.parametrize("scale", [1, 2, 4])
def test_export_is_the_result_times_the_scale(client, image, extra, scale):
    body = {"image": image, "settings": {**SMALL, **extra}, "scale": scale}
    assert opened(client.post("/api/export", json=body)).size == (320 * scale, 240 * scale)


def test_portrait_is_drawn(client, image):
    portrait = client.post("/api/cutout", data={"image": (png(color=(1, 250, 3)), "p.png")}).json["id"]
    body = {"image": image, "scale": 1, "settings": {**SMALL, "vn_enabled": True, "vn": {"portrait": portrait}}}
    assert (np.asarray(opened(client.post("/api/export", json=body)))== (1, 250, 3)).all(-1).any()
    body["settings"]["vn"]["portrait"] = "gone"
    assert client.post("/api/export", json=body).status_code == 410


def test_broken_shader_is_skipped_with_a_message(client, image):
    source = "def process(arr, p, h):\n    return arr / nothing"
    body = {"image": image, "settings": {**SMALL, "shader_enabled": True, "shader_source": source}}
    assert "nothing" in client.post("/api/render", json=body).json["note"]


def test_transparent_becomes_white(client):
    id = client.post("/api/image", data={"image": (png(mode="RGBA", color=(255, 0, 0, 0)), "a.png")}).json["id"]
    assert (web.images.get(id) == 255).all()


# ─── Editors ─────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("kind", ["gpl", "hex", "ase"])
def test_palette_files_survive_a_round_trip(client, kind):
    colors = [[0, 0, 0], [200, 40, 60], [255, 255, 255]]
    file = client.post("/api/palette/save", json={"colors": colors, "kind": kind}).data
    back = client.post("/api/palette/open", data={"file": (io.BytesIO(file), f"p.{kind}")}).json["colors"]
    assert np.abs(np.array(back) - colors).max() <= 1       # ASE stores fractions


@pytest.mark.parametrize("name, data", [
    ("a.png", b"x"), ("a.gpl", b"hello"), ("a.hex", b""), ("a.ase", b"ASEF\0\1\0\0" + struct.pack(">IHI", 1, 1, 9)),
])
def test_bad_palette_files(client, name, data):
    answer = client.post("/api/palette/open", data={"file": (io.BytesIO(data), name)})
    assert answer.status_code == 400 and answer.json["error"]


def test_tidy_palette(client):
    colors = [[250, 0, 0], [0, 0, 0], [252, 0, 0]]
    tidy = lambda how: client.post("/api/palette/tidy", json={"colors": colors, "how": how}).json["colors"]
    assert tidy("brightness")[0] == [0, 0, 0] and len(tidy("dedupe")) == 2


def test_shader_check(client):
    answer = client.post("/api/shader", json={"source": BUILTIN_SHADERS["Neon Glow"]}).json
    assert [p["name"] for p in answer["params"]] == ["intensity", "radius", "saturation", "tint"]
    broken = client.post("/api/shader", json={"source": "def process(:"})
    assert broken.status_code == 400 and "line 1" in broken.json["error"]


# ─── Animation ───────────────────────────────────────────────────────────────

MOTION = {"frames": 10, "bob": 2}


def test_select_then_loop_then_undo(client, image):
    call = lambda mask, **op: client.post("/api/select", json={
        "image": image, "settings": SMALL, "mask": mask, "op": op}).json
    box = call("", tool="box", points=[[10, 10], [29, 39]])
    assert box["count"] == 20 * 30
    assert call(box["mask"], tool="box", points=[[10, 10], [29, 19]], erase=True)["count"] == 20 * 20
    assert call(box["mask"], tool="invert")["count"] == 80 * 60 - 600
    assert call("", tool="wand", points=[[1, 1]], tolerance=0)["count"] > 0
    assert call("", tool="brush", points=[[5, 5], [9, 5]], radius=0)["count"] == 5

    body = {"image": image, "settings": SMALL, "motion": MOTION, "scale": 2, "tab": "t", "mask": box["mask"]}
    loop = client.post("/api/loop", json=body).json
    assert loop["frames"] == loop["length"] == 10 and loop["has_character"]
    frames = [client.get(f"/api/loop/{loop['id']}/frame/{i}").data for i in range(10)]
    assert opened(client.get(f"/api/loop/{loop['id']}/frame/0")).size == (160, 120)
    assert len(set(frames)) == 3        # up by 0, 1 and 2 blocks


def test_typed_dialog_travels_separately(client, image):
    vn = {"text": "Halo dunia", "typewriter": True, "arrow": True}
    body = {"image": image, "settings": {**SMALL, "vn_enabled": True, "vn": vn}, "motion": MOTION, "scale": 1}
    loop = client.post("/api/loop", json=body).json
    assert loop["length"] > loop["frames"] and len(loop["shown"]) == loop["length"]
    assert opened(client.get(f"/api/loop/{loop['id']}/dialog/0")).mode == "RGBA"
    assert client.get(f"/api/loop/{loop['id']}/dialog/{loop['dialog']}").status_code == 404


@pytest.mark.parametrize("kind, start", [("gif", b"GIF89a"), ("mp4", b"ftyp")])
def test_export_loop(client, image, kind, start):
    body = {"image": image, "settings": SMALL, "motion": MOTION, "kind": kind, "canvas": "square"}
    response = client.post("/api/loop/export", json=body)
    assert response.status_code == 200 and start in response.data[:12]


def test_character_png(client, image):
    cut = Image.new("RGBA", (320, 240))
    cut.paste((250, 10, 10, 255), (100, 50, 200, 200))
    data = io.BytesIO()
    cut.save(data, "PNG")
    data.seek(0)
    character = client.post("/api/cutout", data={"image": (data, "c.png")}).json["id"]
    body = {"image": image, "settings": SMALL, "motion": MOTION, "scale": 1, "character": character}
    assert client.post("/api/loop", json=body).json["has_character"]
    wrong = client.post("/api/cutout", data={"image": (png(50, 200, "RGBA", (0, 0, 0, 0)), "c.png")}).json["id"]
    answer = client.post("/api/loop", json={**body, "character": wrong})
    assert answer.status_code == 400 and "proportions" in answer.json["error"]


def test_a_newer_request_stops_the_older_one():
    _, old = web._job({"tab": "a"}, "preview")
    _, other = web._job({"tab": "b"}, "preview")
    assert not old()
    web._job({"tab": "a"}, "preview")
    assert old() and not other()


# ─── Bad input ───────────────────────────────────────────────────────────────

@pytest.mark.parametrize("settings", [
    {"pixel_size": 0}, {"pixel_size": "5"}, {"pixel_size": True}, {"palette": "nope"}, {"palette": ["auto"]},
    {"strength": float("nan")}, {"clean": 1}, {"dither": None}, [], {"custom_palette": [[1, 2]]},
    {"custom_palette": [[0, 0, 300]]}, {"vn": {"font_size": 900}}, {"vn": []}, {"vn": {"text": "a" * 5000}},
    {"vn": {"text_color": [1, 2, "3"]}}, {"shader_params": 3}, {"bloom_radius": 10_000},
])
def test_bad_settings_are_refused(client, image, settings):
    response = client.post("/api/render", json={"image": image, "settings": settings})
    assert response.status_code == 400 and response.json["error"]


@pytest.mark.parametrize("extra", [
    {"mask": "%%%"}, {"mask": "AAAA"}, {"scale": 999}, {"scale": "2"}, {"motion": {"fps": 60}}, {"motion": {"frames": 9999}},
])
def test_bad_loops_are_refused(client, image, extra):
    body = {"image": image, "settings": SMALL, "motion": MOTION, "scale": 1, **extra}
    assert client.post("/api/loop", json=body).status_code == 400


@pytest.mark.parametrize("op", [
    None, {"tool": "x"}, {"tool": "wand"}, {"tool": "box", "points": [["a", 1]]}, {"tool": "brush", "points": [[1e9, 1]]},
])
def test_bad_tools_are_refused(client, image, op):
    body = {"image": image, "settings": SMALL, "op": op}
    assert client.post("/api/select", json=body).status_code == 400


def test_other_websites_are_refused(client, image):
    body = {"image": image, "settings": SMALL}
    assert client.post("/api/render", json=body, headers={"Host": "evil.example"}).status_code == 400
    assert client.post("/api/render", data="{}", content_type="text/plain").status_code == 415


def test_bad_requests_get_a_readable_answer(client):
    not_an_image = client.post("/api/image", data={"image": (io.BytesIO(b"hello"), "a.png")})
    assert not_an_image.status_code == 400 and not_an_image.json["error"]
    truncated = io.BytesIO(png(600, 600).getvalue()[:60])
    assert client.post("/api/image", data={"image": (truncated, "a.png")}).status_code == 400
    assert client.post("/api/render", json={"image": "gone"}).status_code == 404
    assert client.post("/api/render", json=[1]).status_code == 400
    assert client.get("/api/picture/gone").status_code == 404

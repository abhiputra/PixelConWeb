"""
The same number has to give the same picture as in the desktop app.
Every test compares this version with the untouched desktop engine in core/.
"""

import numpy as np
import pytest
from PIL import Image

from core.animation import animate, build_base
from core.pipeline import run_pipeline
from core.shader_engine import BUILTIN_SHADERS
from core.vn_dialog import animate_vn, render_vn_dialog
from engine import loop as loops
from engine.pipeline import STAGES, Cache, run
from engine.sample import draw_sample
from engine.settings import LIMITS, Motion, Settings, VN_DEFAULTS
from pixelmotion import Settings as LoopSettings

SMALL = {"pixel_size": 6, "sampling": "crisp"}
EFFECTS = [name for name in vars(Settings()) if name.endswith("_enabled") and name.split("_")[0] not in ("vn", "shader")]


@pytest.fixture(scope="module")
def picture():
    return draw_sample(482, 361)        # not a multiple of the block size


def same(picture, **settings):
    settings = Settings(**{**SMALL, **settings})
    desktop, palette = run_pipeline(picture, settings.config())
    if settings.vn_enabled:
        desktop = render_vn_dialog(desktop, settings.vn)
    work = run("x", np.asarray(picture), settings, Cache(200))[-1][1].work
    web = work.picture()
    if web.shape == work.pixels.shape:      # nothing needed large pixels, so it is still the grid
        web = web.repeat(settings.pixel_size, 0).repeat(settings.pixel_size, 1)
    assert list(palette) == list(work.palette)
    assert np.array_equal(web, np.asarray(desktop))


@pytest.mark.parametrize("sampling", ["edge", "crisp", "average"])
@pytest.mark.parametrize("line_weight", [0, 2])
def test_sampling(picture, sampling, line_weight):
    same(picture, sampling=sampling, line_weight=line_weight)


@pytest.mark.parametrize("dither", ["none", "floyd_steinberg", "bayer_2x2", "bayer_4x4", "bayer_8x8", "blue_noise"])
@pytest.mark.parametrize("strength", [0, 0.2, 1])
@pytest.mark.parametrize("palette", ["auto", "Gameboy", "PICO-8"])
def test_dither(picture, dither, strength, palette):
    same(picture, dither=dither, strength=strength, palette=palette)


@pytest.mark.parametrize("settings", [
    {"clean": False}, {"clean": False, "dither": "none"}, {"method": "octree"}, {"method": "median_cut", "colors": 40},
    {"palette": "custom", "custom_palette": [(0, 0, 0), (200, 40, 60), (250, 240, 220)]},
    {"brightness": 25, "contrast": 1.4, "saturation": 0.6}, {"pixel_size": 1}, {"pixel_size": 32},
])
def test_other_settings(settings):
    same(draw_sample(320, 240), **settings)


@pytest.mark.parametrize("effect", EFFECTS)
def test_each_effect(picture, effect):
    same(picture, **{effect: True, "grade_contrast": 1.3})


def test_all_effects_together(picture):
    same(picture, **dict.fromkeys(EFFECTS, True), grade_saturation=1.4, vn_enabled=True,
         vn={**VN_DEFAULTS, "name": "Misato", "text": "Boku wa koko ni iru"},
         shader_enabled=True, shader_source=BUILTIN_SHADERS["Warm Glow"], shader_params={"radius": 3.0})


@pytest.mark.parametrize("name", BUILTIN_SHADERS)
def test_shaders(picture, name):
    same(picture, shader_enabled=True, shader_source=BUILTIN_SHADERS[name])


@pytest.mark.parametrize("vn", [
    {}, {"border_style": "rounded", "font_style": "smooth", "opacity": 0.5}, {"position": "top", "arrow": True},
])
def test_dialog(picture, vn):
    same(picture, vn_enabled=True, vn={**VN_DEFAULTS, "name": "Ada", "text": "Halo dari web. " * 8, **vn})


@pytest.mark.parametrize("with_character", [False, True])
def test_animation(picture, with_character):
    settings = Settings(**SMALL, glitch_enabled=True, noise_enabled=True, palette_cycle_enabled=True,
                        vn_enabled=True, vn={**VN_DEFAULTS, "text": "Halo", "typewriter": True})
    motion = Motion(bob=3, ghosting=0.5, echo=0.4, frames=10)
    character, mask = None, None
    if with_character:
        pixels = np.dstack([np.asarray(picture), np.zeros((361, 482), np.uint8)])
        pixels[100:300, 150:330, 3] = 255
        character = Image.fromarray(pixels)
    else:
        mask = np.zeros((60, 80), bool)
        mask[15:50, 25:55] = True

    loop = LoopSettings(bob=3, ghosting=0.5, echo=0.4, frames=10)
    desktop = animate(build_base(picture, settings.config(), character), mask, loop, 1.0)
    done = run("x", np.asarray(picture), settings, Cache(200), until="clean")
    base = loops.make_base(np.asarray(picture), done[-1][1].work, settings, character, lambda: False)
    web = loops.make_animation(base, mask, motion, settings, lambda: False)

    repeats, _ = animate_vn(settings.vn, loop.fps, loop.frames)
    assert web.repeats == repeats
    plain = loops.render_loop(web, 2)
    import io
    for ours, theirs in zip(plain.frames, desktop.at_scale(2), strict=True):
        assert np.array_equal(np.asarray(Image.open(io.BytesIO(ours))), theirs)


def test_first_frame_is_the_still_picture(picture):
    settings = Settings(**SMALL, vhs_enabled=True, bloom_enabled=True)
    done = run("x", np.asarray(picture), settings, Cache(200))
    flat = next(r.work for stage, r, _ in done if stage.key == "clean")
    base = loops.make_base(None, flat, settings, None, lambda: False)
    anim = loops.make_animation(base, None, Motion(frames=10), settings, lambda: False)
    assert np.array_equal(next(iter(anim.at_scale(settings.pixel_size))), done[-1][1].work.picture())


def test_every_setting_belongs_to_exactly_one_stage():
    used = [name for stage in STAGES for name in stage.uses]
    assert sorted(used) == sorted(vars(Settings()))


def test_every_number_has_a_limit():
    numbers = {k for d in (vars(Settings()), VN_DEFAULTS, vars(Motion())) for k, v in d.items()
               if type(v) in (int, float) and k != "fps"}
    assert numbers <= set(LIMITS)
    for name, value in {**vars(Settings()), **VN_DEFAULTS, **vars(Motion())}.items():
        if name in LIMITS:
            assert LIMITS[name][0] <= value <= LIMITS[name][1], name

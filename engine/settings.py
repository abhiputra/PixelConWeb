"""
engine/settings.py
------------------
Everything the user can change, and which values are allowed.

The browser asks for the same limits (GET /api/about), so a slider can never
offer something the server refuses: there is only one list, this one.
"""

from __future__ import annotations

import math
from dataclasses import MISSING, dataclass, field, fields

from core.cells import SAMPLING_MODES
from core.dither import DITHER_MODES
from core.fx import FXConfig
from core.palette import PRESET_PALETTES
from core.pipeline import AdjustConfig, ColorGradeConfig, PipelineConfig
from core.vn_dialog import DEFAULT_VN_CONFIG
from pixelmotion import CANVAS_PRESETS, FPS_CHOICES

VN_DEFAULTS = {k: v for k, v in DEFAULT_VN_CONFIG.items() if k != "portrait_img"} | {"portrait": ""}


@dataclass
class Settings(FXConfig):
    """
    All settings of the still picture, flat. The FX fields (scanlines_enabled,
    bloom_radius ...) are inherited, so they are exactly those of core/fx.py.
    """
    pixel_size: int = 5
    line_weight: int = 0
    sampling: str = "edge"

    brightness: int = 0
    contrast: float = 1.0
    saturation: float = 1.0

    palette: str = "auto"           # "auto", "custom" or a preset name
    colors: int = 16                # for "auto"
    method: str = "kmeans"          # for "auto"
    custom_palette: list = field(default_factory=list)

    dither: str = "bayer_2x2"
    strength: float = 0.2
    clean: bool = True

    grade_enabled: bool = False
    grade_saturation: float = 1.0
    grade_contrast: float = 1.0

    shader_enabled: bool = False
    shader_source: str = ""
    shader_params: dict = field(default_factory=dict)

    vn_enabled: bool = False
    vn: dict = field(default_factory=lambda: dict(VN_DEFAULTS))

    def config(self) -> PipelineConfig:
        """The same settings in the form the desktop app uses."""
        generate = self.palette in ("auto", "custom")
        return PipelineConfig(
            pixel_size=self.pixel_size, sampling=self.sampling, line_weight=self.line_weight,
            adjust=AdjustConfig(self.brightness, self.contrast, self.saturation),
            palette_mode="generate" if generate else "preset",
            preset_palette_name="Anime Retro" if generate else self.palette,
            n_colors=self.colors, quantize_method=self.method,
            custom_palette=self.custom_palette if self.palette == "custom" else [],
            dither_mode=self.dither, dither_intensity=self.strength, clean_strays=self.clean,
            fx=FXConfig(**{f.name: getattr(self, f.name) for f in fields(FXConfig)}),
            color_grade=ColorGradeConfig(self.grade_enabled, self.grade_saturation, self.grade_contrast),
            shader_enabled=self.shader_enabled, shader_source=self.shader_source,
            shader_params=self.shader_params,
        )


@dataclass
class Motion:
    """The ANIMATE settings: pixelmotion.Settings plus how much the FX move."""
    bob: int = 2
    ghosting: float = 0.0
    echo: float = 0.0
    frames: int = 20
    seed: int = 0
    fx_motion: float = 1.0
    fps: float = 12.5


# Ranges of the sliders in PixelForge v1.5 (ui/panels/controls_panel.py).
LIMITS = {
    "pixel_size": (1, 32), "line_weight": (0, 3),
    "brightness": (-60, 60), "contrast": (0.5, 1.8), "saturation": (0, 2),
    "colors": (2, 64), "strength": (0, 1),
    "scanlines_intensity": (0.1, 1), "scanlines_spacing": (2, 12),
    "bloom_radius": (1, 40), "bloom_intensity": (0.1, 1.5),
    "glitch_h_offset": (1, 12), "glitch_intensity": (0, 1),
    "chroma_ab_offset": (1, 12),
    "ghost_offset_x": (1, 40), "ghost_offset_y": (0, 40), "ghost_alpha": (0.05, 0.6),
    "vignette_intensity": (0.1, 1), "noise_intensity": (0.01, 0.3), "vhs_intensity": (0.1, 1),
    "palette_cycle_shift": (1, 8), "dither_fade_amount": (0.1, 0.9),
    "grade_saturation": (0, 2), "grade_contrast": (0.5, 2),
    # VN dialog
    "opacity": (0, 1), "font_size": (8, 28), "margin": (0, 60), "padding": (0, 40), "typing_speed": (5, 60),
    # motion
    "bob": (0, 8), "ghosting": (0, 1), "echo": (0, 1), "frames": (10, 60), "seed": (0, 50), "fx_motion": (0, 1),
}
CHOICES = {
    "sampling": tuple(SAMPLING_MODES.values()), "dither": tuple(DITHER_MODES.values()),
    "palette": ("auto", "custom", *PRESET_PALETTES), "method": ("kmeans", "median_cut", "octree"),
    "position": ("bottom", "middle", "top"), "border_style": ("double", "pixel", "rounded", "none"),
    "font_style": ("pixel", "smooth"), "fps": FPS_CHOICES,
}
CANVASES = {**CANVAS_PRESETS, "none": None}
MAX_TEXT = {"shader_source": 20_000, "text": 1_000, "name": 60, "portrait": 40}


# ─── Reading what the browser sent ───────────────────────────────────────────

def read_settings(raw) -> Settings:
    settings = Settings(**_checked(raw, defaults(Settings)))
    settings.vn = {**VN_DEFAULTS, **_checked(settings.vn, VN_DEFAULTS)}
    if settings.palette == "custom" and not settings.custom_palette:
        settings.palette = "auto"
    return settings


def read_motion(raw) -> Motion:
    return Motion(**_checked(raw, defaults(Motion)))


def defaults(cls) -> dict:
    return {f.name: f.default if f.default is not MISSING else f.default_factory() for f in fields(cls)}


def _checked(raw, allowed: dict) -> dict:
    """
    Never trust the browser: anyone can send anything to this address.
    Raises ValueError with a message for the user.
    """
    if not isinstance(raw, dict):
        raise ValueError("Settings harus berupa objek JSON.")
    clean = {}
    for name, default in allowed.items():
        if name in raw:
            try:
                clean[name] = _check(name, raw[name], default)
            except (TypeError, ValueError):
                raise ValueError(f"Nilai {name} tidak valid.") from None
    return clean


def _check(name: str, value, default):
    if name in CHOICES:
        return CHOICES[name][CHOICES[name].index(value)]    # ValueError if it isn't there
    if name == "custom_palette":
        return read_palette(value)
    if isinstance(default, bool):
        ok = isinstance(value, bool)
    elif isinstance(default, (int, float)):
        low, high = LIMITS[name]
        ok = not isinstance(value, bool) and math.isfinite(value) and low <= value <= high
        value = type(default)(value) if ok else None
    elif isinstance(default, str):
        ok = isinstance(value, str) and len(value) <= MAX_TEXT[name]
    elif isinstance(default, tuple):
        ok, value = True, read_color(value)
    else:
        ok = isinstance(value, type(default))
    if not ok:
        raise ValueError
    return value


def read_palette(value) -> list:
    if not isinstance(value, list) or len(value) > 256:
        raise ValueError("Palet harus berupa daftar, maksimal 256 warna.")
    return [read_color(color) for color in value]


def read_color(value) -> tuple:
    if not (isinstance(value, (list, tuple)) and len(value) == 3
            and all(type(v) is int and 0 <= v <= 255 for v in value)):
        raise ValueError("Warna harus tiga angka 0-255.")
    return tuple(value)

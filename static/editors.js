/*
editors.js
----------
The three editors behind the buttons at the bottom: VN dialog, palette, shader.

They only edit settings. The dialog, the palette and the shader are ordinary
stages of the pipeline, so the normal preview is their live preview.
*/

import {
  $, about, ask, change, changeDialog, download, element, hex, listen, pickFile, rgb, say, send, state, upload, whenQuiet,
} from "./store.js";
import { buildControls } from "./controls.js";

const same = (names) => Object.fromEntries(names.map((name) => [name, name]));
const buttons = (...list) => element("div", { className: "buttons" }, ...list.map(([textContent, onclick]) =>
  element("button", { type: "button", textContent, onclick })));

/* Errors belong in the status line, not in the console. */
const safely = (work) => async (...args) => {
  try { await work(...args); } catch (error) { say(error.message, true); }
};


// ─── VN dialog ───────────────────────────────────────────────────────────────

export function buildDialogEditor() {
  const page = $("#page-vn");
  const refreshSwitch = buildControls(page, [["vn_enabled", "Tampilkan VN Dialog", { check: true }]],
    () => state.settings, (key, value) => change({ [key]: value }));

  const refresh = buildControls(page, [
    ["TEXT CONTENT"],
    ["name", "Char. Name", { text: true, max: 60, placeholder: "mis. Misato" }],
    ["text", "Dialog Text", { textarea: true, max: 1000, placeholder: "「Boku wa koko ni iru」" }],
    ["LAYOUT & STYLE"],
    ["position", "Position", { choices: { bottom: "Bottom", middle: "Middle", top: "Top" } }],
    ["border_style", "Border", { choices: same(about.choices.border_style) }],
    ["font_style", "Font", { choices: { pixel: "Pixel", smooth: "Smooth" } }],
    ["font_size", "Font Size", { step: 1 }],
    ["opacity", "Opacity", { step: 0.05 }],
    ["margin", "Margin", { step: 1 }],
    ["padding", "Padding", { step: 1 }],
    ["COLORS"],
    ["box_color", "Box Fill", { color: true }],
    ["border_color", "Border", { color: true }],
    ["text_color", "Text", { color: true }],
    ["name_color", "Name", { color: true }],
    ["ANIMATION"],
    ["arrow", "Tampilkan ▼ (berkedip di ANIMATE)", { check: true }],
    ["typewriter", "Teks diketik satu-satu (ANIMATE)", { check: true }],
    ["typing_speed", "Letters/sec", { step: 1, when: (vn) => vn.typewriter }],
  ], () => state.settings.vn, (key, value) => {
    // Whoever edits the dialog wants to see it.
    change({ vn_enabled: true, vn: { ...state.settings.vn, [key]: value } });
  });

  const portrait = buttons(["", safely(async () => {
    if (state.settings.vn.portrait) return changeDialog({ portrait: "" });
    pickFile("image/*", safely(async (file) => {
      const { id } = await upload("/api/cutout", "image", file);
      change({ vn_enabled: true, vn: { ...state.settings.vn, portrait: id } });
    }));
  })], ["Reset dialog", () => change({ vn: { ...about.defaults.vn } })]);
  page.append(element("h2", { textContent: "PORTRAIT" }), portrait);

  listen(() => {
    refreshSwitch();
    refresh();
    portrait.firstChild.textContent = state.settings.vn.portrait ? "Hapus portrait" : "Pilih gambar portrait";
  });
}


// ─── Palette ─────────────────────────────────────────────────────────────────

let chosen = 0;         // number of the selected swatch

/* `current()` gives the colors of the picture on screen. */
export function buildPaletteEditor(current) {
  const page = $("#page-palette");
  const colors = () => (state.settings.palette === "custom" ? state.settings.custom_palette : current());
  const edit = (list) => {
    if (!list.length) return say("Palet butuh minimal satu warna.", true);
    chosen = Math.min(chosen, list.length - 1);
    change({ palette: "custom", custom_palette: list });
  };
  const without = (list, at) => list.filter((_, i) => i !== at);
  const move = (step) => {
    const list = colors(), to = chosen + step;
    if (to < 0 || to >= list.length) return;
    const moved = without(list, chosen).toSpliced(to, 0, list[chosen]);
    chosen = to;
    edit(moved);
  };
  const tidy = (how) => safely(async () => edit((await ask("/api/palette/tidy", { colors: colors(), how })).colors));
  const saveAs = (kind) => safely(async () => {
    const response = await send("/api/palette/save", { colors: colors(), kind });
    download(await response.blob(), `pixelforge.${kind}`);
  });

  const grid = element("div", { id: "swatch-grid" });
  const picker = element("input", { type: "color", ariaLabel: "Warna" });
  const code = element("input", { type: "text", maxLength: 7, ariaLabel: "Kode hex" });
  const replace = (color) => edit(colors().toSpliced(chosen, 1, color));
  picker.oninput = () => replace(rgb(picker.value));
  code.onchange = () => {
    const match = code.value.trim().match(/^#?([0-9a-f]{6})$/i);
    if (match) replace(rgb(`#${match[1]}`));
    else say("Kode warna harus seperti #ff8800.", true);
  };

  const note = element("p", { className: "note" });
  page.append(
    note, grid,
    element("h2", { textContent: "WARNA TERPILIH" }),
    element("div", { className: "row wide" }, picker, code),
    buttons(["◀", () => move(-1)], ["▶", () => move(1)],
      ["+ Tambah", () => { const list = colors(); chosen = list.length; edit([...list, list.at(-1) ?? [128, 128, 128]]); }],
      ["Hapus", () => edit(without(colors(), chosen))]),
    element("h2", { textContent: "RAPIKAN" }),
    buttons(["Hue", tidy("hue")], ["Brightness", tidy("brightness")], ["Saturation", tidy("saturation")],
      ["Buang yang mirip", tidy("dedupe")]),
    element("h2", { textContent: "FILE" }),
    buttons(["Import", () => pickFile(".gpl,.hex,.txt,.ase", safely(async (file) =>
      edit((await upload("/api/palette/open", "file", file)).colors)))],
    ["GPL", saveAs("gpl")], ["HEX", saveAs("hex")], ["ASE", saveAs("ase")]),
    buttons(["Kembali ke Auto", () => change({ palette: "auto" })]),
  );

  function show() {
    const list = colors();
    chosen = Math.max(0, Math.min(chosen, list.length - 1));
    note.textContent = state.settings.palette === "custom"
      ? `Palet custom, ${list.length} warna.`
      : list.length ? `${list.length} warna dari gambar ini. Ubah satu, dan palet ini jadi milikmu.`
        : "Import gambar dulu, atau import file palet.";
    grid.replaceChildren(...list.map((color, i) => {
      const swatch = element("button", { type: "button", title: hex([...color]) });
      swatch.style.background = hex([...color]);
      swatch.setAttribute("aria-label", hex([...color]));
      swatch.setAttribute("aria-pressed", i === chosen);
      swatch.onclick = () => { chosen = i; show(); };
      return swatch;
    }));
    if (list[chosen]) picker.value = code.value = hex([...list[chosen]]);
    picker.disabled = code.disabled = !list.length;
  }
  listen(show);
  return show;
}


// ─── Shader ──────────────────────────────────────────────────────────────────

export function buildShaderEditor() {
  const page = $("#page-shader");
  const refreshSwitch = buildControls(page, [["shader_enabled", "Jalankan shader", { check: true }]],
    () => state.settings, (key, value) => change({ [key]: value }));
  const menu = element("select", { ariaLabel: "Shader bawaan" },
    element("option", { value: "", textContent: "Pilih shader bawaan..." }),
    ...Object.keys(about.shaders).map((name) => element("option", { value: name, textContent: name })));
  const code = element("textarea", { id: "shader-code", spellcheck: false, ariaLabel: "Kode shader", maxLength: 20_000 });
  code.placeholder = "def process(arr, p, h):\n    return h.clamp(arr * 1.1)";
  const note = element("p", { className: "note" });
  const sliders = element("div");
  page.append(menu, note, sliders, code, buttons(
    ["Buka .py", () => pickFile(".py,.txt", async (file) => { code.value = await file.text(); menu.value = ""; compile(true); })],
    ["Simpan .py", () => download(new Blob([code.value]), "shader.py")],
    ["Kosongkan", () => { code.value = menu.value = ""; compile(false); }],
  ));

  let refreshSliders = () => {};
  let ticket = 0;

  /* The code only becomes a setting once the server could read it, so a half
     typed line never breaks the picture. */
  async function compile(turnOn, params = {}) {
    const mine = ++ticket, source = code.value;
    sliders.replaceChildren();
    refreshSliders = () => {};
    note.className = "note";
    note.textContent = "";
    if (!source.trim()) return change({ shader_enabled: false, shader_source: "", shader_params: {} });
    try {
      const shader = await ask("/api/shader", { source });
      if (mine !== ticket) return;
      note.textContent = shader.description.split("\n\n")[0];
      const values = Object.fromEntries(shader.params.map((p) => [p.name, params[p.name] ?? p.default]));
      refreshSliders = buildControls(sliders, shader.params.map(control),
        () => ({ ...values, ...state.settings.shader_params }),
        (key, value) => change({ shader_params: { ...values, ...state.settings.shader_params, [key]: value } }));
      change({ shader_source: source, shader_params: values, ...(turnOn ? { shader_enabled: true } : {}) });
    } catch (error) {
      if (mine !== ticket) return;
      note.className = "note error";
      note.textContent = error.message;
    }
  }

  const control = (p) => [p.name, p.label, {
    float: { min: p.min, max: p.max, step: (p.max - p.min) / 100 },
    int: { min: p.min, max: p.max, step: 1 },
    bool: { check: true }, color: { color: true }, select: { choices: same(p.options) },
  }[p.type]];

  menu.onchange = () => { if (menu.value) { code.value = about.shaders[menu.value]; compile(true); } };
  code.oninput = whenQuiet(() => compile(true), 600);
  listen(() => { refreshSwitch(); refreshSliders(); });

  code.value = state.settings.shader_source;
  if (code.value) compile(false, state.settings.shader_params);
}

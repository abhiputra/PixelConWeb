/*
app.js
------
The main window: shows what the server calculated.

Data flows one way only:

    you change something → settings → render() → server → show()

store.js     settings, and talking to the server
controls.js  turns lists into sliders
editors.js   VN dialog, palette, shader
animate.js   the ANIMATE view
*/

import { $, about, ask, change, download, element, fileName, listen, remember, remembered, say, send, state, upload, whenQuiet } from "./store.js";
import { buildControls } from "./controls.js";
import { buildDialogEditor, buildPaletteEditor, buildShaderEditor } from "./editors.js";
import * as animate from "./animate.js";

const AUTO_BLOCKS = 200;            // enough to recognize a face, few enough to see the blocks

const PIXEL_CONTROLS = [
  ["PIXELATION"],
  ["pixel_size", "Block Size", { step: 1 }],
  ["sampling", "Sampling", { choices: { edge: "Edge-Aware", crisp: "Crisp", average: "Average" } }],
  ["line_weight", "Line Weight", { step: 1 }],
  ["ADJUST"],
  ["brightness", "Brightness", { step: 5 }],
  ["contrast", "Contrast", { step: 0.05 }],
  ["saturation", "Saturation", { step: 0.05 }],
  ["AUTO PALETTE", null, { when: (s) => s.palette === "auto" }],
  ["colors", "Colors", { step: 1, when: (s) => s.palette === "auto" }],
  ["method", "Algorithm", {
    choices: { kmeans: "K-Means", median_cut: "Median", octree: "Octree" }, when: (s) => s.palette === "auto",
  }],
  ["DITHERING"],
  ["dither", "Mode", {
    choices: {
      none: "None (Crisp)", floyd_steinberg: "Floyd–Steinberg", bayer_2x2: "Bayer 2×2",
      bayer_4x4: "Bayer 4×4", bayer_8x8: "Bayer 8×8", blue_noise: "Blue Noise",
    },
  }],
  ["strength", "Intensity", { step: 0.05, when: (s) => s.dither !== "none" }],
  ["clean", "Clean Stray Blocks", { check: true, when: (s) => s.dither !== "floyd_steinberg" }],
];

/* [switch, name, sliders]; a slider is only there while its effect is on. */
const FX_CONTROLS = [
  ["FX ENGINE"],
  ...[
    ["scanlines", "CRT Scanlines", [["scanlines_intensity", "Intensity", 0.1], ["scanlines_spacing", "Spacing", 1]]],
    ["bloom", "Bloom / Glow", [["bloom_intensity", "Intensity", 0.1], ["bloom_radius", "Radius", 1]]],
    ["glitch", "RGB Glitch", [["glitch_h_offset", "Offset", 1], ["glitch_intensity", "Rows", 0.05]]],
    ["chroma_ab", "Chromatic Aberration", [["chroma_ab_offset", "Offset", 1]]],
    ["ghost", "Ghost Trail", [["ghost_alpha", "Opacity", 0.05], ["ghost_offset_x", "Offset X", 1], ["ghost_offset_y", "Offset Y", 1]]],
    ["vignette", "Vignette", [["vignette_intensity", "Intensity", 0.1]]],
    ["noise", "Film Grain", [["noise_intensity", "Intensity", 0.01]]],
    ["vhs", "VHS Tape", [["vhs_intensity", "Intensity", 0.1]]],
    ["palette_cycle", "Palette Cycle", [["palette_cycle_shift", "Steps", 1]]],
    ["dither_fade", "Dither Fade", [["dither_fade_amount", "Amount", 0.1]]],
    ["grade", "Color Grade", [["grade_saturation", "Saturation", 0.05], ["grade_contrast", "Contrast", 0.05]]],
  ].flatMap(([name, label, sliders]) => [
    [`${name}_enabled`, label, { check: true }],
    ...sliders.map(([key, text, step]) => [key, `└ ${text}`, { step, when: (s) => s[`${name}_enabled`] }]),
  ]),
];

const PAGE_TITLES = { vn: "VN DIALOG EDITOR", palette: "PALETTE EDITOR", shader: "SHADER EDITOR" };

let answer = null;          // the last answer of /api/render
let result = null;          // its pictures, as canvases: the finished one ...
let flat = null;            // ... and the grid without FX, one pixel per block
let view = "one";           // "one" | "split" | "animate"
let exportScale = 1;


// ─── Rendering ───────────────────────────────────────────────────────────────

async function load(file) {
  const ticket = ++latest;      // answers for the old picture are worthless now
  say("Membaca gambar...");
  try {
    const loaded = await upload("/api/image", "image", file);
    if (ticket !== latest) return;
    state.image = { ...loaded, file, name: file?.name ?? "contoh" };
    sampledWith = null;
    change({ pixel_size: autoBlockSize() });
  } catch (error) {
    if (ticket === latest) say(error.message, true);
  }
}

function autoBlockSize() {
  const side = Math.min(2048, Math.max(state.image.width, state.image.height));
  return Math.max(1, Math.min(32, Math.round(side / AUTO_BLOCKS)));
}

let latest = 0;             // number of the newest request
let sampledWith = null;     // settings the slow stage last ran with

/*
Two tricks against waiting:

  Ticket       Every call takes a number. When an answer arrives and a newer
               number is out, it is dropped. Without this a slow old answer
               could overwrite a fast new one.
  Quick first  Edge-Aware takes a moment. So if it has to run again, ask for
               Crisp first, show that, and swap in the real one when ready.
*/
async function render() {
  if (!state.image) return;
  const ticket = ++latest;
  const { settings, image } = state;
  const slowPart = JSON.stringify([image.id, settings.pixel_size, settings.line_weight, settings.sampling]);
  const passes = settings.sampling === "edge" && slowPart !== sampledWith
    ? [{ ...settings, sampling: "crisp" }, settings]
    : [settings];
  try {
    for (const pass of passes) {
      const isLast = pass === passes.at(-1);
      say(isLast ? "Processing..." : "Preview cepat (Crisp)...");
      const fresh = await ask("/api/render", { image: image.id, settings: pass });
      const pictures = await Promise.all([picture(fresh.result), picture(fresh.flat)]);
      if (ticket !== latest) return;
      answer = fresh;
      [result, flat] = pictures;
      if (isLast) sampledWith = slowPart;
      show();
      for (const button of [$("#save-grid"), $("#save-big"), $("#view-animate")]) button.disabled = !isLast;
      if (isLast) animate.setGrid(flat);
    }
    say(answer.note || `Siap — ${answer.grid.join("×")} blok, ${answer.colors} warna`, Boolean(answer.note));
  } catch (error) {
    if (ticket === latest) say(error.message, true);
  }
}

const recent = new Map();   // picture id -> canvas, so a slider can go back and forth for free

async function picture(id) {
  if (recent.has(id)) return recent.get(id);
  const img = new Image();
  img.src = `/api/picture/${id}`;
  try {
    await img.decode();
  } catch {
    throw new Error("Gambar gagal dimuat. Coba geser slider sekali lagi.");
  }
  const canvas = element("canvas", { width: img.width, height: img.height });
  canvas.getContext("2d").drawImage(img, 0, 0);
  recent.set(id, canvas);
  if (recent.size > 20) recent.delete(recent.keys().next().value);
  return canvas;
}


// ─── Showing the result ──────────────────────────────────────────────────────

function show() {
  $("#empty").hidden = true;
  $("#info-source").textContent = `${state.image.width}×${state.image.height}`;
  $("#info-blocks").textContent = answer.grid.join("×");
  $("#info-colors").textContent = answer.colors;
  paintSwatches($("#palettes [data-name=auto] .swatches"), state.settings.palette === "auto" ? answer.palette : []);
  showPalette();
  showPicture();
}

async function showPicture() {
  if (view === "animate" || !answer) return;
  const split = view === "split";
  $("#before").hidden = $("#after figcaption").hidden = !split;
  // Wide pictures above each other, tall ones side by side: whatever leaves more room.
  const { clientWidth, clientHeight } = $("#preview"), [width, height] = answer.grid;
  $("#preview").classList.toggle("stacked", split && width / height > clientWidth / clientHeight);
  draw($("#after"), result);
  if (!split) return;
  try {
    // Can be 2048 pixels wide, so it is only loaded when someone wants to see it.
    const id = answer.original, original = await picture(id);
    if (view === "split" && id === answer.original) draw($("#before"), original);
  } catch (error) {
    say(error.message, true);
  }
}

/* Blocks get a whole number of screen pixels, or some would look wider than others. */
function fitCanvas(figure, width, height) {
  const ratio = window.devicePixelRatio || 1;
  const room = Math.min(figure.clientWidth * ratio / width, figure.clientHeight * ratio / height);
  const scale = room >= 1 ? Math.floor(room) : room;
  const canvas = figure.querySelector("canvas");
  const w = Math.max(1, Math.round(width * scale)), h = Math.max(1, Math.round(height * scale));
  if (canvas.width !== w || canvas.height !== h) {
    Object.assign(canvas, { width: w, height: h });
    Object.assign(canvas.style, { width: `${w / ratio}px`, height: `${h / ratio}px` });
  }
  return { canvas, scale };
}

function draw(figure, source) {
  const { canvas } = fitCanvas(figure, ...answer.grid);
  const context = canvas.getContext("2d");
  context.imageSmoothingEnabled = source.width > canvas.width;    // only when shrinking
  context.imageSmoothingQuality = "high";
  context.drawImage(source, 0, 0, canvas.width, canvas.height);
}


// ─── Palette tiles ───────────────────────────────────────────────────────────

function buildTiles() {
  for (const [name, colors] of [["auto", []], ["custom", []], ...Object.entries(about.palettes)]) {
    const swatches = element("span", { className: "swatches" });
    paintSwatches(swatches, colors);
    const title = { auto: "Auto (dari gambar)", custom: "Custom" }[name] ?? name;
    const tile = element("button", { type: "button" }, element("span", { textContent: title }), swatches);
    tile.dataset.name = name;
    tile.setAttribute("role", "radio");
    tile.onclick = () => change({ palette: name });
    $("#palettes").append(tile);
  }
}

function showTiles() {
  for (const tile of $("#palettes").children) {
    tile.setAttribute("aria-checked", tile.dataset.name === state.settings.palette);
  }
  const custom = $("#palettes [data-name=custom]");
  custom.hidden = !state.settings.custom_palette.length;
  paintSwatches(custom.querySelector(".swatches"), state.settings.custom_palette);
}

function paintSwatches(target, colors) {
  target.replaceChildren(...colors.map((c) => {
    const swatch = element("i");
    swatch.style.background = `rgb(${c})`;
    return swatch;
  }));
}


// ─── Saving ──────────────────────────────────────────────────────────────────

/* One pixel per block and no FX, for Aseprite or a game engine. */
function saveGrid() {
  const { width, height } = flat;
  flat.toBlob((blob) => {
    download(blob, fileName(`_${width}x${height}.png`));
    say(`Tersimpan — ${width}×${height} px, satu pixel per blok`);
  }, "image/png");
}

async function saveBig() {
  say("Menyimpan PNG...");
  try {
    const response = await send("/api/export", { image: state.image.id, settings: state.settings, scale: exportScale });
    const blob = await response.blob();
    download(blob, fileName(".png"));
    say(`Tersimpan — PNG ${exportScale}×, ${Math.round(blob.size / 1024)} KB`);
  } catch (error) {
    say(error.message, true);
  }
}


// ─── Views, pages, theme ─────────────────────────────────────────────────────

function setView(name) {
  view = name;
  const animating = name === "animate";
  for (const id of ["one", "split", "animate"]) $(`#view-${id}`).setAttribute("aria-pressed", id === name);
  $("#timeline").hidden = !animating;
  if (animating) {
    $("#before").hidden = $("#after figcaption").hidden = true;
    animate.open();
    setPage("motion");
  } else {
    animate.close();
    if (!$("#page-motion").hidden) setPage("settings");
    showPicture();
  }
}

function setPage(name) {
  for (const page of document.querySelectorAll(".page")) page.hidden = page.id !== `page-${name}`;
  for (const button of document.querySelectorAll("button[data-page]")) {
    button.setAttribute("aria-pressed", button.dataset.page === name);
  }
  $("#right-title").textContent = PAGE_TITLES[name] ?? "PROCESSING ENGINE";
}

function setTheme(name) {
  document.documentElement.dataset.theme = name;
  remember("theme", name);
}


// ─── Wiring ──────────────────────────────────────────────────────────────────

const setting = (key, value) => change({ [key]: value });
const refreshPixel = buildControls($("#page-settings"), PIXEL_CONTROLS, () => state.settings, setting);
const refreshFx = buildControls($("#page-fx"), FX_CONTROLS, () => state.settings, setting);
const refreshOutput = buildControls($("#page-settings"), [
  ["OUTPUT"], ["scale", "Export Scale", { choices: { 1: "1×", 2: "2×", 4: "4×" } }],
], () => ({ scale: exportScale }), (_, value) => { exportScale = Number(value); refreshOutput(); });

$("#page-settings").append(element("div", { className: "buttons" },
  element("button", { type: "button", textContent: "Auto Block Size", onclick: () => state.image && change({ pixel_size: autoBlockSize() }) }),
  element("button", {
    type: "button", textContent: "Reset semua",
    onclick: () => change({ ...about.defaults, ...(state.image ? { pixel_size: autoBlockSize() } : {}) }),
  })));

buildTiles();
buildDialogEditor();
const showPalette = buildPaletteEditor(() => answer?.palette ?? []);
animate.connect((width, height) => fitCanvas($("#after"), width, height));
animate.build();
listen(refreshPixel);
listen(refreshFx);
listen(showTiles);
listen(whenQuiet(render));
buildShaderEditor();

$("#import").onclick = () => $("#file").click();
$("#file").onchange = (event) => {
  if (event.target.files[0]) load(event.target.files[0]);
  event.target.value = "";      // so the same file can be picked again
};
$("#sample").onclick = () => load(null);
for (const name of ["one", "split", "animate"]) $(`#view-${name}`).onclick = () => setView(name);
for (const button of document.querySelectorAll("button[data-page]")) {
  const name = button.dataset.page;
  button.onclick = () => {
    // MOTION is useless without the ANIMATE view, so it brings that along.
    if (name === "motion" && view !== "animate" && !$("#view-animate").disabled) return setView("animate");
    // The buttons at the bottom switch their editor on and off again.
    setPage(button.closest("footer") && !$(`#page-${name}`).hidden ? "settings" : name);
  };
}
$("#theme").onclick = () => setTheme(document.documentElement.dataset.theme === "mac" ? "arcade" : "mac");
$("#save-grid").onclick = saveGrid;
$("#save-big").onclick = saveBig;

for (const type of ["pointerdown", "pointermove", "pointerup", "pointercancel"]) {
  $("#after canvas").addEventListener(type, animate.pointer);
}
new ResizeObserver(() => {
  if (!answer) return;
  if (view === "animate") animate.redraw(); else showPicture();
}).observe($("#preview"));
addEventListener("paste", (event) => {
  const file = [...event.clipboardData.files].find((f) => f.type.startsWith("image/"));
  if (file) load(file);
});
addEventListener("dragover", (event) => { event.preventDefault(); document.body.classList.add("dropping"); });
addEventListener("dragleave", (event) => { if (!event.relatedTarget) document.body.classList.remove("dropping"); });
addEventListener("drop", (event) => {
  event.preventDefault();
  document.body.classList.remove("dropping");
  if (event.dataTransfer.files[0]) load(event.dataTransfer.files[0]);
});

setTheme(remembered("theme", "mac"));
setPage("settings");
change({});                         // fills every control once
refreshOutput();

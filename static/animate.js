/*
animate.js
----------
The ANIMATE view: choose the character, play the loop, save it.

The server renders every frame once and the browser plays them. Playing is
only "which picture belongs to this moment", so pausing and stepping are free.
*/

import {
  $, about, ask, download, element, fileName, pickFile, remember, remembered, say, send, state, tab, upload, whenQuiet,
} from "./store.js";
import { buildControls } from "./controls.js";

const HIGHLIGHT = [255, 0, 160];

let motion = { ...about.motion, ...remembered("motion", {}) };
let tool = { tool: "wand", tolerance: 24, radius: 2, erase: false };
let mask = "", undo = [];           // the selection, as the server packs it
let gridKey = "";                   // a selection only fits the grid it was made on
let character = null;               // {id, name} of a loaded PNG

let active = false;                 // is the ANIMATE view open
let grid = null;                    // canvas with one pixel per block
let loop = null;                    // the answer of /api/loop, with decoded pictures
let playing = false, frame = 0, started = 0;
let latest = 0;
let refreshMotion = () => {}, refreshTool = () => {};
let place = () => null;             // see connect()


// ─── From app.js ─────────────────────────────────────────────────────────────

/* fitCanvas(w, h) sizes the preview canvas and returns it with its block size. */
export function connect(fitCanvas) { place = fitCanvas; }

export function open() {
  active = true;
  draw();
}

export function close() {
  active = false;
  $("#after canvas").classList.remove("selecting");
  stop();
}

/* A new still picture arrived. */
export function setGrid(canvas) {
  grid = canvas;
  const key = `${state.image.id} ${canvas.width}x${canvas.height}`;
  if (key !== gridKey) {
    if (gridKey.split(" ")[0] !== state.image.id) character = null;
    gridKey = key;
    mask = "";
    undo = [];
    stop();
  }
  showCharacter();
  if (!active) return;
  if (loop) renderSoon();
  else draw();
}

/* The window changed size. The frames only have to be rendered again if their
   blocks now cover a different number of screen pixels. */
export function redraw() {
  if (!active || !grid) return;
  draw();
  if (loop && frameScale() !== loop.scale) renderSoon();
}

function frameScale() {
  const { scale } = place(grid.width, grid.height);
  return Math.max(1, Math.min(16, Math.floor(scale), Math.floor(2048 / Math.max(grid.width, grid.height))));
}


// ─── Loop ────────────────────────────────────────────────────────────────────

const request = () => ({ image: state.image.id, settings: state.settings, motion, mask, character: character?.id, tab });

async function render() {
  if (!active || !grid) return;
  const mine = ++latest;
  say("Merender loop...");
  try {
    const scale = frameScale();
    const answer = await ask("/api/loop", { ...request(), scale });
    const load = (part, count) => Promise.all(Array.from({ length: count }, async (_, i) =>
      createImageBitmap(await (await send(`/api/loop/${answer.id}/${part}/${i}`)).blob())));
    const [frames, dialog] = await Promise.all([load("frame", answer.frames), load("dialog", answer.dialog)]);
    if (mine !== latest || !active) return;
    const first = !loop;
    loop = { ...answer, scale, pictures: frames, boxes: dialog };
    frame %= loop.length;
    setPlayer(true);
    if (first) play(true); else draw();
    say(`Loop ${loop.length} frame, ${(loop.length / loop.fps).toFixed(2)} detik.`
      + (loop.has_character ? "" : " Belum ada karakter, jadi Bob dan Ghosting tidak menggerakkan apa-apa."));
  } catch (error) {
    if (mine === latest && error.code !== 409) say(error.message, true);
  }
}
const renderSoon = whenQuiet(render, 200);

function stop() {
  latest++;
  playing = false;
  loop = null;
  frame = 0;
  setPlayer(false);
}

function play(on) {
  playing = on;
  $("#play").textContent = on ? "❚❚ PAUSE" : "▶ PLAY";
  if (on) {
    started = performance.now() - frame * 1000 / loop.fps;
    requestAnimationFrame(tick);
  }
}

/* The frame follows from the clock. If the browser is late it skips a frame,
   and the speed stays right. */
function tick(now) {
  if (!playing || !loop) return;
  const next = Math.max(0, Math.floor((now - started) * loop.fps / 1000)) % loop.length;
  if (next !== frame) { frame = next; draw(); }
  requestAnimationFrame(tick);
}

function setPlayer(on) {
  for (const id of ["#step-back", "#step-on", "#frame"]) $(id).disabled = !on;
  $("#play").disabled = !grid;
  $("#frame").max = on ? loop.length - 1 : 0;
  if (!on) $("#play").textContent = "▶ PLAY";
  $("#select-again").hidden = !on;
  $("#tools").hidden = on || Boolean(character);
  $("#motion-hint").textContent = on ? ""
    : character ? `Karakter dari ${character.name}. Tekan PLAY.`
      : "Klik atau gambar di preview untuk memilih karakter. Cara cepat: klik background dengan Wand, lalu Invert.";
}


// ─── Drawing ─────────────────────────────────────────────────────────────────

function draw() {
  if (!grid) return;
  const { canvas } = place(grid.width, grid.height);
  const context = canvas.getContext("2d");
  context.imageSmoothingEnabled = false;
  canvas.classList.toggle("selecting", !loop && !character);
  if (loop) {
    context.drawImage(loop.pictures[frame % loop.frames], 0, 0, canvas.width, canvas.height);
    if (loop.shown.length) context.drawImage(loop.boxes[loop.shown[frame]], 0, 0, canvas.width, canvas.height);
  } else {
    context.drawImage(tinted(), 0, 0, canvas.width, canvas.height);
    drawDrag(context, canvas.width / grid.width);
  }
  showFrame();
}

/* The grid, with the selected blocks half pink. */
function tinted() {
  if (!mask) return grid;
  const canvas = element("canvas", { width: grid.width, height: grid.height });
  const context = canvas.getContext("2d");
  context.drawImage(grid, 0, 0);
  const picture = context.getImageData(0, 0, grid.width, grid.height);
  const bytes = atob(mask);
  for (let i = 0; i < grid.width * grid.height; i++) {
    if (!(bytes.charCodeAt(i >> 3) & (128 >> (i & 7)))) continue;      // 8 blocks per byte
    for (let c = 0; c < 3; c++) picture.data[i * 4 + c] = (picture.data[i * 4 + c] + HIGHLIGHT[c]) / 2;
  }
  context.putImageData(picture, 0, 0);
  return canvas;
}

function showFrame() {
  $("#frame").value = frame;
  $("#frame").style.setProperty("--at", loop ? `${frame / Math.max(1, loop.length - 1) * 100}%` : "0%");
  $("#frame-number").textContent = loop ? `${frame + 1}/${loop.length}` : "—";
}


// ─── Selecting ───────────────────────────────────────────────────────────────

let drag = null;                    // blocks the mouse went over since it went down

/* Every tool sends the current selection and gets the new one back. Undo is
   only going back to an older text. */
let queue = Promise.resolve();
function apply(op) {
  queue = queue.then(async () => {
    try {
      const answer = await ask("/api/select", { image: state.image.id, settings: state.settings, mask, op });
      undo = [...undo.slice(-49), mask];
      mask = answer.mask;
      say(answer.count ? `${answer.count} blok terpilih.` : "Tidak ada yang terpilih.");
    } catch (error) {
      say(error.message, true);
    }
    draw();
  });
}

function blockAt(event) {
  const box = event.currentTarget.getBoundingClientRect();
  const at = (v, size, count) => Math.max(0, Math.min(count - 1, Math.floor(v / size * count)));
  return [at(event.clientX - box.left, box.width, grid.width), at(event.clientY - box.top, box.height, grid.height)];
}

export function pointer(event) {
  if (!active || !grid || loop || character) return;
  if (event.type === "pointerdown" && event.button === 0) {
    event.currentTarget.setPointerCapture(event.pointerId);
    if (tool.tool === "wand") apply({ ...tool, points: [blockAt(event)] });
    else drag = [blockAt(event)];
  } else if (event.type === "pointermove" && drag) {
    const block = blockAt(event), last = drag.at(-1);
    if (block[0] !== last[0] || block[1] !== last[1]) drag.push(block);
  } else if (event.type === "pointerup" && drag) {
    apply({ ...tool, points: drag });
    drag = null;
  } else if (event.type === "pointercancel") drag = null;
  else return;
  draw();
}

/* What the tool is about to do, before the server has answered. */
function drawDrag(context, size) {
  if (!drag) return;
  const [[x0, y0]] = drag, [x1, y1] = drag.at(-1);
  if (tool.tool === "box") {
    context.lineWidth = 2;
    context.strokeStyle = `rgb(${HIGHLIGHT})`;
    context.strokeRect(Math.min(x0, x1) * size, Math.min(y0, y1) * size,
      (Math.abs(x1 - x0) + 1) * size, (Math.abs(y1 - y0) + 1) * size);
    return;
  }
  context.fillStyle = `rgb(${HIGHLIGHT} / .5)`;
  context.beginPath();
  for (const [x, y] of drag) {
    context.moveTo((x + .5) * size, (y + .5) * size);
    context.arc((x + .5) * size, (y + .5) * size, (tool.radius + .5) * size, 0, 7);
  }
  context.fill();
}


// ─── Saving ──────────────────────────────────────────────────────────────────

let canvasChoice = "story";
let exporting = false;

async function save(kind) {
  if (!grid || exporting) return;
  exporting = true;
  showCharacter();
  say(`Menyimpan ${kind.toUpperCase()}...`);
  const watch = setInterval(async () => {
    const step = await ask(`/api/progress/${tab}`).catch(() => null);
    if (step && exporting) say(`Menyimpan ${kind.toUpperCase()}: ${Math.round(step[0] / step[1] * 100)}%`);
  }, 500);
  try {
    const response = await send("/api/loop/export", { ...request(), kind, canvas: canvasChoice });
    const blob = await response.blob();
    exporting = false;
    download(blob, fileName(`.${kind}`));
    say(`Tersimpan — ${kind.toUpperCase()}, ${Math.round(blob.size / 1024)} KB. ${response.headers.get("X-Note") ?? ""}`);
  } catch (error) {
    say(error.message, true);
  } finally {
    exporting = false;
    clearInterval(watch);
    showCharacter();
  }
}


// ─── Building the MOTION tab ─────────────────────────────────────────────────

const characterButton = element("button", { type: "button" });
const saveButtons = ["gif", "mp4"].map((kind) => element("button", {
  type: "button", className: "primary", textContent: `SAVE ${kind.toUpperCase()}`, onclick: () => save(kind),
}));

function showCharacter() {
  characterButton.textContent = character ? "Lepas PNG karakter" : "Pakai PNG karakter...";
  for (const button of [characterButton, ...saveButtons]) button.disabled = !grid || exporting;
  setPlayer(Boolean(loop));
}

export function build() {
  const page = $("#page-motion");
  const tools = element("div", { id: "tools" });
  refreshTool = buildControls(tools, [
    ["tool", "Tool", { choices: { wand: "Wand", brush: "Brush", box: "Box" } }],
    ["tolerance", "Tolerance", { min: 0, max: 128, step: 1, when: (t) => t.tool === "wand" }],
    ["radius", "Brush Size", { min: 0, max: 20, step: 1, when: (t) => t.tool === "brush" }],
    ["erase", "Kurangi dari pilihan", { check: true }],
  ], () => tool, (key, value) => { tool = { ...tool, [key]: value }; refreshTool(); });
  const button = (textContent, onclick) => element("button", { type: "button", textContent, onclick });
  tools.append(element("div", { className: "buttons" },
    button("Invert", () => grid && apply({ tool: "invert" })),
    button("Clear", () => { if (mask) { undo.push(mask); mask = ""; draw(); } }),
    button("Undo", () => { if (undo.length) { mask = undo.pop(); draw(); } })));

  const again = button("■ Pilih karakter lagi", () => { stop(); draw(); });
  again.id = "select-again";
  characterButton.onclick = () => {
    if (character) { character = null; stop(); showCharacter(); draw(); return; }
    pickFile("image/png,image/webp", async (file) => {
      try {
        const { id } = await upload("/api/cutout", "image", file);
        character = { id, name: file.name };
        stop();
        showCharacter();
        draw();
      } catch (error) { say(error.message, true); }
    });
  };
  page.append(element("h2", { textContent: "CHARACTER LAYER" }), element("p", { id: "motion-hint", className: "note" }), tools,
    element("div", { className: "buttons" }, again, characterButton));

  refreshMotion = buildControls(page, [
    ["MOTION"],
    ["bob", "Bob (blok)", { step: 1 }],
    ["ghosting", "Ghosting", { step: 0.05 }],
    ["echo", "TV Echo", { step: 0.05 }],
    ["frames", "Loop (frame)", { step: 1 }],
    ["fps", "FPS", { choices: Object.fromEntries(about.choices.fps.map((v) => [v, `${v}`])) }],
    ["fx_motion", "FX Motion", { step: 0.05 }],
    ["seed", "FX Variation", { step: 1 }],
  ], () => motion, (key, value) => {
    motion = { ...motion, [key]: key === "fps" ? Number(value) : value };
    remember("motion", motion);
    refreshMotion();
    if (loop) renderSoon();
  });

  const refreshFrame = buildControls(page, [
    ["EXPORT LOOP"],
    ["canvas", "MP4 Frame", { choices: { story: "Story 1080×1920", portrait: "Portrait 1080×1350", square: "Square 1080×1080", none: "Tanpa bingkai" } }],
  ], () => ({ canvas: canvasChoice }), (_, value) => { canvasChoice = value; });
  page.append(element("div", { className: "buttons" }, ...saveButtons));

  $("#play").onclick = () => (loop ? play(!playing) : render());
  const step = (by) => { play(false); frame = (frame + by + loop.length) % loop.length; draw(); };
  $("#step-back").onclick = () => step(-1);
  $("#step-on").onclick = () => step(1);
  $("#frame").oninput = (event) => { play(false); frame = event.target.valueAsNumber; draw(); };

  refreshMotion();
  refreshTool();
  refreshFrame();
  showCharacter();
}

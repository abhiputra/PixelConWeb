/*
store.js
--------
Small tools every file needs, and the one place where the settings live.

Nobody changes `state.settings` directly. change() replaces it and tells everyone
who listens. So the sliders, the preview and the VN editor can never disagree.
*/

export const $ = (selector) => document.querySelector(selector);

export function element(tag, properties = {}, ...children) {
  const made = Object.assign(document.createElement(tag), properties);
  made.append(...children);
  return made;
}

export function say(text, isError = false) {
  $("#status").textContent = `◈ ${text}`;
  $("#status").classList.toggle("error", isError);
}

export const hex = (rgb) => "#" + rgb.map((v) => v.toString(16).padStart(2, "0")).join("");
export const rgb = (text) => [1, 3, 5].map((i) => parseInt(text.slice(i, i + 2), 16));


// ─── Talking to the server ───────────────────────────────────────────────────

/* Two tabs may both render a loop. This tells the server which is which. */
export const tab = Math.random().toString(36).slice(2);

/* Sends JSON, or a file as FormData. Gives back the raw answer.

   Pictures only live in the server's memory. If it restarted, the picture is sent
   again and the request repeated, so nobody notices. */
export async function send(url, body, isRepeat = false) {
  const isForm = body instanceof FormData;
  let response;
  try {
    response = await fetch(url, body && {
      method: "POST",
      headers: isForm ? {} : { "Content-Type": "application/json" },
      body: isForm ? body : JSON.stringify(body),
    });
  } catch {
    throw new Error("PixelForge tidak menjawab. Buka lagi PixelForge Studio.bat, lalu ulangi.");
  }
  if (response.ok) return response;
  if (response.status === 404 && body?.image && !isRepeat) {
    await upload("/api/image", "image", state.image.file);
    return send(url, body, true);
  }
  const { error } = await response.json().catch(() => ({}));
  throw Object.assign(new Error(error ?? "Ada error di server. Pesannya ada di jendela hitam PixelForge."), { code: response.status });
}

export const ask = async (url, body) => (await send(url, body)).json();

export function upload(url, field, file) {
  const form = new FormData();
  if (file) form.append(field, file);
  return ask(url, form);
}

export function download(blob, name) {
  const url = URL.createObjectURL(blob);
  element("a", { href: url, download: name }).click();
  setTimeout(() => URL.revokeObjectURL(url), 10_000);
}

/* photo.jpg -> photo_pixelforge.png */
export const fileName = (ending) => `${state.image.name.replace(/\.[^.]+$/, "")}_pixelforge${ending}`;

export function pickFile(accept, use) {
  const input = element("input", { type: "file", accept });
  input.onchange = () => input.files[0] && use(input.files[0]);
  input.click();
}


// ─── State ───────────────────────────────────────────────────────────────────

/* Private windows can refuse localStorage; the app works without it. */
export function remember(key, value) {
  try { localStorage.setItem(`pixelforge2-${key}`, JSON.stringify(value)); } catch {}
}
export function remembered(key, fallback) {
  try { return JSON.parse(localStorage.getItem(`pixelforge2-${key}`)) ?? fallback; } catch { return fallback; }
}

export const about = await ask("/api/about");

export const state = {
  settings: known(about.defaults, remembered("settings", {})),
  image: null,                      // {id, width, height} from the server, and {name, file}
};
// Pictures only live in the server's memory, so an old portrait is gone by now.
state.settings.vn = { ...known(about.defaults.vn, state.settings.vn), portrait: "" };

/* Only settings that still exist: saved ones may come from an older version. */
function known(defaults, saved) {
  return Object.fromEntries(Object.entries(defaults).map(([key, value]) => [key, saved?.[key] ?? value]));
}

const listeners = [];
export const listen = (run) => listeners.push(run);

export function change(patch) {
  state.settings = { ...state.settings, ...patch };
  remember("settings", state.settings);
  for (const run of listeners) run();
}

export const changeDialog = (patch) => change({ vn: { ...state.settings.vn, ...patch } });

/* Runs `work` once things have been quiet for a moment. A dragged slider fires
   dozens of times; only the last position matters. */
export function whenQuiet(work, ms = 120) {
  let timer = 0;
  return () => {
    clearTimeout(timer);
    timer = setTimeout(work, ms);
  };
}

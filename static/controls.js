/*
controls.js
-----------
Turns a list like CONTROLS into sliders, buttons and color fields.

The controls keep no values of their own. refresh() copies the current values
in, and every change goes out through write(). The same builder makes the
settings, the VN dialog editor, the MOTION tab and the sliders of a shader.

One line is [key, label, options]:
  { step }                slider, range from the server's limits (or min/max)
  { choices: {a: "A"} }   buttons, or a menu when there are more than three
  { check: true }  { color: true }  { text: true }  { textarea: true }
  when: (values) => bool  the row is only there while this is true
*/

import { about, element, hex, rgb } from "./store.js";

export function buildControls(target, specs, read, write) {
  const rows = specs.map(([key, label, options]) => {
    if (!label) return { row: element("h2", { textContent: key }), set() {}, when: options?.when };
    const made = makeRow(key, label, options, (value) => write(key, value));
    return { key, when: options.when, ...made };
  });
  target.append(...rows.map((r) => r.row));

  return function refresh() {
    const values = read();
    for (const { key, row, set, when } of rows) {
      row.hidden = Boolean(when) && !when(values);
      if (key) set(values[key]);
    }
  };
}

let count = 0;

function makeRow(key, label, options, write) {
  const id = `c${++count}-${key}`;
  const row = (kind, ...children) => element("div", { className: `row ${kind}` }, ...children);
  const name = element("label", { textContent: label, htmlFor: id });

  if (options.check) {
    const input = element("input", { type: "checkbox", id });
    input.onchange = () => write(input.checked);
    return { row: row("check", element("label", {}, input, label)), set: (v) => { input.checked = v; } };
  }
  if (options.color) {
    const input = element("input", { type: "color", id });
    input.oninput = () => write(rgb(input.value));
    return { row: row("wide", name, input), set: (v) => { input.value = hex([...v]); } };
  }
  if (options.text || options.textarea) {
    const input = element(options.text ? "input" : "textarea", { id, placeholder: options.placeholder ?? "" });
    if (options.text) input.type = "text";
    input.maxLength = options.max;
    input.oninput = () => write(input.value);
    // Writing the same text back would move the cursor to the end.
    return {
      row: row(options.text ? "wide" : "stack", name, input),
      set: (v) => { if (input.value !== v) input.value = v; },
    };
  }
  if (options.choices) return makeChoice(row, name, id, label, Object.entries(options.choices), write);

  const [min, max] = options.min === undefined ? about.limits[key] : [options.min, options.max];
  const input = element("input", { type: "range", id, min, max, step: options.step });
  const output = element("output");
  input.oninput = () => write(input.valueAsNumber);
  return {
    row: row("", name, input, output),
    set(value) {
      input.value = value;
      input.style.setProperty("--at", `${(value - min) / (max - min) * 100}%`);
      output.textContent = options.step < 1 ? value.toFixed(2) : value;
    },
  };
}

function makeChoice(row, name, id, label, choices, write) {
  if (choices.length > 3) {
    const menu = element("select", { id }, ...choices.map(([value, text]) => element("option", { value, textContent: text })));
    menu.onchange = () => write(menu.value);
    return { row: row("wide", name, menu), set: (v) => { menu.value = v; } };
  }
  const group = element("div", { className: "choices" });
  group.setAttribute("role", "group");
  group.setAttribute("aria-label", label);
  for (const [value, text] of choices) {
    const button = element("button", { type: "button", textContent: text });
    button.dataset.value = value;
    button.onclick = () => write(value);
    group.append(button);
  }
  return {
    row: row("", element("span", { textContent: label }), group),
    set(v) {
      for (const button of group.children) button.setAttribute("aria-pressed", button.dataset.value === String(v));
    },
  };
}

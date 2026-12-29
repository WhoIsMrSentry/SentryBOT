/* The robot's small screens as pictures: the eyes (128x64 dots), the text display (20x4) and the front plate. */

const EYE = [56, 200, 255];
const [WIDE, HIGH] = [128, 64]; // dots of the eye display
const DARK = "#1a2232";
export const LEDS = 23;
const range = (from, to) => Array.from({ length: to - from }, (_, i) => from + i);
export const GROUPS = { ring: range(0, 7), right: range(7, 15), left: range(15, 23) }; // left and right as seen from the front
export const ALL = range(0, LEDS);

/** Where a light of the round one sits, seen from its middle; the robot tells which light is in the middle. */
export function jewelSpot(i, centre) {
  if (i === centre) return [0, 0];
  const angle = ((-90 + (i < centre ? i : i - 1) * 60) * Math.PI) / 180;
  return [Math.cos(angle), Math.sin(angle)];
}

const dots = document.createElement("canvas");
dots.width = WIDE;
dots.height = HIGH;

/** The dots of a packed picture, 1 where it is lit. The display takes eight rows of dots in one byte. */
export function unpackDots(packed) {
  const bytes = packed ? atob(packed) : "";
  const lit = new Uint8Array(WIDE * HIGH);
  if (bytes.length < lit.length / 8) return lit;
  return lit.map((_, i) => (bytes.charCodeAt((i % WIDE) + (Math.floor(i / WIDE) >> 3) * WIDE) >> (Math.floor(i / WIDE) & 7)) & 1);
}

export function packDots(lit) {
  const bytes = new Uint8Array(lit.length / 8);
  lit.forEach((on, i) => {
    const y = Math.floor(i / WIDE);
    if (on) bytes[(i % WIDE) + (y >> 3) * WIDE] |= 1 << (y & 7);
  });
  return btoa(String.fromCharCode(...bytes));
}

/** Paints the dots on a canvas of 128x64. */
export function showDots(canvas, lit) {
  const ink = canvas.getContext("2d");
  const image = ink.createImageData(WIDE, HIGH);
  lit.forEach((on, i) => on && image.data.set([...EYE, 255], i * 4));
  ink.putImageData(image, 0, 0);
}

export const readEyes = (packed) => showDots(dots, unpackDots(packed));

export function drawEyes(ink, width, height) {
  ink.fillStyle = "#020712";
  ink.fillRect(0, 0, width, height);
  ink.imageSmoothingEnabled = true;
  ink.drawImage(dots, 0, 0, width, height);
}

/** The text sits on the display as it was sent; the board itself centres its own menu. */
export function drawLcd(ink, width, height, rows) {
  const cw = width / 21;
  const ch = height / 4.4;
  ink.fillStyle = "#0b2f8f";
  ink.fillRect(0, 0, width, height);
  ink.font = `600 ${ch * 0.74}px "Cascadia Mono",Consolas,"DejaVu Sans Mono",monospace`;
  ink.textAlign = "center";
  ink.textBaseline = "middle";
  for (let row = 0; row < 4; row++) {
    const text = (rows?.[row] || "").slice(0, 20);
    for (let i = 0; i < 20; i++) {
      const x = cw * (i + 1);
      const y = ch * (row + 0.7);
      ink.fillStyle = "rgba(255,255,255,.055)";
      ink.fillRect(x - cw * 0.42, y - ch * 0.42, cw * 0.84, ch * 0.84);
      if (text[i] && text[i] !== " ") {
        ink.fillStyle = "#eaf3ff";
        ink.fillText(text[i], x, y + 2);
      }
    }
  }
}

function circle(parent, values) {
  const node = document.createElementNS("http://www.w3.org/2000/svg", "circle");
  for (const [name, value] of Object.entries(values)) node.setAttribute(name, value);
  parent.append(node);
  return node;
}

export function buildPlate(svg) {
  const lights = [];
  const add = (index, cx, cy, r) => {
    const mark = circle(svg, { cx, cy, r: r + 3.4, class: "mark" }); // around a light that is taken in hand
    const glow = circle(svg, { cx, cy, r: r + 5, opacity: 0 });
    const dot = circle(svg, { cx, cy, r, fill: DARK, stroke: "#334155" });
    const gleam = circle(svg, { cx: cx - r * 0.28, cy: cy - r * 0.28, r: Math.max(1.1, r * 0.24), fill: "#fff", opacity: 0.24 });
    lights[index] = { mark, glow, dot, gleam, hit: circle(svg, { cx, cy, r: Math.max(10.5, r + 3.6), class: "hit" }) };
    lights[index].hit.dataset.light = index;
  };
  for (let i = 0; i < 7; i++) add(i, 427, 170, 8);
  for (let i = 0; i < 8; i++) {
    add(7 + i, 353 + i * 21.1, 43, 5.2);
    add(15 + i, 39 + i * 21.1, 43, 5.2);
  }
  return lights;
}

export function layJewel(lights, centre) {
  GROUPS.ring.forEach((i) => {
    const [x, y] = jewelSpot(i, centre).map((way) => way * 24);
    for (const node of Object.values(lights[i])) node.setAttribute("transform", `translate(${x} ${y})`);
  });
}

export function paintPlate(lights, leds) {
  lights.forEach(({ glow, dot }, i) => {
    const [r, g, b] = leds[i];
    const sum = r + g + b;
    const color = `rgb(${r | 0},${g | 0},${b | 0})`;
    dot.setAttribute("fill", sum < 14 ? DARK : color);
    glow.setAttribute("fill", color);
    glow.setAttribute("opacity", sum < 14 ? 0 : Math.min(0.7, 0.2 + (sum / 765) * 0.5).toFixed(2));
  });
}

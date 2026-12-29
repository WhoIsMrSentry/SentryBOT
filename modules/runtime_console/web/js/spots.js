/* Frosted dots on the robot: every place that can be taken in hand has one, and shows its name when the pointer is near. */
import { GROUPS } from "./face.js";
import { placeOf } from "./parts.js";
import { esc } from "./text.js";

const [FRONT, BACK, LEFT, RIGHT] = [[1, 0, 0], [-1, 0, 0], [0, 1, 0], [0, -1, 0]];
const { brows, ears, lasers } = Object.fromEntries(["brows", "ears", "lasers"].map((key) => [key, placeOf(key)]));

// take: the panel it opens (hands.js), paint: the tools for the face (paint.js); key: the part whose value stands beside the
// name; way: where it faces, so that it goes out of sight behind the robot. Without a way it is in sight from everywhere.
const SPOTS = [
  { take: "bas", name: "Baş", at: [440, 104, 60], way: LEFT, on: "head" },
  { take: "bas", name: "Baş", at: [440, -55, 60], way: RIGHT, on: "head" },
  { paint: "lights", lights: GROUPS.left, name: "Soldaki kaş", key: "brows", way: FRONT },
  { paint: "lights", lights: GROUPS.right, name: "Sağdaki kaş", key: "brows", at: brows.pair, way: FRONT },
  { paint: "lights", lights: GROUPS.ring, name: "Halka ışıkları", key: "brows", at: [531.4, 74, 47.5], way: FRONT },
  { paint: "eyes", name: "Göz ekranı", key: "eyes", way: FRONT },
  { take: "kamera", name: "Kamera", key: "camera", way: FRONT },
  { take: "kulak", name: "Kulaklar", key: "ears", way: LEFT },
  { take: "kulak", name: "Kulaklar", key: "ears", at: ears.pair, way: RIGHT },
  { take: "pan", name: "Pan servosu", key: "pan" },
  { take: "tilt", name: "Tilt servosu", key: "tilt" },
  { take: "kumanda", name: "Kumanda alıcısı", key: "ir", way: [0.6, 0, 0.8] },
  { take: "rfid", name: "Kart okuyucu", key: "rfid", way: FRONT },
  { take: "mesafe", name: "Mesafe sensörü", key: "sonar", way: FRONT },
  { take: "lazer", name: "Lazerler", key: "lasers", way: FRONT },
  { take: "lazer", name: "Lazerler", key: "lasers", at: lasers.pair, way: FRONT },
  { take: "fan", name: "Fan", key: "fan", way: BACK },
  { take: "ekran", name: "Karın ekranı", key: "lcd", way: FRONT },
  { take: "palet", name: "Paletler", key: "tracks", at: [430, 224, -415], way: LEFT },
  { take: "palet", name: "Paletler", key: "tracks", at: [430, -174, -415], way: RIGHT },
].map((spot) => ({ at: placeOf(spot.key)?.at, on: placeOf(spot.key)?.on, ...spot }));

const SIZE_MM = 23; // as large as this on the robot, but never too small to hit or in the way
const [SMALLEST, LARGEST] = [14, 30];
const REACH = { mouse: 7, touch: 20 }; // pixels around a dot that still belong to it

export class Spots {
  constructor(box, press) {
    this.box = box;
    this.tag = box.querySelector("p");
    this.dots = SPOTS.map((spot) => {
      const button = document.createElement("button");
      button.setAttribute("aria-label", spot.name);
      button.addEventListener("click", () => press(spot)); // the keyboard; the pointer goes through to the robot, see near()
      button.addEventListener("focus", () => this.point(dot));
      button.addEventListener("blur", () => this.point(null));
      const dot = { spot, button, x: 0, y: 0, seen: false };
      box.append(button);
      return dot;
    });
  }

  /** Puts every dot where its part is now. `inHand`: tells whether a dot's panel is open, `parts`: what the parts measure. */
  draw(podium, inHand, parts = {}) {
    const { clientWidth: wide, clientHeight: high } = this.box;
    this.size = Math.min(LARGEST, Math.max(SMALLEST, SIZE_MM * podium.pixelsPerMm()));
    this.box.style.setProperty("--d", `${this.size.toFixed(1)}px`);
    for (const dot of this.dots) {
      const { at, on, way, key } = dot.spot;
      const { x, y } = podium.anchor(at, on);
      const turned = way ? podium.facing(at, way, on) : 1;
      Object.assign(dot, { x, y, seen: turned > 0.12 && x > 0 && y > 0 && x < wide && y < high });
      const { button } = dot;
      button.hidden = !dot.seen;
      if (!dot.seen) continue;
      button.style.transform = `translate(${x.toFixed(1)}px,${y.toFixed(1)}px)`;
      button.style.opacity = Math.min(1, (turned - 0.12) * 5).toFixed(2);
      button.classList.toggle("on", inHand(dot.spot));
      button.classList.toggle("off", parts[key]?.ok === false);
    }
    this.#name(parts);
  }

  /** The dot under the pointer, or the nearest one within reach of a finger. */
  near(event) {
    const { left, top } = this.box.getBoundingClientRect();
    const reach = this.size / 2 + (event.pointerType === "touch" ? REACH.touch : REACH.mouse);
    const away = (dot) => Math.hypot(event.clientX - left - dot.x, event.clientY - top - dot.y);
    const [found] = this.dots.filter((dot) => dot.seen && away(dot) < reach).sort((a, b) => away(a) - away(b));
    return found || null;
  }

  point(dot) {
    if (this.pointed === dot) return;
    this.pointed?.button.classList.remove("near");
    this.pointed = dot;
    dot?.button.classList.add("near");
  }

  /** The name beside the dot that is pointed at, with what the part measures now. */
  #name(parts) {
    const dot = this.pointed;
    this.tag.hidden = !dot?.seen;
    if (this.tag.hidden) return;
    const now = parts[dot.spot.key]?.value;
    const text = `<b>${esc(dot.spot.name)}</b>${now ? ` · ${esc(now)}` : ""}`;
    if (this.tag.drawn !== text) this.tag.innerHTML = this.tag.drawn = text;
    this.tag.style.transform = `translate(${dot.x}px,${dot.y - this.size / 2 - 10}px) translate(-50%,-100%)`;
  }
}

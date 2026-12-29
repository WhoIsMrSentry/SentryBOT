/* The face in hand: a press on the plate opens it. Lights are chosen one by one or together and get a colour. */
import { call } from "./api.js";
import { ALL, GROUPS } from "./face.js";
import { Faces } from "./faces.js";

const CHOICES = [["all", "Tümü", ALL], ["left", "Soldaki kaş", GROUPS.left], ["right", "Sağdaki kaş", GROUPS.right], ["ring", "Halka", GROUPS.ring]];
const COLORS = [
  ["#ff2020", "Kırmızı"], ["#ff7010", "Turuncu"], ["#ffc010", "Sarı"], ["#80e000", "Fıstık yeşili"], ["#10d050", "Yeşil"],
  ["#10d8c0", "Turkuaz"], ["#20a0ff", "Gök mavisi"], ["#2040ff", "Mavi"], ["#8840ff", "Mor"], ["#ff30a8", "Pembe"],
  ["#ffa860", "Sıcak beyaz"], ["#ffffff", "Beyaz"],
];
const NAMES = { left: "Soldaki kaş", right: "Sağdaki kaş", ring: "Halka" };
const nameOf = (light) => {
  const group = Object.keys(GROUPS).find((name) => GROUPS[name].includes(light));
  return `${NAMES[group]}, ${GROUPS[group].indexOf(light) + 1}. ışık`;
};

const lightTools = `
  <p class="count" role="status"></p>
  <div class="row pick" role="group" aria-label="Işık seç">${CHOICES.map(([name, title]) => `<button data-choose="${name}" aria-pressed="false">${title}</button>`).join("")}</div>
  <div class="spots" role="group" aria-label="Tek tek seç"></div>
  <div class="colors" role="group" aria-label="Renk">
    ${COLORS.map(([hex, name]) => `<button data-color="${hex}" title="${name}" aria-label="${name}" style="--c:${hex}"></button>`).join("")}
    <label title="Başka bir renk"><input type="color" value="#38c8ff" aria-label="Başka bir renk"></label>
  </div>
  <div class="row pick"><button data-color="#000000">Söndür</button><button data-color="">Duruma göre</button></div>
  <p>Robot dinlerken ve konuşurken kendi ışığını gösterir, sonra sizinki geri gelir.</p>`;

export class Paint {
  /** `lights`: the drawn lights of the plate, `moved`: called when the plate has another size, `attempt`: tells what went wrong. */
  constructor({ panel, plate, lights, robot, attempt, moved }) {
    Object.assign(this, { panel, plate, lights, robot, attempt, moved });
    this.tab = null; // "lights", "eyes" or "drawing" while it is open
    this.chosen = new Set();
    this.done = false; // the chosen lights have got a colour: the next press begins a new choice
    this.group = "left"; // whose lights are the big buttons of a narrow page
    this.eyes = new Faces(panel.querySelector("[data-tools=eyes]"), robot, attempt);
    this.tools = panel.querySelector("[data-tools=lights]");
    this.tools.innerHTML = lightTools;
    this.#listen();
  }

  /** `lights`: those to begin with, else all of them. */
  open(tab, lights) {
    const opens = !this.tab;
    this.tab = tab;
    document.body.classList.toggle("painting", true);
    document.body.dataset.painting = tab;
    this.panel.hidden = false;
    for (const button of this.panel.querySelectorAll("[data-tab]")) button.setAttribute("aria-selected", button.dataset.tab === tab);
    for (const tools of this.panel.querySelectorAll("[data-tools]")) tools.hidden = (tools.dataset.tools === "lights") !== (tab === "lights");
    if (tab !== "lights") this.eyes.open(tab === "drawing");
    else if (lights) this.#choose(lights);
    else if (opens) this.#choose(ALL);
    this.#mark();
    if (!opens) return;
    this.moved();
    this.plate.scrollIntoView({ block: "nearest" });
  }

  close() {
    if (!this.tab) return;
    this.tab = null;
    document.body.classList.remove("painting");
    delete document.body.dataset.painting;
    this.panel.hidden = true;
    this.#mark();
    this.moved();
  }

  /** The robot has sent new lights, or what is chosen for its eyes. */
  follow() {
    if (this.tab === "lights") this.#spots();
    else if (this.tab) this.eyes.follow();
  }

  // --- choosing lights -----------------------------------------------------------------------------------------------

  #choose(lights) {
    this.chosen = new Set(lights);
    this.done = false;
    this.#mark();
  }

  /** One light more or less; `on` is given while the pointer is drawn over several. */
  #take(light, on) {
    if (this.done) this.#choose([]);
    const more = on ?? !this.chosen.has(light);
    if (more) this.chosen.add(light);
    else this.chosen.delete(light);
    this.#mark();
    return more;
  }

  #mark() {
    const editing = this.tab === "lights";
    this.lights.forEach(({ mark, hit }, i) => {
      const on = editing && this.chosen.has(i);
      mark.classList.toggle("on", on);
      for (const [name, value] of Object.entries({ role: "checkbox", tabindex: 0, "aria-label": nameOf(i), "aria-checked": on })) {
        if (editing) hit.setAttribute(name, value);
        else hit.removeAttribute(name);
      }
    });
    if (!editing) return;
    const count = this.chosen.size;
    this.tools.querySelector(".count").textContent = !count ? "Bir ışığa basın ya da sürükleyerek birkaçını seçin."
      : count === 1 ? `${nameOf([...this.chosen][0])} seçili. Rengini aşağıdan verin.` : `${count} ışık seçili. Rengini aşağıdan verin.`;
    for (const [name, , lights] of CHOICES) {
      const same = count === lights.length && lights.every((light) => this.chosen.has(light));
      this.tools.querySelector(`[data-choose=${name}]`).setAttribute("aria-pressed", same);
    }
    for (const tool of this.tools.querySelectorAll("[data-color], input")) tool.disabled = !count;
    this.#spots();
  }

  /** The lights of one group as big buttons, for fingers; a wide page has no need of them. */
  #spots() {
    const box = this.tools.querySelector(".spots");
    if (box.dataset.group !== this.group) {
      box.dataset.group = this.group;
      box.innerHTML = GROUPS[this.group].map((i) => `<button data-spot="${i}" aria-label="${nameOf(i)}"></button>`).join("");
    }
    for (const button of box.children) {
      const light = Number(button.dataset.spot);
      button.style.setProperty("--c", `rgb(${(this.robot.leds?.[light] || [26, 34, 50]).join()})`);
      button.setAttribute("aria-pressed", this.chosen.has(light));
    }
  }

  // --- giving a colour ----------------------------------------------------------------------------------------------

  /** `hex`: the colour, "" gives the lights back to the robot. */
  #color(hex) {
    this.done = true;
    const all = this.chosen.size === ALL.length;
    const pixels = Object.fromEntries([...this.chosen].map((light) => [light, hex || null]));
    const work = () => (all && !hex ? call("/neopixel/animate", { name: "BREATHE", order: true }) : call("/neopixel/paint", { pixels }));
    this.#send(work);
  }

  /** The colour field sends while it is moved: at most eight orders a second, and always the last one. */
  #send(work) {
    this.next = work;
    if (this.sending) return;
    this.sending = setTimeout(() => {
      this.sending = null;
      this.attempt(this.next());
    }, 120);
  }

  // --- the pointer --------------------------------------------------------------------------------------------------

  #listen() {
    const lightAt = (x, y) => document.elementFromPoint(x, y)?.dataset?.light;
    this.plate.addEventListener("pointerdown", (event) => {
      const [x, y] = [event.clientX, event.clientY];
      const light = lightAt(x, y);
      if (this.tab !== "lights" || light === undefined) return;
      this.drawn = { on: this.#take(Number(light)), last: light, x, y };
    });
    this.plate.addEventListener("pointermove", (event) => {
      if (!this.drawn) return;
      const { x, y } = this.drawn;
      const [far, down] = [event.clientX - x, event.clientY - y];
      const steps = Math.ceil(Math.hypot(far, down) / 6); // a quick hand jumps: look at the way between, too
      for (let step = 1; step <= steps; step++) {
        const light = lightAt(x + (far * step) / steps, y + (down * step) / steps);
        if (light === undefined || light === this.drawn.last) continue;
        this.drawn.last = light;
        this.#take(Number(light), this.drawn.on);
      }
      Object.assign(this.drawn, { x: event.clientX, y: event.clientY });
    });
    for (const over of ["pointerup", "pointercancel"]) addEventListener(over, () => setTimeout(() => (this.drawn = null)));
    this.plate.addEventListener("click", (event) => {
      if (this.drawn) return; // the press has chosen already
      if (event.target.id === "oled") this.open("eyes");
      else if (event.target.dataset.light !== undefined) this.open("lights", [Number(event.target.dataset.light)]);
      else if (!this.tab) this.open("lights");
    });
    this.plate.addEventListener("keydown", (event) => {
      if (![" ", "Enter"].includes(event.key) || event.target.dataset.light === undefined) return;
      event.preventDefault();
      this.#take(Number(event.target.dataset.light));
    });
    this.panel.addEventListener("click", (event) => {
      const { tab, choose, color, spot } = event.target.closest("button")?.dataset || {};
      if (tab) this.open(tab);
      if (event.target.closest("[data-shut]")) this.close();
      if (choose) {
        this.group = choose === "all" ? this.group : choose;
        this.#choose(CHOICES.find(([name]) => name === choose)[2]);
      }
      if (spot) this.#take(Number(spot));
      if (color !== undefined) this.#color(color);
    });
    this.tools.querySelector("input").addEventListener("input", (event) => this.#color(event.target.value));
    addEventListener("keydown", (event) => event.key === "Escape" && this.close());
  }
}

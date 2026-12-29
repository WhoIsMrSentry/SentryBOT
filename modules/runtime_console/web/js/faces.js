/* The eyes in hand: a face for both or for one of them, a move, or a drawing of one's own. */
import { NeedsKey, ask, call } from "./api.js";
import { packDots, showDots, unpackDots } from "./face.js";
import { capital, esc } from "./text.js";

const [WIDE, HIGH] = [128, 64];
const WHICH = [["both", "İki göz"], ["left", "Soldaki göz"], ["right", "Sağdaki göz"]];
const STEPS_BACK = 30;

const tools = `
  <div data-of="faces">
    <div class="row pick" role="group" aria-label="Hangi göz">${WHICH.map(([name, title]) => `<button data-which="${name}">${title}</button>`).join("")}<button data-usual>Duruma göre</button></div>
    <div class="tiles" role="group" aria-label="Yüz"></div>
    <h3>Bir kez yapsın</h3>
    <div class="row pick moves" role="group" aria-label="Hareket"></div>
    <p data-covered hidden>Çiziminiz ekrandayken bunlar görünmez; önce bir yüz seçin ya da duruma göreye dönün.</p>
  </div>
  <div data-of="drawing" hidden>
    <div class="row pick" role="group" aria-label="Kalem">
      <button data-pen="1">İnce kalem</button><button data-pen="3">Kalın kalem</button><button data-pen="0">Silgi</button>
      <button data-back>Geri al</button><button data-wipe>Temizle</button><button data-usual>Duruma göre</button>
    </div>
    <canvas class="sheet-of-dots" width="${WIDE}" height="${HIGH}" aria-label="Çizim alanı"></canvas>
    <p>Ekran tek renklidir. Hareketsiz bir resimde kendini korumak için bir süre sonra kararır.</p>
  </div>`;

export class Faces {
  constructor(box, robot, attempt) {
    Object.assign(this, { box, robot, attempt, which: "both", pen: 1, draws: false, known: null });
    this.lit = new Uint8Array(WIDE * HIGH);
    this.before = [];
    box.innerHTML = tools;
    this.sheet = box.querySelector("canvas");
    this.#listen();
  }

  /** `draws`: a drawing of one's own instead of the ready faces. */
  async open(draws) {
    if (draws && !this.draws && this.asked.eyes?.picture) this.lit = unpackDots(this.robot.eyes);
    this.draws = draws;
    showDots(this.sheet, this.lit);
    this.follow();
    if (this.known) return;
    try {
      this.known = await ask("/runtime_console/page/yuz");
    } catch (error) {
      this.attempt(Promise.reject(error)); // the key window, or what went wrong
      if (!(error instanceof NeedsKey)) this.box.querySelector(".tiles").textContent = "Yüzler alınamadı.";
      return;
    }
    this.known.faces.forEach((face) => (face.lit = unpackDots(face.picture)));
    this.box.querySelector(".moves").innerHTML = this.known.moves.map(({ name, title }) => `<button data-move="${esc(name)}">${esc(capital(title))}</button>`).join("");
    this.#tiles();
  }

  get asked() {
    return this.robot.slow?.asked || {};
  }

  follow() {
    const { eyes } = this.asked;
    for (const button of this.box.querySelectorAll("[data-face]")) {
      const { face } = button.dataset;
      const on = this.which === "both" ? eyes?.left === face && eyes?.right === face : eyes?.[this.which] === face;
      button.setAttribute("aria-pressed", on);
    }
    for (const button of this.box.querySelectorAll("[data-which]")) button.setAttribute("aria-pressed", button.dataset.which === this.which);
    for (const button of this.box.querySelectorAll("[data-pen]")) button.setAttribute("aria-pressed", Number(button.dataset.pen) === this.pen);
    for (const button of this.box.querySelectorAll("[data-move]")) button.disabled = Boolean(eyes?.picture);
    this.box.querySelector("[data-covered]").hidden = !eyes?.picture;
    for (const button of this.box.querySelectorAll("[data-usual]")) button.setAttribute("aria-pressed", !eyes);
    for (const part of this.box.querySelectorAll("[data-of]")) part.hidden = (part.dataset.of === "drawing") !== this.draws;
  }

  /** Small pictures of all faces; for one eye only those that one eye can wear, and only its half. */
  #tiles() {
    const one = this.which !== "both";
    const faces = this.known.faces.filter((face) => !one || face.single);
    const box = this.box.querySelector(".tiles");
    box.classList.toggle("one", one);
    box.innerHTML = faces.length
      ? faces.map(({ name, title }) => `<button data-face="${esc(name)}"><span class="${this.which}"><canvas width="${WIDE}" height="${HIGH}"></canvas></span>${esc(capital(title))}</button>`).join("")
      : "Göz ekranı bu robotta çalışmıyor.";
    faces.forEach((face, i) => showDots(box.children[i].querySelector("canvas"), face.lit));
    this.follow();
  }

  #order(body) {
    return this.attempt(call("/oled_faces/order", body).then(({ asked }) => {
      this.asked.eyes = asked;
      this.follow();
    }));
  }

  #wear(face) {
    const { eyes, mood } = this.asked;
    const now = eyes?.left ? eyes : { left: mood || face, right: mood || face };
    this.#order(this.which === "both" ? { left: face, right: face } : { ...now, [this.which]: face });
  }

  // --- drawing -----------------------------------------------------------------------------------------------------

  #change(work) {
    this.before.push(this.lit.slice());
    this.before.splice(0, this.before.length - STEPS_BACK);
    work();
    this.#show();
  }

  /** Draws on the page at once and on the robot at most six times a second; the last picture always arrives. */
  #show() {
    showDots(this.sheet, this.lit);
    this.sending ??= setTimeout(() => {
      this.sending = null;
      this.#order({ picture: packDots(this.lit) });
    }, 160);
  }

  #at(event) {
    const { left, top, width, height } = this.sheet.getBoundingClientRect();
    return [((event.clientX - left) / width) * WIDE, ((event.clientY - top) / height) * HIGH];
  }

  #line([x, y], [toX, toY]) {
    const wide = this.pen || 5;
    const steps = Math.max(1, Math.ceil(Math.hypot(toX - x, toY - y)));
    for (let step = 0; step <= steps; step++) {
      const left = Math.round(x + ((toX - x) * step) / steps - wide / 2);
      const top = Math.round(y + ((toY - y) * step) / steps - wide / 2);
      for (let row = Math.max(0, top); row < Math.min(HIGH, top + wide); row++) {
        for (let column = Math.max(0, left); column < Math.min(WIDE, left + wide); column++) this.lit[row * WIDE + column] = this.pen ? 1 : 0;
      }
    }
  }

  #listen() {
    this.box.addEventListener("click", (event) => {
      const button = event.target.closest("button");
      if (!button) return;
      const { which, face, move, pen } = button.dataset;
      if (which && this.known) {
        this.which = which;
        this.#tiles();
      }
      if (face) this.#wear(face);
      if (move) this.attempt(call("/oled_faces/manual", { mode: "gesture", name: move }));
      if (pen) this.pen = Number(pen);
      if ("usual" in button.dataset) this.#order({ as_usual: true });
      if ("wipe" in button.dataset) this.#change(() => this.lit.fill(0));
      if ("back" in button.dataset && this.before.length) {
        this.lit = this.before.pop();
        this.#show();
      }
      this.follow();
    });
    let last = null;
    this.sheet.addEventListener("pointerdown", (event) => {
      this.sheet.setPointerCapture(event.pointerId);
      last = this.#at(event);
      this.#change(() => this.#line(last, last));
    });
    this.sheet.addEventListener("pointermove", (event) => {
      if (!last) return;
      const at = this.#at(event);
      this.#line(last, at);
      last = at;
      this.#show();
    });
    for (const over of ["pointerup", "pointercancel"]) this.sheet.addEventListener(over, () => (last = null));
  }
}

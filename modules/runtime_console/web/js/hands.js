/* What a person can take in hand: every part of the robot that moves, shines, measures or listens. */
import { call, order, withKeys } from "./api.js";
import { placeOf } from "./parts.js";
import { ago, esc, put } from "./text.js";

const slider = (name, text, low, high) =>
  `<label>${text} <output data-of="${name}"></output><input type="range" min="${low}" max="${high}" data-turn="${name}"></label>`;

const LASERS = [["", "Kapalı"], ["1", "Lazer 1"], ["2", "Lazer 2"], ["both", "İkisi"]];
const FAN = [["auto", "Otomatik"], ["50", "Yarım"], ["100", "Tam"], ["0", "Kapalı"]];
const KEYS = [
  ["1"], ["2"], ["3"], ["4"], ["5"], ["6"], ["7"], ["8"], ["9"], ["*", "✱", "ana ekran"], ["0", "0", "durdur"], ["#", "#", "geri"],
];
const ARROWS = [["UP", "▲", "Yukarı", "u"], ["LEFT", "◀", "Sola", "l"], ["OK", "OK", "Tamam", "c"], ["RIGHT", "▶", "Sağa", "r"], ["DOWN", "▼", "Aşağı", "d"]];
const KEY_NAMES = { ...Object.fromEntries(ARROWS.map(([key, , name]) => [key, name.toLocaleLowerCase("tr")])), UNKNOWN: "tanımadığı bir tuş" };
const NEAR_CM = 60; // from here on the robot shows on its own that something stands before it
const FAR_CM = 200; // the end of the bar

const big = (text, more = "") => `<b>${esc(text)}</b>${more ? `<span>${esc(more)}</span>` : ""}`;
const choices = (what, label, list) =>
  `<div class="row pick" role="group" aria-label="${label}">${list.map(([value, name]) => `<button data-${what}="${value}">${name}</button>`).join("")}</div>`;
const front = `<button data-front>Öne bak</button><p>Elinizi çekince robot birkaç saniye sonra kendi bakışına döner.</p>`;

/** The card that was read last; `known`: whether it is one of the owner's. */
function cardText({ card }) {
  if (!card) return big("Kart bekliyor", "Kartı gövdenin önündeki okuyucuya yaklaştırın; numarası burada görünür.");
  const whose = { yes: "Sahibin kartı", no: "Tanımadığı bir kart", none: "Robota henüz bir kart tanıtılmamış" }[card.known];
  return big(card.uid, `${whose}, ${ago(card.at)}.`);
}

function distanceText(sonar) {
  if (sonar === null || sonar === undefined) return big("Ölçüm yok");
  const near = sonar < NEAR_CM;
  return `${big(`${Math.round(sonar)} cm`, near ? "Önünde bir şey var." : "Önü açık.")}<i class="${near ? "close" : ""}" style="--g:${Math.min(1, sonar / FAR_CM)}"></i>`;
}

function sightText({ slow, people, looks_for }) {
  if (slow?.camera !== true) return big("Görüntü yok", slow?.parts.camera.why || "");
  const names = people.map((person) => person.name || "tanımadığı biri");
  return big(looks_for ? `Arıyor: ${looks_for}` : names.length ? names.join(", ") : "Kimse yok");
}

// at: place in the model that the panel stands beside, gap: how far beside it, in pixels; live: what it says now
const PARTS = {
  bas: {
    name: "Baş", at: [412, 25, 95], on: "head", gap: 130,
    body: ({ pan = [-45, 45], tilt = [-25, 25] }) =>
      slider("pan", "Sağa, sola", ...pan) + slider("tilt", "Aşağı, yukarı", ...tilt) + front,
  },
  pan: { name: "Pan servosu", ...placeOf("pan"), gap: 130, body: ({ pan = [-45, 45] }) => slider("pan", "Sağa, sola", ...pan) + front },
  tilt: { name: "Tilt servosu", ...placeOf("tilt"), gap: 130, body: ({ tilt = [-25, 25] }) => slider("tilt", "Aşağı, yukarı", ...tilt) + front },
  kamera: {
    ...placeOf("camera"), name: "Kamera", gap: 150, alone: true, live: sightText,
    body: () => `<button data-snap>Fotoğraf çek</button><button data-page="kamera">Kamera sayfası</button>`,
  },
  rfid: { ...placeOf("rfid"), name: "Kart okuyucu", gap: 170, live: ({ slow }) => cardText(slow?.parts.rfid || {}), body: () => "" },
  mesafe: { ...placeOf("sonar"), name: "Mesafe sensörü", gap: 170, live: ({ sonar }) => distanceText(sonar), body: () => "" },
  lazer: {
    ...placeOf("lasers"), name: "Lazerler", at: placeOf("lasers").pair, gap: 120,
    body: () =>
      choices("shine", "Lazerler", LASERS) +
      `<p>Göze tutmayın. Kart lazeri bir süre sonra kendisi söndürür; bu sayfa bunu göremez.</p>`,
  },
  fan: {
    ...placeOf("fan"), name: "Fan", gap: 170,
    body: () => choices("fan", "Fan", FAN) + `<p>Otomatikte kart, içerisi ısındıkça fanı hızlandırır. Kapatırsanız gövde ısınabilir; işiniz bitince Otomatik'e alın.</p>`,
  },
  kumanda: {
    ...placeOf("ir"), name: "Kumanda", gap: 190,
    live: ({ slow }) => {
      const last = slow?.parts.ir?.key;
      return last ? `<span>Kumandadan son basılan: <strong>${esc(KEY_NAMES[last.name] || last.name)}</strong>, ${ago(last.at)}</span>` : `<span>Kumandadan henüz bir tuş gelmedi.</span>`;
    },
    body: () =>
      `<div class="pad">${ARROWS.map(([key, sign, name, area]) => `<button data-key="${key}" aria-label="${name}" style="grid-area:${area}">${sign}</button>`).join("")}</div>` +
      `<div class="keys">${KEYS.map(([key, sign = key, what]) => `<button data-key="${key}"${key === "0" ? ' class="halt"' : ""}>${sign}${what ? `<small>${what}</small>` : ""}</button>`).join("")}</div>` +
      `<p>Karındaki ekranın menüsünü yönetir.</p>`,
  },
  kulak: {
    name: "Kulaklar", at: [330, 118, 150], on: "head", gap: 60, alone: true,
    body: () => slider("earL", "Sol kulak", -40, 40) + slider("earR", "Sağ kulak", -40, 40) + `<button data-upright>Dik dursun</button>`,
  },
  palet: {
    name: "Paletler", at: [430, 224, -420], gap: 70,
    body: () =>
      `<div class="pad"><button data-roll="1,0" style="grid-area:u">İleri</button><button data-roll="0,1" style="grid-area:l">Sola</button>` +
      `<button data-roll="0,-1" style="grid-area:r">Sağa</button><button data-roll="-1,0" style="grid-area:d">Geri</button></div>` +
      `<p>Basılı tuttukça gider, bırakınca durur.</p>`,
  },
  ekran: {
    ...placeOf("lcd"), name: "Karın ekranı", gap: 120,
    body: () =>
      `<form data-write><textarea rows="4" maxlength="83" aria-label="Ekrana yazılacak yazı" placeholder="En çok 4 satır, satır başı 20 harf"></textarea>` +
      `<button>Yaz</button></form><button data-menu>Menüye dön</button>`,
  },
};

export class Hands {
  constructor(panel, robot, tell) {
    Object.assign(this, { panel, robot, tell, part: null, waiting: {}, roll: null });
    panel.addEventListener("input", (event) => this.#slide(event.target));
    panel.addEventListener("click", (event) => this.#press(event.target.closest("button")));
    panel.addEventListener("submit", (event) => this.#write(event));
    panel.addEventListener("pointerdown", (event) => this.#hold(event));
    panel.addEventListener("keydown", (event) => [" ", "Enter"].includes(event.key) && !event.repeat && this.#hold(event));
    for (const over of ["pointerup", "pointercancel", "blur", "keyup"]) addEventListener(over, () => this.letGo());
  }

  /** Opens a part, or closes it when it is open. */
  take(name) {
    this.letGo();
    this.part = this.part === name ? null : name;
    this.panel.hidden = !this.part;
    if (!this.part) return;
    const part = PARTS[this.part];
    const missing = this.robot.slow?.board === false && !part.alone;
    this.panel.innerHTML =
      `<header><h3>${esc(part.name)}</h3><button data-close aria-label="Kapat">✕</button></header>` +
      (part.live ? `<div class="live-now"></div>` : "") + part.body(this.robot.control || {}) +
      (missing ? `<p class="missing">${part.live ? "Kart bağlı değil; robotun gövdesinden bilgi gelmiyor." : "Kart bağlı değil; hareket yalnız bu sayfada görünür."}</p>` : "");
    this.follow();
  }

  get place() {
    return this.part ? PARTS[this.part] : null;
  }

  /** The panel follows the robot, except the slider that is being moved. */
  follow() {
    if (!this.part) return;
    const { live } = PARTS[this.part];
    if (live) put(this.panel.querySelector(".live-now"), live(this.robot));
    for (const input of this.panel.querySelectorAll("[data-turn]")) {
      const { turn } = input.dataset;
      if (Date.now() - (this.touched?.[turn] || 0) > 1500) input.value = this.robot[turn] ?? 0;
      this.panel.querySelector(`[data-of="${turn}"]`).textContent = `${Math.round(input.value)}°`;
    }
    const [one, two] = this.robot.lasers;
    const lit = one && two ? "both" : one ? "1" : two ? "2" : "";
    this.#mark("shine", lit);
    this.#mark("fan", this.robot.slow?.parts.fan?.set ?? null);
    const snap = this.panel.querySelector("[data-snap]");
    if (snap) snap.disabled = this.robot.slow?.camera !== true;
  }

  #slide(input) {
    if (!input.dataset.turn) return;
    this.touched = { ...this.touched, [input.dataset.turn]: Date.now() };
    this.follow();
    const at = (name) => this.panel.querySelector(`[data-turn="${name}"]`)?.valueAsNumber;
    this.#send(this.part === "kulak" ? () => this.#ears(at("earL"), at("earR")) : () => this.#head(at("pan"), at("tilt")));
  }

  #press(button) {
    if (!button) return;
    const { dataset } = button;
    if ("close" in dataset) this.take(this.part);
    if ("front" in dataset) this.#try(this.#head(0, 0));
    if ("upright" in dataset) this.#try(this.#ears(0, 0));
    if ("menu" in dataset) this.#try(order("lcd", { overlay: true, restore: true, wait: false }));
    if ("shine" in dataset) this.#try(this.#shine(dataset.shine));
    if ("fan" in dataset) this.#try(order("fan", dataset.fan === "auto" ? { auto: true } : { duty: Number(dataset.fan) }));
    if ("key" in dataset) this.#try(order("ir_key", { key: dataset.key }));
    if ("snap" in dataset) open(withKeys("/camera/snap"), "_blank", "noopener");
  }

  #write(event) {
    event.preventDefault();
    const [l1 = "", l2 = "", l3 = "", l4 = ""] = event.target.querySelector("textarea").value.split("\n").map((row) => row.slice(0, 20));
    this.#try(order("lcd", { l1, l2, l3, l4, overlay: true, wait: false }));
  }

  // The robot counts servo degrees: 90 is straight ahead, more is to the right and down. Ears: less is forward.
  /** Shows which of the choices is the present one. */
  #mark(what, now) {
    for (const button of this.panel.querySelectorAll(`[data-${what}]`)) button.setAttribute("aria-pressed", button.dataset[what] === String(now));
  }

  // An axis that is not given stays where it is.
  #head = (pan, tilt) => order("track", {
    ...(pan === undefined ? {} : { head_pan: 90 - pan }), ...(tilt === undefined ? {} : { head_tilt: 90 - tilt }), wait: false,
  });
  #shine = (which) => order("laser", { on: Boolean(which), ...(which === "both" ? { both: true } : which ? { id: Number(which) } : {}), wait: false });
  #ears = (left, right) => call(`/piservo/set?left=${90 - left}&right=${90 - right}`, {});

  /** At most eight orders a second, and always the last one. */
  #send(work) {
    this.next = work;
    if (this.sending) return;
    this.sending = setTimeout(() => {
      this.sending = null;
      this.#try(this.next());
    }, 120);
  }

  #hold(event) {
    const button = event.target.closest?.("[data-roll]");
    if (!button || this.roll) return;
    const [ahead, left] = button.dataset.roll.split(",").map(Number);
    const { speed, turn, ttl_ms } = this.robot.control.drive;
    const go = (wait) => order("drive", { value: ahead * speed, turn: -left * turn, ttl_ms, sit: true, wait });
    this.roll = setInterval(() => go(false).catch(() => this.letGo()), ttl_ms / 2);
    go(this.robot.slow?.board === true).catch((error) => {
      this.letGo();
      this.tell(error.message);
    });
  }

  letGo() {
    if (!this.roll) return;
    clearInterval(this.roll);
    this.roll = null;
    this.#try(order("drive", { value: 0, wait: false }));
  }

  #try(work) {
    work.catch((error) => this.tell(error.message));
  }
}

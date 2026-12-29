/* The log: one line for one thing that happened, a conversation as one block. Newest first. */
import { esc, seconds } from "./text.js";

const SIGNS = { warn: "⚠ ", error: "✖ " };
const low = (text) => text.toLocaleLowerCase("tr");
const clock = (at) => new Date(at * 1000).toLocaleTimeString("tr");
const day = (at) => new Date(at * 1000).toLocaleDateString("tr", { day: "numeric", month: "short" });

/** Modules that had a part in it. */
const involved = (event) => (event.you ? ["duyma", "ses", ...event.steps.map((step) => step.module)] : [event.module]);
const wentWrong = (event) =>
  Boolean(event.level) || event.steps.some((step) => step.failed) || Boolean(event.you && !event.open && !event.answer);
const words = (event) => low([event.you, event.text, event.answer, event.detail, ...event.steps.map((step) => step.text)].join(" "));

export class Logs {
  /** `onLine` hears the line that was opened, or null when it was closed. */
  constructor(box, onLine) {
    this.chips = box.querySelector("#chips");
    this.list = box.querySelector("#flow");
    this.empty = box.querySelector(".none");
    Object.assign(this, { onLine, rows: new Map(), modules: {}, off: new Set(), only: false, find: "", opened: null });
    box.querySelector("#find").addEventListener("input", (event) => this.#sift({ find: low(event.target.value.trim()) }));
    box.querySelector("#only").addEventListener("click", ({ currentTarget: button }) => {
      this.#sift({ only: !this.only });
      button.setAttribute("aria-pressed", this.only);
    });
    this.chips.addEventListener("click", ({ target }) => {
      const name = target.dataset.chip;
      if (!name) return;
      if (!this.off.delete(name)) this.off.add(name);
      target.setAttribute("aria-pressed", !this.off.has(name));
      this.#sift();
    });
    this.list.addEventListener("click", ({ target }) => {
      const row = target.closest("button")?.parentElement;
      if (row) this.open(Number(row.dataset.line) === this.opened ? null : Number(row.dataset.line));
    });
  }

  /** `events` holds everything the page knows; a row is drawn again only when its event has changed. */
  draw(events, modules) {
    if (this.modules !== modules) {
      this.modules = modules;
      this.#drawChips();
    }
    for (const [id, row] of this.rows) {
      if (events.has(id)) continue;
      row.node.remove();
      this.rows.delete(id);
    }
    for (const event of events.values()) this.#row(event);
    this.#sift();
  }

  showOnly(module) {
    this.off = new Set(Object.keys(this.modules).filter((name) => name !== module));
    this.#drawChips();
  }

  open(id) {
    for (const row of [this.rows.get(this.opened), this.rows.get(id)]) if (row) row.rev = -1;
    this.opened = id;
    for (const row of [...this.rows.values()]) if (row.rev < 0) this.#row(row.event);
    this.onLine(id === null ? null : this.rows.get(id).event);
  }

  #row(event) {
    let row = this.rows.get(event.id);
    if (!row) {
      row = { node: document.createElement("li") };
      row.node.dataset.line = event.id;
      row.node.innerHTML = `<button><time></time><div></div></button>`;
      const next = [...this.list.children].find((other) => Number(other.dataset.line) < event.id);
      this.list.insertBefore(row.node, next || null);
      this.rows.set(event.id, row);
    }
    if (row.rev === event.rev) return;
    Object.assign(row, { rev: event.rev, event, words: words(event) });
    const { node } = row;
    const isOpen = event.id === this.opened;
    const today = day(event.at) === day(Date.now() / 1000);
    node.className = `${event.level}${event.you ? " talk" : ""}`;
    node.firstChild.setAttribute("aria-expanded", isOpen);
    node.querySelector("time").innerHTML = clock(event.at) + (today ? "" : `<br>${esc(day(event.at))}`);
    node.querySelector("div").innerHTML = event.you ? this.#talk(event) : this.#line(event);
    node.querySelector("pre")?.remove();
    if (!isOpen || !event.detail) return;
    const detail = document.createElement("pre");
    detail.textContent = event.detail;
    node.append(detail);
  }

  #name(module) {
    const { name = module, color = "inherit" } = this.modules[module] || {};
    return `<b style="color:${esc(color)}">${esc(name)}</b>`;
  }

  #line({ module, level, text, count }) {
    return `<p>${this.#name(module)} ${SIGNS[level] || ""}${esc(text)}${count > 1 ? ` <i>${count} kez</i>` : ""}</p>`;
  }

  #talk(event) {
    const steps = event.steps.map((step) =>
      `<p class="s${step.failed ? " bad" : ""}">${this.#name(step.module)} ${esc(step.text)} <i>${step.failed ? "olmadı" : step.s === null ? "sürüyor" : seconds(step.s)}</i></p>`);
    const said = event.answer || event.saying;
    return (
      `<p class="q">${esc(event.you)}</p>${steps.join("")}` +
      (said ? `<p class="a">${esc(said)}</p>` : event.open ? `<p class="s">Cevap hazırlanıyor</p>` : `<p class="s bad">⚠ Cevap vermedi</p>`) +
      (event.first_s === null ? "" : `<small>ilk ses ${seconds(event.first_s)}</small>`)
    );
  }

  #drawChips() {
    this.chips.innerHTML = Object.entries(this.modules)
      .map(([key, { name, color }]) => `<button data-chip="${esc(key)}" aria-pressed="${!this.off.has(key)}" style="--c:${esc(color)}">${esc(name)}</button>`)
      .join("");
    this.#sift();
  }

  #sift(change = {}) {
    Object.assign(this, change);
    let shown = 0;
    for (const { node, event, words: text } of this.rows.values()) {
      const fits = (!this.only || wentWrong(event)) && involved(event).some((name) => !this.off.has(name)) && text.includes(this.find);
      node.hidden = !fits;
      shown += fits;
    }
    this.empty.hidden = shown > 0;
    this.empty.textContent = this.rows.size ? "Bu seçimle görünecek kayıt yok. Modülleri açın ya da aramayı silin." : "Henüz kayıt yok.";
  }
}

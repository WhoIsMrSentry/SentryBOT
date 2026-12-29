/* The conversation: what was heard, what the robot did about it, and what it said. */
import { esc, seconds } from "./text.js";

const SHOWN = 12;
const OWN_WORDS = "Kendiliğinden: "; // the robot spoke without being asked, see story.py

export class Talk {
  constructor(box) {
    this.box = box;
    this.draw(new Map(), {});
  }

  draw(events, modules) {
    this.modules = modules;
    const latest = [...events.values()]
      .filter((event) => event.you || event.text.startsWith(OWN_WORDS))
      .sort((a, b) => b.id - a.id)
      .slice(0, SHOWN);
    this.box.innerHTML = latest.length
      ? latest.map((event, i) => this.#one(event, i === 0)).join("")
      : `<p class="hint">Robota seslenin ya da aşağıya yazın. Konuşma burada adım adım görünür.</p>`;
  }

  #one(event, first) {
    const said = event.answer || event.saying || (event.you ? "" : event.text.slice(OWN_WORDS.length));
    const time = new Date(event.at * 1000).toLocaleTimeString("tr", { hour: "2-digit", minute: "2-digit" });
    const waits = event.open && !said && !event.steps.some((step) => step.s === null);
    return (
      `<article class="${first ? "live" : "old"}">` +
      (event.you ? `<p class="q">${esc(event.you)}</p>` : "") +
      event.steps.map((step) => this.#step(step)).join("") +
      (waits ? `<p class="s">Cevap hazırlanıyor<i class="run"></i></p>` : "") +
      (said ? `<p class="a">${esc(said)}</p>` : "") +
      `<small>${time}${event.first_s === null ? "" : `, ilk ses ${seconds(event.first_s)}`}</small></article>`
    );
  }

  #step(step) {
    const module = this.modules[step.module] || { name: step.module, color: "inherit" };
    const took = step.s === null ? `<i class="run"></i>` : `<i>${step.failed ? "olmadı" : seconds(step.s)}</i>`;
    return `<p class="s${step.failed ? " bad" : ""}"><b style="color:${esc(module.color)}">${esc(module.name)}</b> ${esc(step.text)}${took}</p>`;
  }
}

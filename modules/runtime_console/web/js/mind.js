/* The page Hafıza: whom and what the robot remembers, places, its character, and its voice and ears. */
import { ask, call } from "./api.js";
import { ago, esc, put, why } from "./text.js";

const RELATIONS = { owner: "sahibi", friend: "arkadaşı", family: "ailesi", known: "tanıdığı", unknown: "yeni tanıdığı" };
const ROOMS = {
  base_station: "şarj yeri", living_room: "salon", kitchen: "mutfak", hallway: "koridor", bedroom: "yatak odası", quiet_corner: "sakin köşe",
};
const HOW = { voice: "sesinden", face: "yüzünden", rfid: "kartından" };
const SWITCHES = [
  ["listens", "Dinleme", "/speech", ({ voice }) => (voice.listens ? "mikrofonu dinliyor" : "mikrofonu dinlemiyor")],
  ["wake", "Adını bekleme", "/wakeword", ({ voice }) => (voice.wake_words.length ? `uyandıran söz: ${voice.wake_words.join(", ")}` : "")],
  ["turns", "Sese dönme", "/speech/track", ({ voice }) => (voice.turns ? "başını sesin geldiği yöne çevirir" : "başını sese çevirmez")],
];
const room = (name) => ROOMS[name] || String(name).replaceAll("_", " ");
const lines = (items, none) => items.map((item) => `<li>${item}</li>`).join("") || `<li class="none">${none}</li>`;

export class Mind {
  constructor(sheet, attempt) {
    Object.assign(this, { sheet, attempt, data: null, person: null });
    this.$ = (query) => sheet.querySelector(query);
    sheet.addEventListener("click", ({ target }) => target.closest("button") && this.#press(target.closest("button")));
    sheet.addEventListener("submit", (event) => {
      event.preventDefault();
      this.#send(event.target.dataset.mindForm, event.target, event.submitter);
    });
  }

  fill(data) {
    this.data = data;
    this.#people(data.people);
    put(this.$("#things"), lines(data.things.map(({ name, place, near, at }) =>
      `<b>${esc(name)}</b> ${esc([place, near.length ? `yakınında ${near.join(" ve ")}` : ""].filter(Boolean).join(", ") || "yeri belli değil")}<i>${ago(at)}</i>`), "Henüz bir eşyanın yerini yazmadı."));
    put(this.$("#facts"), lines(data.facts.map(({ name, text, at }) => `<b>${esc(name)}</b> ${esc(text)}<i>${ago(at)}</i>`), "Henüz bir şey yazmadı."));
    this.#places(data);
    this.#persona(data.persona);
    this.#voice(data);
  }

  #people(people) {
    const chosen = people.find(({ name }) => name === this.person);
    put(this.$("#people"), people.map((one) => {
      const isOpen = one === chosen;
      const seen = one.seen ? `${one.seen} kez gördü` : "henüz görmedi";
      const more = [`${RELATIONS[one.relationship] || one.relationship}`, one.seen && one.last_seen ? `en son ${ago(one.last_seen)}` : "", one.trust ? `güven %${Math.round(one.trust * 100)}` : ""].filter(Boolean).join(", ");
      return (
        `<li class="${one.owner ? "owner" : ""}"><button data-person="${esc(one.name)}" aria-expanded="${isOpen}" style="--g:${one.trust || 0}">` +
        `<em>${esc(one.name.slice(0, 1).toLocaleUpperCase("tr"))}</em><b>${esc(one.name)}</b><small>${one.owner ? "sahibi, " : ""}${seen}</small></button>` +
        (isOpen ? `<div><p>${esc(more)}</p>${one.notes.map((note) => `<p class="note">${esc(note)}</p>`).join("") || "<p>Hakkında bir not yok.</p>"}</div>` : "") + "</li>"
      );
    }).join("") || `<li class="none">Henüz kimseyi tanımıyor.</li>`);
  }

  #places({ places, rooms }) {
    put(this.$("#places"), places.map(({ id, name, rest, route, learned }) =>
      `<li><b>${esc(room(name))}</b><small>${learned ? [rest ? "dinlenme yeri" : "", route ? "yolu biliyor" : "yolu bilmiyor"].filter(Boolean).join(", ") : "hazır gelen, gerçek yeri öğretilmedi"}</small>` +
      (learned ? `<button data-go="${esc(id)}">Oraya git</button>` : "") + "</li>").join("") || `<li class="none">Henüz yer öğretilmedi.</li>`);
    this.$("#rooms-note").textContent = !rooms.names.length ? "Oda haritası yok."
      : rooms.learned ? `Robot kendini burada sanıyor: ${room(rooms.here)}. Yolu görmek için bir odaya basın.`
        : "Bu harita hazır gelen bir örnektir, evinize göre öğretilmedi. Yolu görmek için bir odaya basın.";
    put(this.$("#rooms"), rooms.names.map((name) => `<button data-room="${esc(name)}">${esc(room(name))}</button>`).join(""));
  }

  #persona({ active, language, all }) {
    put(this.$("#personas"), all.map(({ id, name, says }) =>
      `<li><button data-persona="${esc(id)}" aria-pressed="${id === active}"><b>${esc(name)}</b><small>${esc(says)}</small></button></li>`).join("") || `<li class="none">Kişilik bilgisi yok.</li>`);
    for (const button of this.sheet.querySelectorAll("[data-tongue]")) button.setAttribute("aria-pressed", button.dataset.tongue === language);
  }

  #voice(data) {
    const { voice } = data;
    put(this.$("#switches"), SWITCHES.map(([key, name, , says]) => {
      const on = voice[key];
      return `<li><button role="switch" data-switch="${key}" aria-checked="${on === true}" ${on === null ? "disabled" : ""}><b>${name}</b><small>${esc(on === null ? "bu modül çalışmıyor" : says(data))}</small></button></li>`;
    }).join(""));
    const { here } = voice;
    const now = here.name ? [`<b>${esc(here.name)}</b> şu an karşısında, ${esc(here.by.map((how) => HOW[how] || how).join(" ve "))} tanıdı`] : [];
    put(this.$("#voices"), lines([...now, ...voice.voices.map((name) => `<b>${esc(name)}</b><button data-forget="${esc(name)}">Sesini unut</button>`)], "Henüz kimsenin sesini öğrenmedi."));
  }

  // --- what a person does --------------------------------------------------------------------------------------------

  #press({ dataset }) {
    const { topic, person, mind, go, room: to, persona, tongue, switch: key, forget } = dataset;
    if (topic) this.open(topic);
    if (person) {
      this.person = this.person === person ? null : person;
      this.#people(this.data.people);
    }
    if (mind === "owner") this.attempt(call("/autonomy/owner/learn", {}), "Karşısındaki kişiyi sahibi olarak öğrendi.");
    if (mind === "who") this.attempt(this.#isOwner());
    if (mind === "rest") this.attempt(call("/autonomy/navigation/rest-corner", {}), "Dinlenmeye geçti.");
    if (mind === "quiet") this.attempt(Promise.all([call("/speak/stop", {}), call("/agent/speech/interrupt", {})]));
    if (go) this.attempt(this.#goTo(go));
    if (to) this.attempt(this.#route(to));
    if (persona) this.#become({ name: persona }, "Kişilik değişti.");
    if (tongue && this.data.persona.active) this.#become({ name: this.data.persona.active, response_language: tongue }, "Cevap dili değişti.");
    if (key) {
      const [, , path] = SWITCHES.find(([name]) => name === key);
      this.attempt(call(`${path}/${this.data.voice[key] ? "stop" : "start"}`, {}));
    }
    if (forget && confirm(`${forget} adlı kişinin ses kaydı silinsin mi? Geri alınamaz.`)) {
      this.attempt(call(`/speaker_id/profiles/${encodeURIComponent(forget)}`, undefined, "DELETE"), "Sesini unuttu.");
    }
  }

  open(topic) {
    for (const tab of this.sheet.querySelectorAll("[data-topic]")) tab.setAttribute("aria-selected", tab.dataset.topic === topic);
    for (const part of this.sheet.querySelectorAll("[data-about]")) part.hidden = part.dataset.about !== topic;
  }

  async #isOwner() {
    const { identified, owner, reason } = await call("/autonomy/owner/identify", {});
    return identified ? `Sahibi olduğunu düşünüyor: ${owner.name}` : why(reason) || "Sahibi olarak tanımadı.";
  }

  async #goTo(id) {
    const { moved, reason } = await call("/autonomy/navigation/goal", { place_id: id });
    return moved === false ? why(reason) : "Yola çıktı.";
  }

  async #route(name) {
    const { path } = await ask(`/agent/slam/pathfind?destination=${encodeURIComponent(name)}`);
    this.$("#route").textContent = path?.length ? `Yol: ${path.map(room).join(" → ")}` : "Oraya giden bir yol bilmiyor.";
  }

  #become(persona, done) {
    this.attempt(call("/agent/persona/select", persona), done);
  }

  #send(what, form, button) {
    const text = form.querySelector("input").value.trim();
    if (what === "search") this.attempt(this.#search(text));
    if (what === "place") {
      const path = button?.value === "map" ? "/autonomy/navigation/topomap/learn" : "/autonomy/navigation/places/learn";
      this.attempt(call(path, { name: text }).then(() => form.reset()), `Yeri öğrendi: ${text}`);
    }
    if (what === "say") this.attempt(call("/speak/say", { text, language: form.language.value, tone: form.tone.value }));
    if (what === "persona") {
      const urls = form.urls.value.split(/\s+/).filter(Boolean);
      const work = call("/agent/persona/create", { name: text, instructions: form.instructions.value.trim(), urls });
      this.attempt(work.then(() => form.reset()), "Yeni kişiliğe geçti.");
    }
  }

  /** Two memories: what was talked about, and what the robot wrote down about the world. */
  async #search(text) {
    const [talks, world] = await Promise.all([
      ask(`/agent/memory/search?query=${encodeURIComponent(text)}&limit=10`),
      ask(`/autonomy/memory/search?q=${encodeURIComponent(text)}&limit=5`),
    ].map((work) => work.catch(() => ({}))));
    const found = [
      ...(world.items || []).map(({ name, summary }) => `<b>${esc(name)}</b> ${esc(summary)}`),
      ...(talks.results || []).map(({ content, time }) => `${esc(content)}<i>${esc(time)}</i>`),
    ];
    put(this.$("#found"), lines(found, "Bununla ilgili bir şey hatırlamıyor."));
  }
}

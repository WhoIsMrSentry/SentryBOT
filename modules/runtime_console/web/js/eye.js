/* The page Kamera: what the robot sees, what it can be asked about it, and the pictures on its own display. */
import { ask, call, withKeys } from "./api.js";
import { ago, esc, put, why } from "./text.js";

const EMOTIONS = { joy: "mutlu", happiness: "mutlu", sadness: "üzgün", anger: "kızgın", surprise: "şaşkın", fear: "korkmuş" };
const WORKING = ["queued", "preparing_prompt", "unloading_ollama", "generating", "downloading"];
const ENDED = { failed: "Çizilemedi", cancelled: "Bırakıldı" };
const SIDES = { left: "solunda", right: "sağında", ahead: "tam karşısında" };
const called = (one) => one.name || (one.person ? "tanımadığı biri" : one.label);
const metres = (value) => `${value.toFixed(1).replace(".", ",")} m`;

function whatIsThere(found) {
  const people = found.filter((one) => one.person).map(called);
  const things = [...new Set(found.filter((one) => !one.person).map(called))];
  const lines = [people.length ? `${people.length} kişi: ${people.join(", ")}` : "", things.length ? `Eşyalar: ${things.join(", ")}` : ""];
  return lines.filter(Boolean).join(". ");
}

const whyNotPainted = (error) => (/connection|timed out|max retries/i.test(error) ? "resim sunucusuna ulaşılamadı" : error.slice(0, 120) || "nedeni bilinmiyor");

/** Where it is, "masada, yakınında bardak, solunda", or what the robot still remembers of it. */
function whereItIs(name, answer) {
  const placed = ({ place, near = [], side }) => [place, near.length ? `yakınında ${near.join(" ve ")}` : "", SIDES[side]].filter(Boolean).join(", ");
  if (answer.found) return `Buldu: ${name}. ${placed(answer.thing)}`;
  const looked = answer.looked ? "Şimdi göremedi" : `Bakamadı: ${why(answer.reason || "no_picture")}`;
  const [last] = answer.remembered || [];
  if (!last) return `${looked}. Daha önce gördüğünü de hatırlamıyor.`.replace("..", ".");
  return `${looked}. En son ${ago(Date.now() / 1000 - last.ago_s)} gördü: ${placed(last) || "yeri belli değil"}.`.replace("..", ".");
}

function whomItFollows({ active, target, in_view: seen, note }) {
  if (!active) return "Kimseyi izlemiyor.";
  if (note === "owner_face_unknown") return "Sahibinin yüzü öğretilmemiş; en yakındaki kişiyi izliyor.";
  return seen ? `${target} izleniyor.` : `${target} şu an görünmüyor; görünce izleyecek.`;
}

export class Eye {
  constructor(sheet, attempt) {
    Object.assign(this, { sheet, attempt, data: null });
    this.$ = (query) => sheet.querySelector(query);
    sheet.addEventListener("click", ({ target }) => {
      const button = target.closest("button");
      const { eye, face, picture } = button?.dataset || {};
      if (eye) this.#press(eye, button);
      if (face) this.attempt(call("/vlm/focus/person", { name: face }), `Başını çevirdi: ${face}`);
      if (picture) this.attempt(call("/display/show", { image_id: picture }));
    });
    sheet.addEventListener("submit", (event) => {
      event.preventDefault();
      this.#send(event.target.dataset.eyeForm, event.target);
    });
  }

  fill(data) {
    this.data = data;
    const { camera, in_view: found, looks_for: wanted, follow, chip, faces } = data;
    this.$("[data-eye=power]").textContent = camera.runs ? "Kamerayı kapat" : "Kamerayı aç";
    this.$("[data-eye=power]").disabled = !camera.there;
    this.$("[data-eye=follow]").setAttribute("aria-pressed", follow.active);
    for (const name of ["snap", "look", "read", "follow"]) this.$(`[data-eye=${name}]`).disabled = !camera.sees;
    this.$("#view figcaption").textContent = !camera.sees
      ? !camera.there ? "Kamera modülü kapalı" : camera.runs ? "Kameradan görüntü gelmiyor" : "Kamera kapalı"
      : wanted ? `Aranıyor: ${wanted}` : whatIsThere(found) || "Kimse ve bir şey seçilmiyor";
    this.$("#view figcaption").title = camera.why;
    this.#boxes(camera.sees ? found : []);
    put(this.$("#faces"), faces.map((name) => `<button data-face="${esc(name)}" title="Başını bu kişiye çevir">${esc(name)}</button>`).join("") || "<span>Henüz yüz öğretilmedi.</span>");
    this.$("#chip form").hidden = !chip;
    if (chip) put(this.$("#chip select"), chip.known.map(([label, name]) => `<option value="${esc(label)}">${esc(name)}</option>`).join(""));
    this.$("#chip p").textContent = chip ? `Şu an: ${chip.name}` : why("imx500_unavailable");
    this.#screen(data.screen);
  }

  /** Without a connection nobody knows what the camera sees. */
  lost() {
    this.#boxes([]);
    this.$("#view figcaption").textContent = "Robota ulaşılamıyor";
  }

  #boxes(found) {
    put(this.$("#boxes"), found.map((one) => {
      const [x1, y1, x2, y2] = one.box.map((value) => value * 100);
      const words = [called(one), one.far_m ? metres(one.far_m) : "", EMOTIONS[one.emotion] || ""].filter(Boolean).join(", ");
      return `<i class="${one.name ? "known" : one.person ? "" : "thing"}" style="left:${x1}%;top:${y1}%;width:${x2 - x1}%;height:${y2 - y1}%"><b>${esc(words)}</b></i>`;
    }).join(""));
  }

  #screen({ on, paints, current, jobs, gallery }) {
    const box = this.$("#screen figure");
    box.classList.toggle("dark", !current);
    const source = current ? withKeys(`/display/current/image?t=${encodeURIComponent(current.image_id)}`) : "";
    const image = box.querySelector("img");
    if ((image.getAttribute("src") || "") !== source) source ? image.setAttribute("src", source) : image.removeAttribute("src");
    box.querySelector("figcaption").textContent = current ? current.prompt || "" : on ? "Ekran boş" : "Ekran modülü kapalı";
    this.$("[data-eye=wipe]").hidden = !current;
    const job = jobs[0];
    const busy = job && WORKING.includes(job.status);
    this.$("#job").hidden = !job && paints;
    this.$("#job").textContent = !paints ? "Resim çizen sunucu bağlı değil; yalnız eski resimler gösterilebilir."
      : busy ? `Çiziyor, %${Math.round(job.progress * 100)}: ${job.prompt}`
        : job && ENDED[job.status] ? `${ENDED[job.status]}: ${job.prompt}${job.status === "failed" ? ` (${whyNotPainted(job.error || "")})` : ""}` : "";
    this.$("#job").style.setProperty("--g", busy ? job.progress : 0);
    this.$("[data-eye=cancel]").hidden = !busy;
    this.$("[data-eye-form=paint] button").disabled = !paints || busy;
    put(this.$("#gallery"), gallery.map(({ image_id: id, prompt }) =>
      `<button data-picture="${esc(id)}" title="${esc(prompt || "Ekranda göster")}"><img loading="lazy" alt="${esc(prompt || "Eski resim")}" src="${esc(withKeys(`/display/gallery/${encodeURIComponent(id)}/image`))}"></button>`).join(""));
  }

  #press(what, button) {
    const { camera, follow, screen } = this.data || {};
    if (!camera) return;
    if (what === "power") this.#wait(button, () => call(camera.runs ? "/camera/stop" : "/camera/start", {}));
    if (what === "snap") window.open(withKeys("/camera/snap"), "_blank", "noopener");
    if (what === "follow") this.#tell(button, async () => whomItFollows(await call(follow.active ? "/vlm/follow/stop" : "/vlm/follow/owner/start", {})));
    if (what === "look") {
      this.#tell(button, async () => {
        const { context } = await call("/vlm/context/refresh", {});
        return context?.text || whatIsThere(this.data.in_view) || "Kimseyi ve bir şeyi seçemedi.";
      });
    }
    if (what === "read") this.#tell(button, async () => (await call("/vlm/ocr", {})).text || "Okunacak yazı görmedi.");
    if (what === "cancel") this.attempt(call(`/display/jobs/${encodeURIComponent(screen.jobs[0].job_id)}/cancel`, {}));
    if (what === "wipe") this.attempt(call("/display/clear", {}));
  }

  #send(what, form) {
    const button = form.querySelector("button");
    const text = form.querySelector("input")?.value.trim();
    if (what === "ask") this.#tell(button, async () => (await ask("/vlm/ask", { question: text })).answer || "Cevap veremedi.");
    if (what === "find") this.#tell(button, async () => whereItIs(text, await ask("/vlm/things/find", { name: text })));
    if (what === "learn") this.#tell(button, async () => (await ask(`/vlm/faces/register?name=${encodeURIComponent(text)}`, {})).message);
    if (what === "target") this.attempt(call("/camera/tracking/select", { label: form.label.value, strategy: form.strategy.value }), "Hedef seçildi.");
    if (what === "paint") {
      this.#wait(button, () => call("/display/generate", {
        prompt: text, aspect_ratio: form.aspect_ratio.value, style: form.style.value.trim(), enhance_prompt: form.enhance_prompt.checked,
      }));
    }
  }

  async #wait(button, work) {
    button.disabled = true;
    await this.attempt(work());
    button.disabled = false;
  }

  /** The answer stands under the picture; looking takes the model some seconds. */
  async #tell(button, work) {
    const told = this.$("#told");
    told.hidden = false;
    told.className = "busy";
    told.textContent = "Bakıyor…";
    button.disabled = true;
    try {
      told.textContent = await work();
    } catch (error) {
      told.textContent = error.message;
    }
    told.className = "";
    button.disabled = false;
  }
}

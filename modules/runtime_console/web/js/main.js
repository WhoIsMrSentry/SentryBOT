/* The page: the robot on its podium, and around it what it hears, thinks, says and measures. */
import { NeedsKey, ask, call, key, live, order, setKeys, withKeys } from "./api.js";
import { Eye } from "./eye.js";
import { LEDS, buildPlate, drawEyes, layJewel, paintPlate, readEyes } from "./face.js";
import { Hands } from "./hands.js";
import { Inside } from "./inside.js";
import { Logs } from "./logs.js";
import { Mind } from "./mind.js";
import { Paint } from "./paint.js";
import { Podium } from "./scene.js";
import { Spots } from "./spots.js";
import { Talk } from "./talk.js";
import { capital, esc, rgb } from "./text.js";

const $ = (query) => document.querySelector(query);
const $$ = (query) => [...document.querySelectorAll(query)];
const calm = matchMedia("(prefers-reduced-motion: reduce)").matches;
const wide = () => innerWidth >= 1000;
const NO_LIGHT = Array.from({ length: LEDS }, () => [0, 0, 0]);
const STOPPED = "#ff5d5d";
const PAGES = ["sahne", "kamera", "hafiza", "kayit", "sistem"];
const ASKS_EVERY_MS = { kamera: 500, hafiza: 2500 }; // pages with more than the live picture brings
const KEPT_EVENTS = 400;
const PICTURE_S = 1.6; // how long each picture of a past conversation stays
const MOODS = [["neutral", "Sakin"], ["joy", "Mutlu"], ["curiosity", "Meraklı"], ["sleepy", "Uykulu"]];
const INKS = [["", "Duruma göre"], ["#ec4899", "Pembe"], ["#38c8ff", "Camgöbeği"], ["#34d399", "Yeşil"], ["#fbbf24", "Kehribar"], ["#ffffff", "Beyaz"]];
const TESTED = {
  camera: "kamera", arduino: "ana kart", neopixel: "ışıklar", speech: "mikrofon", speak: "hoparlör", wakeword: "adını duyma",
  oled_faces: "göz ekranı", agent_core: "beyin", autonomy: "otonomi",
};

/** The last picture of the robot; the stream sends only what is different. */
const robot = { state: "", people: [], lasers: [false, false], modules: {}, slow: null, control: {}, voice: null, mic: null };
let page = "sahne";
let linked = false;
let locked = false; // the robot wants a key first
let eyesChanged = true;
const events = new Map(); // the log, by the number of the line
let past = null; // the pictures of one line of the log, while the podium shows that moment

const colorOf = (module) => robot.modules[module]?.color || "#a9b4c1";
const plate = buildPlate($("#plate-leds"));
const talk = new Talk($("#talk"));
const logs = new Logs($("#logs"), showMoment);
const sheets = { kamera: new Eye($("#eye"), attempt), hafiza: new Mind($("#mind"), attempt) };
const inside = new Inside($("#inner"), $("#wires"));
const hands = new Hands($("#part"), robot, tell);
const paint = new Paint({
  panel: $("#paint"), plate: $(".plate"), lights: plate, robot, attempt,
  moved: () => {
    layout();
    podium?.view(podium.viewName || "on");
  },
});
const spots = new Spots($("#spots"), press);
let podium = null;
try {
  podium = new Podium($("#stage"));
} catch {
  document.body.classList.add("flat"); // no WebGL: everything but the model still works
}

function tell(text) {
  const note = $("#note");
  note.textContent = text;
  note.hidden = false;
  clearTimeout(tell.timer);
  tell.timer = setTimeout(() => (note.hidden = true), 5000);
}

/** Does something on the robot and tells how it went: `done`, or the words the work brings itself. */
function attempt(work, done) {
  return work.then(
    (words) => (done || typeof words === "string") && tell(done || words),
    (error) => (error instanceof NeedsKey ? askKey(error) : tell(error.message)),
  );
}

// --- what the robot reports ------------------------------------------------------------------------------------------

function take(picture) {
  Object.assign(robot, picture);
  if (picture.modules) {
    events.clear(); // a new connection: after a restart of the robot the old numbers mean nothing
    drawModules();
  }
  if ("eyes" in picture && !past) lookWith(robot.eyes);
  if (picture.control) layJewel(plate, robot.control.centre || 0);
  if (picture.leds !== undefined) paintPlate(plate, robot.leds || NO_LIGHT);
  if (picture.leds !== undefined || picture.slow) paint.follow();
  if (picture.story || picture.modules) keep(picture.story || []);
  if (picture.slow) showSlow(robot.slow);
  if ("people" in picture || picture.slow || "looks_for" in picture) showSight();
  if ("state" in picture || "line" in picture) showState();
}

function keep(fresh) {
  for (const event of fresh) events.set(event.id, event);
  for (const id of [...events.keys()].slice(0, Math.max(0, events.size - KEPT_EVENTS))) events.delete(id);
  if (past && !events.has(past.line)) logs.open(null);
  talk.draw(events, robot.modules);
  logs.draw(events, robot.modules);
}

function lookWith(eyes) {
  readEyes(eyes);
  drawEyes($("#oled").getContext("2d"), 256, 128);
  eyesChanged = true;
}

// --- a moment of the past --------------------------------------------------------------------------------------------

/** What the podium shows: the robot as it is, or as it stood at a line of the log. */
const seen = () => (past ? past.pictures[past.at] : robot);

/** The robot goes back to how it stood when this line was written; null brings it back to now. */
async function showMoment(event) {
  showMoment.wanted = event?.id;
  let pictures = [];
  if (event) {
    try {
      ({ pictures } = await ask(`/runtime_console/moment/${event.id}`));
    } catch (error) {
      error instanceof NeedsKey ? askKey(error) : tell(error.message);
    }
    if (showMoment.wanted !== event.id) return; // another line was pressed meanwhile
    if (!pictures.length) tell("Robotun o anki hâli saklanmamış.");
  }
  past = pictures.length ? { line: event.id, pictures, at: 0, since: performance.now() } : null;
  lookWith(seen().eyes);
  showState();
}

/** A conversation has several pictures; they follow each other and the last one stays. */
function goOn(at) {
  if (!past || past.at + 1 >= past.pictures.length || at - past.since < PICTURE_S * 1000) return;
  Object.assign(past, { at: past.at + 1, since: at });
  lookWith(seen().eyes);
  showState();
}

function showLink() {
  const board = robot.slow?.board;
  $("#link").textContent = locked ? "anahtar gerekli" : !linked ? "bağlantı koptu" : board ? "bağlı" : "bağlı, kart yok";
  $("#link").classList.toggle("bad", !linked || !board);
}

function showState() {
  const { state, module, word, line, at } = seen();
  const there = linked || past;
  document.documentElement.style.setProperty("--s", state === "dur" ? STOPPED : colorOf(module));
  $("#word").textContent = there ? word || "" : "Bağlantı yok";
  $("#line").textContent = there ? line || "" : locked ? "Robot bu tarayıcıdan bir anahtar istiyor." : "Robotla bağlantı koptu, yeniden deneniyor.";
  $("#then").hidden = !past;
  if (past) $("#then span").textContent = `Saat ${new Date(at * 1000).toLocaleTimeString("tr")}`;
  const stopped = robot.state === "dur"; // the button is always about now
  $("#stop").textContent = stopped ? "Devam et" : "Durdur";
  $("#stop").classList.toggle("held", stopped);
  $("#hush").hidden = Boolean(past) || !["konusuyor", "dusunuyor", "ariyor"].includes(robot.state);
}

function drawModules() {
  $("#mods").innerHTML = Object.entries(robot.modules)
    .filter(([name]) => name !== "sistem")
    .map(([name, { name: title, color }]) => `<button data-mod="${esc(name)}" title="Yalnız bu modülün kayıtları" style="--c:${esc(color)}"><b>${esc(title)}</b><span></span><canvas width="112" height="28" aria-hidden="true"></canvas></button>`)
    .join("");
}

const activity = {};
/** The small graphs: real loudness, light and work, four times a second. */
function beat() {
  if (!robot.slow || document.hidden || !linked) return;
  const lights = Math.max(0, ...(robot.leds || NO_LIGHT).map((led) => Math.max(...led))) / 255;
  const fresh = { duyma: robot.mic || 0, ses: robot.voice || 0, yuz: lights, hareket: robot.drive || robot.turn ? 1 : 0 };
  for (const row of $$("#mods [data-mod]")) {
    const name = row.dataset.mod;
    const past = (activity[name] ??= new Array(28).fill(0));
    past.push(fresh[name] ?? robot.slow.lines[name]?.busy ?? 0);
    past.shift();
    const ink = row.querySelector("canvas").getContext("2d");
    ink.clearRect(0, 0, 112, 28);
    ink.fillStyle = colorOf(name);
    past.forEach((value, i) => {
      const height = 2 + value * 24;
      ink.globalAlpha = 0.35 + 0.65 * value;
      ink.fillRect(i * 4, 28 - height, 2.6, height);
    });
  }
}

function showSlow({ lines, needs, parts, asked = {} }) {
  const yours = [asked.lights && "ışıklar", asked.eyes && "gözler"].filter(Boolean).join(" ve ");
  $("#yours").hidden = !yours;
  $("#yours span").textContent = capital(`${yours} sizin seçtiğiniz gibi.`);
  for (const row of $$("#mods [data-mod]")) {
    const now = lines[row.dataset.mod];
    if (!now) continue;
    row.querySelector("span").textContent = now.text;
    row.classList.toggle("on", now.busy > 0.05);
    row.classList.toggle("trouble", now.trouble);
  }
  $("#needs").innerHTML = needs
    .map(({ name, value }) => `<p style="--g:${value}">${esc(name)}<b>%${Math.round(value * 100)}</b></p>`)
    .join("");
  inside.fill(parts, colorOf);
  showLink();
  showCamera();
}

let noPictureUntil = 0;
/** The camera sends pictures only to the page that shows them. */
function showCamera() {
  const there = linked && robot.slow?.camera === true && !document.hidden && Date.now() > noPictureUntil;
  for (const [box, name] of [["#cam", "sahne"], ["#view", "kamera"]]) {
    const image = $(`${box} img`);
    const on = there && page === name;
    $(box).classList.toggle("dark", !on);
    const source = on ? withKeys("/camera/video") : "";
    if ((image.getAttribute("src") || "") !== source) on ? image.setAttribute("src", source) : image.removeAttribute("src");
  }
}

/** What a page shows beside the live picture; asked for only while that page is open. */
async function askPage() {
  clearTimeout(askPage.again);
  const name = page;
  if (!sheets[name] || document.hidden) return;
  try {
    if (linked) sheets[name].fill(await ask(`/runtime_console/page/${name}`));
  } catch (error) {
    if (error instanceof NeedsKey) askKey(error);
  }
  if (page !== name) return; // the other page has begun its own round
  clearTimeout(askPage.again);
  askPage.again = setTimeout(askPage, ASKS_EVERY_MS[name]);
}

function showSight() {
  const names = robot.people.map((person) => person.name).filter(Boolean);
  const count = robot.people.length;
  $("#cam p").textContent = robot.slow?.camera === false ? "Kamera yok"
    : robot.looks_for ? `Aranan: ${robot.looks_for}`
      : names.length ? names.join(", ") : count ? `${count} kişi, tanımıyor` : "kimse yok";
}

// --- the picture on the podium ---------------------------------------------------------------------------------------

/** The crown of light bars on the rim: `u` runs once around the robot, from its front; `r` is what is shown of it. */
const CROWN = {
  konusuyor: (u, t, r) => (r.voice || 0) * (0.35 + 0.65 * Math.abs(Math.sin(u * 56 + t * 4))) + 0.06,
  dinliyor: (u, t, r) => 0.12 + (r.mic || 0) * (0.35 + 0.65 * Math.abs(Math.sin(u * 44 + t * 3))),
  dusunuyor: (u, t) => 0.08 + 0.95 * Math.exp(-260 * ((((u - t * 0.22) % 0.5) + 0.5) % 0.5 - 0.25) ** 2),
  ariyor: (u, _t, r) => 0.1 + 0.9 * Math.exp(-150 * (u - 0.5 - (r.pan || 0) / 130) ** 2), // opposite of where it looks
  yuruyor: (u, t) => 0.15 + 0.4 * Math.max(0, Math.sin(u * 75 - t * 9)),
  oynuyor: (u, t) => 0.12 + 0.8 * Math.abs(Math.sin(u * 25 + t * 2) * Math.sin(t * 5)), // in time with the steps
  uyuyor: (u, t) => 0.03 + 0.03 * Math.sin(t * 1.1),
  dur: () => 0.34,
};
const resting = (u, t, r) => 0.1 + 0.05 * Math.sin(u * 19 + t * 1.2) + 0.3 * (r.mic || 0);

function moment() {
  const now = seen();
  const { state } = now;
  const bar = CROWN[state] || resting;
  return {
    ...now, calm, eyesChanged, leds: now.leds || NO_LIGHT, centre: robot.control.centre || 0,
    color: state === "dur" ? STOPPED : colorOf(now.module),
    level: state === "konusuyor" ? now.voice || 0 : { uyuyor: 0, bosta: 0.35 }[state] ?? 0.75,
    bar: (u, t) => bar(u, t, now),
    wave: { konusuyor: 1, dinliyor: -1 }[state] || 0,
    sight: ["ariyor", "takip", "bakiyor"].includes(state) || hands.part === "kamera",
    sonar: now.sonar !== null && (now.drive || now.sonar < 60 || hands.part === "mesafe") ? now.sonar : 0,
  };
}

function follow() {
  hands.follow();
  if (!podium?.ready) return;
  const { place, panel } = hands;
  if (place && wide()) {
    const at = podium.anchor(place.at, place.on);
    const x = Math.min(innerWidth - 300, Math.max(20, at.x + place.gap));
    const y = Math.max(12, Math.min($("#stage").clientHeight - panel.offsetHeight - 150, at.y - 40));
    panel.style.transform = `translate(${x}px,${y}px)`;
  } else if (place) panel.style.transform = "";
  if (page === "sistem") inside.draw(podium, wide(), colorOf);
  if (page === "sahne") spots.draw(podium, inHand, robot.slow?.parts);
}

/** Whether what a dot opens is open now. */
const inHand = ({ take: part, paint: tab, lights }) =>
  part ? part === hands.part : tab === paint.tab && (!lights || lights.some((light) => paint.chosen.has(light)));

let last = 0;
function draw(at) {
  requestAnimationFrame(draw);
  if (document.hidden || at - last < (innerWidth < 700 ? 30 : 14)) return;
  last = at;
  goOn(at);
  if (podium?.ready && robot.state) {
    podium.frame(moment());
    eyesChanged = false;
  }
  follow();
}

function layout() {
  if (!podium) return;
  const { clientWidth: width, clientHeight: height } = $("#stage");
  const sides = !wide() ? [0, 0] : {
    sahne: [$("#left").offsetWidth + 32, $("#right").offsetWidth + 32], sistem: [290, 290],
  }[page] || [0, $(`.sheet[data-for=${page}]`).offsetWidth + 76];
  const below = wide() ? 172 : page === "kayit" ? 146 : 96;
  const free = width - sides[0] - sides[1];
  podium.fit = Math.max(((760 / 951) * height + below + 24) / height, (772 * height) / 951 / free);
  const aside = hands.part && wide() ? 60 : 0; // makes room for the panel of the part in hand
  podium.setWheel(wide());
  podium.offset = [(sides[0] - sides[1]) / 2 - aside, -(below - 20) / 2];
  document.documentElement.style.setProperty("--mid", `${sides[0] + free / 2}px`);
  document.documentElement.style.setProperty("--free", `${free - 32}px`);
}

function turnTo(view, atOnce) {
  podium?.view(view, atOnce);
  $$("#views button").forEach((button) => button.setAttribute("aria-pressed", button.dataset.view === view));
}

function open(name) {
  page = name;
  paint.close();
  document.body.dataset.page = name;
  $$("nav [data-page]").forEach((button) => (button.dataset.page === name ? button.setAttribute("aria-current", "page") : button.removeAttribute("aria-current")));
  if (hands.part) hands.take(hands.part);
  if (past || logs.opened !== null) logs.open(null);
  podium?.setXray(name === "sistem");
  layout();
  turnTo(name === "sistem" ? "ic" : "on");
  showCamera();
  askPage();
  history.replaceState(null, "", name === "sahne" ? location.pathname + location.search : `#${name}`);
  scrollTo(0, 0);
}

// --- what a person does ----------------------------------------------------------------------------------------------

/** The window for the key; `error` is the robot's refusal, without one a person opened it. */
function askKey(error) {
  const box = $("#keys");
  if (box.open) return;
  const here = ["localhost", "127.0.0.1"].includes(location.hostname);
  $("#key-why").textContent = error?.message || (here ? "Bu bilgisayardan açınca anahtar gerekmez." : "");
  $$("#keys .away").forEach((words) => (words.hidden = here));
  $("#key-home").href = `http://localhost:${location.port || 80}/console`;
  $("#key-token").parentElement.hidden = error?.which !== "token" && !key("token");
  for (const name of ["api", "token"]) $(`#key-${name}`).value = key(name);
  box.showModal();
}

async function selfTest(button) {
  button.disabled = true;
  try {
    const { failed = [], degraded = [] } = await ask("/diagnostics/run", {});
    const names = (list) => list.map((name) => TESTED[name] || name).join(", ");
    tell(failed.length ? `Cevap vermeyen: ${names(failed)}` : degraded.length ? `Yavaş cevap veren: ${names(degraded)}` : "Sınama bitti, hepsi cevap veriyor.");
  } catch (error) {
    tell(error.message);
  } finally {
    button.disabled = false;
  }
}

function colorLights(hex, button) {
  // An order stays: it is the light of the robot until another one comes, or "Duruma göre".
  const [r, g, b] = hex ? rgb(hex) : [];
  const work = hex ? call(`/neopixel/fill?r_=${r}&g=${g}&b=${b}&order=true`, {}) : call("/neopixel/animate", { name: "BREATHE", order: true });
  attempt(work.then(() => $$("#inks button").forEach((ink) => ink.setAttribute("aria-pressed", ink === button))));
}

/** The robot decides again about its lights and its eyes. */
function asUsual() {
  const { lights, eyes } = robot.slow.asked;
  attempt(Promise.all([lights && call("/neopixel/animate", { name: "BREATHE", order: true }), eyes && call("/oled_faces/order", { as_usual: true })]));
}

function wire() {
  $("#moods").innerHTML = MOODS.map(([mood, name]) => `<button data-mood="${mood}">${name}</button>`).join("") + `<button data-paint="eyes">Tüm yüzler</button>`;
  $("#inks").innerHTML = INKS.map(([hex, name]) => `<button data-ink="${hex}" title="${name}" aria-label="Işık rengi: ${name}" aria-pressed="false" style="--c:${hex || "conic-gradient(#5aa8ff,#b3a5ff,#ff7fb1,#ff8a4a,#4ad462,#5aa8ff)"}"></button>`).join("") + `<button data-paint="lights">Tek tek boya</button>`;
  $("#yours button").addEventListener("click", asUsual);
  document.addEventListener("click", (event) => {
    const button = event.target.closest("button");
    if (!button) return;
    const { page: to, view, part, mood, ink, mod, paint: tab } = button.dataset;
    if (mod) logs.showOnly(mod);
    if (to || mod) open(to || "kayit");
    if (view) turnTo(view);
    if (part) hands.take(part);
    if (mood) attempt(call("/expression/express", { emotion: mood, modalities: ["leds", "oled", "ears"], duration_s: 6, force: true }));
    if (ink !== undefined) colorLights(ink, button);
    if (tab) paint.open(tab);
    if (button.id === "stop") attempt(order(robot.state === "dur" ? "estop_clear" : "estop"));
    if (button.id === "hush") attempt(call("/agent/speech/interrupt", {}));
    if (button.id === "back") logs.open(null);
    if (button.id === "test") selfTest(button);
    if (button.id === "key") askKey();
    markPart();
  });
  $("#say").addEventListener("submit", (event) => {
    event.preventDefault();
    const input = $("#say input");
    const text = input.value.trim();
    if (!text) return;
    input.value = "";
    attempt(call("/autonomy/speech", { text, final: true })); // the same way as a spoken sentence
  });
  $("#keys form").addEventListener("submit", () => {
    setKeys({ api: $("#key-api").value.trim(), token: $("#key-token").value.trim() });
    location.reload();
  });
  addEventListener("hashchange", openFromAddress);
  addEventListener("resize", () => {
    layout();
    podium?.view(podium.viewName || "on", true);
  });
  document.addEventListener("visibilitychange", () => {
    showCamera();
    askPage();
  });
  for (const image of $$("#cam img, #view img")) {
    image.addEventListener("error", () => {
      noPictureUntil = Date.now() + 10_000; // asks again then
      showCamera();
    });
  }
}

function markPart() {
  $$("#parts button").forEach((button) => button.setAttribute("aria-pressed", button.dataset.part === hands.part));
  layout();
}

/** A dot on the robot: its panel, or the tools for the face. */
function press({ take: part, paint: tab, lights }) {
  if (part) hands.take(part);
  else {
    if (hands.part) hands.take(hands.part);
    paint.open(tab, lights);
    $(".plate").scrollIntoView({ block: "nearest" });
  }
  markPart();
}

/** A click on a dot or on the robot itself takes the part under the pointer; a drag turns the podium. */
function wireStage() {
  const stage = $("#stage");
  let down = null;
  stage.addEventListener("pointerdown", (event) => (down = [event.clientX, event.clientY]));
  stage.addEventListener("pointerup", (event) => {
    if (!down || !podium.ready || page !== "sahne") return;
    if (Math.hypot(event.clientX - down[0], event.clientY - down[1]) > 6) return;
    const dot = spots.near(event);
    if (dot) return press(dot.spot);
    const part = podium.pick(event) || hands.part;
    if (part) hands.take(part);
    markPart();
  });
  stage.addEventListener("pointermove", (event) => {
    if (event.buttons || !podium.ready || page !== "sahne" || event.pointerType === "touch") return;
    const dot = spots.near(event);
    spots.point(dot);
    stage.style.cursor = dot || podium.pick(event) ? "pointer" : "grab";
  });
  stage.addEventListener("pointerleave", () => spots.point(null));
}

function openFromAddress() {
  const name = location.hash.slice(1) || "sahne";
  if (PAGES.includes(name) && name !== page) open(name);
}

async function start() {
  wire();
  live(take, (state, error) => {
    linked = state === "open";
    locked = state === "key";
    if (state === "key") askKey(error);
    if (state === "lost") hands.letGo();
    if (!linked) sheets.kamera.lost();
    showState();
    showLink();
    showCamera();
  });
  setInterval(beat, 250);
  requestAnimationFrame(draw);
  if (!podium) return openFromAddress();
  wireStage();
  layout();
  turnTo("on", true);
  openFromAddress();
  try {
    await podium.load();
    document.body.classList.add("ready");
  } catch (error) {
    console.error(error);
    document.body.classList.add("flat");
  }
  if (page === "sistem") podium.setXray(true);
  return undefined;
}

start();

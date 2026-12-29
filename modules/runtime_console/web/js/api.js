/* Talking to the robot: keys, requests and the live stream. */
import { why } from "./text.js";

const KEYS = { api: "sb_api_key", token: "sb_console_token" }; // shared with the older pages
export const key = (name) => localStorage.getItem(KEYS[name]) || "";

export function setKeys({ api, token }) {
  for (const [name, value] of Object.entries({ api, token })) {
    if (value) localStorage.setItem(KEYS[name], value);
    else localStorage.removeItem(KEYS[name]);
  }
}

/** An address for things that cannot send headers: pictures and the live stream. */
export function withKeys(path) {
  const query = new URLSearchParams();
  if (key("api")) query.set("api_key", key("api"));
  if (key("token")) query.set("token", key("token"));
  const text = query.toString();
  return text ? `${path}${path.includes("?") ? "&" : "?"}${text}` : path;
}

/** The robot does not know this browser. `which`: "api", or "token" for the console's own key. */
export class NeedsKey extends Error {
  constructor(which) {
    super(key(which) ? "Bu anahtar doğru değil." : "Robot bu tarayıcıyı tanımıyor.");
    this.which = which;
  }
}

/** The answer as it is, also when the robot says that something is wrong. */
export async function ask(path, body, method = body === undefined ? "GET" : "POST") {
  const headers = { "Content-Type": "application/json" };
  if (key("api")) headers["X-API-Key"] = key("api");
  if (key("token")) headers["X-Auth-Token"] = key("token");
  const answer = await fetch(path, { method, headers, body: body === undefined ? undefined : JSON.stringify(body) });
  const data = await answer.json().catch(() => ({}));
  if (answer.status === 401) throw new NeedsKey(data.detail ? "token" : "api"); // the gateway's refusal has no detail
  if (!answer.ok) throw new Error(why(typeof data.detail === "string" ? data.detail : data.error) || `Robot ${answer.status} döndürdü.`);
  return data;
}

/** Does something on the robot; an answer with `ok: false` is an error too. */
export async function call(path, body, method) {
  const data = await ask(path, body, method);
  if (data && data.ok === false) throw new Error(why(data.error || data.reason) || "Robot bunu yapamadı.");
  return data;
}

/** One order for the board. It is built and checked by the robot, see contract.py. */
export const order = (action, values = {}) => call("/runtime_console/hardware/action", { action, ...values });

/** The live picture of the robot. `onState` hears "open", "lost" or "key". */
export function live(onPicture, onState) {
  let source = null;
  let again = 0;
  const close = () => {
    clearTimeout(again);
    source?.close();
    source = null;
  };
  const open = async () => {
    close();
    try {
      onPicture(await ask("/runtime_console/stage"));
    } catch (error) {
      if (error instanceof NeedsKey) return onState("key", error);
      onState("lost");
      again = setTimeout(open, 2000);
      return undefined;
    }
    source = new EventSource(withKeys("/runtime_console/stage/stream"));
    source.onopen = () => onState("open");
    source.onmessage = (event) => onPicture(JSON.parse(event.data));
    source.onerror = () => {
      close();
      onState("lost");
      again = setTimeout(open, 2000);
    };
    return undefined;
  };
  document.addEventListener("visibilitychange", () => (document.hidden ? close() : open()));
  open();
  return open;
}

/* Small helpers for words and numbers on the page. */
const SIGNS = { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" };
export const esc = (text) => String(text ?? "").replace(/[&<>"]/g, (sign) => SIGNS[sign]);
export const capital = (text) => text.charAt(0).toLocaleUpperCase("tr") + text.slice(1);
export const seconds = (value) => `${value.toFixed(1).replace(".", ",")} sn`;
export const rgb = (hex) => [1, 3, 5].map((i) => parseInt(hex.slice(i, i + 2), 16));

const STEPS = [["day", 86400], ["hour", 3600], ["minute", 60]];
const distance = new Intl.RelativeTimeFormat("tr", { numeric: "auto" });
/** "3 saat önce", "dün"; nothing when nobody knows. */
export function ago(at) {
  if (!at) return "";
  const past = Date.now() / 1000 - at;
  const [unit, size] = STEPS.find(([, step]) => past >= step) || [];
  return unit ? distance.format(-Math.floor(past / size), unit) : "az önce";
}

/** Draws only what is different, so that the focus and the place in a list stay. */
export function put(node, html) {
  if (node.drawn === html) return;
  node.innerHTML = node.drawn = html;
}

/* Short codes of the robot's modules, for people. */
const WHY = {
  camera_unavailable: "Kamera görüntüsü yok.", camera_disabled: "Kamera ayarlardan kapatılmış.", no_picture: "Kamera görüntüsü yok.",
  no_frame_available: "Kamera görüntüsü yok.", dark: "Ortam çok karanlık.", busy: "Şu an başka bir şey arıyor.",
  imx500_unavailable: "Yapay zekâ kamerası yok; hedef seçilemiyor.", ocr_mode_disabled: "Yazı okuma ayarlardan kapatılmış.",
  person_not_visible: "Bu kişi şu an kamerada görünmüyor.", "Vision processor not initialized": "Görme modülü çalışmıyor.",
  "object finder not available": "Eşya arama çalışmıyor.", "display service unavailable": "Robotun ekranı kapalı.",
  stt_unavailable: "Yazıya çevirme hazır değil; robot dinleyemiyor.", place_not_found: "Bu yere giden yol öğretilmemiş.",
  base_motion_disabled: "Paletlerle yer değiştirme ayarlardan kapalı; robot yerinde kaldı.",
  clearance_blocked: "Önünde engel var, gitmedi.", ultrasonic_unavailable: "Mesafe ölçülemiyor, bu yüzden gitmedi.",
  motion_plan_missing: "Bu yere giden yol öğretilmemiş.", no_owner_learned: "Robota sahibi henüz öğretilmemiş.",
  safe_navigation_unavailable: "Yer bulma çalışmıyor.", topomap_unavailable: "Yer bulma çalışmıyor.",
  admin_required: "Bu ayar yalnız robotun çalıştığı bilgisayardan değiştirilir.",
  "unknown light": "Robotta böyle bir ışık yok.", "unknown colour": "Bu renk anlaşılmadı.", "unknown face": "Robot bu yüzü bilmiyor.",
  "display is switched off": "Göz ekranı ayarlardan kapatılmış.", "engine not started": "Göz ekranı çalışmıyor.",
  "somebody asked for this light": "Işıklar sizin seçtiğiniz renkte; önce duruma göreye dönün.",
  "the robot is listening or talking": "Robot konuşurken ışığını kendisi kullanıyor.",
  client_missing: "Robotun gövdesine ulaşılamıyor.", "Not Found": "Bu modül çalışmıyor.",
};
export const why = (code) => WHY[code] || code;

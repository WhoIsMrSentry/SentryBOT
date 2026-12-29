/* Where every part of the robot sits. The page "Sistem" names them all, "Sahne" puts a dot on those within reach. */

// at: place in the CAD file, on: the joint it moves with, pair: the second one of the same kind, side: its column on "Sistem"
export const PARTS = [
  { key: "brows", side: "L", module: "yuz", name: "Kaş ışıkları (NeoPixel)", about: "23 ışık: kaşlarda 8 + 8, halkada 7", at: [503, -21, 82.5], pair: [503, 70, 82.5], on: "head" },
  { key: "eyes", side: "L", module: "yuz", name: "Göz ekranı (OLED)", about: "128 × 64 nokta, alında", at: [502, 24.8, 76], on: "head" },
  { key: "camera", side: "L", module: "gorme", name: "Kamera", about: "alında, gözlerin altında", at: [506, 24.8, 40], on: "head" },
  { key: "pi", side: "L", module: "sistem", name: "Raspberry Pi 5 ve ses kartı", about: "başın içinde", at: [430, 25, 45], on: "head" },
  { key: "rfid", side: "L", module: "sistem", name: "Kart okuyucu (RFID)", about: "gövdenin önünde", at: [518, 10, -135] },
  { key: "sonar", side: "L", module: "hareket", name: "Mesafe sensörü", about: "önündeki boşluğu ölçer", at: [520, 10, -186] },
  { key: "lasers", side: "L", module: "hareket", name: "Lazerler", about: "iki tane, kart okuyucunun altında", at: [529, -20, -198], pair: [529, 69.5, -198] },
  { key: "ears", side: "R", module: "hareket", name: "Kulak motorları", about: "Pi'den sürülür", at: [330, 118, 50], pair: [330, -68, 50], on: "head" },
  { key: "pan", side: "R", module: "hareket", name: "Pan servosu", about: "MG996R, başı sağa sola çevirir", at: [395, 36, -12], on: "neck" },
  { key: "tilt", side: "R", module: "hareket", name: "Tilt servosu", about: "MG996R, boynu eğer", at: [440, 46, -66] },
  { key: "ir", side: "R", module: "hareket", name: "Kumanda alıcısı (IR)", about: "gövdenin üstünde, önde", at: [500, 25, -78] },
  { key: "board", side: "R", module: "hareket", name: "Ana kart (ESP32-S3)", about: "gövdenin içinde", at: [384, 39, -125] },
  { key: "fan", side: "R", module: "hareket", name: "Fan", about: "gövdenin arkasında, içini soğutur", at: [344, 24.8, -138.5] },
  { key: "lcd", side: "R", module: "hareket", name: "20×4 ekran", about: "karında, kumanda menüsü de burada", at: [525, 66, -234] },
  { key: "tracks", side: "R", module: "hareket", name: "Palet motorları", about: "iki NEMA17, dişli kutulu", at: [430, 153, -391] },
];
const named = Object.fromEntries(PARTS.map((part) => [part.key, part]));
export const placeOf = (key) => named[key];

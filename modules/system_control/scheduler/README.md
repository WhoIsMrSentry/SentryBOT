# Zamanlayıcı

Üç işi var: robotun düzenli denetimlerini yapmak, verdiği sözü zamanında söylemek (hatırlatma, alarm, zamanlayıcı) ve beklediği şey olunca haber vermek ya da bir iş yapmak ("biri gelirse haber ver", "Ayşe gelince ışığı yak").

## Hatırlatmalar

"10 dakika sonra çayı hatırlat", "yarın 7 buçukta uyandır", "her gün 9'da ilacımı söyle". Dil modeli `set_reminder`, `list_reminders` ve `cancel_reminder` araçlarını kullanır.

- Zamanı gelince ışıklar ve gözler dikkat çeker, kart kısa bir melodi çalar, robot cümleyi söyler.
- O sırada biri konuşuyorsa bekler ve yeniden dener. Sessiz saatlerde de söyler.
- Tek seferlik olanlar `data/scheduler_jobs.json` içinde durur (git'e girmez). Robot kapalıyken zamanı geçen, açılışta "şu saatte hatırlatacaktım" diye söylenir. Her gün tekrarlanan için bu yapılmaz, ertesi güne kalır.
- Aynı söz aynı dakikaya iki kez kurulmaz.

| Adres | İş |
|---|---|
| `GET /scheduler/reminders` | Kurulu olanlar |
| `POST /scheduler/reminders` | `{"text": "...", "in_minutes": 10}` ya da `{"text": "...", "at": "07:30", "day": "tomorrow", "every_day": false}` |
| `DELETE /scheduler/reminders?which=çay` | Numarasıyla ya da sözüyle iptal; `all` hepsini siler |

Cümleler, ses ve en çok kaç hatırlatma tutulacağı [config/config.yml](config/config.yml) içindeki `reminders` bölümündedir.

"Her sabah sekizde hava durumunu söyle" gibi bir soruysa robot cümleyi tekrarlamaz, o andaki cevabı söyler (hava, saat, tarih, pil).

## Süren görevler

"Biri gelirse haber ver", "Ayşe gelince ona anahtar masada de", "anahtarımı görürsen söyle", "pilin yüzde 30'un altına düşerse uyar", "herkes gidince ışıkları kapat". Dil modeli `tell_when` ve `stop_telling` araçlarını kullanır. "Olunca şunu yap" cümlesi açıkça anlaşılırsa görev modele sorulmadan kurulur.

| Olay (`event`) | Ne zaman olur |
|---|---|
| `comes` | Biri, adı bilinen biri ya da bir yabancı kameranın önüne gelince. Zaten orada duran ve başını çevirip dönen kişi sayılmaz |
| `leaves` | Kişi bir süre görülmeyince |
| `thing_seen` | Eşya, görev kurulduktan sonra görülünce |
| `battery_low` | Pil verilen yüzdeye inince |

- Görev bir kez çalışır ve biter. "Her geldiğinde" denirse sürer. 30 gün sonra kendiliğinden silinir; "saat sekize kadar" gibi bir son da verilebilir.
- Görevler yeniden başlatmada kaybolmaz.
- Kendi başına yapabildikleri: ışık, baş yönü, dans, numara, melodi, ses ayarı; hava, saat, tarih ve pil söylemek. "Haber ver ve ışığı yak" ikisini de yapar.
- **Robot kendiliğinden yürümez.** "Biri gelince ileri git", lazer, kapanma ve takip geri çevrilir. Olaya bağlanamayan komutlar `basic_commands.py` içindedir (`_NEVER_LATER`).
- İş yapılınca robot susar. Yapamazsa bunu söyler; ikisi de "son olanlar" listesine yazılır.
- Kamera kapalıyken hiçbir şey tahmin edilmez. Yüzü tanınmayan bir ad için görev kurulmaz, robot bunu söyler.

| Adres | İş |
|---|---|
| `GET /scheduler/watches` | Beklenenler ve son olanlar |
| `POST /scheduler/watches` | `{"event": "comes", "who": "Ayşe", "say": "Hoş geldin!", "do": "ışığı yak", "tell": true, "every_time": false}`; yapılamayacak bir `do` hata verir, cevaptaki `hint` engeli söyler (kamera kapalı gibi) |
| `DELETE /scheduler/watches?which=Ayşe` | Adıyla ya da numarasıyla iptal; `all` hepsini siler |

Süreler, sınırlar ve cümleler `watches` bölümündedir. Robotun gözleri ve elleri `modules/gateway/services/bootstrap_ai.py` içinde bağlanır (`_wire_standing_tasks`).

## Düzenli işler

`config.yml` içindeki `jobs` listesi: `every_s` ile aralık, `at` ile günlük saat, `run_at` ile tek sefer. Türler: `http`, `speak`, `interaction_event`, `diagnostics`, `state_set`, `notify` ([job_types.py](../../common/job_types.py)); `reminder`, `news` ve `watch` bu modülün kendisindedir. Sonuçlar `GET /scheduler/results` adresindedir. Saatlik öz denetim yalnız bakar; mikrofonu ya da kamerayı kendiliğinden açmaz.

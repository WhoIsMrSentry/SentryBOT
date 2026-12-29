# Robot yazılımı: araştırma ve iyileştirme planı (2026-12-25)

Kapsam: Pi tarafındaki yazılım. Otonomluk, yapay zekâ, gerçek zaman, karar verme, canlılık.

**Durum (2026-12-25):** Faz 0-3 onaylandı ve kodlandı, sonuçlar [10](#10-faz-0-ve-1-sonucu), [11](#11-faz-2-sonucu) ve [12. bölümde](#12-faz-3-sonucu). Paketler ve gerçek model denemesi [13](#13-yerel-tanıma-yankı-önleme-ve-gerçek-model), Faz 4 (2026-12-26) [14](#14-faz-4-sonucu), Faz 5 (2026-12-26) [15. bölümde](#15-faz-5-sonucu). Sırada robot üstünde deneme var. Aşağıdaki tablolar düzeltmeden önceki hâli anlatır.

Kanıt türü her satırda yazılı:
- **[Ö]** ölçüldü: gerçek sınıflar ve gerçek ayarlar, bu PC'de, sahte sunucuya karşı çalıştırıldı
- **[K]** kod okunarak doğrulandı
- **[İ]** inceleme ajanının bulgusu (kendi simülasyonu veya okuması); düzeltmeden önce testle tekrar gösterilmeli

Robotun üstünde hiçbir şey ölçülmedi. Pi, ESP Wi-Fi, Google STT ve PC'deki LLM süreleri bilinmiyor.

## 1. Bozuk olanlar (özellik var, sonuç yok)

| # | Sorun | Kanıt | Yer |
|---|---|---|---|
| B1 | **"Dur" tekerlekleri durdurmuyor.** Refleks yalnız `motor.stop` olayı atıyor, onu dinleyen kod yok. "Dur!" sonrası 5,5 s içinde ESP'ye hiçbir durdurma komutu gitmedi. Durma, LLM'in kendi kararına kalıyor | Ö+K | `modules/autonomy/services/spinal_cord_reflex.py:78-138` |
| B2 | **Kısa "Dur!" hiç duyulmuyor.** 0,35 s'den kısa ses gürültü sayılıp siliniyor (0,31 s'lik "Dur!" elendi, "Hayır" 0,38 s geçti) | Ö | `modules/voice/speech/services/recognizer.py:78` |
| B3 | **LLM'in ileri/geri komutunda süre sınırı yok.** `ttl_ms` gönderilmiyor; firmware bunu "yeni komuta kadar sür" sayıyor. Firmware engel kaçınması varsayılan açık, tek koruma o | K | `modules/agent_core/services/agent_handlers.py:312-314` |
| B4 | **Kafa hareketi motora ulaşmıyor.** Onaylanan hareket aynı hakemden ikinci kez geçiyor ve reddediliyor: 20 takip komutu, 19 onay, ESP'ye 0. Yüz takibi, sese dönme, `move_head` etkileniyor; hata yutulduğu için "ok" dönüyor | Ö | `modules/vlm_bridge/services/head_control_arbiter.py:99-110`, `modules/arduino_serial/xArduinoSerialService.py:354` |
| B5 | Tek seferlik kafa hareketi yarım kalıyor: 90→120 isteği 105 olarak gidiyor | Ö | `head_control_arbiter.py:179` |
| B6 | `head_move` ve `look_around` yanlış biçimde gönderiliyor (gövde JSON, uç sorgu parametresi istiyor) → 422 | K | `agent_handlers.py:76-83,134`, `modules/vlm_bridge/api/control.py:12` |
| B7 | **Araç kullanan cevabın sonu söylenmiyor.** "Let me check my sensors." seslendi, asıl cevap metinde kaldı | Ö | `modules/agent_core/services/agent_turn.py:301-305` |
| B8 | **İçinde insan olan sahne açıklaması atılıyor.** İstem `appearance` istiyor, sınıf bu alanı reddediyor, hata yalnız debug'da | Ö+K | `modules/vlm_bridge/services/processor_vlm.py:459,478` |
| B9 | **"Mutlu ol" nötr gösteriyor.** `str(Emotion.JOY)` = `"Emotion.JOY"`, sözlük bunu nötre çeviriyor | Ö | `modules/autonomy/services/brain_parts/emotion_sync.py:72-77,186` |
| B10 | Kulaklar 4 hareketi tanımıyor (`attend/happy/alert/sleep`) | K | `modules/expression/piservo/services/runner.py:216-234` |
| B11 | B10'daki hata yüzünden ışık ve yüz "konuşuyor"da takılı kalabiliyor | İ | `modules/expression/semantic/services/output_bridge.py:82-95` |
| B12 | **Pil hep %100.** Değer hiç güncellenmiyor, robot sorulunca "Battery: 100%" diyor | Ö+K | `modules/agent_core/services/world_state.py:23` |
| B13 | LLM'e verilen sahnenin yaşı denetlenmiyor, çok eski görüntüyü "şu an görüyorum" diye anlatabilir | K | `world_state.py:52-70` |

## 2. Gerçek zaman

| # | Sorun | Kanıt |
|---|---|---|
| R1 | **Beyin konuşma sırasında donabiliyor.** Cümleyi beynin kendi yoklaması yakalarsa cevap beyin döngüsünde üretiliyor: LLM 6-8 s sürerken duyular ve refleksler 12-13,6 s durdu. LLM hiç dönmeyince 25 s boyunca ses de tepki de yok | Ö |
| R2 | Kendiliğinden konuşma cümlesi de aynı döngüde bekleniyor (45 s sınır) | İ |
| R3 | Döngü 0,5 s uyuyor, en iyi 1,85 Hz. Servisler 60 ms'ye yavaşlayınca 1,3 Hz ve tur başına 252 ms. Tur başına 5-7 iç HTTP isteği | Ö |
| R4 | **Tek meşgul iş parçacığı tüm iç çağrıları yavaşlatıyor.** Linux'ta 0,3 → 11 ms, üç iş parçacığıyla 32 ms. Geçiş aralığı 0,5 ms yapılınca 1,5 ve 2,9 ms. Kamera, ses, ONNX ve LLM akışı aynı Python sürecinde | Ö (WSL, basit sunucu) |
| R5 | **Söz sonu sabit sessizlikle bulunuyor (0,35 s).** 0,4-0,5 s duraklayınca cümle 2-3 parçaya bölünüyor ve her parça önceki cevabı iptal ediyor | Ö |
| R6 | **Oda sesi eşiği geçince robot sağırlaşıyor.** Ortalama gürültü 120'de sorun yok, 140'ta söz bitiminden 13,7 s sonra gönderiyor. Fan ve motor sesi için risk büyük | Ö |
| R7 | Tanıma akışlı değil: cümle bitince Google'a iki dilde gönderiliyor, yavaş olan bekleniyor. İnternet yoksa robot sağır | K |
| R8 | Aynı metin tekrarlanınca refleks ikinci kez çalışmıyor | K |

## 3. Yapay zekâ

| # | Sorun | Kanıt |
|---|---|---|
| Y1 | **Türkçe konuşma Google Çeviri'den geçiyor**: soru ve önceki cevap TR→EN, cevabın her cümlesi EN→TR. Ek gecikme (çağrı başına 2,5 s sınır), anlam kaybı, ev içi konuşma dışarı gidiyor. Google düşerse İngilizce metin okunur | Ö+K (`config/agent.yaml:51-60`) |
| Y2 | **Sohbette düşünme modu açık** (`think: true`), 2048 belirteç sınırı. İlk sözden önce uzun sessizlik | Ö |
| Y3 | **Her soruya 45 araç tanımı ekleniyor** (18.794 karakter; sistem metni 4.474). Küçük model için hem yavaş hem yanlış araç seçme sebebi | Ö |
| Y4 | Beklerken ses çıkmıyor: konuşma turunda "hızlı yol" hep açık, dolgu sözü hiç söylenmiyor | K (`agent.py:649,720`) |
| Y5 | Her turdan sonra hafıza çıkarma LLM'e kullanıcıyla aynı öncelikte gidiyor, sonraki soruyu bekletebiliyor | K (öncelik), İ (bekletme) |
| Y6 | Söz kesilince yeni soru 1,5 s kilit bekleyip sessizce düşebiliyor | İ |
| Y7 | Model, araç sonuçlarını sonraki turda hatırlamıyor; hafıza özeti hiç eklenmiyor | İ |
| İyi | System 1 hızlı ve çoğunlukla doğru: ilk çağrı dışında ≤7 ms (PC). "Dur", "ışıkları kapat", "sola bak" doğru. "Yangın var" ise ışık modülüne gidiyor | Ö |

## 4. Karar verme ve otonomluk

| # | Sorun | Kanıt |
|---|---|---|
| O1 | **Görme ve duyma, hedef seçen beyne hiç ulaşmıyor.** İki besleme ucu var, çağıran yok | K |
| O2 | **Güvenlik ölçeği ters.** "Güvende = 100" değeri tehlike sayılıyor, sakin robotun ilk hedefi "dur ve gözle" oluyor | İ (simülasyon); eşik K |
| O3 | Hedef hakkı ~20 s'de tükeniyor, sonra 15 dakikanın çoğu boş | İ (simülasyon) |
| O4 | **Sahibi odadayken 25 s'de bir "Hoş geldin".** Selam bekleme süresi 15 s, kişi süresi 25 s. 30 dakikada 72 kez | K (süreler), İ (sayı) |
| O5 | Gündüz "uyku" modunda her turda uyanıp "Günaydın" sahnesi | K, İ (20/20 tur) |
| O6 | Ruh hâli saat gibi: yalnızken 2 dk'da üzgün, 17 dk'da enerji 0; sosyal ihtiyaç ters işliyor | İ (simülasyon) |
| O7 | Kural katmanı bir eylemi yasaklasa da çalıştırılan plan eski hâli | K (`companion_execution_loop.py:392-397`), İ |
| O8 | Yaklaşık 10 ayrı tetikleyici yarışıyor, ortak karar verici yok | İ |
| O9 | Öğrenme "istek başarılı" sonucunu ödül sayıyor, insanın tepkisini değil | İ |
| O10 | Tekerlek kendi kararıyla hiç dönmüyor (ayar kapalı). Bu şimdilik doğru: yürütücü yolda tek bir mesafe okuması yapıyor | K (ayar), İ |

## 5. Canlılık

| # | Sorun | Kanıt |
|---|---|---|
| C1 | Kişi görününce ona bakmıyor; takip yalnız istenince başlıyor (ve B4 yüzünden çalışmıyor) | İ |
| C2 | Takip hesabı kafanın o anki açısını kullanmıyor, kişi kenardayken salınım yapar. Hedef kaybolunca donup kalıyor | K |
| C3 | Boşta kafa sabit bir sinüs (~±5,6°, 4,5 s), tam derece adımlı; sağa sola bakınma yok | K+İ |
| C4 | Konuşurken ağız/ışık sesi izlemiyor, OLED "düşünüyor" yüzünde | İ |
| C5 | OLED gözleri kafayı ya da yüzü izlemiyor (`set_gaze` yalnız testlerde) | İ |
| C6 | Işık efektlerinin çoğu "eye" modu yüzünden reddediliyor | İ |

## 6. Neden fark edilmedi

- 888 `except Exception:` bloğunun 441'i doğrudan `pass`. Hatalar görünmüyor.
- Testler "olay gönderildi" diyor, "motor komutu çıktı" demiyor (B1). Hakem sahte geri çağrıyla test edilmiş (B4).
- Aynı ayar birden çok yerde; bazı dosyalar (`agent_core/config/config.yml`, `vlm_bridge/config/config.yml`, `loop_interval_ms`) hiç okunmuyor **[İ]**.

## 7. Dış kaynaklar

| Konu | Bulgu | Robot için sonuç |
|---|---|---|
| [Konuşma sırası, 10 dil](https://pmc.ncbi.nlm.nih.gov/articles/PMC2705608) | İnsanlar cevap arasını çok kısa tutuyor; diller arası fark ortalamadan en çok ~250 ms | İlk **tepki** 0,5 s altında olmalı (bakış, ışık, kulak) |
| [LLM'li sanal karakterler](https://arxiv.org/html/2507.22352v1) | ~4 s üstü gecikme deneyimi bozuyor, doğal dolgular algıyı iyileştiriyor (VR, robot değil) | Ses ~1 s'de çıkmazsa kısa dolgu |
| [Robotla sıra alma, 39 kişi](https://arxiv.org/html/2501.08946v1) | Sürekli sıra modeli, sabit sessizliğe göre medyan yanıtı 2,7'den 1,5 s'ye, söz kesmeyi %16,6'dan %6,9'a indirmiş (sayılar özetten) | R5 için model tabanlı söz sonu |
| [Smart Turn v3](https://www.daily.co/blog/announcing-smart-turn-v3-with-cpu-inference-in-just-12ms/) | 8 MB, Türkçe dahil 23 dil, işlemcide 12-60 ms, BSD-2; 200 ms sessizlik + Silero VAD ile | R5 ve R6 için ilk aday; Türkçe başarısını kendimiz ölçmeliyiz |
| [seda-v0.1](https://huggingface.co/atasoglu/seda-v0.1) | Akışlı Türkçe tanıma, Apache-2.0, FLEURS hata %11,5-15, tek çekirdekte gerçek zamanın ~%3'ü, uzak mikrofon ölçülmemiş | R7 için yerel aday |
| [Ollama önbelleği](https://leanpub.com/read/ollama/prompt-caching) | Yalnız birebir aynı baş kısmı yeniden kullanıyor | Saat ve durum sona alınmalı |

Pi 5 için ölçülmüş yankı önleme (AEC) kaynağı bulunamadı; robotta denenmeli.

## 8. Plan

Sıradaki fazlar (6-10) ayrı dosyada: [modül taraması ve plan](MODUL_TARAMASI_VE_PLAN.md).

Her adım: önce hatayı gösteren test, sonra düzeltme. Donanım yerine sahte ESP ve sahte ağ geçidi kullanılır.

**Faz 0 — Ölçüm düzeneği.** Bu araştırmadaki sahte sunucu testi depoya alınır: döngü hızı, donma süresi, söz sonu, "dur → motor komutu" süresi. Robotta her turun aşama süreleri kaydedilir. Sınır aşılırsa test kırılır.

**Faz 1 — Bozukları onar.** B1-B13, O2, O4, O5, O7, R8.
- "Dur": metin gelir gelmez, LLM'den önce `build_drive_cmd(0)`; sürüş komutuna her zaman `ttl_ms`.
- Kafa: tek hakem geçişi, tek pan+tilt komutu, yumuşatma yalnız sürekli takipte, kafa açısına göre takip.
- Yutulan hatalar için sayaç ve uyarı.
- *Kabul:* "Dur" metninden motor komutuna 100 ms altı; 20 takip komutunun hepsi sahte ESP'de.

**Faz 2 — Gerçek zaman omurgası.** R1-R4.
- Olay kuyruğu: ses, kişi, mesafe gelince beyin uyanır; yoklama kalkar.
- LLM, animasyon ve hafıza işçi iş parçacığında; beyin döngüsü hiçbir çağrıyı beklemez.
- Aynı süreçteki modüller doğrudan çağrılır, HTTP yalnız dışarıya. Geçiş aralığı 0,5 ms.
- *Kabul:* LLM 40 s yanıt vermese de döngü 10 Hz ve üstü, en uzun boşluk 200 ms altı.

**Faz 3 — Akıcı konuşma.** R5-R7, Y1-Y7.
- Silero VAD + Smart Turn; cümle tamamlanmadıysa bekler, tamamsa hemen geçer.
- Yerel akışlı tanıma, Google yedek. Kısmi metinle kafa ve kulak konuşurken tepki verir.
- Sohbette düşünme kapalı, soruya göre 8-12 araç, durum bilgisi istemin sonunda.
- ~1 s'de ses yoksa kısa dolgu; sonraki cümle önceden seslendirilir; yankı önleme denemesi.
- Çeviri köprüsü: doğrudan Türkçe ile yan yana denenir.
- *Hedef:* ilk tepki 0,5 s, ilk söz 2 s altı (robotta ölçülecek).

**Faz 4 — Tek karar verici.**
- Bütün istekler (konuş, bak, selamla, dinlen) tek listede puanlanır: ihtiyaç + gerçek algı + yenilik − tekrar − rahatsızlık. Öncelik ve kesme kuralı tek yerde.
- İhtiyaçlar algıdan beslenir. LLM yavaş danışman: öneri verir, döngüyü tutmaz.
- Öğrenme insanın tepkisine bağlanır (cevap verdi, güldü, "sus" dedi).
- Ulaşılamayan kod listelenip onayla silinir.
- *Kabul:* 30 dakikalık benzetimde aynı selam en çok bir kez, ardışık aynı davranış yok.

**Faz 5 — Canlılık.** C1-C6.
- Kişiye yumuşak bakış, arada gözünü kaçırma; OLED gözü önce, kafa sonra döner.
- Boşta gürültü tabanlı hareket ve rastgele bakınma, ivme sınırı.
- Sesin gerçek zarfıyla ağız ve ışık. Işığın tek sahibi olur.

Tekerleklerin kendi kararıyla dönmesi bu planda yok: önce Faz 1-2 ve robot üstünde güvenlik testi.

## 9. Karar bekleyenler

1. ~~Çeviri köprüsü (Y1)~~: 2026-12-25'te doğrudan Türkçe seçildi, sonuç 13. bölümde.
2. ~~Yeni paketler (Faz 3)~~: izin verildi, sonuç 13. bölümde.
3. Kafa yön testi: tezgâhta bakılmalı (bkz. 10. bölüm, masa denemesi).
4. ~~Ulaşılamayan kod~~: 2026-12-26'da onayla silindi. Yarım kalmış özellikler [listede](ULASILAMAYAN_KOD.md) duruyor.

## 10. Faz 0 ve 1 sonucu

Hepsi bu PC'de, sahte robot sunucusuna karşı denendi. **Robotun üstünde hiçbiri denenmedi.**

**Faz 0:** `tests/realtime/` gerçek beyni ve gerçek ayarları sahte ağ geçidi, ESP ve LLM ile çalıştırır. İnternete çıkış kapalıdır. LLM yavaşken döngünün donması (R1) "beklenen hata" olarak işaretli; Faz 2'de bu işaret kalktı (11. bölüm). Robotta aşama sürelerini kaydetmek de Faz 2'de geldi.

| # | Yapılan |
|---|---|
| B1, R8 | "Dur" metni gelince LLM beklenmeden `drive 0` gider, tekrarlanınca yine gider. Sahte ESP'ye varış 1-62 ms (12 deneme, bu PC) |
| B2 | En kısa ses sınırı 0,35 → 0,15 s (`speech.recognition.min_speech_sec`) |
| B3 | Pi'den giden her sürüş komutunda süre sınırı var (0,1-5 s) |
| B4, B5 | Kafa hareketi hakemden bir kez geçer. 20 takip komutunun 20'si sahte ESP'ye ulaştı; tek seferlik hareket tam hedefe gider |
| C2 | Takip, kafanın o anki tahmini açısını kullanır. Benzetimde 0,05-0,35 s gecikmede oturur, en çok 7° taşar; kişi kaybolunca kafa ortaya döner |
| B6 | `head_move`, `look_around` ve kişiye dönme doğru biçimde gönderilir, reddedilen hareket "oldu" sayılmaz |
| B7 | Araçtan sonraki cevap da söylenir; aynı cümle ikinci kez söylenmez |
| B8 | İnsan içeren sahne açıklaması saklanır |
| B9 | "Mutlu ol" ışık ve yüze `joy` olarak gider |
| B10, B11 | Kulaklar dört hareketi de bilir. Her çıkış ayrı izlenir; biri hata verince ötekiler takılı kalmaz |
| B12 | Pil, güç kartı ölçene kadar "unknown"; ölçünce gerçek yüzde |
| B13 | 45 s'den eski sahne LLM'e verilmez, yenisi yaşıyla verilir |
| O2 | Güvenlik puanı riske çevrilir; yalnız gerçekten tehlike varsa "dur ve gözle" |
| O4 | Karşılama yalnız 5 dakikadan uzun yokluktan sonra (`vision_hooks.greet_absence_s`) |
| O5 | "Uyku" modu saatten üstündür, bir kez uyur, mod değişince bir kez uyanır. Bakım ve duraklatma modunda robot kendiliğinden hareket etmez |
| O7 | Kuralın yasakladığı eylem çalıştırılan plandan da çıkar |
| Hata sayacı | Onarılan yollarda yutulan hata sayılır ve uyarı yazar: `/status` → `failures`. Geri kalan yüzlerce sessiz `except` duruyor |

**Onarırken çıkan ek hatalar (düzeltildi):**
- Sahne açıklaması "Dur!" cümlesine ekleniyordu; cümle uzayınca acil durum kuralı hiç çalışmıyordu. Kameradaki bir yazı sahte acil durum da başlatabilirdi.
- Kafa takibi her harekette `drive 0` da yolluyor, tekerlekleri durduruyordu.
- ESP bağlantısı koptuğunda 120 s boyunca durdurma komutu da denenmiyordu.
- Hemen tekrarlanan "Dur!" (2 s içinde) çift teslim sayılıp atılıyordu.
- `look_around` adımları arasında bekleme yoktu, kafa yalnız son noktaya gidiyordu.

**Görülen ama bu fazda olmayan:** O3 doğrulandı. 15 dakikalık boş bekleme benzetiminde 180 turun 177'sinde hedef yok; düzeltmeden önce de 175'ti (Faz 4).

**Masa denemesinde bakılacaklar:**
1. Kafa yönü. Görme kodu "sağ = pan artar" sayar, LLM araç tanımı "0 = sağ" der. Yanlışsa `config/agent.yaml` → `follow.invert_pan` / `invert_tilt`.
2. Kamera kafada mı, gövdede mi: `follow.camera_on_head` (şimdi `true` varsayılıyor).
3. Tekerlek takozdayken sesli "dur" ve LLM'in "ileri git" komutunun süre sonunda durması.
4. 0,15 s sınırıyla tık sesi ya da motor gürültüsü konuşma sanılıyor mu.

## 11. Faz 2 sonucu

Yine yalnız bu PC'de, sahte robot sunucusuna karşı denendi. **Robotun üstünde denenmedi**; Pi 5 daha yavaş olduğu için sayılar orada farklı çıkar.

LLM 40 s yanıt vermezken, servisler 20 ms gecikmeliyken (durum başına ~4 s ölçüm). Yeni sütunlar 0,08 s vuruşla ölçüldü; ayar sonradan 0,05 s yapıldı, kabul testleri bu ayarla da geçti:

| Durum | Önce: en uzun tur | Sonra: döngü hızı | Sonra: en uzun boşluk |
|---|---|---|---|
| Boşta | 376 ms | 10,7 Hz | 95 ms |
| Yalnız kalınca konuşma | 503 ms | 10,8 Hz | 98 ms |
| Ses duyunca | 628 ms | 10,4 Hz | 164 ms |
| Sahibi görünce | 1277 ms | 10,8 Hz | 96 ms |
| Misafir görünce | 1482 ms | 10,7 Hz | 96 ms |
| Uykuya geçerken | 2426 ms | 10,7 Hz | 96 ms |
| Soru sorulunca | 2443 ms | 10,7 Hz | 95 ms |

"Önce" sütunu LLM yalnız 2 s gecikmeliyken ölçüldü; 40 s asılı kalsaydı o turlar daha da uzardı.

- "Dur" (LLM asılıyken, 10 deneme): sahte ESP'ye 2-4 ms.
- Kamera olayından kişinin fark edilmesine: 9 ms. Önceden bir sonraki yoklama beklenirdi (en çok 5 s).

| # | Yapılan |
|---|---|
| R1 | Her söz kendi iş parçacığında yanıtlanır. `/autonomy/speech` hemen döner. Yanıt asılıyken yeni söz işlenir |
| R2 | Selam, kendiliğinden konuşma ve hedefler arka plan şeritlerinde. Kısa cümle için LLM süresi 45 → 6 s; geç kalan ya da araya konuşma giren cümle söylenmez |
| R3 | Döngü 0,05 s'de bir atar, 0,5 s'de bir ya da olay gelince düşünür. Dinleme ve bakma kendi iş parçacığında. Döngünün yaptığı istek sayısı 0 |
| R4 | Beynin 9 sık ucu aynı süreçte doğrudan çağrılır. Geçiş aralığı 0,5 ms (`gateway` → `runtime.thread_switch_interval_ms`) |
| Ölçüm | `/autonomy/state` → `telemetry`: döngü hızı, en uzun boşluk, bekleyen işler, son konuşmanın aşama süreleri. Her konuşma sonunda log satırı |

**Onarırken çıkan ek hatalar (düzeltildi):**
- "Beni takip et", engellenen istek ve bağlantısız yanıttan sonra robot kendini hâlâ konuşuyor sanıyordu; sonraki söze kadar kendiliğinden hiçbir şey yapmıyordu.
- Adımlı bir hareket planı "Dur" sözünden sonra sıradaki adıma geçebiliyordu. Artık durur ve 5 s yeni plan başlatmaz (`topomap_motion.hold_after_stop_s`).
- Söz, beyinden önce ekrana alt yazı olarak gidiyor, "dur" en çok 0,2 s gecikiyordu.

**HTTP'de kalanlar:** ses çıkışı, ışık, OLED, kulak, animasyon ve LLM sohbet uçları. Şeritlerden çağrıldıkları için döngüyü bekletmezler.

**Masa denemesinde bakılacaklar (10. bölüme ek):**
1. `/autonomy/state` → `telemetry.loop`: Pi 5'te `hz` 10'un üstünde, `longest_gap_ms` 200'ün altında mı.
2. `telemetry.last_turn_ms`: sözün bitişinden `audio.play_start` aşamasına kaç ms geçiyor (Faz 3'ün başlangıç sayısı).
3. `/status` → `failures` içinde "brain loop waited for a service" var mı; varsa döngüde gözden kaçan bir çağrı kalmıştır.

## 12. Faz 3 sonucu

Yalnız bu PC'de, sahte robot sunucusuna karşı denendi. **Robotun üstünde denenmedi.** Bu bölüm yazılırken Ollama kapalıydı (gerçek süreler 13. bölümde); aşağıdaki "ilk söz" sayısında LLM anında cevap veriyor sayıldı.

Mikrofondan hoparlöre bütün zincir (`tests/realtime/test_microphone_to_voice.py`; tanıma 0,4 s sayıldı):

| Ne | Süre |
|---|---|
| Ses başladı → kulak sese döner, yüz ve ışık "dinliyor" olur | 0,16 s (Silero ile ~0,25 s) |
| Söz bitti → soru LLM'e gider | 0,83 s |
| Söz bitti → ilk cümle seslendirmeye gider | 0,84 s + LLM süresi |

| # | Önce | Şimdi |
|---|---|---|
| R5 | 0,35 s susunca cümle bitmiş sayılıyordu | Karar sözcüklere göre: "dur" hemen, biten cümle 0,6 s, "... olursa ve" 1,4 s sessizlikte biter. Araya giren duraklama cümleyi bölmez |
| R6 | Oda sesi eşiği geçince robot sağırlaşıyordu | Sesi Silero (sinir ağı) ayırır; dosyası yoksa ses şiddeti, odanın gürültüsüne göre ölçülür. Oda gürültüsü denemelerinde konuşma sandığı ses olmadı; 60 "Dur"un 60'ı duyuldu (sentetik ses) |
| R7 | Metin beklenirken mikrofon okunmuyordu, yavaş dil bekleniyordu | Metin ayrı iş parçacığında alınır, dinleme sürer. Türkçe metin açıksa İngilizce beklenmez, değilse en çok 0,4 s |
| R7 | İnternet yoksa sağır | Yerel Türkçe tanıma var (13. bölüm) |
| Y2 | Sohbette düşünme açık | Kapalı (`llm.chat_think`); kod yazma rolünde açık |
| Y3 | Her soruya 45 araç, ~19.600 karakter | Soruya göre en çok 12 araç; örnek soruda 7 araç, ~3.800 karakter. Eksik aracı model `find_tool` ile ister |
| Y3 | Durum bilgisi istemin başında, her soruda değişiyordu | Son mesajda; istemin başı aynı kaldığı için Ollama önceki hesabını yeniden kullanabilir |
| Y4 | Beklerken sessizlik | Söz bittikten 1 s sonra ses yoksa kısa dolgu; sıradaki cümle önceden seslendirilir |
| Y5 | Hafıza işi soruyla aynı öncelikte | Konuşma 45 s durunca, düşük öncelikle ve toplu |
| Y6 | Söz kesilince yeni soru düşebiliyordu | Kişinin sorusu hiç düşmez; kesilen cevap 20 ms içinde bırakır |
| Y7 | Araç sonucu ve hafıza özeti unutuluyordu | İkisi de sonraki soruda modele gider |
| Y1 | Google Çeviri köprüsü | Kapalı, model doğrudan Türkçe konuşur (13. bölüm) |

**Onarırken çıkan ek hatalar (düzeltildi):**
- Robot konuşurken duyduğu her sözü atıyordu, "dur" dahil. Artık "dur" geçer.
- Hafıza birleştirici dünya belleğine hiç yazmıyordu (olmayan bir fonksiyonu çağırıyordu).
- İnsan konuşurken robot kendiliğinden söze girebiliyordu. Artık ses duyduğu sürece bekler.
- Kişi düşünürken kafa eğilirken ortaya dönüyordu; şimdi baktığı yerde eğilir.
- Hiç kullanılmayan ya da çalışmayan kod silindi: `_step_internal`, `build_context`, `_chat_rag_note`, eski `vad.enabled` ve `vad.aggressiveness` ayarları.

**Masa denemesinde bakılacaklar (10 ve 11. bölüme ek):**
1. `/speech/status` → `stt.primary.voice_detector`: `silero` yazmalı. `energy` ise `openwakeword` model dosyasını indirememiştir.
2. Motorlar dönerken robot kendi sesini konuşma sanıyor mu. Yapay motor sesinde bu oluyor; sonuç yalnız boşa giden bir tanıma isteği ve "dinliyor" yüzü.
3. Robot konuşurken yüksek sesle "dur": yankı süzgeci çalışmıyorsa ses, hoparlör yankısının 2,8 katını geçmeli (13. bölüm).
4. `telemetry.last_turn_ms`: gerçek tanıma ve LLM ile ilk söz 2 s altında mı.

## 13. Yerel tanıma, yankı önleme ve gerçek model

2026-12-25, yalnız bu PC'de (i5-210H, RTX 5060). **Robotta ve Pi 5'te denenmedi.** Sesler sentetik, yankı benzetilmiş bir oda.

| Paket | Karar | Neden |
|---|---|---|
| [`sherpa-onnx` 2.0.4](https://pypi.org/project/sherpa-onnx/) + [seda-v0.1](https://huggingface.co/atasoglu/seda-v0.1) | Kullanılıyor | İnternetsiz akışlı Türkçe tanıma. Emin olduğu cümlede Google beklenmez |
| [`pywebrtc-audio` 0.2.0](https://pypi.org/project/pywebrtc-audio/) | Denendi, elendi | İki kişi aynı anda konuşurken kişinin sesini de bastırıyor: 6 komuttan 0'ı anlaşıldı |
| Yankı süzgeci (`modules/voice/echo_canceller.py`) | Kendimiz yazdık, yalnız numpy | Robotun sesini ~30 dB azaltır, kişinin sesine dokunmaz |
| [Smart Turn v3.2](https://huggingface.co/pipecat-ai/smart-turn-v3) | Gerek kalmadı | Söz sonu sözcüklerden bulunuyor |

**Tanıma** (30 Türkçe cümle, sözcük hatası):

| | Yalnız Google | Yalnız yerel | İkisi birlikte |
|---|---|---|---|
| Sessiz oda | %6 | %9 | **%2** |
| Gürültülü | %14 | %18 | %13 |

Son sesten metne: Google 1,1 s; yerel model eminse 0,55–0,66 s. "Dur" Google'da hiç duyulmuyordu, şimdi 0,55 s. İnternet yokken ortanca 0,66 s. İngilizceyi yalnız Google anlar.

**Söz kesme** (kişinin sesi robotunkinden 3 dB kısık, 5'er deneme): süzgeç yokken hiçbir komut anlaşılmadı. Süzgeçle "ışıkları kapat" 4/5, "hemen dur" 5/5, tek başına "dur" 3/5. Robot konuşurken eskisi gibi yalnız "dur" ve uyandırma sözü geçer.

**Gerçek model** (`sentry:latest`, son metinden ilk söze):

| 24 Türkçe soru | Doğrudan Türkçe | Google Çeviri köprüsü |
|---|---|---|
| İlk söz, ortanca / en geç | **0,63 s / 1,21 s** | 1,15 s / 1,97 s |
| Doğru yapılan eylem | 10/10 | 9/10 (kafa ters yöne) |
| Dil | "sen" der, doğal | "siz"e kayar, yer yer çeviri kokar |
| Zayıf yanı | Fıkrası tatsız | Çeviri bir kez gecikirse 15 s boyunca **İngilizce** konuşur (bir denemede oldu) |

Elma problemini iki mod da önce yanlış söyledi; bu, modelin küçüklüğünden. **Karar: doğrudan Türkçe.** Köprünün kodu yedek duruyor (`config/agent.yaml` → `translation.enabled`). Kapanınca kişiliğin kendi yanıt dili (`response_language`) modele ulaşmıyordu, düzeltildi. İngilizce konuşan birine İngilizce cevap verir; kendiliğinden söylediği sözler Türkçedir.

**Gerçek modelle çıkan hatalar (düzeltildi):**
- Model araç çağrısını bazen düz metin yazıyordu. Robot bunu sesli okuyor ya da yapmadan "yaptım" diyordu. `written_calls.py` artık bu yazıları tanıyıp çalıştırıyor.
- Her cevaptan önce uzun bir `express_emotion` çağrısı geliyordu (~0,6 s). Artık cevabın ilk satırı tek sözcük duygu; yüz ve ışık ilk cümleyle birlikte değişir. Doğrudan Türkçede ilk söz 1,07 s'den 0,46 s'ye indi (aynı 6 soru).
- Duygu çağrısının yanındaki cevap akarken söylenmiyordu.

**Pi 5, 4 GB:**
- Robottaki bütün yerel modeller tek süreçte ~715 MB tutar (PC ölçümü): e5 172, tanıma 154, Piper 128, uyandırma sözü 104, yüz 65. torch yüklenmez.
- Tanıma bir çekirdekle çalışır. PC'de 0,64 s'lik sesi 74 ms'de işler; Pi'de birkaç kat yavaş olması beklenir, ölçülmeli.
- `scripts/install_all.sh` bitemezdi: istediği 6 sürüm PyPI'de yok. Artık modüllerin `requirements.txt` dosyalarını kurar (~250 MB, torch'suz). Paketlerin Pi için bulunduğu denetlendi, betik Pi'de çalıştırılmadı.
- Python 3.11 gerekir (`uv` kendisi getirir): `openwakeword`'ün istediği `tflite-runtime` Pi için daha yenisinde yok.
- `models/face_models` ve özel Piper sesi indirilmez, PC'den kopyalanır.

**Masa denemesinde bakılacaklar:**
1. `/speech/status` → `local` dolu mu; "yerel tanıma" bir cümleyi kaç ms'de bitiriyor (`top` ile bir çekirdeğin altında kalmalı).
2. Mikrofon 16 kHz, hoparlör 22,05 kHz ayarlı ve aynı I²S hattını paylaşıyor. İkisi aynı anda açılabiliyor mu? Açılamıyorsa hoparlör 16 ya da 48 kHz'e alınmalı.
3. Robot uzun konuşurken normal sesle "dur". Olmuyorsa günlükte `voice.echo` satırlarına bakılmalı.
4. Robot yalnız konuşurken kendi kendini kesmemeli.

## 14. Faz 4 sonucu

Hepsi bu PC'de, sahte robot sunucusuna karşı denendi. **Robotun üstünde denenmedi.**

Robotun kendiliğinden yaptığı her şey artık tek yerden geçer: `modules/autonomy/services/decision_center.py`. Beynin parçaları istek verir (selam, uyarı, sohbet, sahneye söz, bakma, hedef, oyalanma), merkez hepsini aynı formülle puanlar ve en çok birini seçer. Eski ayrı tetikleyiciler silindi.

> puan = temel + ihtiyaç + yenilik − tekrar − rahatsızlık + insanların tepkisinden öğrenilen

**Ne zaman ne yapar** (sayılar `modules/autonomy/config/config.yml` → `decision_center`):

| Durum | Davranış |
|---|---|
| Tehlike | Her an uyarır, konuşuyorsa sözünü keser; aynı şeyi 10 dakika tekrarlamaz |
| Biri geldi | Beklemeden selamlar. 30 dakikadan kısa yoklukta sözsüz karşılar |
| İki kişi konuşuyor ya da robot cevap veriyor | Kendiliğinden bir şey yapmaz; sohbet bitince 15 s daha bekler |
| "Sus", "sessiz ol", "rahatsız etme" | 30 dakika ya da "konuşabilirsin" denene kadar susar. Sorulana cevap verir, tehlikede yine uyarır |
| Gece sessiz saatleri | Kendiliğinden konuşmaz |
| Oda boş | Konuşmaz; 3-5 dakikada bir küçük bir hareket yapar |
| Söz sınırı | İki kendi sözü arası en az 60 s, saatte en çok 12; aynı cümleyi 2 saat tekrarlamaz |

| # | Yapılan |
|---|---|
| O1 | Kamera ve kulak ihtiyaçları doğrudan besler: insan görmek yalnızlığı, yeni bir şey ve ses merakı doyurur |
| O3 | Hedef hakkı yalnız gerçekten yapılan hedefte düşer. Boş odada sessizlik artık en çok 6 dakika |
| O6 | Duygular zamanla dinlenme değerine döner. Yalnızlık yalnızken artar, sohbetle azalır (eskiden tersti) |
| O8 | Bakışlar için LLM'e gidilmez. Yoğun yarım saatte 120 "sahibini gördüm" çağrısı vardı, şimdi 0 |
| O9 | `reaction_learner.py`: söz söyledikten sonra cevap, gülümseme, ilgisizlik ya da "sus" o davranışı sıklaştırır veya seyreltir. Etkisi sınırlıdır, 5 günde yarıya iner, `data/reactions.json` içinde kalır |

**Kabul testi** (`tests/realtime/test_half_hour.py`, hızlandırılmış yarım saat, 11 test): aynı selam en çok bir kez, ardışık aynı davranış yok.

| Yoğun yarım saat | Önce | Sonra |
|---|---|---|
| Kendiliğinden davranış | 278 | ~23 |
| Konuşma ya da LLM isteği | 188 | 6 söz |

**Gerçek modelle** (`sentry:latest`, yarım saatlik benzetim): 7 söz de Türkçe; modelin cevabı 0,2-0,5 s, bir kez 2,5 s. Çıkan hatalar düzeltildi:
- Sahibi ilk görünüşünde "1,8 milyar saniye yoktu" sanılıyordu. Artık süre modele "about 2 hours" gibi yazılır.
- Kiminle konuştuğunu bilmiyordu; artık o an gördüğü kişi.
- "Bugün ne yapmak istersin?" iki kez çıktı; son söyledikleri artık modele de verilir.
- Model küçük olduğu için arada tuhaf cümle kurar ("Emir benimle vakit geçirmeyi çok seviyor").

**45 s canlı çalışma** (bütün iş parçacıkları, 100 ms gecikmeli ağ, 1,5 s gecikmeli model): döngü saniyede 16 tur, en uzun ara 79 ms. Uyarı 0,1 s'de, sese kulak 0,3-0,5 s'de tepki verdi.

**Merkezin dışında kalanlar:** nefes ışığı ve küçük göz/kulak kıpırtıları (`idle_behavior.py`, `gesture:*`), uyku ve uyanma sahnesi. Bunlar karar değil, arka plan canlılığı; Faz 5'in konusu. Tekerlek kendi kararıyla yine dönmez (O10).

**Görülen ama bu fazda olmayan:** kameranın yakın cisim uyarısı hiç çalışmıyor. `config/agent.yaml` → `vision.alerts.classes` içinde yalnız `person` var, kod da insanı tehlike saymayıp atıyor. Tehlike uyarısı şimdilik yalnız sahne açıklamasından gelir. Listeye `knife`, `scissors` yazılırsa çalışır.

**Testler:** testler robotun gerçek hafızasına kayıt bırakıyordu (Windows açık duran dosyayı geri döndürmeye izin vermiyor). Artık `data/` içindeki veritabanları yerine geçici dosya açılır (`tests/conftest.py`). Birikmiş test kayıtları 2026-12-26'da silindi, yedeği `data/yedek_2026-12-26/`. Aynı anda birden çok takım koşturulacaksa yine de her biri projenin ayrı bir kopyasında çalışmalı.

**Masa denemesinde bakılacaklar:**
1. Robot çok mu konuşuyor, az mı: `speech_gap_s`, `max_spoken_per_hour`.
2. Neyi neden yaptı ya da yapmadı: `/autonomy/state` → `telemetry.decisions` (her isteğin puanı ve ret nedeni), öğrendikleri `telemetry.reactions`.
3. "Sus" deyince susuyor mu, "konuşabilirsin" deyince dönüyor mu.

## 15. Faz 5 sonucu

Hepsi bu PC'de, sahte robot ve sahte ekran/LED ile denendi. **Robotun üstünde denenmedi; yeni ESP yazılımı da henüz yüklenmedi.**

| # | Önce | Şimdi |
|---|---|---|
| C1 | Kimseye kendiliğinden bakmıyor | Gördüğü kişiye bakar (`modules/vlm_bridge/services/soft_gaze.py`). Kimse yoksa 6-18 s'de bir etrafa bakınır. 4-9 s'de bir gözünü kısa süre kaçırır |
| C3 | Kafa 4,5 s'de bir aynı hareketi tekrarlar, dakikada 292 küçük sıçrama | Kendini tekrarlamayan yavaş salınım, sıçrama yok. Her kafa hareketinin hızlanması sınırlı (240°/s²) |
| C4 | Konuşurken ekranda "düşünüyor" yüzü | Ağız ve ışık, hoparlörden çıkan sesin yüksekliğini izler. Cümle arasında ağız kapanır |
| C5 | Gözler kafadan bağımsız | Önce gözler döner, kişi yanda kalırsa 0,35 s sonra kafa gelir ve gözler ortaya döner |
| C6 | "Göz" modunda 10 ışık efektinden 0'ı kabul ediliyor | Hepsi kabul ediliyor |

**Öncelik:** "beni takip et", bir hareket ya da konuşma sırasındaki kafa komutu her zaman yumuşak bakıştan önce gelir. Uyurken ve "dur" denince bakış da durur. Tekerlekler bu fazda hiç kullanılmaz.

**Işığın tek sahibi** (`modules/visual_output/neopixel/services/companion_leds.py`):

| Durum | Işık |
|---|---|
| Dinlenirken | Ruh halinin renginde nefes alır. Kısa efektlere izin verir, en geç 4 s sonra geri alır |
| Dinlerken, düşünürken | Yalnız onu gösterir, efekt kabul etmez |
| Konuşurken | Sesle parlar |
| "Işıkları kırmızı yak" | Cevap bitene kadar bekler, sonra 30 dakika kırmızı kalır. "Kapat" denirse konuşurken de karanlık kalır; "ışıkları normale döndür" eski hâline getirir. Gerçek modelle (`sentry:latest`) 6 cümlenin 6'sında doğru efekt seçildi |

**Yolda bulunup düzeltilenler:**
- Işık, konuşma bittikten sonra "düşünüyor"da takılı kalıyordu: `speech.end` ve `agent.processing.end` olayları ruh hali motorunda tanımlı değildi. Birini görmek ya da sevinmek de ışığı "dinliyor" yapıyordu.
- "Işıkları kırmızı yak" isteği robot o anda düşündüğü için geri çevriliyordu.
- Olay kurallarının efektleri (sahibini tanıma, uyarı vb.) sıraya giriyor ama hiç çizilmiyordu.
- Sese dönme sahnesi (`curious_scan`) kafayı hep 90°'ye çeviriyordu, sesin geldiği yöne değil.
- Boşta salınım 24,8 gün sonra duruyordu.
- 15 saniyede bir ayrı bir "nefes" ışığı isteniyordu (`agent_core` → `idle`). Dinlenme ışığı zaten nefes aldığı için kapatıldı; ayarı artık okunuyor.
- Bir test gece 01:00-05:00 arasında kendiliğinden düşüyordu (robotun sessiz saatleri). Testler artık saatten bağımsız.

**Testler:** 2.034 test geçti, model dosyası isteyen 4 test de gerçek dosyalarla ayrıca geçti. Firmware gerçek derleyiciyle derlendi (program hafızasının %41'i).

**Ayarlar:** bakış `config/agent.yaml` → `vlm_bridge.vision.gaze`; ışık `modules/visual_output/neopixel/config/config.yml` → `companion.effects`; kafa hızlanması `follow.servo_accel_deg_s2` ile `xConfig.h` → `SERVO_ACCEL_DEG_S2` aynı olmalı.

**Masa denemesinde bakılacaklar:**
1. Önce yeni ESP yazılımı yüklenmeli; eskisiyle kafa yine sert başlar.
2. Gözler kişiden kaçıyorsa `gaze.mirror_eyes: true`. Kafa kaçıyorsa `follow.invert_pan: true`.
3. Ağız sesten önce ya da sonra oynuyor mu. Hoparlör gecikmesi ses kartının bildirdiği değerden alınıyor; I²S kartı yanlış bildirirse kayar.
4. Kafa hareketi titriyor mu ya da ses çıkarıyor mu: `SERVO_ACCEL_DEG_S2`.
5. Bakınma çok mu, az mı: `gaze.about_every_s`, `gaze.aside_every_s`.

## 16. Eşya bulma ("Anahtarım nerede?")

Bu PC'de gerçek konuşma ve görme modeliyle, **çizilmiş bir odada** denendi. **Gerçek kamerayla ve robotun üstünde denenmedi.** Gerçek görüntü daha zordur: ışık, bulanıklık, üst üste duran eşyalar.

**Soru gelince** (`modules/vlm_bridge/services/object_finder.py`):
1. Önündeki görüntüye bakar.
2. Yoksa eşyayı en son gördüğü yöne döner.
3. Orada da yoksa etrafa bakar (`look_pans`), en çok 10 s.
4. Bulursa kafasını eşyaya çevirir ve yerini söyler. Bulamazsa son gördüğü yeri ve zamanı söyler, ya da hiç görmediğini.

Yalnız kafa döner, tekerlek dönmez. "Beni takip et" sırasında kafa takipte kalır, yalnız önündeki görüntüye bakar. Araya başka söz girerse arama durur.

**Kimse bir şey istemezken** 60 s'de bir gördüğü eşyaları yeri ve yönüyle yazar (`SocialDB.things`, 90 gün). Konuşurken, uyurken, karanlıkta ve görüntü değişmemişse yazmaz.

**Bugüne kadar neden çalışmıyordu:**
- Yarım kod (`locate_object`) hiç çağrılmıyordu; yalnız o an ekranda olan eşyayı, adı birebir aynıysa tanıyordu.
- Görme modeline giden Türkçe sorular dosyada bozuk harflerle kayıtlıydı ("gÃ¶z").
- Kamera görüntüsü 16:9 gidiyordu. Model bu biçimde ortadaki anahtara "göremiyorum" diyordu; 4:3'te hemen buldu.
- Kameranın gördüğü eşyalar hafızaya yersiz ve `{'label': 'cup'}` gibi bir adla yazılıyordu.
- Arka planda bir bakış sürerken sorulan soru cevapsız kalıyordu; artık sırasını bekler.

**Gerçek modelle ölçülenler:**

| Ne | Sonuç |
|---|---|
| Doğru soru ve 4:3 görüntü | 16 denemenin 16'sı doğru, yer hatası en çok %1,2 |
| Küçük eşya: bütün geniş görüntü / iki yakın yarım | 11/13 / 13/13. Aramada yarımlar kullanılır |
| Arka plan listesi | Eşyaların yaklaşık 4'te 3'ünü yazar (20/28); her dakika tekrarlandığı için eksikler zamanla tamamlanır |
| Soru sorulunca eşya önündeyse / kafayı çevirmesi gerekiyorsa / yoksa | yaklaşık 2 s / 4-8 s / 7-8 s |
| Arka planda bakmanın sonraki cevaba yükü | 0,05 s (iki model aynı dosyayı kullanıyor, bellekten atılmıyor) |

**Denerken bulunup düzeltilenler:**
- "Gözlüğümü bulamıyorum" hızlı karar katmanında ışık komutu sanılıyordu ("gözlerim kamaştı, ışığı azalt"a benziyor). Artık bir kural önce yakalar.
- Bir arama boş çıkınca sonraki eşya için hiç bakmadan "göremiyorum" diyordu. Artık soruyla birlikte "henüz bakmadın" notu gider.
- Anlatılan yerler ("yedek anahtarı çekmeceye koydum") cevaba katılır; duyduğu soru cümleleri katılmaz.

**Bilinen sınırlar:** Robot hangi odada olduğunu bilmez, yön ve "masanın üstünde" gibi tarif verir. Robot yer değiştirirse hatırladığı yön yanlış olur, tarif doğru kalır. Aynı adlı iki eşyadan son görüleni tutar.

**Ayarlar:** `config/agent.yaml` → `vlm_bridge.vision.finding`. Eşya yazmasın istenirse `stock_every_s: 0`.

**Masa denemesinde bakılacaklar:**
1. Kafa eşyanın olduğu yana dönüyor mu; ters dönüyorsa `follow.invert_pan`.
2. Eşyalar kameradan aşağıda kalıyorsa `finding.look_tilt` büyütülmeli (100-110).
3. Kafa dönünce görüntü bulanıksa `finding.settle_s` büyütülmeli.

## 17. Kod incelemesi (2026-12-26)

Faz 0'dan beri değişen bütün kod baştan okundu. Bulunan 11 hata düzeltildi, her birinin testi var:

| Ne oluyordu | Şimdi |
|---|---|
| Model art arda `find_tool` çağırınca robot hiç cevap vermeden takılabiliyordu | Yalnız yeni araç bulunan arama adımdan sayılmaz; bulunacak araç kalmayınca `find_tool` listeden çıkar |
| Kelimeleri daha önce geçmiş yeni bir cümle söylenmeden atlanıyordu | Yalnız bir araçtan önce söylenmiş cümlenin aynısı atlanır (`repeat_overlap` ayarı kalktı) |
| "evet", "tamam" gibi tek kelimelik cevap yutuluyordu | Arkasından bir şey gelmeyen bilinmeyen kelime cevap sayılır |
| Robot kapanınca ya da PC kapalıyken anlatılanlar unutuluyordu | Öğrenilene kadar `data/memory_waiting.json` içinde bekler, `agent.memory.retry_s` sonra yeniden denenir |
| Robot kendisi için bakarken "Ne görüyorsun?" cevapsız kalıyordu | Süren inceleme beklenir (`vision_llm.wait_for_model_s`) |
| Kamera modeli uzaklığı "2 m" diye yazınca tehlike uyarısı hiç yapılmıyordu | Okunamayan uzaklık bilinmiyor sayılır |
| Başka bilgisayardan gelen bardak misafir sanılıp selamlanıyordu | Önce etikete bakılır, "Unknown" ad sayılmaz |
| ESP'nin reddettiği kafa hareketi yapılmış sanılıyordu | Reddedilen hareket geri alınır |
| Bir hareket başarısız olunca ondan sonraki başarılı hareket unutuluyordu | Her hareketin numarası var, yalnız başarısız olan geri alınır |
| Tek eksenli komut öbür ekseni eski açısına çeviriyordu | Öbür eksen kafanın son açısında kalır |
| Süreli pozdan sonra kafa yeni hedefe saniyelerce ağır gidiyordu (ESP) | Yeni hedef süreli hızı bitirir (`ServoMove::goTo`) |

ESP düzeltmesi karta henüz yüklenmedi. Hiçbiri robotta denenmedi.

`tests/realtime` testleri gece 03:00-06:00 arasında koşulunca robot gerçek saate göre uyuduğu için üçü hata veriyordu; testlerde artık hep gündüz.

**WSL'de deneme (2026-12-26):** Güncel kod `~/SentryBOT` içinde robotsuz başlatıldı, bütün modüller yüklendi. Sanal ses kartından sorulan iki soruya sesli Türkçe cevap verdi (ilk söz 0,7-1,4 s sonra). Açılış, kulak servosunun `pigpio` servisini beklerken takılıyordu; servis cevap vermezse artık hemen geçilir (`_pigpio_daemon_answers`). Gerçek mikrofon ve hoparlörle denenmedi.

## 18. Uyandırma ve söz kesme (2026-12-26, WSL kayıtlarından)

| Ne oluyordu | Neden | Şimdi |
|---|---|---|
| "Hey Mycroft" bazen "Minecraft" diye yazılıp cevaplanıyordu | Algılayıcı 1280 örneklik parça ister, 1024 veriliyordu; ses de 3 kat yükseltilip kırpılıyordu | Tam parça, kazanç 1 (yapay seslerle bulunan: 22/50 → 31/50, Türkçe seslerde 8-9/10). Kaçırılırsa yerel modelin metninden sesine göre tanınır (`after_the_wakeword`) |
| "Hey Mycroft" demeden de dinliyordu | `speech.listening` her cümleyi cevaplıyordu | `speech.wakeword_required`: yalnız uyandırmadan sonraki tek cümle; "dur" hariç |
| "Hey Mycroft" sözünü kesmiyordu | Yalnız o anki ses susuyor, süren cevabın sonraki cümlesi başlıyordu; robot konuşurken algılayıcıya ses pek gitmiyordu | Süren cevap iptal olur, robot dinlerken hiçbir ses çalmaz (`keep_quiet`), dinlerken yeniden de söylenebilir |
| Ara vermeden söylenen komutun ilk kelimesi kayboluyordu ("Sentry moduna geç" → "moduna geç") | Cümle, uyandırma kelimesinin bulunduğu andan başlatılıyordu | Duyulduğu andan başlar; son 2 saniyelik ses saklanır (`LastSound`) |
| Kesilen soru bir sonrakiyle birlikte yine cevaplanıyordu | Geçmişte cevapsız duruyordu | Hiç cevaplanmadıysa unutulur, yarım kaldıysa söylenen kadarı yazılır (`drop_answer`) |
| Televizyon açıkken cevap 15-25 saniye gecikiyor, komut televizyonun sözlerine karışıyordu | Cümle sessizlikle bitiyordu, televizyon hiç susmuyordu; 15 saniyelik ses Google'a da zamanında yetişmiyordu | Cümle, uyandıran kişi susunca biter (`caller.py`). Yapay ölçüm: 9-13 s ya da hiç → 0,7-2,9 s |
| Kalabalıkta söz 3 saniyede anlaşılıyor, robot 5-14 saniye daha dinliyordu; bazen hiç cevap vermiyordu (kayıt: 28 Aralık) | Herkes aynı yükseklikte duyulunca sessizlik gelmiyordu; her yeni ses anlaşılan metni attırıyordu, gürültü boğunca son metin boş çıkıyordu | Yeni sözcük gelmeyince cümle biter, anlaşılan söz saklanır (`listening.py`). Yapay kalabalıkta gerçek tanıyıcıyla son sözcükten sonra 6,0-6,9 s yerine 2,0-3,3 s; hiç cevap gelmeyen iki durumda 2,6 ve 4,1 s |
| "Ben kimim" sorusuna "bilgisayarıma ulaşamıyorum" dedi, oysa Ollama cevabı 1,6 saniyede bitirmişti (kayıt: 28 Aralık) | 1,5 s söz gelmeyince bilgisayar yoklanıyor; yoklama 1 saniyeyi aşınca, o arada gelen cevaba bakılmadan vazgeçiliyordu. Yoklama model listesini istiyordu, Ollama cevap yazarken bu 1,2 saniyeye çıkıyor | Yoklama beklemenin yanında yürür, gelen söz hemen kullanılır; yalnız sürüm sorulur; üst üste 2 yoklama cevapsız kalmadan vazgeçilmez (`abortable.py`, `agent.stream_checks`) |
| WSL'de her cevaptan önce 2-4 s fazladan bekleniyordu | `ollama` paketi 0.4.2, `think: false` ayarını bilmiyor ve sessizce atılıyordu; model gizlice düşünüyordu | `ollama>=0.6` istenir, eski pakette bir kez uyarı yazılır |
| Robot "ben SentryBOT" derken "Hey Mycroft" yok sayılıyordu | Kendi adını da uyandırma kelimesi sanıyordu | Yalnız "Mycroft" benzeri sözler sayılır |
| İnternet araması sonuç bulamayınca 10 s'yi aşıyordu | Kaynaklar sırayla soruluyordu | Hepsi aynı anda sorulur, en geç 6 s'de biter |
| Hafıza öğrenmesi konuşma sırasında modeli meşgul ediyordu | Yalnız tamamlanan cevaplar konuşma sayılıyordu | Uyandırma da konuşma sayılır, 45 s sessizlik beklenir |
| "Sentry" "century" oluyordu, robot kendi adını "Sentry be-o-te" diye okuyordu | Tanıyıcılar ve sesler bu adları bilmiyor | `misheard_names` ve `pronunciations` listeleri |
| "Hey Mycroft" bazen robotu 6-7 s sonra susturuyordu | Ses kartını iki iş parçacığı aynı anda durduruyor, birbirini bekliyordu | Yalnız çalan iş parçacığı durdurur, kalan sesi de atar; sanal kartta 14 denemenin 14'ünde anında |
| Robot "robot_posture{}" diye okudu | Model o soruda sunulmayan bir aracı metne yazdı, okuyucu yalnız sunulanları tanıyordu | Bütün araç adları tanınır (`WrittenCalls.other_names`) |
| Hafızada bulunmayan soru için "istersen internette arayayım" deniyordu | Hafıza araması ne yapılacağını söylemiyordu | Sonuç, herkese açık konularda hemen aramasını söyler |
| Arama başarısız olunca aynı arama üç kez yapılıyordu | `bing` ve `yandex` yeni `ddgs` paketinde yok | Yalnız pakette olan sorulur |
| Uyku özeti `FOREIGN KEY` hatasıyla kayboluyordu | Kayıtlı sahip yokken "owner" diye yazılıyordu | Sahip varsa ona yazılır |
| Robot bir dakika açılıp "address already in use" ile kapanıyordu | Arkada kalan eski robot 8080 kapısını tutuyordu | Başlatıcı önce bakar ve eski robotu kapatacak komutu yazar |
| "Sistemi durdur" ve "yazılımını durdur" sohbet sanılıyordu | Böyle bir komut yoktu | Robot sorar, "Hey Mycroft, evet" gelirse vedalaşıp kapanır, konsol da kapanır (`brain_parts/shutdown.py`) |
| "Sistemi kapat" bir kez "raft Sistemi kapat" diye duyuldu | Cümlenin başında "Mycroft"un sonu kalıyordu | Bu kalıntı atılır (`without_the_tail`) |
| Testler çalışan robota cümle gönderiyordu | Konuşma modülü 8080 kapısına yazar, WSL'deki robot da oradadır | Testler robotun kapılarına bağlanamaz (`tests/conftest.py`) |

Sınırlar: ölçümler yapay sesle ve sanal ses kartıyla yapıldı, gerçek mikrofonla değil. Robotun sesi kişininkinin iki katıysa "Hey Mycroft" çoğunlukla duyulmaz. Yankı süzgeci çalışmayan bilgisayarda robot konuşurken söylenen "dur" ancak yüksek sesle duyulur; o anda "Hey Mycroft" daha güvenlidir. Yerel model kurulu değilse uyandırmadan söylenen "dur" duyulmaz.

## 19. İkinci WSL kayıtları (2026-12-26, 15:59-16:03)

| Ne oluyordu | Neden | Şimdi |
|---|---|---|
| "GitHub hesabına bak" İngilizce "the top hits on the back" oldu, cevap da İngilizce geldi | Google iki dilde ayrı yazar, puanı yüksek olan seçiliyordu; yerel tanıma hiç sorulmuyordu | Yerel tanıma tanıklık eder (`second_opinion.py`). Yapay sesle 20 Türkçe cümlenin 19'u doğrulandı, 24 İngilizce cümlenin hiçbiri Türkçe sayılmadı |
| "GitHub" sözü "kitap" ya da "gitar" yazılıyor | Tanıyıcılar bu adı bilmiyor | Yalnız "hesap, profil, repo, io" yanında düzeltilir (`misheard_beside`); "kitap önerir misin" aynı kalır. "internette araçtır" → "araştır" da böyle |
| İki internet araması da boş döndü | Brave, DuckDuckGo ve Startpage robot denetimi gösteriyor; `ddgs` rastgele kaynak seçiyor ve Yahoo'nun ikinci sayfa düzenini okuyamıyor | Doğrudan Yahoo ve Wikipedia; iki düzen de okunur (`yahoo_search.py`). On nötr sorunun dokuzu ilk seferde, biri yinelemede cevaplandı, yaklaşık 1,3 s |
| `ddgs` hiçbir kurulum listesinde yoktu | Pi'de yalnız Wikipedia kalırdı | `modules/agent_core/requirements.txt` içinde |
| Sahibini sorunca "bilgim yok" diyordu, oysa sabah bulmuştu | Kendi eski "bilmiyorum" cevapları soruya en çok benzeyen kayıtlardı | Boş cevaplar okunmaz, aynı soru bir kez sayılır, soru sözcükleri aramadan çıkar (`worth_recalling.py`) |
| "Hafızana bak" deyince ilgisiz şeyler anlatıyordu | Dünya belleğinin eşiği 0,20 idi | Eşik 0,5 (ölçülen: doğrular en az 0,53, yanlışlar en çok 0,49) |
| "Her gün 06:00'da uyuyorsun" diye bir alışkanlık uydurdu | Uyku özeti istemi alışkanlık istiyordu, elinde tek olay vardı | Yalnız insanların söyledikleri yazılır; yoksa kayıt tutulmaz |
| EMA'nın "s" ve "ş" sesleri hışırdıyordu | 48 kHz ses süzülmeden 22 kHz'e indiriliyordu | Kart destekliyorsa 48 kHz çalınır, yoksa süzülür |
| Her açılıştan 6 s sonra kırmızı "SAFETY WATCHDOG TRIPPED" | Kart hiç bağlanmamışken "koptu" sanılıyordu | İlk cevaptan sonra sayar; hareket varsa her durumda durdurur |
| Cevaptan önce "Hafıza taraması tamamlandı." diyordu, listeler virgülde bölünüyordu | Araç bitiş cümlesi; ilk parça erken kesiliyordu | Cümle kalktı; bekleme sözü çalarken virgülde bölünmez |
| Yanlış duyulan "en sevdiğim yemek miydi" sorusuna hafızaya bakmadan "kayıt yok" dedi (yeni sürümün denemesinde) | Komut metni hafıza aracının yalnız adını sayıyordu | Ne zaman kullanılacağı yazılı; gerçek modelle 3 denemede 1 yerine 3 kez baktı |
| "Anıtkabir," tek başına okunup duruyordu (aynı deneme) | İlk parça tek kelime de olabiliyordu | Virgülden önce en az üç kelime |

Son deneme, WSL'de sanal ses kartıyla ve gerçek modelle: arama, hafıza ve GitHub sorularının üçü de doğru duyuldu ve cevaplandı; cevabın ilk cümlesi, cümle bittikten 2,3-2,4 s (aramalı soruda 4,1 s) sonra hazırdı. Sınır: yapay ses, üç soru; gerçek mikrofonla ve hoparlörle denenmedi.

## 20. Hafıza ve talimat (2026-12-29)

| Ne oluyordu | Neden | Şimdi |
|---|---|---|
| Robot aynı sohbette 2-5 sorudan eskisini unutuyordu | Geçmiş 20 mesajla sınırlıydı; bir soru, araç çağrılarıyla 4 mesaj tutuyor | Sınır mesajla değil karakterle (`agent.history.chars`, 8000). 12 soruluk denemede sonuncuya gelince 2 yerine 11 soruyu biliyor |
| Robot yeniden başlayınca sohbet siliniyordu | Yalnız bellekteydi | 12 saat içindeki sohbet `data/talk_history.json` dosyasından geri gelir |
| Eski notlar Türkçe soruda bulunamıyordu | `models/e5-small-onnx` İngilizce modeldi (`intfloat/e5-small-v2`), Pi'ye hiçbir betik kurmuyordu | `multilingual-e5-small`, kurulum betiğiyle. Doğru not ilk üçte: 20 soruda 14, yeni 28 soruda 27. Bellek aynı kaldı (172 MB) |
| Sohbet kayıtlarının yalnız son ~48'i anlamca aranıyordu | Aday listesi kısaydı | Bütün kayıtlar aranır, PC'de 3-7 ms |
| Düz sözler komut sanılıyordu ("sessizlik huzur veriyor") | En yakın örnek hep bir komuttu | Söz, en yakın sohbet örneğine değil komuta daha yakınsa komuttur. 60 düz sözün 2'sinde yanlış ipucu, 0'ında yanlış hareket |
| Talimat aynı soruda iki farklı şey istiyordu | "`express_emotion` çağır" ve "duygu için araç çağırma" yan yanaydı; araçların çoğu iki kez anlatılıyordu | Tek kural: ilk satır duygudur. Talimat 5996 karakterden 3512'ye indi |
| Durum notunda modele yaramayan sayılar vardı (`system1_last_ms`) | Bütün iç durum JSON olarak gidiyordu | Yalnız bilinenler, cümleyle: "Your battery is at 63%." |
| Robot kendini "Arduino Mega bacaklı" sanıyordu | Eski kişilik bilgisi dizinde kalmıştı; dosya silinse de dizin yenilenmiyordu | Bilgi yeniden yazıldı, dizin dosyayı izler; yalnız konusu geçince gönderilir |
| "Sunum neredeydi" sorusunda yön bulma araçları açılıyordu | "nerede" sözcüğü haritaya bağlıydı | Harita yalnız "neredesin, mutfak, oda" gibi sözlerle açılır |

Sınırlar: anlam benzerliği tek başına ilgisiz notu ayıramaz, bu yüzden notlar modele "uymayanı kullanma" diye verilir.

## 21. Sınav ve süren görevler (2026-12-29)

**Sınav.** 56 Türkçe soru, gerçek modelle (`sentry:latest`), her sürüme iki kez. Eski sürüm: 20. bölümdeki değişikliklerden önceki kod.

| Bölüm | Eski | Yeni |
|---|---|---|
| Uzun sohbette önce söyleneni bilmek | 1 / 24 | 22 / 24 |
| Başka günden kalan notu kullanmak | 20 / 28 | 22 / 28 |
| Doğru aracı çağırmak | 36 / 40 | 38 / 40 |
| Genel sohbet | 16 / 20 | 20 / 20 |
| **Toplam** | **73 / 112** | **102 / 112** |

Cevap süresinin ortancası 0,8 saniyeden 0,6 saniyeye indi. O sürümün iki turda da yapamadıkları (sonradan ne olduğu aşağıda):

- "Hocamın adı neydi?": cevap sohbette var, model yine de hafıza aracını çağırıyor.
- "Teleferiğe binmeli miyim?": yükseklik korkusu notu bulunmuyor. Dolaylı sorularda not kaçabiliyor; alerji gibi önemli notlar için ayrı bir kural gerekebilir.
- "Genelde kaçta uyanırım?", "Ne zaman doğdum?": not modele gidiyor, model "kayıt yok" diyor.
- "Işık hızı neden aşılamaz?": cevap doğru ama gereksiz yere internette arıyor.

**Süren görevler.** "Biri gelirse haber ver" artık bir sözden ibaret değil: zamanlayıcı bakar, olunca robot söyler ([zamanlayıcı](../../modules/system_control/scheduler/README.md)). Gerçek modelle, benzetilmiş yüzlerle yapılan denemelerde çıkan kusurlar:

| Ne oluyordu | Şimdi |
|---|---|
| Model "iptal et" için `cancel_action` çağırdı, o da bilmediği numaraya "tamam" dedi; görev yerinde kaldı | "İptal" sözünde doğru araçlar sunulur, yanlış araç da doğru görevi siler |
| Yüzünü tanımadığı kişi için söz veriyordu | Görev kurulmaz, nedeni söylenir |
| "Her sabah sekizde…" sözünde saati araca geçirmiyordu | Eksik saat söylenen cümleden okunur |
| Ayşe gelmişken "kimse gelmedi", iptal etmeden "durduruyorum" dedi | İki söz de araç çağrılmadan söylenemez (`empty_promises.py`) |
| "Haber vereceğim, not edeceğim" biçimleri boş söz sayılmıyordu | Sayılıyor |
| Aynı anda değişen görevler dosyaya yazılamayabiliyordu | Yazma sıraya girer |

Sınırlar: kamera, robot ve gerçek yüzlerle denenmedi. Telefona haber göndermek yoktur.

**Kalan yanlışlar (aynı gün, ikinci adım).** Aynı 56 soru, yine iki tur:

| Bölüm | Önce | Sonra |
|---|---|---|
| Uzun sohbette önce söyleneni bilmek | 22 / 24 | 23 / 24 |
| Başka günden kalan notu kullanmak | 22 / 28 | 28 / 28 |
| Doğru aracı çağırmak | 38 / 40 | 38 / 40 |
| Genel sohbet | 20 / 20 | 20 / 20 |
| **Toplam** | **102 / 112** | **109 / 112** |

- Alerji, ilaç, korku ve doğum günü notları her cevapta modele gider; öbür notlardan üç yerine sekiz tane gider.
- Notların başlığı kimin sorduğunu yazar. "Ne zaman doğdum?" sorusu bu yüzden boş kalıyordu.
- Hafıza araması süren sohbete de bakar. "Kaydım yok" sözü aramadan söylenemez; model geri dönüp bir kez arar. Bu, cevabı birkaç saniye uzatabilir.
- Fıkra ve alıntı içindeki sözler artık robotun sözü sayılmaz; fıkralar yarıda kesiliyordu.
- Kalanlar: "Işık hızı neden aşılamaz?" doğru cevaplanır ama gereksiz yere internette aranır. İki saat arasındaki farkı bir turda hesaplamadı.

**Olay olunca iş yapmak.** "Ayşe gelince ışığı yak", "herkes gidince ışıkları kapat", "ben gelince saati söyle". Kendiliğinden yürümek kapalıdır. Gerçek modelle denemede çıkanlar:

| Ne oluyordu | Şimdi |
|---|---|
| Model görevi kuruyor, sonra "ayarladım, şimdi bekliyorum" ya da "hoş geldin" gibi ilgisiz bir cevap veriyordu | Açıkça anlaşılan cümlede görev modele sorulmadan kurulur: "Tamam, Ayşe gelince yaparım." |
| Söylenmediği halde "her seferinde" ekliyordu | Söylenen cümle esas alınır |
| "Ayşe gelince ışıkları yeşil yapacağım" deyip aracı çağırmayabilirdi | Boş söz denetimi bunu da yakalar |
| Görev varken "takip ettiğim bir şey yok" dedi | Bu söz listeye bakmadan söylenemez |

## 22. Çevredeki eşyaları görme (2026-12-29)

Robot kişileri tanıyor, "elimde ne var" ya da "sağımda ne var" sorusunu cevaplayamıyor. Aşama 1 ve 2 yapıldı: robot cevaplamadan önce bakar, eşyaları listeler, sağı ve solu soran kişiye göre söyler ve gördüğünü 10 dakika aklında tutar. Aynı 20 soruda doğru cevap 4'ten 20'ye çıktı (çizilmiş odalar, gerçek model). Kafasını çevirip bakması ve AI kameranın bütün eşya türleri (Aşama 3) robotu bekliyor. Ayrıntı: [GORME_PLANI.md](GORME_PLANI.md).

## 23. Açılıştan sonraki ilk cevap (2026-12-29)

WSL'deki 11:31 denemesinde ilk görme sorusunun cevabı 11 saniyede başladı. Ollama robottan 12 saniye sonra açılmış, modeli diskten yüklemesi 23 saniye sürmüş ve soru yükleme bitmeden 2 saniye önce sorulmuştu.

| Neden | Şimdi |
|---|---|
| Selam cümlesi modele soruluyor, 6 s sonra vazgeçiliyor, ama istek sırada kalıp ilk cevabın önüne geçiyordu (0,8 s) | Model yüklenirken selam hazır cümleyle söylenir |
| Değişmez metni okutma işi de cevabın önündeydi (0,6 s) | Biri cevap bekliyorsa atlanır |
| Kameranın kendi bakışları yüklemeyi bekleyip 18 s sonra vazgeçiyordu | Model yüklenene kadar kendiliğinden bakmaz |
| Isıtma bir kez deneniyordu ve 30 s sınırı vardı; bu açılışta 29 s sürdü | Bilgisayar gelene kadar yeniden dener, yüklemeye 180 s tanır |
| `autonomy.llm.warmup_on_start` olmayan bir işlevi çağırıyordu | Kaldırıldı; ayar `agent.warm_up` |
| "Sahne analizi tamamlandı." sözü | Kaldırıldı |

Aynı açılış taklit edildi (Ollama önünde geciktiren bir ara sunucu, çizilmiş oda, gerçek model; ikişer deneme). İlk cevabın başlaması 4,7 ve 4,3 saniyeden 3,4 ve 3,4 saniyeye, selam açılıştan sonra 8. saniyeden 2. saniyeye indi. Sesi yazıya çevirme bu sürelere dahil değildir.

Sınırlar: Modelin diskten yüklenme süresi değişmedi (dosya bellekteyken 6-8 s, bilgisayar yeni açılmışken 23 s). Robotta denenmedi. Akan cevapların sıradaki yerini erken bırakması 24. bölümde düzeltildi.

## 24. Modelin sırası: önce insan (2026-12-29)

Ollama aynı anda tek istek yazar. Robotun kendi istekleri (selam cümlesi, sohbetten not çıkarma, davranış planı, rüya özeti) insanın sorusunun önüne geçebiliyordu.

| Neden | Şimdi |
|---|---|
| Akan cevap sıradaki yerini, isteği daha gitmeden bırakıyordu; bekleyen selam aynı anda modele gidiyordu | Yer son söze, kesintiye ya da hataya kadar tutulur |
| Kameraya bakılırken ya da araç çalışırken sıra boştu | Soru sorulduğu andan cevap bitene kadar robotun kendi isteği alınmaz |
| Not çıkarma gibi uzun bir istek başlamışsa soru onun bitmesini bekliyordu | Soru gelince o istek kesilir; notlar kuyrukta kalır ve sonra yeniden denenir |
| Davranış ve değerlendirme planları sıraya hiç girmiyordu | Aynı sıradan geçer |
| 6 saniye sonra vazgeçilen selam sunucuda sırada kalıyordu | Vazgeçilen istek sıradan çıkar, modele gitmez |

Gerçek modelle ölçüldü: robot not çıkarırken ve bir selam sırada beklerken soru soruldu (üçer deneme). İlk söz önce 1,83, 1,89 ve 1,75 saniyede, şimdi 0,42, 0,58 ve 0,50 saniyede geldi. Robot boştayken süre aynı kaldı (0,4-0,6 s). Kamera ve sesi yazıya çevirme bu ölçümde yoktu.

Sınırlar: Robotta denenmedi. Kameranın kendi bakışları bu sıradan geçmez; soru gelince ayrı bir yoldan kesilir (`vlm_bridge/services/model_gate.py`).

Ölçerken bulunan not kaybı 25. bölümde düzeltildi.

## 25. Uzun sohbetten not çıkarma (2026-12-29)

Not listesi en çok 512 parça yazılabiliyordu. Art arda altı ya da daha çok bilgi söylenince liste yarıda kesiliyor, okunamıyor ve hiçbiri kaydedilmiyordu; sohbet yine de öğrenilmiş sayılıp kuyruktan siliniyordu.

- Uzun konuşma en çok 6 cümlelik parçalarla sorulur ve en uzun duraklamadan bölünür (`agent.memory.sentences_at_once`).
- Liste sınırı 1024 parça oldu (`agent.memory.answer_tokens`); bir not yaklaşık 100 tutar.
- Liste yine de yarım kalırsa parça ikiye bölünüp yeniden sorulur. Tek cümlede yarım kalırsa kesintiden önceki notlar kaydedilir.
- Her parça bitince kuyruktan çıkar. Araya soru girerse yalnız kalan parçalar ertelenir.

| Art arda söylenen bilgi | Önce hatırlanan | Şimdi |
|---|---|---|
| 4 | 4 | 4 |
| 6, 8, 12, 16, 24 | 0 | hepsi |

Gerçek modelle ölçüldü (`nemotron-3.5-bolt:e4b`, her uzunluk birer deneme; 8 ve 12 önceki kodla ikişer). 24 bilgi 4 istekte ve 15 saniyede işlendi; bu iş yalnız kimse konuşmazken yapılır.

WSL'deki hafızada bu kayıp görülmedi: 26-29 Aralık arasındaki 83 cümle 25 konuşmaya ayrılıp eski ayarla yeniden soruldu; hepsinin listesi tamdı (en uzunu 309 parça).

Ölçerken bulunan yanlış notlar 26. bölümde ele alındı.

## 26. Komut ve sorudan not çıkmaması (2026-12-29)

Robota verilen komutlardan ve sorulardan da not çıkıyordu: "sigara iç" sözünden "Kullanıcı sigara içer" notu oluşmuştu.

- Not isteği modele artık bunların robota söylenmiş cümleler olduğunu söylüyor. Yalnız komut ya da soru olan cümle bilgi sayılmaz; "kedimin adı Pamuk, unutma" gibi ikisini birden taşıyan cümleden bilgi alınır.
- Model çıkardığı her notu ikinci bir istekte söylenen cümleyle karşılaştırır (`_CHECK_PROMPT`, `memory_consolidator.py`). Söylenmemiş not atılır. Kontrol cevabı okunamazsa hiçbir not atılmaz. Not çıkmadıysa ikinci istek yapılmaz.

Gerçek modelle, dört ayrı cümle kümesiyle ölçüldü (170 komut ve soru; ayrıca komutlarla karışık 78 bilgi). İstem ilk üç kümeyle ayarlandı, son kümeyi hiç görmedi:

| | Önce | Şimdi |
|---|---|---|
| Yalnız komut ve sorudan çıkan not | 23 | 2 |
| Karışık konuşmada söylenmemiş ya da gereksiz not | 23 | 4 |
| Kaçırılan gerçek bilgi (78'de) | 1 | 5 |

Kalan notların çoğu doğru ama gereksiz ("Kullanıcının montu vardır"). Kaçırılanlar, bilginin yanında başka bir istek olan cümleler ("balık yemem başka bir şey öner"). Kontrol adımı bunların hiçbirini atmıyor; model ilk listeye yazmıyor. Daha gevşek bir istem ve üçer cümlelik parçalar denendi, düzelme olmadı. Yalnız bilgi söylenince kayıp yok: 24 bilgide 24 not, 8 istek, 36 saniye.

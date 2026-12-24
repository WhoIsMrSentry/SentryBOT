# ESP yazılımı, LCD menüsü ve web kokpiti planı

Durum: **kod yazıldı, masa denemesi bekliyor** (2026-12-25). Onaydaki ek istek: LCD'de bütün satırlar iki yandan ortalı.
Denenebilir taslak: [onizleme.html](onizleme.html) (tarayıcıda açılır, robota bağlanmaz, veriler örnektir).

## Kararlar

| Konu | Karar |
|---|---|
| Menü girişi | Yalnız IR kumanda ve web. Karta fiziksel düğme eklenmeyecek. |
| PCB | Bu işte kartlara dokunulmaz. Yazılım bitince devre kartı sohbetine not gönderilir (son bölüm). |
| Arka mesafe | Şimdi yapılmaz. Yazılımda ikinci mesafe için yer bırakılır, pin önerisi karta not edilir. |
| Ana ekrana kendiliğinden dönüş | Eklenmez, daha önce istenmediği için kaldırılmıştı. |
| Dil | LCD Türkçe ama ş, ğ, ı gibi harfler olmadan. Web Türkçe açılır, İngilizce seçilebilir. |

## Kumanda tuşları (her sayfada aynı)

| Tuş | Görev |
|---|---|
| OK | Gir, onayla, kaydet |
| ▲ ▼ | Satır seç. Basılı tutunca kayar |
| ◀ ▶ | Değeri değiştir. Basılı tutunca hızlanır |
| `#` | Bir geri. Düzenlemedeyse vazgeç |
| `*` | Ana ekran |
| 1–8 | Ana ekranda ve ana menüde gruba doğrudan gir |
| 9 | Seçilebilir kısayol sayfası |
| 0 | **Acil stop** (yeni davranış) |

Sürüş sayfasında oklar basılı tutulduğu sürece sürer, bırakınca durur; 1–9 hızı seçer. Bugün ana ekranda oklar motoru doğrudan döndürüyor, bu kalkıyor.

## LCD menüsü: 41 sayfa

| Grup | Sayfalar |
|---|---|
| Genel | Ana ekran (Özet, Yüz, Saat; ◀ ▶ ile değişir), 8 simgeli ana menü |
| 1 Hareket | Kumandayla sürüş, kalk/otur, hız, ivme, kaçınma ve sınırı, motor testi, enkoder ve PID, canlı hız |
| 2 Ses ve ışık | 5 melodi, 20 ifade, ses çıkışı, frekans, tuş sesi, 2 lazer ve otomatik kapanma, durum LED'i |
| 3 Kafa | Sürgüyle elle çevirme, hazır ve kayıtlı konumlar, canlılık, servo hızı, sınırlar |
| 4 Ağ | Wi-Fi ve sinyal çubuğu, Raspberry Pi durumu, web adresi, saat, kurulum ağı |
| 5 Sensör | Büyük rakamlı mesafe, denge, 8 sıcaklık, okunan kartlar, enkoder, ek sensörler |
| 6 Ayarlar | Ana ekran düzeni, LCD ışığı, bildirim süresi, 9 tuşu, kumanda öğretme, sensör adları, pil profili, fabrika ayarı |
| 7 Güç | Pil, akım çubukları, voltaj grafiği, motor ve Pi gücü, sigortalar, fan, akım sıfırlama |
| 8 Tanılama | Saatli alarmlar, sistem, I2C cihazları, donanım testi, kalibrasyon, istatistik, yeniden başlatma |
| Üstte açılan | Açılış, acil stop, onay, bildirim, kalibrasyon ilerlemesi |

Yerleşim: bütün satırlar sağdan ve soldan eşit boşlukla ortalanır. Seçili satır iki yandan okla (`→ ... ←`) gösterilir, çubuklar köşeli ayraç içindedir, ana menü iki yana ayna simetriktir.

Kurallar: bir sayfada en çok 8 özel karakter (LCD'nin sınırı), bildirimler süre dolunca önceki sayfaya döner, riskli işlem OK ile onay ister, acil stop ekranı her şeyin üstündedir. Taslaktaki sayfalar 20 sütun ve 8 karakter sınırına göre denetlendi.

Güç kartındaki OLED seçili sayfanın grafiğini gösterir: güç, denge ufku, mesafe grafiği ve web adresinin QR kodu.

## Web kokpiti

| Bölüm | İçerik |
|---|---|
| Kokpit | Canlı LCD ve kumanda, basılı tutunca süren kol, kafa yönü, mesafe, güç, alarmlar, kısayollar |
| Ekran | Canlı LCD, herhangi bir sayfaya gitme, LCD'ye mesaj |
| Sensörler | Yapay ufuk, mesafe grafiği, sıcaklıklar, tekerlek hızı, kartlar, ek sensörler |
| Güç | Pil, akım grafiği, motor ve Pi gücü, sigortalar, fan, pil profili |
| Ses ve ışık | Melodiler, ifadeler, lazerler, mors, ses ayarları |
| Ayarlar | LCD'deki ayarların aynısı, PID ve canlı grafik, yedek indirme/yükleme, güncelleme, tema, dil, robot şifresi |
| Tanılama | Alarm ve olay kaydı, sistem, I2C cihazları, donanım testi, komut konsolu |

Özelleştirme: kokpitteki paneller gizlenir ve sıralanır, tema seçilir; tercih o tarayıcıda saklanır. Acil durdurma düğmesi her bölümde görünür. "Tüm LCD ekranları" sekmesi yalnız taslakta var.

Bugünkü web sayfasında bulunan ve düzeltilecek sorunlar:
- Pil, akım, sigorta, fan ve alarm paneli hiç yok; robot bu verileri gönderdiği hâlde sayfa göstermiyor.
- Acil durdurma komutu diğer komutların arkasında sıra bekliyor. Bağlantı yavaşsa gecikir.
- Şifre kurulup tarayıcıya girilmemişse acil durdurma da reddediliyor. Durdurma her zaman şifresiz çalışacak, yeniden kurma şifre isteyecek.
- Robot komutu reddederse bu yalnız konsolda yazıyor. Artık basılan yerde söylenecek.
- "İleri" düğmesi "Dur"a basılana kadar sürüyor.
- LCD önizlemesi gerçek ekran değil, düğmelerin çoğu İngilizce.

## Teknik yapı

- **Tek ayar tablosu:** `app/xSettings.h`. Her ayarın adı, türü, sınırı ve varsayılanı bir kez yazılır; LCD formu, web formu ve Pi komutları buradan üretilir. Değerler NVS'de saklanır, `xConfig.h` varsayılan kalır.
- **Tablodan menü:** `app/menu/` altında menü motoru, ekran çizim yardımcıları (çubuk, sürgü, grafik, büyük rakam, simge seti) ve sayfa tabloları. Eski `xIrMenuController.h` ve `app/menus/*` bununla değişti.
- **LCD:** Simgeler sayfa değişince yazılardan önce, parça parça yüklenir; motor döngüsü beklemez. Ekran düzenli aralıkla yeniden başlatılıp bozulmadan kurtarılır.
- **Kumanda:** Tekrar sinyali okunur (basılı tutma). Tuş kodları NVS'den gelir, yeni kumanda öğretilebilir.
- **Sürüş güvenliği:** `drive` komutuna isteğe bağlı `ttl_ms` eklenir; web ve kumanda yenilemezse motor durur. Pi'nin bugünkü kullanımı değişmez.
- **Web:** Kaynak `web/cockpit.html`; küçük bir araç sıkıştırıp `index.h` üretir. Taslak sıkışınca yaklaşık 22 KB, bugünkü sayfa 12 KB.
- **Yeni adresler:** `GET /panel` (canlı veri ve LCD görüntüsü), `GET /info`, `GET /settings`, `GET /log`, `POST /update`. Ayarlar `settings_set` komutuyla değişir. Değiştirenler şifre ister.
- **Pi tarafı:** `contract.py`, `contract_validators.py`, `command_validators.py` ve testleri birlikte güncellenir. Eski `menu_goto` adları çalışmaya devam eder.

## Uygulama sırası

| # | Adım | Bitti sayılması için |
|---|---|---|
| 0 | Mevcut commit edilmemiş değişiklikler ayrı bir dala alınır (`local_config.h` hariç) | Geri dönülecek nokta var |
| 1 | Güvenlik: karttaki acil stop düğmesini algılama ve kilitleme, şifresiz ve öncelikli durdurma, `ttl_ms`, denge sensörü kopunca geçersiz sayma, açı filtresi düzeltmesi | Derleme ve testler geçer |
| 2 | Ayar tablosu ve NVS, Pi sözleşmesi | Ayarlar yeniden başlatınca kalır, sınır dışı değer reddedilir |
| 3 | Menü motoru ve çizim yardımcıları, basılı tutma | Ana ekran, ana menü ve formlar çalışır |
| 4 | 41 sayfa ve üstte açılan ekranlar | Her sayfa sığma testinden geçer |
| 5 | Web kokpiti ve yeni adresler | Taslaktaki bölümler gerçek veriyle çalışır, telefonda taşma yok |
| 6 | Saat, kalıcı olay kaydı, Wi-Fi güncelleme, kumanda öğretme, OLED sayfaları, ek sensörler | Güncelleme şifresiz reddedilir; açılmayan sürüm geri alınır |
| 7 | README ve test listesi, `ruff`, güvenlik denetimi, ilgili testler, son derleme | Hepsi temiz |
| 8 | Masada deneme (robot gerekir) | **Bekliyor:** liste `arduino/firmware/xMain/TESTING.md` içinde |
| 9 | Devre kartı sohbetine not | Gönderildi (2026-12-25), masa sonuçları sonra eklenecek |

Her adımın sonunda firmware derlenir ve ilgili testler çalıştırılır.

**Masada denenecekler:** acil stop algılaması motoru titretmiyor mu, menü gezerken adımlar düzgün mü, LCD simgeleri bozuluyor mu, kumanda basılı tutma süresi, denge yönleri, güncelleme ve geri alma.

## Devre kartı sohbetine gönderilen not

2026-12-25'te gönderildi; masa denemesinin sonuçları sonra eklenecek:
1. **Acil stop hattı:** Yazılımla algılama masada güvenilir çıkmazsa `DRV_EN_N`, telemetri kablosunun 5. pininden güç kartındaki PCF8574'ün boş P5 bacağına bağlanmalı.
2. **Arka mesafe için yer:** Boş ve uygun görünen tek ESP bacağı GPIO46. ECHO buraya (2.2k/3.3k bölücüyle), TRIG ön sensörle ortak GPIO6'ya bağlanabilir. GPIO46 açılışta düşük kalmalı, HC-SR04 boştayken düşük tutar; kesinleşmeden önce denenmeli. Pinsiz seçenek: yedek I2C soketine VL53L0X.
3. **İki VL53L0X:** Adresleri aynı. İkisi birden istenirse birinin XSHUT bacağı PCF8574 P6'ya gitmeli.
4. **Hâlâ açık:** ESP pin sıralarının arası (kart 25.4 mm kabul ediyor) ve HP fişinin ölçüsü.
5. Yazılımın kullandığı son pin listesi ve eskimiş kart belgeleri (`S3_GPIO_MAP.csv`, `EXTERNAL_HEADERS.csv`).

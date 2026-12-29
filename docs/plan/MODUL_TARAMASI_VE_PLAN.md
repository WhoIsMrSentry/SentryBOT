# Modül taraması ve sıradaki fazlar (2026-12-26)

Faz 0-5 beyin, konuşma, karar ve canlılıkla ilgiliydi ([önceki plan](YAZILIM_ARASTIRMA_VE_PLAN.md)); kodu bitti. Bu taramada o fazların dokunmadığı modüllere bakıldı: kamera, ışık, kulak, yüz, ekran, hafıza, kişi tanıma, araçlar, zamanlayıcı, bildirim, ağ geçidi, konsollar, Pi kurulumu.

Tarama yalnız okuma ve sahte donanımla küçük denemelerdir. **Pi'de ve robotta hiçbiri denenmedi.**

**Kanıt:** Ç = çalıştırılıp görüldü (PC, sahte donanım), K = kodda okundu, G = kullanıcının 11:48 WSL kaydında görüldü, ? = robotta ya da kütüphane belgesinden doğrulanmalı.
**Boyut:** K küçük, O orta, B büyük.

## Önceki fazlardan kalan

- Yeni ESP yazılımı karta yüklenmedi, hiçbir faz robotta denenmedi. Bakılacaklar önceki planın 10-16. bölümlerinde.
- Üç yarım özellik duruyor: uykuda hafıza toparlama, buluta yedek, neye bakacağını seçme ([liste](ULASILAMAYAN_KOD.md)).
- İngilizce tanıma internet ister; yerel model yalnız Türkçe.

## Faz 6 — Güvenlik ve görme

**Kodu bitti (2026-12-26);** sonuç [aşağıda](#faz-6-ve-6b-sonucu-2026-12-26). Tablo yapılmadan önceki durumu anlatır.

| # | Sorun | Yer | Kanıt | Boyut |
|---|---|---|---|---|
| 6.1 | **Ev ağındaki herkes anahtarsız robotu hareket ettirebilir.** `GET /ollama/chat` korunan listede değil ve cevaptaki eylemler uygulanıyor (kalk, otur, kafa). `/logs`, `/profiles`, `/config/list`, `/config/get` de açık. Çözüm: okuma uçları da varsayılan kapalı, açık olanlar listede | `modules/gateway/xGatewayService.py:274`, `modules/gateway/config/config.yml:66`, `config/agent.yaml:132` | Ç+K | K |
| 6.2 | **Acil durdurma ekranı yanıltıyor.** Terminal konsolu istek ulaşmasa da "motorlar kilitlendi" yazıyor. Web konsolu acil durdurmayı hiç göstermiyor ve çözemiyor | `modules/runtime_console/widgets/tab_controls.py:489`, `services/web_snapshot.py:280` | Ç+K | K |
| 6.3 | **Gerçek kamerayla robot insan göremiyor.** Kamera yongasının verisi beklendiği için yüz bulucu hiç çalışmıyor; köprü bu veriyi göndermiyor. Selam, bakış, takip ve tanıma buna bağlı. Yonga verisi gelse de gövde kutusu yüz sanılıyor. WSL'de kamera olmadığı için görünmüyor. **Faz 6B ile birlikte yapılmalı:** yonga verisi tek başına bağlanırsa herkes tanıdık sanılır | `modules/vlm_bridge/services/processor_identity.py:205`, `:380` | Ç+K | K-O |
| 6.4 | **Kamerada kırmızı ile mavi yer değiştiriyor.** `RGB888` zaten B,G,R sırasında gelir, kod bir daha çeviriyor | `modules/camera/services/capture_loops.py:63`, `capture_bridge.py:56` | Ç+? | K |
| 6.5 | **PC cevabın ortasında düşerse robot susuyor.** Hazır Türkçe hata sözü atılıyor, 45 saniyeye kadar ikinci deneme yapılıyor, sonra sessizlik | `modules/autonomy/services/brain_parts/vocal.py:226`, `:287` | Ç+K | K |
| 6.6 | **İngilizce cevabı Türkçe sesle okuyor.** Dil ilk cümleden ("Merhaba!") seçilip değişmiyor | `modules/agent_core/services/agent.py:488` | G+K | K |
| 6.7 | Servis ayar şablonundaki örnek anahtar gerçek anahtar gibi kabul ediliyor; boş ESP anahtarı `.env` içindekini eziyor | `deploy/systemd/sentrybot.env.example:20`, `:40`, `modules/common/config_loader.py:223` | Ç+K | K |

*Kabul:* anahtarsız istek hiçbir eylem başlatamaz; sahte kamerada yonga verisi olmadan kişi bulunur; model cevabın ortasında kesilince 3 saniye içinde bir söz duyulur.

## Faz 6B — Tek görüş merkezi (görme araştırması, 2026-12-26)

**Kodu bitti (2026-12-26);** sonuç [aşağıda](#faz-6-ve-6b-sonucu-2026-12-26). Bu bölüm yapılmadan önceki durumu anlatır.

Soru: robot nasıl görüyor, kim karar veriyor, dil modeline ne gidiyor, yaş tahmini var mı? Aşağıdaki ölçümler PC'de örnek fotoğraflar, projenin gerçek ayarları ve buradaki Ollama ile yapıldı. Pi'de ve gerçek kamerayla denenmedi.

### Görüntünün bugünkü yolu

```
kamera ──► yonga (IMX500): gövde ve 80 çeşit eşya kutusu ─┐
      └──► kare ──► YuNet: yüz ─► SFace / ORB: kim? ──────┤
                    parlaklık kuralı: duygu? ─────────────┴─► son sonuçlar ─► beyin
                                                                  │
                         "model baksın mı?" (5 ayrı kapı) ◄───────┘
                                      ▼
                         PC'deki görme modeli (VLM) ─► sahne özeti ─► dil modeli
```

- Pi'de çalışanlar hızlı ve dardır: kutu, yüz, ad. PC'deki model yavaş ve geniştir: sahneyi cümleyle anlatır.
- Sohbet modeli `sentry:latest` ile görme modeli `nemotron-3.5-bolt:e4b` **aynı ağırlık dosyasıdır**. Sohbet modeli de resim görebilir.
- Yonga verisi beyne bugün hiç ulaşmıyor (6.3). Aşağıdaki sorunların bir bölümü o düzelince ortaya çıkar; bu yüzden 6.3 tek başına yapılmamalı.

### Kaç karar verici var?

| Soru | Bugün kim karar veriyor | Çakışma |
|---|---|---|
| Orada kim/ne var? | yonga, YuNet, takipçi (CSRT), VLM, PC görüntü sunucusu | Sonuçlar birleşmiyor, son yazan kazanıyor |
| Bu kişi kim? | SFace, ORB, VLM'in yazdığı ad, PC sunucusu, ses/kart birleştirici, "son 10 saniyede görünen" kuralı | Yedek yöntem ORB yanlış ad veriyor |
| Sahip kim? | kişi kaydındaki seviye ve ayrıca beyin ayarındaki ad | İki ayrı tanım |
| Ne hissediyor? | parlaklık kuralı; ses tarafı ayrı | Işığa bakıyor, yüze değil |
| Model ne zaman bakacak? | örnekleyici, istek kapısı, anlam bütçesi, "tek istek" kilidi, ajan tarafındaki hakem, eşya sayımı | Sıra ve öncelik yok |
| Tehlike mi? | mesafe kuralı, uyarı kuralı, VLM, PC sunucusu | Biri yakındaki insanı tehlike sayıyor, öbürü saymıyor |
| Ne görüyorum? | son sonuçlar, sahne belleği, dünya durumu, beynin özeti, ihtiyaç köprüsü, çevresel görüş | Altı kopya, farklı içerik |
| Kafa nereye baksın? | tek hakem | Sorun yok, böyle kalsın |

### Bulunan sorunlar

| # | Sorun | Yer | Kanıt |
|---|---|---|---|
| a | **Yonga kutusuyla herkes tanıdık sanılıyor.** Bir kişi yüzüyle kaydedildikten sonra 5 yabancının 5'ine onun adı verildi; bina ve çiçek resimlerinden kesilen parçaların da %72'sine. Kutuda hizalı yüz olmayınca ORB yedeği çalışıyor. Aynı kişiler YuNet + SFace ile doğru biçimde "bilinmiyor" çıktı | `modules/vlm_bridge/services/face_manager.py:480`, `processor_identity.py:83` | Ç |
| b | **Yakında biri varken model boşuna meşgul, robot geç cevap veriyor.** Yakındaki kişi "tehlike" sayılıyor, model 50 saniyede 9 kez soruluyor (zamanın %58'i). O sırada cevabın ilk sözü 0,2 yerine 2-3 saniyede geliyor (bir kez 7,7) | `processor_vlm_signals.py:64`, `config/agent.yaml:237` | Ç |
| c | **Dil modeline çoğu zaman yalnız sayı gidiyor.** Yeni bir yabancı için modele bakma izni yok; "1 kişi ve 0 nesne algılandı." yazılıyor ve daha önceki zengin sahne anlatımını siliyor | `processor_vlm.py:395`, `processor_vlm_signals.py:43` | Ç |
| d | Sahne cevabı 256 kelime parçasında kesiliyor: 6 denemenin 5'inde yarım kaldı | `ollama_vlm_client.py:138` | Ç |
| e | **Kamera kapalıyken "odada kimse yok" deniyor.** Çevresel görüş (`scene_register`) veri gelmediğini söylemiyor. Herkesi sağ altta gösteriyor, iki yabancıyı bir sayıyor, hareketi hiç almıyor | `modules/autonomy/services/scene_register.py:107`, `brain_parts/perception_context.py:139` | Ç |
| f | **Duygu, ışıktan tahmin ediliyor.** Aynı yüz karanlıkta "üzgün", aydınlıkta "şaşkın" çıktı; robot buna göre teselli edebiliyor | `modules/vlm_bridge/services/face_emotion.py:138` | Ç |
| g | Yalnız sandalye varken "insan var" deniyor. Model "Bilinmiyor" yazarsa bu bir tanıdık adı sayılıyor | `modules/agent_core/services/sensor_loop.py:178`, `world_state.py:77` | Ç |
| h | Kimin sahip olduğu yan kopyaya yazılıyor, sonuçları okuyanlar görmüyor | `processor_stream.py:121` | Ç |
| i | Karşıda kimse yokken "yüzünü kaydet" bir önceki yüzün yeriyle kayıt yapıp "oldu" diyor | `face_manager.py:394` | Ç |
| j | Onda bir karede yüz kaçınca 20 saniyede 18 kez "gitti", 18 kez "geldi" olayı çıkıyor | `processor_identity.py:158` | Ç |
| k | Mesafe olduğundan yakın: 2 metredeki yüze 1,2 m deniyor (mercek değeri 640 piksel için, resim 1280) | `processor_identity.py:350` | Ç (hesap) |
| l | PC görüntü sunucusunun adresi elle yazılmış. Üç başarısız denemeden sonra robot yeniden başlayana kadar hiç denenmiyor. Yazı okuma aracı da ona bağlı | `config/agent.yaml:257`, `processor_vlm.py:200` | Ç+K |
| m | Kamera modülünün `config/config.yml` dosyası okunmuyor; içindeki duygu, bütçe ve cevap uzunluğu ayarları etkisiz | `modules/vlm_bridge/config_loader.py` | Ç+K |

### Yaş tahmini

**Bugün yok.** Yalnız PC sunucusunda isteğe bağlı bir seçenek; açılsa bile robot gelen yaşı kaydetmeden atıyor (Ç).

Yeni model gerekmiyor, elimizdeki model yapabiliyor. Kişinin resimden kesilmiş parçası ayrıca sorulunca:

| Örnek | Model ne dedi (3 deneme) | Süre |
|---|---|---|
| 77 yaşındaki kişinin portresi | yaşlı, 65-80/85 | 0,6 sn |
| İki yetişkin | 50-70 ve 35-55, her seferinde aynı | 0,6-0,7 sn |
| Uzaktaki iki kişi (yüz ~50 piksel) | 25/30-45 ve 30-50 | 0,6-0,8 sn |

Çocuk ve genç fotoğrafıyla denenmedi; örnek sayısı az. Aynı model portredeki kadını sahne anlatımında "erkek" diye yazdı, bu yüzden **cinsiyet söylenmemeli**.

Dış kaynak: 34 modelin karşılaştırıldığı [ön baskı](https://arxiv.org/html/2602.07815), genel görme modellerinin ortalama 5,65 yıl, yaş için eğitilmişlerin 9,88 yıl yanıldığını bildiriyor (en iyileri 4,32 ve MiVOLO 5,10). Bizimki kadar küçük bir model orada yok. Aynı yazıda görme modelleri 18 yaş altının %16-29'unu yetişkin sanıyor. Sonuç: yaş **aralık** olarak ve yalnız konuşma tonu ile sohbet için kullanılmalı; izin veya güvenlik kararı buna bağlanmamalı.

### Öneri: tek merkez

```
yonga (kutu + iz no) ─┐
YuNet (yüz yeri) ─────┼─► KİŞİ LİSTESİ ─► beyin, bakış, takip
SFace (ad, oylama) ───┘   (tek kayıt)  ─► dil modeline tek metin
                               │ ▲
                    "bakılsın mı?" │ kişi kartı: yaş aralığı, ifade, giysi
                               ▼ │
                        TEK MODEL KAPISI ─► VLM
```

| # | Yapılacak | Çözdüğü | Boyut |
|---|---|---|---|
| 6B.1 | **Tek kişi listesi.** Her kişi bir iz: yer, uzaklık, ad ve emin olma, ilk/son görülme. 1-2 saniye kaybolan gitmiş sayılmaz. Yonga yoksa YuNet tek başına yeter. "Kamera kapalı" ile "kimse yok" ayrı söylenir | c, e, g, h, j, k; 6.3 | O |
| 6B.2 | **Tanıma yalnız YuNet + SFace.** ORB kalkar. Kişi başına birkaç açıdan kayıt, ad birkaç karede oylanır. O anda yüz yoksa kayıt reddedilir | a, i; 9.2 ve 9.4'ün temeli | O |
| 6B.3 | **Tek model kapısı.** Sıra: soru, eşya arama, yeni kişi, sahne değişti, eşya sayımı. Kullanıcı konuşunca süren arka plan bakışı bırakılır. İnsan tehlike sayılmaz. Sayı cümlesi zengin anlatımı ezmez | b, c, d | O |
| 6B.4 | **Kişi kartı.** Biri gelince bir kez: yaş aralığı, yüz ifadesi, giysi. Parlaklık kuralı kalkar | f, yaş | K-O |
| 6B.5 | **Dil modeline tek metin**, altı kopya yerine: kim, nerede, ne kadar emin, kaç saniye önce. "Ne görüyorsun?" sorusunda resim doğrudan sohbet modeline verilir | c, e, g | O |
| 6B.6 | PC görüntü sunucusu yolu, `inference_budget.py`, `budgeted_inference.py`, örnek kişiler (Alice, Bob) ve etkisiz ayarlar kalkar; yazı okuma VLM'e geçer | l, m | K-O |

**Neden işe yarar (Ç):**

| Deneme | Bugün | Öneri |
|---|---|---|
| Robot bakarken ilk söz | 2,1-7,7 sn | bakış bırakılınca 0,18-0,23 sn |
| "Ne görüyorsun?" ilk söz | iki adım 0,82 sn, ayrıca araç seçme süresi | resim doğrudan 0,39 sn |
| Yaş ve ifade | yok; tüm sahneyle birlikte sorulunca 3,5-4,7 sn | kişi başına 0,6-0,8 sn |
| Yüz arama (PC, 4 iş parçacığı) | 1280 piksel, 88 ms | 640 piksel, 16 ms |
| Yazı okuma | PC sunucusu yok, çalışmıyor | VLM üç satır Türkçe notu doğru okudu, 0,7 sn |

640 pikselde resmin kenarındaki yarım yüz kaçtı; ara sıra tam boy bakmak gerekir. Tanıma, aynı fotoğraf küçültülünce 5-6 metreye denk gelen boyda da tuttu (benzerlik 0,89, sınır 0,36). Gerçek ışık ve açıda daha kısa olur.

**Dış kaynaklar:**
- [Pi AI Camera belgesi](https://www.raspberrypi.com/documentation/accessories/ai-camera.html) ve [model listesi](https://github.com/raspberrypi/imx500-models): yonga için hazır **yüz modeli yok**, örneklerin hepsi tek ağ yüklüyor. Yüz bu yüzden Pi işlemcisinde kalmalı. Listedeki YOLO modelleri AGPL lisanslı; bugün kullanılan SSD MobileNet MIT.
- [OpenCV ölçümleri](https://github.com/opencv/opencv_zoo/blob/main/benchmark/README.md): Pi 4'te YuNet 6 ms (160×120 resim), SFace 69 ms. Pi 5 değeri bulunamadı. SFace her karede değil, yeni izde çalışmalı.
- [Yüz ifadesi modeli](https://github.com/opencv/opencv_zoo/tree/main/models/facial_expression_recognition): 4,6 MB, Apache 2.0, 7 ifade, bildirilen doğruluk %88. PC kapalıyken de ifade istenirse yedek seçenek; indirme onayı gerekir.
- [Ollama](https://docs.ollama.com/faq): ekran kartında varsayılan olarak model başına tek istek; sıradakiler bekler. Öncelik ayarı belgede yok, bu yüzden sırayı robot yönetmeli.
- KVKK: yüz kaydı [özel nitelikli veri](https://www.mevzuat.gov.tr/mevzuat?MevzuatNo=6698&MevzuatTur=1&MevzuatTertip=5) (md. 6). Kişinin kendisi ve aynı evdeki aile için, veri kimseye verilmeden yapılan kullanım kanun dışında (md. 28). Misafir bunun içinde görünmüyor: **misafirin yüzü ve yaşı sorulmadan kaydedilmemeli**. Hukuki görüş değildir.

*Kabul:* yabancı hiçbir zaman tanıdık adıyla anılmaz; biri 1 metrede dururken model dakikada en çok bir kez sorulur ve ilk söz 0,5 saniyeyi geçmez; kamera kapalıyken "kimse yok" denmez; aynı kişi 1 saniye kaybolunca yeniden selamlanmaz; yaş yalnız aralık olarak söylenir.

## Faz 6 ve 6B sonucu (2026-12-26)

Kod ve testler PC'de. **Pi'de, gerçek AI Camera'yla ve robotta denenmedi.**

| # | Şimdi |
|---|---|
| 6.1 | Dışarıdan gelen her istek anahtar ister, okuma uçları da. Açık yollar listede |
| 6.2 | Acil durdurmanın durumu tek yerde (`estop_state.py`), web ve terminal konsolu aynısını gösterir ve çözebilir. Karta ulaşmayan istek "durduruldu" yazmaz |
| 6.3, 6B.1 | `people_list.py`: tek kişi listesi. Yonga verisi olmadan da yüzle insan bulur, 2 saniyeye kadar kaybolan gitmiş sayılmaz |
| 6.4 | Renk çevrimi yalnız gerçekten gerekince yapılır |
| 6.5 | Model cevabın ortasında kesilince kısa bir söz söylenir |
| 6.6 | Her cümle kendi dilinin sesiyle okunur |
| 6.7 | Şablondaki örnek anahtar kabul edilmez; boş anahtar `.env` içindekini ezmez |
| 6B.2 | Yalnız YuNet + SFace. Ad için son bakışların yarısından çoğu anlaşmalı. Kayıt birkaç resimle; yüz yoksa, birden çok yüz varsa ya da sahibin adına başka yüz gelirse reddedilir |
| 6B.3 | `model_gate.py`: tek kapı, sıra soruda. Biri konuşunca robotun kendi bakışı bırakılır |
| 6B.4 | Kişi kartı: yaş aralığı, ifade, giysi. Saklanmaz. Yerinde başkası durunca kart silinir |
| 6B.5 | Dil modeline tek metin (`scene_text.py`). Kamerayla ilgili soruda resim doğrudan sohbet modeline gider (`picture_question.py`; 29 Aralık'ta değişti, bkz. [GORME_PLANI.md](GORME_PLANI.md)) |
| 6B.6 | Bölündü: yazı okuma görme modeline geçti, örnek kişiler ve etkisiz ayarlar kalktı. PC görüntü sunucusunun kodu duruyor, yalnız model cevap vermezse devreye girer (karar 4) |

Silinen dosyalar (`modules/vlm_bridge/services/`): `processor_vlm_signals.py`, `vision_sampler.py`, `vision_request_gate.py`, `one_request.py`, `face_emotion.py`, `inference_budget.py`, `budgeted_inference.py`.

**Gerçek model ve örnek fotoğraflarla (PC):**

| Deneme | Sonuç |
|---|---|
| Kaydedilen kişi / iki yabancı | adı doğru / ikisi de "bilinmiyor" |
| Kişi karşıda dururken 14 saniye | model iki kez soruldu: kişi kartı ve sahne |
| Robot kendi kendine bakarken soru gelince modelin ilk sözü (3 deneme) | 0,31-0,32 sn; bakış bırakılmasaydı 1,65-1,70 sn |
| "Ne görüyorsun?" (cevabın tamamı) | 1,2-1,5 sn, resim modelde, ad doğru |
| "Ne giyiyorlar?" | 0,6-0,8 sn, ikisini de anlattı |
| Kamera kapalı, "Odada kim var?" | "görüntü alamadığı için söyleyemiyorum" |

**Yaparken bulunanlar:**
- Kamera metni hızlı karara da ekleniyordu ve 44 Türkçe komutun 33-37'sinde kararı değiştiriyordu ("müziği durdur" acil durdurma oluyordu). Kaldırıldı.
- Yerine başkası geçince yeni kişi eskisinin yaşını ve giysisini alıyordu. Düzeltildi.
- Eski sahnedeki eşyalar "görünen" diye söyleniyordu. Şimdi "O sırada" diye ayrılıyor.

**Robotla bakılacak:** renkler (kırmızı bir şey göster), Pi'de saniyedeki resim sayısı, gerçek ışıkta tanıma, uzaklık, kamera kafayla dönerken kişinin aynı kalması.

## Faz 7 — Pi 5 kurulumu

**Kodu bitti (2026-12-26);** sonuç [aşağıda](#faz-7-sonucu-2026-12-26). Tablo yapılmadan önceki durumu anlatır.

| # | Sorun | Yer | Kanıt | Boyut |
|---|---|---|---|---|
| 7.1 | **Servis açılmaz.** Ön kontrol `picamera2` paketini sanal ortamda arıyor, kurulum onu sistemin Python'ına kuruyor. İki kurulum betiği birbiriyle çelişiyor | `deploy/systemd/sentrybot.service:11`, `tools/pi_runtime_readiness.py:48`, `scripts/install_all.sh:69` | K | O |
| 7.2 | **Işıklar yanmaz.** `pi5neo` kurulmuyor. Kurulunca hız 3 kat yanlış, renkler iki kez çevriliyor, saniyede ~10 kare | `modules/visual_output/neopixel/requirements.txt:4`, `services/driver.py:54`, `:191` | Ç+? | O |
| 7.3 | **Kulaklar oynamaz.** Yalnız `pigpio` kuruluyor, o Pi 5'i desteklemiyor; `lgpio` kurulmuyor | `modules/expression/piservo/requirements.txt:4` | Ç+? | K |
| 7.4 | Kamera köprüsü `cv2` ister, kurulum sistem Python'ına kurmuyor. Köprü ölürse yeniden başlamıyor | `modules/camera/services/capture_bridge.py:24` | Ç+? | K |
| 7.5 | SPI, I²C ve I²S'i açan adım yok; yüz, ışık ve ses bunlara bağlı | `scripts/install_all.sh` | K | K |
| 7.6 | **Benzetimdeki parça "sağlam" görünüyor.** Sahte kulak, ışık ve duran kamera sağlık kontrolünde `ok` | `/healthz`, `modules/system_control/diagnostics/services/selftest.py:57` | Ç | O |

*Kabul:* tek kurulum komutu; açılışta hangi parçanın gerçek, hangisinin sahte olduğu tek satırda yazar.

## Faz 7 sonucu (2026-12-26)

Kod ve testler PC'de, köprü ile sunucu ayrıca WSL'de (Linux). **Pi'de, gerçek kamera, ışık ve kulakla denenmedi; `install_all.sh` baştan sona hiç çalıştırılmadı.**

| # | Şimdi |
|---|---|
| 7.1, 7.5 | Tek komut: `scripts/install_all.sh`. Paketler, SPI, I²C, ses kartı, sesler, denetim. Çelişen iki betik (`tools/pi_dependency_installer.sh`, `tools/pi_model_downloader_layout.sh`) silindi. Servis yalnız olmazsa olmaz eksikte açılmaz |
| 7.2 | `pi5neo` kuruluyor, hız 800, renk bir kez çevriliyor, kare başına bekleme 100 ms yerine 0,5 ms |
| 7.3 | Kulaklar `lgpio` ile; `pigpio` kodu kalktı |
| 7.4 | Köprü ölür ya da susarsa yeniden başlar. 3 saniyeden eski resim "şu an" diye verilmez. Kamerayı iki ayrı yer kuruyordu, tek yer oldu (`from_config.py`) |
| 7.6 | Açılışta ve `/healthz` içinde parça listesi (`body_parts.py`); konsol kartları ve öz denetim aynı bilgiyi kullanır |

**Yaparken bulunanlar:**
- AI kameranın gördükleri köprüden hiç geçmiyordu; robot Pi'de kişileri yongadan göremezdi. Şimdi geçiyor.
- Ağ geçidi, ışıkların parlaklık ve akım sınırı ayarını okumuyordu. Düzeltildi.
- Terminal konsolunun kartları olmayan bir alana baktığı için hep "OK" gösteriyordu. Düzeltildi.
- Köprü, "paket kurulu değil" diyerek kapanan kamera programını sözünü bitirmeden öldürüyordu; Linux'ta sonsuza dek yeniden denerdi. Yalnız Linux denemesinde çıktı, düzeltildi.

**Aynı gün istenenler:**
- **EMA sesi:** `scripts/setup/install_ema_model.py` indirir ve denetler, kurulum da çağırır. Aynı gün kullanıcının isteğiyle etkin Türkçe ses oldu. Üç cümlelik denemede yerel tanıyıcı EMA'yı neredeyse eksiksiz, Rick'i yer yer yanlış anladı.
- **Tek uzak sunucu:** `services/remote_server` üç eski sunucunun yerini aldı; tek adres, tek anahtar ([anlatım](../../services/remote_server/README.md)). Robot tarafı kapalı gelir. Docker paketi hiç kurulup denenmedi, yalnız tanımı denetlendi.

**Robotla bakılacak:** kurulumun baştan sona bitmesi, açılış listesinde yedi parçanın da "çalışıyor" olması, ışık renkleri (kırmızı, yeşil, mavi sırayla), kulakların yönü, mikrofon ve hoparlörün aynı anda çalışması, kamera kablosu çekilip takılınca görüntünün dönmesi, bellek.

## Faz 8 — Gündelik yardımcı

| # | Eksik | Bugün | Boyut |
|---|---|---|---|
| 8.1 | **Hatırlatma, zamanlayıcı, alarm** | Araç yok. Hafıza aracı "hatırlatma" kaydettiğini söylüyor, hiç çalmıyor. Zamanlayıcının konuşma işi de bozuk (`say` diye bir işlev yok) ve tek seferlik iş bilmiyor | O |
| 8.2 | Zamanlayıcı işleri | Ağ kontrolü (`aiohttp` kurulu değil), saatlik öz denetim, olay ve bildirim işleri hata veriyor (`modules/common/job_types.py`) | K-O |
| 8.3 | **Hava durumu** | Yalnız genel internet araması | K |
| 8.4 | "Sesi kıs / aç" | Araç yok | K |
| 8.5 | "Bunu unut" | İşlev var, araç yok | K |
| 8.6 | PC kapalıyken temel komutlar (saat, ışık, kafa) | Yapmıyor ama "not ettim" diyor; hiçbir yere not etmiyor | O |

Sonraya: alışveriş listesi, takvim, müzik. Kaynak ve hesap seçimi ister.

**8.1 ve 8.2 yapıldı (27 Aralık 2026).** Hatırlatma, alarm ve zamanlayıcı konuşarak kurulur, listelenir ve iptal edilir ([anlatım](../../modules/system_control/scheduler/README.md)). Yeniden başlatmada kaybolmaz, robot kapalıyken kaçan tek seferlik hatırlatma açılışta söylenir. Zamanlayıcının beş iş türü de gerçek servislerle çalışıyor. Saatlik öz denetim artık yalnız bakar; onarılmasaydı mikrofonu ve kamerayı kendiliğinden açacaktı. Gerçek dil modeliyle yazılı denendi, robotta denenmedi.

**8.3-8.6 yapıldı (27 Aralık 2026).** Hava durumu gerçek tahminden gelir; robot yaşanan şehri ilk soruda sorar ve aklında tutar. Ses konuşarak kısılıp açılır, yeniden başlatmada kalır. "Bunu unut" bilgiyi bütün hafızalardan siler, birkaç not uyuyorsa hangisi olduğunu sorar. Dil modelinin bilgisayarı kapalıyken saat, tarih, hava, hatırlatma, ışık, baş, dans, melodi, ses ayarı, pil ve "dur" çalışır; robot diğer her şeyde yapamadığını söyler ([anlatım](../../modules/agent_core/README.md)). Gerçek dil modeliyle ve model kapalıyken yazılı denendi, robotta denenmedi.

*Kabul:* "10 dakika sonra hatırlat" robot yeniden başlasa da zamanında söylenir.

## Faz 9 — Kişiler ve hafıza

| # | Sorun | Yer | Kanıt | Boyut |
|---|---|---|---|---|
| 9.1 | **Kişi hakkındaki yeni bilgi eskisini siliyor.** "Fındığa alerjisi var", ardından "kız kardeşi Ayşe": alerji gidiyor | `modules/cognitive_memory/services/world_memory_rag.py:298` | Ç+K | K-O |
| 9.2 | **"Beni takip et" listedeki ilk kişiyi izliyor.** Hedef "owner", yüzün adı ise gerçek ad | `modules/vlm_bridge/api/control.py:68`, `services/processor_follow.py:253` | Ç+K | K |
| 9.3 | Son 10 saniyede başka biri göründüyse sahibin sözü ona yazılıyor | `modules/autonomy/services/brain_parts/owner_guard.py:163` | Ç+K | K |
| 9.4 | "Bu Ayşe", "Ben kimim?", "Beni hatırla" yarım: ad kaydediliyor, yüz kaydedilmiyor. Yakınlık ziyareti değil kamera karesini sayıyor | araçlar `remember_person`, `register_face` | Ç | O |
| 9.5 | Araçlar iş olmadan "oldu" diyor: takip, odaklanma, yazı okuma, kişi güncelleme | `modules/agent_core/services/tools/vision_tools.py:115`, `:158`, `:168`, `:195` | Ç+K | K |
| 9.6 | Sesten tanıma hiç öğretilmiyor ve yöntemi zayıf: yapay denemede kadın sesi "Emir" sayıldı | `modules/voice/speaker_id` | Ç | B |
| 9.7 | Kart (RFID) sahibi hiç tanımıyor: izinli kart listesi boş, okuma aralığı izin süresinden uzun | `modules/arduino_serial/config/config.yml:47` | K | K |

**9.1 ve 9.5 yapıldı (27 Aralık 2026).** İnsanın söylediği her bilgi ayrı bir not olur ve günüyle saklanır; kameranın gördüğü yalnız kendi eski kaydının yerine geçer. Araçlar modülün "olmadı" cevabını artık olduğu gibi aktarır. Boş söz denetimi (`empty_promises.py`) not, hatırlatma ve dans sözlerini de tanır, başarısız aracı yapılmış saymaz.

**9.2, 9.3 ve 9.4 yapıldı (27 Aralık 2026).** "Beni takip et" konuşan kişiyi, "sahibini takip et" sahibi izler; yüzü bilinmeyen birini izliyormuş gibi yapmaz. Kimin konuştuğu yalnız o an görünen yüzden anlaşılır, başkasının eski görüntüsü sayılmaz. "Bu Ayşe", "beni hatırla, ben Can" ve "yüzümü kaydet" adı ve yüzü birlikte kaydeder; yüz yalnız söylenen adla kaydedilir, ad yoksa robot sorar, yüz görünmüyorsa yalnız adı kaydettiğini söyler. "Ben kimim" kameradaki yüze göre cevaplanır, robot tahmin etmez. Beş dakikadan kısa ayrılıklar yeni ziyaret sayılmaz. 9.6 (sesten tanıma) araştırıldı, [sonucu ve adımları](SES_TANIMA_VE_RESIM.md) onay bekliyor; 9.7 (kart) duruyor.

## Faz 10 — Hareket ve konsollar

| # | Sorun | Yer | Kanıt | Boyut |
|---|---|---|---|---|
| 10.1 | **"Dans et", "numara yap": robot yaptım diyor, bir şey olmuyor.** `animation` ve `sound` eylemlerini karşılayan kod yok, dans dosyası da yok | `modules/agent_core/services/agent_handlers.py:385-401` | Ç+K | O |
| 10.2 | Pil azalınca Pi tarafı tepki vermiyor: yorgunluk, "pilim azaldı" sözü ve yüzdeki pil çizgisi hiç yazılmayan bir değeri okuyor | `modules/autonomy/services/living_needs.py:75`, `modules/visual_output/oled_faces/xOledFacesService.py:287` | K | K |
| 10.3 | Uzun animasyonlar sürerken başarısız sayılıyor, üstüne ikinci hareket biniyor | `modules/autonomy/services/client_parts/client_hardware.py:169` | Ç | K |
| 10.4 | Terminal konsolunda F6, F7, F8, Ctrl+R, Ctrl+K ve q çalışmıyor | `modules/runtime_console/tui_app.py:91-104` | Ç+K | K |
| 10.5 | Web konsolunda mesafe, sıcaklık ve denge boş; ihtiyaç çubukları hep 50/50/85; Hızlı/Dengeli/Derin hata veriyor | `modules/runtime_console/web/app.js` | Ç | O |
| 10.6 | `/status` ağ geçidi yerine ses profillerini gösteriyor; terminal konsolu bu yüzden 0 servis sayıyor | `modules/voice/speaker_id/api/router.py:127` | Ç+K | K |
| 10.7 | Etkisiz ayarlar: kamera kare hızı, ışık akım sınırı; `/config/set` modül dosyasına yazıyor, `agent.yaml` eziyor | `modules/gateway/services/bootstrap_hardware.py:292` | Ç+K | O |
| 10.8 | "Bana resim çiz": üretim kapalı, resim yalnız önizleme sayfasında | `config/agent.yaml:748` | Ç+K | K; gerçek ekran B |

**10.1 ve 10.3 yapıldı (27 Aralık 2026).** İki dans ve iki numara var ([anlatım](../../modules/expression/animate/README.md)); `play_animation` aracı başlatır. Gösteri ilk adımdan sonra cevap verdiği için uzun sürünce başarısız sayılmıyor, baş gösteri boyunca başka harekete kapalı. Karşılayanı olmayan eylem türü artık "sıraya alındı" demek yerine reddediliyor. Tekerlekli dans, tekerlek denemesinden sonraya kaldı.

**10.2, 10.4, 10.5 ve 10.6 yapıldı (27 Aralık 2026).** Kartın ölçtüğü pil tek yerden (`arduino_serial/services/power_state.py`) beyne, yüze ve konsollara gider. Pil %20'nin altına inince robot bir kez söyler, gözleri ve hareketleri yorulur; %30'u geçince düzelir. Prizdeyken yüzde uydurmaz. Sınırlar ve sözler `modules/autonomy/config/config.yml` → `battery`. Terminalde Ctrl+K ve Ctrl+C yazı kutusundayken de çalışır. Web'de gövde sıcaklığı kartın en sıcak sensöründen gelir, pil ana kartın satırında yazar, Hızlı/Dengeli/Derin robotun kaç adım düşünebileceğini değiştirir (`agent_core/services/realtime_profile.py`), Engel Kaçınma ve Baş Canlılığı düğmeleri bilinmeyen durumu "kartın ayarında" diye gösterir. `/status` artık ağ geçidinindir; bir adresi iki modülün almadığını `tests/modules/gateway/test_one_owner_per_address.py` denetler. Bu sırada çıkan bir hata da düzeltildi: "17:23" ve "36.4" ortasından bölünüp iki ayrı cümle gibi okunuyordu.

**10.7 yapıldı (27 Aralık 2026).** Kameranın tek hızı `fps_target`'tır; ışık akım sınırı uygulanır. `agent_core` ve `ai_provider` kendi `config.yml` dosyalarını hiç okumuyordu, artık okuyor (`agent.yaml` yine üstte). `/config/set` ayarı `agent.yaml` içinde de değiştirir ve açıklamaları korur. Hangi modelin konuştuğu yalnız `agent.yaml` içindedir. Hiçbir kodun okumadığı satırlar silindi; `tests/test_settings_are_read.py` yenisini geçirmez.

**Web'deki 2-3 saniyelik gecikme giderildi (27 Aralık 2026).** Kart yokken her yoklama sayfanın resmini 2,1 saniye durduruyor, komutlar da onu bekliyordu (`arduino_serial/transports/esp_transport.py`). Artık komut 0,05 saniyede cevaplanır, 0,13 saniyede sayfada görünür; kart varken de aynı hızdadır (taklit kartla ölçüldü).

**10.8 incelendi:** resim programı ve modeller bilgisayarda kurulu, robota bağlı değil. [Eksikler ve plan](SES_TANIMA_VE_RESIM.md) onay bekliyor.

## Robotla deneme

Faz 7'den sonra, robot yanındayken: ESP yazılımını yükle, tekerlekler takozdayken "dur", kafa ve kamera yönü, mikrofonla hoparlörün aynı anda çalışması, ışık renkleri, Pi'de hız ve bellek. Tekerleğin kendi kararıyla dönmesi bu denemeden önce açılmaz.

## Sağlam bulunanlar

Yüz ekranı, duygu dağıtımı (ışık, yüz, kulak, kafa), etkileşim kuralları, durum yöneticisi, POST uçlarının anahtar denetimi, 46 aracın çoğu, web araması. MCP istemcisinde yalnız örnek sunucu tanımlı.

## Bakılmayanlar

Gerçek Pi ve ESP, gerçek mikrofonla ses tanıma başarısı, `data/` içeriği, veritabanlarının büyümesi, ComfyUI modelleri, Telegram ve Discord gönderimi.

## Karar bekleyenler

1. Müzik, takvim ve alışveriş listesi istenir mi (Faz 8 sonrası).
2. Sesten kişi tanıma: 26,5 MB'lık bir modelle bilgisayarda denensin mi ([ayrıntı](SES_TANIMA_VE_RESIM.md)).
3. "Bana resim çiz" bağlansın mı: her resimde robot yaklaşık bir dakika sohbet edemez ([ayrıntı](SES_TANIMA_VE_RESIM.md)).

"Tester" yüz kaydı kullanıcının isteğiyle silindi (2026-12-26): `data/faces.json` ve `data/social.sqlite3` içindeki boş kişi kaydı.

# Sesten kişi tanıma ve resim çizme (2026-12-27)

[Modül planının](MODUL_TARAMASI_VE_PLAN.md) 9.6 ve 10.8 satırları için araştırma. Ses modeli izinle indirildi ve bilgisayarda ölçüldü (aşağıda); **robota eklenmedi.** Resim işi onay bekliyor.

## 1. Sesten kişi tanıma (9.6)

**Sonuç: Pi'ye sığar, yeni paket gerekmez.** Robotta kurulu olan `sherpa-onnx` 2.0.4 bu işi yapan sınıfı (`SpeakerEmbeddingExtractor`) zaten içeriyor. Eksik olan tek şey 26,5 MB'lık bir model dosyası ve öğretme konuşması.

### Bugünkü durum

`modules/voice/speaker_id` sesin kabaca tonuna bakar (20 bant ve perde). Yapay denemede bir kadın sesini "Emir" saydı. Hiç ses öğretilmediği için şu an kimseyi tanımaz, zararı da yoktur. Ölçüm nedenini gösterdi: bütün sesler ona 0,97-1,00 benzer geliyor. Tek kişi öğretilirse **herkesi** o kişi sanır, iki kişi öğretilirse **kimseyi** tanımaz. Kayıt yeri, adresleri ve beyne giden yol hazırdır; değişecek olan yalnız `services/voiceprint.py`.

### Bilgisayarda ölçüm (27 Aralık)

12 yapay ses (4 ses, her biri kalın ve ince haliyle), kişi başına 3 cümleyle öğretme ve 8 cümleyle deneme; yankı ve gürültü eklendi. "Tanıdı", tanımadığı seslerin en çok %1'ine isim verecek kadar sıkı eşikle ölçülmüştür.

| Cümle | Bugünkü yöntem tanıdı | Yeni model tanıdı | Yeni model en yakını doğru buldu |
|---|---|---|---|
| Tam (ort. 2,7 sn), sessiz oda | %7 | **%100** | %100 |
| En çok 3 sn, normal oda | %19 | **%99** | %100 |
| 2 sn, normal oda | %6 | **%92** | %100 |
| 1 sn, normal oda | %5 | %64 | %100 |
| En çok 3 sn, gürültülü | %1 | %65 | %100 |
| 2 sn, gürültülü | %3 | %50 | %100 |

- **Süre:** 3 saniyelik ses bir çekirdekte 246 ms, iki çekirdekte 101 ms (bu bilgisayarda; Pi'de ölçülmedi). **Bellek:** 69 MB, açılışı 0,15 saniye.
- **Eşik** 0,60-0,67 arasında çıktı; altı, benzer sesleri karıştırıyor.
- **Yanlış isim:** öğretilmiş 12 kişi arasında hiç olmadı.
- **Bunlar gerçek insan değil.** Yapay ses her gün aynı çıkar, insanınki yorgunlukla, hastalıkla, uzaklıkla değişir; gerçek sonuç daha düşük olur. Öte yandan aynı sesin kalın ve ince hali birbirine çoğu insandan daha yakındır. Karar için evdekilerin sesi gerekir.
- Dosya `models/speaker-id/` altındadır (git dışı), özeti yayımlanan kayıtla aynıdır.

### Modeller

| Model | Dosya | Hata: tam cümle / 3 sn / 2 sn | İş yükü | Not |
|---|---|---|---|---|
| **WeSpeaker ResNet34 (öneri)** | 26,5 MB | %0,97 / %1,84 / %2,71 | 6,84 G | Kısa seste sonucu kararlı, dosyası hazır |
| CAM++ | 29,3 MB | %0,73 / – / – | 1,72 G | Yaklaşık 2,5 kat hızlı, ama hazır dosyalarda sonuç sesin **uzunluğuna** göre kayıyor ([hata kaydı](https://github.com/k2-fsa/sherpa-onnx/issues/4201)); düzeltme 19 Kasım 2026'da girdi, dosyaların yenilendiği görülmedi |
| ERes2NetV2 | 71 MB | %0,61 / %0,98 / %1,48 | 12,6 G | Kısa cümlede en iyisi, ama listede hazır olanı yalnız Çince |

Hata, "başkasını o kişi sanma" ile "kişiyi tanımama" oranının eşit olduğu noktadır; İngilizce kayıtlarla ölçülmüştür. Tam cümle sayıları ile kısa cümle sayıları ayrı makalelerdendir, birebir karşılaştırılmaz. İş yükü bir işlemci çekirdeğinin yapacağı hesaptır.

**Bilinmeyenler:** Türkçe için ve Pi 5 için yayımlanmış bir ölçüm bulunamadı. Bir çalışma, eğitim ve kullanım dili farklı olunca başarının belirgin düştüğünü Türkçe kayıtlarla göstermiş. Robotun "dur", "sola bak" gibi komutları 2 saniyeden kısadır; oralarda ses tek başına güvenilir olmaz.

**Lisans:** WeSpeaker bu modeli verisinin lisansıyla, CC BY 4.0 ile verir: kaynak gösterilerek ticari kullanım da serbesttir.

### Nasıl çalışmalı

- **Önce yüz, sonra ses.** Yüz görünüyorsa o geçerlidir. Görünmüyorsa ve ses yeterince uzunsa ses söyler. İkisi çelişirse robot isim söylemez.
- **Emin değilse "bilmiyorum".** Eşik, yanlış isim söylemeyi 100'de 1'in altında tutacak biçimde sizin seslerinizle ayarlanır.
- **Kilit değildir.** Ses, telefondan çalınan bir kayıtla kandırılabilir. Yalnız hitap ve kişi notları için kullanılır; sahibine özel işler için kullanılmaz.
- **Öğretme konuşarak olur:** "Hey Mycroft, sesimi öğren" → robot adı sorar, beş cümle söyletir (15-20 saniye), sonunda bir cümleyle dener.
- **Kayıt saklanmaz.** Diskte yalnız sayı dizisi durur (`data/`, git dışı). "Beni unut" sesi de siler. Ses izi kişisel veridir, yalnız kişinin kendisi öğretebilir.

### Adımlar

1. **Bilgisayarda deneme.** ~~Model indirilir, yapay seslerle ölçülür~~ (yapıldı); evden 2-4 kişi robotun mikrofonuna onar cümle söyler. Devam şartı: 3 saniyelik cümlelerin en az %90'ı tanınır, yanlış isim %1'i geçmez. Geçemezse iş burada biter.
2. `voiceprint.py` yeni modelle değişir; kayıt yeri ve adresler aynı kalır.
3. Konuşarak öğretme, "beni unut" ve web'de "tanıdığım sesler" listesi.
4. Pi'de hız ve bellek ölçümü. Cümle bittikten sonra ses tanıma cevabı bekletmez, yan işte çalışır.

**Gereken:** evdekilerin ses vermesi.

## 2. "Bana resim çiz" (10.8)

**Sonuç: parçaların hepsi var, birbirine bağlı değil.** ComfyUI ve resim modelleri (38 GB) sizin bilgisayarınızda kurulu; 8-14 Aralık'ta 10 resim çizilmiş. Kayıtlara göre 1664×2496'lık bir resim **41-50 saniye** sürüyor. Bizim çizim tarifimiz sizin çalışan tarifinizle aynı parçaları kullanıyor.

### Ne eksik

| # | Eksik | Bugün ne oluyor |
|---|---|---|
| 1 | Resim programı (ComfyUI) kapalı, onu robota bağlayan `services/remote_server` da çalışmıyor; `.env` içinde adresi yok | "Bana kedi resmi çiz" hata veriyor |
| 2 | Robot çizemeyeceğini bilmiyor | Deniyor, "hata oluştu, tekrar deneyeyim mi?" diyor |
| 3 | Ekran kartı 8 GB; robotun beyni açıkken 6,6 GB'ı dolu. Resim için beyin boşaltılıyor, sonra **kimse geri yüklemiyor** | Resim sürerken sorulan soru beyni geri çağırır, ikisi de yavaşlar; resimden sonraki ilk cevap gecikir |
| 4 | Resmin tarifini ikinci bir model (`nemotron`, 7,9 GB) yazıyor | Çizmeden önce beyin gereksiz yere bir kez daha değişiyor |
| 5 | Resim yalnız Kamera sayfasındaki küçük kutuda görünüyor | Ana sayfada bir şey olmuyor, ilerleme görünmüyor |
| 6 | Robotta resim gösterecek ekran yok (gözler 128×64 tek renk, LCD yalnız yazı) | Buna rağmen "ekrana yansıttım" diyor |

### Plan

1. **Dürüst cevap.** Çizim aracı yalnız resim programı cevap verirken sunulur. Kapalıysa robot "resim çizen program kapalı" der. (Resim hiç bağlanmasa da yapılmalı.)
2. **Tek komutla açma.** Windows'ta resim programını penceresiz ve `remote_server`'ı birlikte açan bir betik. Robot WSL'deyken adres `http://127.0.0.1:8090`; Pi'de bilgisayarın ev ağı adresi ve anahtar gerekir.
3. **Beynin nöbeti.** Robot "Çiziyorum, bir dakika kadar sürer; bu sırada yalnız kısa komutları anlarım" der. Işık, baş, "dur", saat gibi komutlar beyinsiz çalıştığı için sürer. Sohbet sorusu gelirse beklediğini söyler. Resim bitince beyin hemen geri yüklenir. Tarifi robotun kendi beyni yazar, ikinci model yüklenmez.
4. **Görünür resim.** Ana sayfada, robotun yanında ilerleme çubuğu, bitince büyük resim; tıklayınca tam boy. Robot "Hazır, sayfada" der. Eski resimler Kamera sayfasında kalır.
5. **Sonra, isterseniz:** robota küçük bir HDMI ekran. Bu bir donanım kararıdır.

**Kabul:** "Bana kedi resmi çiz" → 2 saniye içinde cevap, 90 saniye içinde resim ana sayfada, ardından gelen soruya normal hızda cevap. Program kapalıyken tek cümlelik doğru cevap.

**Bedeli:** her resimde robot yaklaşık bir dakika sohbet edemez. Bunu istemezseniz resim ayrı bir ekran kartında (kiralık bilgisayar) çizilmelidir; `remote_server` bunun için hazırdır.

**Daha hafif model** (FLUX.2 klein 4B, Z-Image-Turbo) süreyi kısaltabilir, ama yeni ve büyük bir indirme ister ve 8 GB'lık kart için güvenilir bir süre ölçümü bulunamadı. Önce eldeki modelle başlanmalı.

**Lisans:** kurulu MiniMax H3 modelinin kendi topluluk lisansı var. İkinci elden kaynaklara göre küçük işletmelere ücretsizdir ve adının gösterilmesini ister; lisans metninin kendisi okunamadı. Robot satılacaksa önce okunmalı.

## Kaynaklar

- Ses modelleri: [CAM++ makalesi](https://arxiv.org/html/2303.00332v3), [ERes2NetV2 makalesi](https://arxiv.org/pdf/2406.02167) (kısa cümle tablosu), [WeSpeaker modelleri ve lisansı](https://wenet-e2e.github.io/wespeaker/pretrained.html), [hazır dosyalar](https://huggingface.co/csukuangfj/speaker-embedding-models/tree/main), [CAM++ hatası](https://github.com/k2-fsa/sherpa-onnx/issues/4201)
- Türkçe ve dil farkı: [2017 çalışması](https://dergipark.org.tr/download/article-file/298313)
- Resim modelleri: [FLUX.2 klein belgesi](https://docs.comfy.org/tutorials/flux/flux-2-klein), [MiniMax H3 lisans soruları](https://huggingface.co/MiniMaxAI/MiniMax-H3/blob/main/docs/QA-about-License.md), [H3 Image lisans haberi](https://magica.com/news/minimax-h3-image-open-weights-license-limits)
- Süre ve model bilgisi: bu bilgisayardaki ComfyUI kaydı (14 Aralık 2026)

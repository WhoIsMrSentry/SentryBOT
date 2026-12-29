# Çevredeki eşyaları görme: araştırma ve plan (2026-12-29)

**Durum: Aşama 1 ve 2 yapıldı (2026-12-29), Aşama 3 robotu bekliyor.** Sonuçlar 7. bölümde. Ölçümler bilgisayarda, gerçek modelle ve çizilmiş oda resimleriyle yapıldı. Web kamerasıyla bir kez kısaca denendi, robotla denenmedi.

## 1. Ne oluyor

Robot kişileri doğru söylüyor, eşyaları söyleyemiyor. 27 Aralık 20:43-20:54 kaydında 9 eşya sorusunun 6'sı yanlış:

| Soru | Cevap |
|---|---|
| "Ekranda başka ne var?" | Yalnız kişiyi saydı |
| "Sağımda ne var?" | "Kameram sadece önüme odaklanmış" |
| "Elimdeki ne?" | "Göremiyorum" |
| "Bu ne?" | "Bu bir fotoğraf" |

Kişi tanıma ayrı ve küçük bir modelle sürekli çalışır. Eşyalar içinse her soruda dil modelinin resme bakması gerekir; sorun bu yolda.

## 2. Neden

1. **Resim çoğu soruda gönderilmiyor.** Yalnız belli kalıplar ("ne görüyorsun" gibi) resmi ekler. Kayıttaki 11 gerçek sorudan 3'ü, benzer 16 sorudan 4'ü bu kalıplara uyuyor.
2. **Resim gidince de küçük gidiyor.** Kamera 1280x720 veriyor, modele 640x360 ve sıkıştırılmış hali gidiyor. Elindeki fincan bu boyda görülmüyor, büyük resimde her denemede görülüyor.
3. **Talimat "göremiyorum" demeye itiyor.** Doğrudan sorulan 7 sorunun 4-5'inde kamera modeli yarım saniyede "göremiyorum" dedi. Aynı resimde önce eşyaları saydırınca hepsini buldu.
4. **Resim yokken eski bir tarif kullanılıyor.** En çok 10 dakikalık; içinde kişiler ve genel bir cümle var. Yeni bakış yalnız kişiler değişince yapılıyor, masaya konan bir şey fark edilmiyor.
5. **Sağ ve sol karışıyor.** Kamera karşıdan bakar: kişinin sağı resmin solundadır. Bunu hesaplayan kod yok.
6. **"Ekranda" sözü robotun kendi ekranı sanılıyor.**
7. **Robotta:** AI kamera 80 tür eşya tanıyor, ayarda (`classes_of_interest`) yalnız 10'u geçiyor.

## 3. Denenen çözümler

Aynı 9 soru: elinde fincan tutan biri; sağında komodin, lamba ve çalar saat; solunda raf, saksı, kitaplar, gitar ve pencere.

| Yol | Doğru | Not |
|---|---|---|
| Bugünkü | 2-3 / 9 | Fincan, çalar saat, saksı ve gitar hiç söylenmedi |
| Yalnız resmi her soruda göndermek | Yetmedi | "Elinde bir şey yok", "bu bir çizim" |
| **Önce eşya listesi, sonra cevap (öneri)** | **7,5 / 9** | Cevap 2,0-2,5 saniye, ilk soruda 4,5 saniye |

Önerilen yol: kamera modeli büyük resme bakıp eşyaları yazar (elindeki, adı, yeri; 1,5-1,9 saniye). Kod sağı ve solu kişiye göre çevirir. Sohbet modeli soruyu bu listeden cevaplar. Yanlış kalan soru "şu anda ekranda ne var" idi (6. neden).

## 4. Plan

### Aşama 1: Soruyu anlasın, düzgün baksın (yapıldı)

- "Bu ne", "elimdeki", "sağımda", "masada ne var", "arkamda" gibi sorular anlamından tanınır; her sohbet cümlesinde kameraya bakmaz.
- Yalnız bu sorularda büyük ve yeni resim kullanılır. Kendi kendine bakışlar küçük kalır, ekran kartına yük binmez.
- Eşya listesi, kişiye göre sağ-sol ve cevap: 3. bölümdeki yol.
- "Ekranda" kamera görüntüsü sayılır. Robotun kendi ekranını soran cümleler ayrı kalır.
- "Göremiyorum" yalnız kamera kapalı, oda karanlık ya da liste boşsa denir; nedeni de söylenir.
- Sınava "görme" bölümü eklenir: yaklaşık 20 soru, eski ve yeni kodla.

### Aşama 2: Gördüğünü aklında tutsun (yapıldı)

- Liste kısa süre saklanır; "peki rengi ne", "yanındaki ne" için yeniden bakmaz.
- Eşya bulma işinin dakikada bir tuttuğu liste "etrafta ne var" sorusunda da kullanılır.
- Kişiler aynı kalsa bile görüntü belirgin değişince tarif yenilenir.

### Aşama 3: Robotta (robot yanınızdayken)

- "Sağımda ne var" sorusunda eşya görüntüde değilse kafasını o yana çevirip bakar. Tekerlekler dönmez.
- AI kameranın tanıdığı ev eşyalarının hepsi açılır; dil modelinin bilgisayarı kapalıyken de "bardak görüyorum" diyebilir.
- Pi 5 üzerinde süre ve bellek ölçülür.

### Önermediğim: bilgisayara ayrı bir eşya tanıma modeli

YOLO gibi küçük modeller hızlıdır ama 80 tür bilir. Komodin ve gitar bu türlerin içinde yok, "bu ne" sorusunun cevabı çoğu zaman liste dışında kalır. Pi 5'te YOLO11n saniyede yaklaşık 7 resim işler ([Ultralytics](https://docs.ultralytics.com/guides/raspberry-pi)), oysa robottaki AI kamera [aynı işi kendi içinde yapar](https://www.raspberrypi.com/documentation/accessories/ai-camera.html). Hiçbir şey indirmek gerekmiyor.

## 5. Bilinmeyenler

- Çizilmiş oda gerçek oda değildir: ışık, bulanıklık ve dağınıklık sonucu düşürebilir. Küçük yazılar ve uzaktaki küçük eşyalar kaçabilir.
- Eşya sorularının cevabı yaklaşık 2 saniye sürer. Beklerken kısa bir söz ("bakıyorum") söylenebilir.
- Resim bugünkü gibi yalnız sizin kurduğunuz modele gider.

## 6. Sizden gereken

- Aşama 3 için robot.

## 7. Yapılanlar ve sonuç (2026-12-29)

**Sınav.** Üç çizilmiş oda, gerçek sohbet ve kamera modeli, aynı 20 soru (elimde, sağımda, solumda, arkamda, "bu ne", renkler, "rafta kaç kitap var", "masada ne var", boş el, boş oda):

| | Doğru |
|---|---|
| Sabahki kod | 4 / 20 |
| Yeni kod | 20 / 20, birinde ayrıntı yanlış (mavi pencereye "mavi duvar" dedi) |

Sınav, düzeltmeler yapılırken kullanılan resimlerle koştu; gerçek odada sonuç daha düşük olur.

**Soruyu tanıma.** 251 cümleyle ölçüldü. İlk kez denenen son 30 görme sorusunun 25'i tanındı. Kaçanlardan bazıları eklendikten sonra 120 görme sorusunun 116'sında bakıyor, 131 başka cümlenin hiçbirinde bakmıyor. Kaçanlar: "Bana bak, bu sana ne gibi görünüyor?", "Odanın durumu nasıl, dağınık mı?", "Bana gösterebildiğin eşyaları söyle", "Bak, bunu yeni aldım, nasıl?".

**Nasıl çalışıyor.**

1. Soru tanınır, model cevaplamadan önce kameraya bakılır (`look_first.py`, `seeing_question.py`).
2. Kamera modeli 1280 genişlikte resimden liste yazar: elindeki, giydikleri, eşyalar ve yerleri (`surroundings.py`).
3. Kod yalnız sorulan yeri anlatır (`things_text.py`). "Sağımda" için listenin tamamı verilince sohbet modeli solundakileri de sağa katıyordu.
4. Görülenler 10 dakika akılda kalır ve kaç saniye önce görüldüğü söylenir. Eşya bulma işinin listesi de buraya yazılır.
5. Kişiler aynı kalsa da oda değişirse tarif yenilenir, en sık 3 dakikada bir. Yüzü görünen insanın kıpırdaması değişiklik sayılmaz.
6. Kamera kapalı, oda karanlık ya da model cevapsızsa neden söylenir.

Ayarlar: `modules/vlm_bridge/config/config.yml` (`vision.surroundings`, `vision.room_looked_at_again_s`, `vision_llm.sharp`) ve `config/agent.yaml` (`agent.look_first`).

**Web kamerası (2026-12-29, 9 soru, resim kaydedilmedi).** Cevaplar 2,3-4,6 saniyede hazırdı. Resme bakılmadı; söylenen eşyaların (pencere, yatak başlığı, yastık, battaniye, su şişesi, siyah kazak) doğru olduğunu kullanıcı onayladı. Çizilmiş odada görülmeyen üç hata çıktı ve düzeltildi:

- Kişi aşağı bakarken yüz bulunamadı ve robot "kimse görünmüyor" dedi. Artık "yüzü görünmeyen biri var" bilgisi verilir (`somebody_lasts_s`).
- Robot bir kez karşısındakine "soran kişi" diye seslendi.
- Kamera modeli yasak olduğu halde cinsiyet tahmini yazdı. Bu sözler artık "kişi" olarak değiştirilir.

Düzeltmeler çizilmiş odayla denendi, kamera yeniden açılmadı. Bulanık kamerada eşya adları bakıştan bakışa değişiyor (kazak, gömlek).

**Süre.** Görme sorusunun cevabı bu bilgisayarda 3-5 saniyede hazır oluyor (tahmin 2-2,5 saniyeydi). Uzun sessizlikte robot kısa bir bekleme sözü söyler. Bilgisayar kapalıysa bakmayı hiç denemez.

**Testler.** Windows'ta bütün paketler geçti. WSL'de yalnız önceden bilinen iki hata var.

**Bilinen sınırlar.** Masadaki küçük anahtar listeye girmiyor; "anahtarım nerede" sorusu resmi yakından incelediği için ayrı çalışır. "Kedi nerede?" sorusunda yer yanlış söylendi (masanın altındaki kediye "üzerinde" dedi). Robot kendi arkasını göremez ve bunu söyler.

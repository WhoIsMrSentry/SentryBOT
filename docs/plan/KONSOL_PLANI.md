# Konsol planı: web, TUI ve kayıtlar

2026-12-27. Durum: **dört aşama da onaylandı ve yapıldı.**

Yapılanlar taklit bir kart ve taklit verilerle bilgisayarda denendi; gerçek robotta, Pi'de ve gerçek telefonda denenmedi.

Taslaklar (veriler örnek, robota bağlanmaz):

- Web konsolu ve resimli TUI taslağı: iki sayfa toplam 6 MB olduğu için depoda değil, yalnız geliştirme bilgisayarında.
- TUI'nin terminalde çalışan denemesi: [tui_taslagi.py](tui_taslagi.py)

## 1. Web konsolu (gateway, `/console`)

Açılış sayfası **Sahne**: robotun kendi 3B modeli bir podyumun üstünde durur ve o an ne yapıyorsa onu yapar. Yüz ikizi, ifade düğmeleri ve ışık renkleri yerinde, solda.

| Robot ne yapıyor | Sahnede ne görünür | Veri bugün geliyor mu |
|---|---|---|
| Boşta | Etrafa bakınır, ışıklar yavaş nefes alır | Baş açısı, ışıklar ve göz ekranı: evet |
| Dinliyor | Başını sese çevirir, kulakları kalkar, sesin geldiği yönde mavi yaylar | Evet; mikrofon düzeyi eklendi |
| Düşünüyor | Mor ışık podyumun çevresinde döner | Evet |
| Konuşuyor | Işık çubukları ve dalgalar sesle oynar | Evet; ses düzeyi eklendi |
| Arıyor, takip ediyor | Kameranın baktığı yön, podyumun kenarında kişi işareti | Evet |
| Yürüyor | Palet baklaları ve dişliler döner, zemin akar, önündeki boşluk görünür | Evet; sürüş, robotun son komutundan okunur |
| Durduruldu | Her şey kırmızı ve hareketsiz | Evet |

Göz ekranı, 23 ışık, boyun kolu, kulaklar ve gövde eğimi modelde gerçek yerlerinde canlıdır.

- **Robotun kendisi menüdür:** basılabilen her yerde buğulu bir nokta durur (baş, servolar, kulaklar, kamera, RFID, mesafe, IR, lazerler, fan, ekranlar, paletler); basınca o parçanın kumandası açılır. Aynı düğmeler altta da vardır.
- **Sağda:** konuşma adım adım, kameranın gördüğü, "Robota yazın" kutusu.
- **Sistem:** gövde saydamlaşır, içindeki kartlar ve motorlar yerlerinde görünür; her birinin canlı değeri çizgiyle bağlanır. 13 parça: kaş ışıkları, OLED gözler, kamera, Raspberry Pi, RFID, mesafe sensörü, lazerler, kulak motorları, pan ve tilt servoları, ana kart, 20×4 ekran, palet motorları.
- **Kayıtlar:** renkli modül süzgeci, arama, yalnız sorunlar. Bir kayda basınca soldaki robot o anki hâlini gösterir.
- **Kamera ve Hafıza:** eski sayfalardaki işlevleri bu görünümdedir (taslakta çizilmemişti). Eski konsolun kalan sekmeleri (Hareket ve Işık, Bakım) Sistem → "Bütün ayarlar" ile açılır.
- **Durdur** her sayfada, telefonda da görünür.
- Veri yoksa uydurma sayı yerine "veri yok" yazar (eski sayfa baş 90°/90°, merak %50, enerji %85 uyduruyordu; düzeltildi).

## 2. Robot modeli

Kaynak: kökteki `SentryBOT.step` (13 Aralık 2026, 199 MB). `3d_Print` klasörüne bakılmadı.

| | Üçgen | Dosya |
|---|---|---|
| Modelin tamamı | 1.979.867 | 199 MB (STEP) |
| Bunun ana kart + güç kartı sandviçi | 708.339 | |
| Bunun ses kartı + Raspberry Pi 5'i | 452.539 | |
| Web için robot (servolar, motorlar ve sensörler dahil) | 279.573 | **2,0 MB** |
| Web için iç parçalar, yalnız Sistem sayfası açılınca iner | 166.469 | **1,4 MB** |

- **Kartlar modelin %59'u.** Dışarıdan görünmedikleri için ana dosyadan çıkarıldılar, ayrı dosyaya kondular. Lehim yolu, delik ve yazı gibi en ağır ayrıntılar atıldı.
- Boyun menteşesi, servo kolu ve itme çubuğu CAD'deki eksenlerden okundu; robottaki gibi birlikte hareket eder. Palet baklaları (her yanda 31) gerçek yollarında döner.
- **Raspberry Pi'ye yük binmez:** Pi yalnız dosyaları bir kez gönderir, çizimi konsolu açan bilgisayar ya da telefon yapar.
- 3B kütüphanesi (three.js, MIT lisanslı) ve yazı tipi projenin içinde durur; internet gerekmez.
- Tarayıcı 3B çizemezse sahnenin yerine kısa bir açıklama çıkar, yüz ikizi ve düğmeler çalışmaya devam eder.
- STEP'te pan servosunun yalnız mili var; gövdesi, tilt servosunun aynısı (MG996R) boyundaki boş yuvaya konarak gösterilir.
- Dönüştürme aracı `tools/robot_model` içindedir; model değişince PC'de bir kez çalıştırılır.
- `SentryBOT.step` depoya girmez: GitHub 100 MB'tan büyük dosyayı almaz. Yalnız iki küçük dosya girer.

## 3. TUI (terminal)

Eskiden F6, F7, F8, `t`, `i`, `m`, `/`, `q` ve Ctrl+L çalışmıyor, her şey kırmızı görünüyor, değerlerin bir kısmı uyduruluyor ve yazılar İngilizce çıkıyordu. Yeni konsolun ekranları ve tuşları: `modules/runtime_console/README.md`.

- **Akış:** solda robotun renkli yüzü, hâli ve modüllerin hareket çizgileri; ortada konuşmalar; sağda seçili konuşmanın süresi, son sekiz cevabın hızı ve ayrıntı.
- **Parçalar:** altı kutu, her birinde kendi grafiği. Görme kutusunda kameranın küçük, kaba görüntüsü.
- **Kumanda:** baş, paletler, yüz ifadesi, ışık, kapatma. Paletler terminalde her basışta yarım saniye gider; terminal tuşun bırakıldığını bildirmediği için sürekli sürüş yalnız web'dedir.
- **Ayarlar:** sık değişenler, altında dosya düzenleyici. Ses, ses düzeyi, uyandırma sözü, cevap uzunluğu, persona ve dil robot çalışırken değişir.
- Fare ve klavye birlikte çalışır; Ctrl+P ile komut aranır. Pencere daralınca önce sağ, sonra sol bölüm gizlenir.
- Varsayılan tema sade koyu; bugünkü temalar listede kalır.

## 4. Kayıtların ortak düzeni

4,7 dakikalık son denemede 974 satır vardı; üçte biri bağlı olmayan ESP32 kartı hakkındaydı ve aynı cümle dört kez görünüyordu. Üç yüzey de aynı düzeni kullanır:

1. Dokuz modül, dokuz renk; rengin yanında ad her zaman yazar. Sarı ⚠ ve kırmızı ✖ yalnız sorun içindir.
2. Bir konuşma tek blok: ne dediniz, robot ne yaptı, ne cevap verdi, kaç saniye sürdü.
3. Tekrar eden satır tek satır olur, yanında "5 kez" yazar.
4. Kısa Türkçe cümle; teknik metin ayrıntıda. `logs/sentry.log` tam kalır.

## 5. Son denemede bulunan hatalar

| Sorun | Nedeni | Çözüm |
|---|---|---|
| "close the system" deyince kapatıyorum dedi, hiçbir şey yapmadı | Söz, kapatma listesinde yok; model de yapmadığı işi yapmış gibi söyledi | Eksik sözler eklenir; araç çalışmadıysa "yaptım" diyemez |
| "persona değiştir" deyince yalnız "glados" dedi | Listeye baktı, devamını getirmedi | Tek seçenek kaldıysa doğrudan ona geçer |
| Onay beklenmezken söylenen "yes" ışık komutu sayılıyor | Hızlı karar katmanı tek sözcükte yanılıyor | Kısa onay sözleri komut sayılmaz |
| "- " ile başlayan maddeler seslendirilmiyor | `xSpeakService.py` satırı atıyor | Yalnız işaret silinir |
| İki soruda 40–46 sn konuştu | Uzunluk sınırı yok | Sesli cevap 2–3 cümle, sonra "devam edeyim mi?" |
| Kapanış 5 sn sürüyor, iki kırmızı hata dökümü basıyor | Açık canlı akışlar bekletiyor | Akışlar kapanışta kendileri biter |

## 6. Sıra

| Aşama | İş | Bitti sayılması için |
|---|---|---|
| 1 (yapıldı) | Bölüm 5'teki altı hata ve kayıtların ortak düzeni | Aynı cümleler gerçek modelle denenir; 16:57 kaydı yeni düzende basılıp karşılaştırılır |
| 2 (yapıldı) | Sahne: model, podyum, yüz ikizi, konuşma, kumanda; ayrıca Sistem | Her durum gerçek veriyle denenir; bilgisayar ve telefon genişliği |
| 3 (yapıldı) | Kayıtlar, Kamera ve Hafıza sayfaları | Bugünkü her işlev yeni sayfada bulunur; uydurma sayı kalmaz |
| 4 (yapıldı) | TUI | Her tuş testle denenir |

Her aşamada testler, `ruff`, güvenlik denetimi ve README'ler güncellenir, WSL kopyası yenilenir.

## 7. Bilmeniz gerekenler

- Karın ekranındaki yazının aynısını göstermek için ESP32 yazılımına küçük bir ekleme gerekir. Kart yüklenene kadar sahnede yalnız robotun gönderdiği yazılar görünür.
- Taslak gerçek bir telefonda ve Pi üzerinde denenmedi; telefon genişliği bilgisayarda denendi.
- Modeli depoya koyunca GitHub'daki herkes, depo açıksa, robotun dış görünümünü ve kart yerleşimini görebilir.
- TUI'nin eski sürümünden kalan ve kullanılmayan 24 dosya 2026-12-27'de onayla silindi; [liste](ULASILAMAYAN_KOD.md#silinenler-onaylandı).

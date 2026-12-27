# Agent Core

Robotun cevap veren kısmı. Cümleyi alır, dil modeline sorar, modelin istediği aracı çalıştırır, cevabı konuşmaya verir. Dil modeli başka bir bilgisayardadır (`config/agent.yaml`, `agent.ollama_base_url`).

## Gündelik işler

| Söz | Araç | Kod |
|---|---|---|
| "10 dakika sonra çayı hatırlat" | `set_reminder`, `list_reminders`, `cancel_reminder` | `services/tools/reminder_tools.py`; [zamanlayıcı](../system_control/scheduler/README.md) |
| "Biri gelirse haber ver", "Ayşe gelince ışığı yak", "ben yokken biri geldi mi" | `tell_when`, `stop_telling`, `list_reminders` | `services/tools/watch_tools.py`, `services/spoken_watch.py`; [süren görevler](../system_control/scheduler/README.md) |
| "Yarın hava nasıl", "Paris'te yağmur var mı" | `get_weather` | `services/weather.py` |
| "Sesini kıs", "sesini yüzde 40 yap" | `set_volume` | `services/tools/voice_tools.py` |
| "Mantıyı sevdiğimi unut" | `forget_fact` | `services/forgetting.py` |
| "Dans et" | `play_animation` | [animasyonlar](../expression/animate/README.md) |

**Hava durumu.** Tahmin [Open-Meteo](https://open-meteo.com/) servisinden gelir (CC BY 4.0, anahtar istemez). Yaşanan şehir ilk soruda sorulur ve `data/home.json` içinde durur (git'e girmez). Servise yalnız şehrin adı ve konumu gider. Ayarlar: `agent.weather`.

**Ses.** Yeni düzey hemen duyulur ve `agent.yaml` içindeki `speak.tts.volume` satırına yazılır. Robot tamamen susturulmaz, çünkü o zaman sesini açması istenemez. Sınırlar: `agent.volume`.

**Unutma.** Bilgi bütün hafızalardan silinir: notlar, sohbet geçmişi, kişi kaydı, henüz işlenmemiş konuşmalar ve şehir. Birkaç not uyuyorsa robot hangisi olduğunu sorar; "her şeyi unut" kabul edilmez. Kişinin adı ve yüzü kalır. **Günlük dosyalarına (`logs/`) ve `data/yedek_…` klasörlerine dokunulmaz.**

## Neyi hatırlar

**Süren sohbet** (`services/agent_history.py`). Son konuşma yaklaşık 8000 karakter tutar; bu, 20-40 soru eder. Dolunca eski yarısı kısalır: önce araç sonuçları gider, kişinin söyledikleri tek satırlık bir özet olarak en sonda kalır. Robot kapanıp açılınca 12 saat içindeki sohbet geri gelir (`data/talk_history.json`, git'e girmez). Yarım saatten uzun aradan sonra modele "3 saat sonra" notu düşer. Her kişiliğin sohbeti ayrıdır; "bunu unut" hepsinden siler. Ayarlar: `agent.history`.

**Eski günler.** Soruyla ilgili en çok sekiz not cevaptan önce modele verilir (`memory.recall_items`). Alerji, ilaç, korku ve doğum günü gibi notlar soruya uymasa da gider (`memory.always`, en çok dört tane). Robot "kaydım yok" demeden önce bir kez aramak zorundadır (`services/empty_promises.py`). Notlar anlamca aranır: "Kardeşim ne iş yapıyor" sorusu "Zeynep doktor" notunu bulur. Model: `scripts/setup/install_sentence_model.py`.

**Kendisi hakkında.** Sentry'nin bildikleri `modules/ai_provider/config/personalities/sentry/knowledge/` içindedir. Dosya değişince robot bir sonraki açılışta yenisini okur. Bu bilgi yalnız konusu geçince modele gider.

**Talimat** (`modules/common/system_prompts.py`). Araçların ne yaptığı kendi açıklamalarında yazar, burada yalnız aralarında seçim kuralları durur. Burada adı geçen aracı model daha sık çağırır; istenmeyen aracın adını yazmayın.

## Dil modelini açılışta hazırlama

`services/model_warm_up.py` açılışta modeli yükletir ve her sorunun başında giden değişmez metni okutur (`agent.warm_up`).

- Modelin bilgisayarı robottan sonra açılırsa `retry_s` saniyede bir yeniden bakılır. Yükleme en çok `load_s` sürebilir; cevap için geçen 30 saniyelik sınır burada geçerli değildir.
- Model yüklenene kadar robotun kendi kamera bakışları ve selam cümlesi modele gitmez; selam hazır cümleyle söylenir. İnsanın sorusu her zaman gider ve değişmez metni okutma işi onu bekletmez.
- Model hazır olunca konsolda "Dil modeli hazır (açılıştan N sn sonra)" yazar.

## Modelin sırası

Model aynı anda tek istek yazar; sırayı `modules/common/model_queue.py` tutar.

- Soru sorulduğu andan cevap bitene kadar robotun kendi isteği (selam, not çıkarma, davranış planı) alınmaz; başlamış olan kesilir.
- Kendi isteği en çok `llm.own_wait_s` saniye bekler, sonra vazgeçer (`ModelBusy`). Selam o zaman hazır cümleyle söylenir, notlar kuyrukta kalır.
- Uzun sohbet not çıkarılırken parçalara bölünür (`agent.memory.sentences_at_once`); yarım kalan liste ikiye bölünüp yeniden sorulur. Yarıda kesilirse yalnız kalan parçalar beklemeye geçer.
- Çıkan notlar ikinci bir istekte söylenen cümlelerle karşılaştırılır; yalnız komut ya da soru olan cümleden gelen not atılır.
- Robotun kendisi için soran yeni kod `ask_for_itself(...)` kullanır; `/ollama/chat` üzerinden soran `own_wait_s` gönderir.

## Dil modeli yokken

Modelin bilgisayarı kapalıysa ya da bağlantı cümlenin başında koparsa `services/basic_commands.py` devreye girer. Sesle ve web'den gelen cümleler aynı yoldan geçer.

- Çalışanlar: saat, tarih, hava durumu, şehir öğretme, hatırlatma kurma, listeleme ve iptal, "biri gelirse haber ver", "Ayşe gelince ışığı yak", ışık, baş yönü, dans, numara, melodi, ses ayarı, pil ve "dur".
- Cümle kalıpları ve cevaplar [config/basic_commands.yml](config/basic_commands.yml) içindedir. Kalıplar küçük harfli, Türkçe harfleri sadeleştirilmiş ve sayıları rakama çevrilmiş cümleyle karşılaştırılır.
- Saatleri `services/spoken_time.py` okur: "yarın sabah sekizde ilacımı içmemi hatırlat". Emin olmadığı saati tahmin etmez, nasıl söyleneceğini anlatır.
- Araç başarısız olursa robot bunu söyler. İleri tarihli istekleri ("yarın ışıkları aç") yapmış gibi davranmaz.
- Diğer her cümleye "bilgisayarıma ulaşamıyorum" der.

Yeni bir komut için `basic_commands.yml` dosyasına bir satır ve `tests/modules/agent_core/test_basic_commands.py` dosyasına bir örnek eklemek yeter.

## Kişileri tanıma

- `services/introductions.py` tanıştırmayı anlar: "bu Ayşe", "beni hatırla, ben Can", "yüzümü kaydet". `remember_person` aracı adı kaydeder; kişi kameranın önündeyse yüzünü de.
- Yüz yalnız konuşmada geçen adla kaydedilir. Ad söylenmediyse robot sorar, yüz görünmüyorsa yalnız adı kaydettiğini söyler.
- "Beni hatırla, ben Can" sözüne araç çalışmadan "hatırladım" denirse `empty_promises.py` bunu boş söz sayar ve kaydettirir.
- "Ben kimim" sorusunda modele konuşanın kameradaki adı verilir. Yüz tanınmıyorsa robot tahmin etmez.

## Çevredeki eşyalar

"Elimde ne var?", "sağımda ne var?", "bu ne renk?" gibi sorularda robot, model cevaplamadan önce kameraya bakar (`services/look_first.py`). Modele bırakılınca çoğu zaman bakmadan cevap veriyordu.

- Soruyu `services/seeing_question.py` kalıplarla tanır. Kalıba uymayan cümlede anlam katmanı en az `agent.look_first.sure_from` kadar emin olmalıdır; örnekleri `system1_examples.py` içinde `camera:ask_vlm_about_scene` grubundadır.
- Bakış, model aracı çağırmış gibi sohbete eklenir. Liste sohbette kaldığı için "peki rengi ne?" sorusunda yeniden bakılmaz.
- "Ekranda" kamera görüntüsü sayılır. "Senin ekranında", "OLED ekranda" robotun kendi ekranıdır.
- Kamera kapalı ya da oda karanlıksa neden söylenir. Listeyi görme modülü yapar: [vlm_bridge/services/surroundings.py](../vlm_bridge/services/surroundings.py).

## Gövdesini bilme

`services/sensor_loop.py` pili, gövde sıcaklığını ve Pi'nin sıcaklığını okur. Ölçülmeyen değer boş kalır, prizdeyken pil yüzdesi söylenmez. Pil %15'in altındayken ya da Pi 80 °C'yi geçince modele kısa bir not gider; robot yine istenen işi yapar.

## Hızlı, Dengeli, Derin

Profiller `config/agent.yaml` → `realtime_profile.profiles` içindedir ve yalnız `services/realtime_profile.py` okur. `GET /agent/profile` seçili olanı, `POST /agent/profile/switch` (`{"mode": "thorough"}`) değişikliği yapar; sonraki cevaptan itibaren geçerlidir.

Diğer ayarlar bu modülün `config/config.yml` dosyasındadır; aynı ad `config/agent.yaml` içinde de varsa oradaki geçerlidir. Hangi modelin konuşacağı (`llm`, `models`) yalnız `agent.yaml` içinde yazar.

## Boş söz verilmez

`services/empty_promises.py`, aracı çalıştırmadan söylenen "yaptım, not ettim, unuttum" gibi cümleleri yakalar ve modeli aracı kullanmaya ya da gerçeği söylemeye zorlar.

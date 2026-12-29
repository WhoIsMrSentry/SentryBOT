# Animasyonlar

Baş, kulak, göz, ışık ve kart melodisinden oluşan kısa gösteriler. Her gösteri `animations/` altında bir YAML dosyasıdır; kod değişmeden yenisi eklenir. Tekerlekler hiçbir gösteride dönmez.

| Ad | Ne yapar |
|---|---|
| `dance_sway`, `dance_robot` | iki dans; `dance` ikisinden birini seçer, art arda aynısını seçmez |
| `trick_sneeze`, `trick_dizzy` | hapşırık ve baş dönmesi; `trick` birini seçer |
| `stretch`, `look_around`, `sit`, `blink`… | robotun kendi kendine yaptığı küçük hareketler |

## Bir adım

```yaml
name: dance_sway
about: a swaying dance            # dil modeli gösteriyi bu sözle anlatır
title: Sallanarak dans ediyor     # konsol podyumun altında bunu yazar; küçük hareketlerde yoktur
steps:
  - pose: [74, 84, 60, 120]       # baş sağ-sol, baş yukarı-aşağı, sol kulak, sağ kulak (derece); null: olduğu gibi kalır
    duration_ms: 640              # hareketin süresi
    hold_ms: 200                  # sonra bekleme
    eyes: "gesture:excited"       # gesture:, bitmap:, vibe: ya da "scanning" gibi bir etkinlik
    led: {effect: RAINBOW, iterations: 3, color: [0, 160, 255]}   # biter, sonra eski ışık döner
    sound: walle                  # kartın melodisi: walle, bb8, bb8_1, bb8_2, bb8_3
```

Baş saniyede en çok 60 derece döner ve yavaş kalkıp yavaş durur. 30 derece için en az 600 ms verin; `test_shows.py` yetişemeyecek adımı yakalar.

## Kurallar

- Gösteri sürerken baş gösteriye aittir. Boşta bakışlar ve kişi takibi araya girmez; güvenlik ve elle kumanda girer.
- Kart yoksa ya da hareketi almazsa gösteri gözler, kulaklar ve ışıklarla sürer; cevapta nedeni yazar. Acil durdurma gösteriyi bitirir.

## Adresler

| Adres | İş |
|---|---|
| `POST /animate/run?name=dance&wait=false` | Başlatır, ilk adımdan sonra cevap verir. `ok`: gövde katılıyor, değilse `reason` |
| `POST /animate/run?name=dance` | Bitene kadar bekler |
| `POST /animate/stop`, `GET /animate/status`, `GET /animate/list` | Durdurur, durumu ve listeyi verir |

Konuşurken `play_animation` aracı kullanır ("dans et", "bir numara yap"). Ayarlar: [config/config.yml](config/config.yml).

# Robotun 3D modeli

Web konsolundaki 3D robot (`modules/runtime_console/web/model/`) bu araçla `SentryBOT.step` dosyasından üretilir.
Konsolu çalıştırmak için gerekmez; yalnız gövde değişince kullanılır. STEP dosyası depoya konmaz.

| Dosya | İşi |
| --- | --- |
| `step_to_glb.py` | STEP'i üçgenlere çevirir; parçaları hareket ettikleri yere göre ayırır (baş, kulaklar, tekerler, palet). |
| `pack.mjs` | Üçgenleri azaltır, sıkıştırır ve `web/model/` içine yazar. |
| `bundle.mjs` | three.js'in sayfada kullanılan kısmını `web/lib/three.min.js` dosyasına toplar. |

## Yeniden üretmek

Robota değil, bilgisayara kurulur. Node 20.11 veya üstü ve ayrı bir Python 3.12 ortamı ister.

```bash
pip install cadquery-ocp==8.0.1.1.0 trimesh==5.2.6 scipy==1.18.1 numpy==2.5.5
python tools/robot_model/step_to_glb.py SentryBOT.step ../robot_model_out
cd tools/robot_model
npm install
node pack.mjs ../../../robot_model_out
node bundle.mjs
```

Aynı STEP her seferinde aynı dosyaları verir. Bugünkü model: dış gövde 2,0 MB ve 279.573 üçgen, içi 1,4 MB ve
166.469 üçgen. İçi yalnız Sistem sayfası açılınca yüklenir.

## Gövde değişirse

- Hangi parçanın neyle döndüğü, STEP içindeki adlara ve yerlere bakılarak `piece_of`, `is_inside` ve `WHEELS` içinde
  belirlenir. Yeni STEP'te adlar değiştiyse önce buraya bakın.
- Gövdenin parçası olmayıp dışarıdan görünenler (servolar, NEMA motorları ve redüktörleri, IR alıcı, OLED) `SEEN_PARTS`
  içindedir. Dış dosyaya girerler ve gövde camlaşınca da dolu kalırlar. Buraya yazılmayan bir parça, içeride sayılırsa
  yalnız Sistem sayfasında görünür.
- Üçgene çeviren kütüphane bazı konik yüzeyleri sessizce kaybeder (alt tekerlerin yan diskleri böyle kaybolmuştu).
  `is_torn` alanları karşılaştırıp bunu yakalar, `face_meshes` yüzeyi onarıp yeniden çevirir.
- STEP'te pan servosunun yalnız mili var. Gövdesi, tilt servosunun aynısı (MG996R) kopyalanarak boyundaki boş yuvaya
  konur (`as_pan_servo`). STEP'e pan servosu eklenirse bu adım kaldırılmalıdır.
- Dönme merkezleri `web/js/scene.js` içindedir.

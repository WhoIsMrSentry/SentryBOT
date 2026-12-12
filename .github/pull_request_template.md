## Özet
Ne değişti ve neden değişti?

## Değişiklik tipi
- [ ] Hata düzeltmesi
- [ ] Yeni özellik
- [ ] Refactor
- [ ] Dokümantasyon güncellemesi
- [ ] Test güncellemesi

## Etkilenen modüller
Etkilenen yolları yazın (örnek: `modules/voice/speech`, `modules/visual_output/display`, `services/remote_image_server`, `arduino/firmware/xMain`).

## Doğrulama
- [ ] Lokal çalıştırma tamamlandı (`python scripts/run_robot.py` veya hedef modül çalıştırma)
- [ ] İlgili testler geçiyor
- [ ] Gerekli doküman/konfig güncellemeleri yapıldı

## Arduino Kontrat Kontrolü (uygunsa)
- [ ] `modules/arduino_serial/contract.py` dışında elle Arduino payload yazılmadı
- [ ] Kritik komutlar gerektiğinde `/arduino/request` kullanıyor
- [ ] Yeni komut ailesi builder + validator + test içeriyor

## Risk ve geri alma
Olası riskleri ve geri alma yaklaşımını açıklayın.

## İlgili issue
Closes #<issue-number>

"""What the vision model is asked; ``str.format`` fills in the braces of THINGS and FIND."""
from __future__ import annotations

SCENE = """Sen bir robotun göz sistemisin. Kameranın gördüğü sahneyi analiz et.
JSON formatında yanıt ver. Şu alanları doldur:
{
  "summary": "Sahnenin kısa Türkçe özeti (2-3 cümle)",
  "objects": [{"label": "nesne adı", "distance_m": tahmini_mesafe}],
  "people": [{"name": "bilinmiyorsa Unknown", "appearance": "kısa açıklama", "distance_m": tahmini}],
  "hazards": [{"type": "tehlike türü", "severity": "low|medium|high", "distance_m": tahmini}],
  "interesting": ["dikkat çekici detaylar"],
  "recommended_focus": {"type": "person|object|hazard", "reason": "neden odaklanmalı"}
}
İnsanların adını ve cinsiyetini yazma, "bir kişi" de. Sadece JSON döndür, başka açıklama ekleme. Türkçe yaz."""

# Asked for the answer itself it says "I cannot see it" at once, or takes the wrong side; it only makes the list.
THINGS = """Bu, bir robotun kamera görüntüsü. Gördüğün her şeyi tek tek yaz, küçük eşyaları da. Yalnız JSON:
{{"held": "kişinin elinde tuttuğu ya da kameraya gösterdiği şey, rengiyle; eli boşsa boş bırak", "person": "kişinin giydikleri ve ne yaptığı; kimse yoksa boş bırak", "things": [{{"name": "eşyanın Türkçe adı, rengiyle", "side": "left|middle|right (resimdeki yeri)", "where": "neyin üstünde, neyin yanında"}}], "detail": "Robota şu soruldu: '{question}' Cevap için gereken, yukarıda yazmadığın ayrıntı; gerekmiyorsa boş bırak"}}
İnsanları eşya olarak yazma; ad ve cinsiyet yazma. En çok 12 eşya, yalnız gerçekten gördüklerin."""

# Naming what is there before judging found 16 of 16 test things; asking only "is it there?" missed some.
FIND = """Bu bir robotun kamera görüntüsü. Robotun sahibi bir eşyasını arıyor: {name}.
Önce görüntüdeki eşyaları tek tek say, sonra aranan eşya aralarında mı söyle. Yalnız JSON ile cevap ver:
{{"seen": ["gördüğün eşyalar"], "found": true veya false, "box_2d": [ymin, xmin, ymax, xmax], "where": "aranan eşya neyin üstünde, neyin yanında"}}
box_2d 0-1000 arasıdır. Aranan eşya yoksa "found": false yaz, benzerini onun yerine koyma."""

STOCK = """Bu bir robotun kamera görüntüsü. İnsanların arayabileceği taşınabilir eşyaları listele (anahtar, gözlük, telefon, kitap, bardak, çanta gibi). Duvar, masa, zemin ve insanları yazma. En çok 8 eşya, yalnız gerçekten gördüklerin. Yalnız JSON ile cevap ver:
{"things": [{"name": "eşyanın yalın Türkçe adı", "box_2d": [ymin, xmin, ymax, xmax], "where": "neyin üstünde, neyin yanında"}]}
box_2d 0-1000 arasıdır."""

# The picture is cut out around one person. Age is only ever a range, and the answer is checked against these lists.
AGES = ("çocuk", "genç", "20-30", "30-45", "45-60", "60 üstü")
EXPRESSIONS = ("neutral", "joy", "sadness", "anger", "surprise", "fear")
PERSON = f"""Bu, bir robotun kamera görüntüsünden kesilmiş bir parça. Ortadaki kişiyi anlat. Yalnız JSON ile cevap ver:
{{"age_range": "{'|'.join(AGES)}", "expression": "{'|'.join(EXPRESSIONS)}", "clothes": "üstündekiler, en çok 5 kelime"}}
Emin olmadığın alanı boş bırak. Ad, cinsiyet, köken ve sağlık hakkında hiçbir şey yazma."""

TEXT = """Görüntüdeki veya ekrandaki tüm okunabilir yazıları olduğu gibi satır satır yaz. Yalnızca gördüğün metni yaz; hiç metin yoksa sadece YOK yaz."""

__all__ = ["AGES", "EXPRESSIONS", "FIND", "PERSON", "SCENE", "STOCK", "TEXT", "THINGS"]

"""What people say, by the part of the robot it is for ("part" or "part:tool"). The fast decision looks which sentence is closest in meaning.

Most of them are plain talk on purpose: with few of those, "kapattım ses geliyor" was taken for a light command.
"""
from __future__ import annotations

from typing import Dict, List, NamedTuple, Optional, Tuple

TALK = "system2_chat"
_NOT_AT_ONCE = {"display", TALK}  # the language model decides about these
_LOOK = "ask_vlm_about_scene"  # and it answers after a look

_SAYINGS: Dict[str, str] = {
    # light and mood
    "neopixel": """
        ışığı aç | ışıkları kapat | kırmızı yap | mavi led yak | yeşili yak | mor ışık aç | twinkle efekti başlat |
        yanıp sönme animasyonu | nefes animasyonu aç | parlaklığı artır | turn light red | dim the lights |
        ortam çok karanlık oldu | ortam zifiri karanlık hiçbir şey göremiyorum |
        burası çok karanlık önümü göremiyorum | gözüm önümü görmüyor biraz aydınlat |
        bu ışık çok parlak gözümü aldı biraz kıs | gözlerim kamaştı ışığı azalt | ortama biraz renk kat |
        gece lambasını yak | uyuyacağım ışıkları söndür | film izleyeceğiz loş bir ortam yap |
        parti havası yarat renkli ışıklar yansın | ışıkları mavi yap | lambayı söndür | ledleri yeşile çevir |
        odayı kırmızı ışıkla doldur
    """,
    # stop and danger
    "emergency_stop": """
        acil dur | hemen dur | dur robot | stop robot emergency stop | tehlike var dur |
        önünde duvar var çarpacaksın | masanın kenarına geldin düşeceksin | dikkat et önünde engel var |
        sakın kıpırdama olduğun yerde kal | fren yap motorları durdur | kablo dolandı hareket etme |
        ayağıma çarpacaksın dur
    """,
    # head and legs
    "arduino_serial": """
        sağa bak | sola dön | kafanı yukarı kaldır | başını aşağı indir | ileri git | geri gel | beni takip et |
        follow me | sol taraftan garip bir ses geldi oraya bak | sağ tarafta bir tıkırtı var oraya dön |
        arkanda biri var arkana dön bak | bana doğru yaklaş yanıma gel | biraz geri çekil çok yaklaştın |
        peşimden gel benden ayrılma | yüzüme bak kafanı kaldır | tavana bak yukarıda bir şey var |
        yere bak aşağıda ne düştü | kafanı çevir
    """,
    "arduino_serial:move_body": """
        ayağa kalk | otur | çömel | ayaklarını oynat | bir adım öne gel | biraz ileri yürü | etrafında dön |
        dans et | öne doğru git
    """,
    "arduino_serial:move_ears": """
        kulaklarını oynat | kulaklarını dik
    """,
    # looking
    "camera": """
        fotoğraf çek | kamerayı aç | resim çek | take a photo | görüntüyü kaydet |
        bu anı ölümsüzleştir bir kare yakala | bu yazıyı oku
    """,
    # a question about what is in view, answered by looking first
    f"camera:{_LOOK}": """
        masanın üstünde ne var kontrol et | elimdeki nesneye bak ne olduğunu söyle |
        etrafta kimse var mı kamerayla bak | karşında kim duruyor yüzünü tanı | odada kaç kişi var bak |
        önünde ne var | ne görüyorsun | şu an neler görüyorsun | burada kimler var | elimde ne tutuyorum |
        bu elimdeki şey ne işe yarıyor | sana gösterdiğim şey ne | şunu tanıyor musun | gördüğün eşyaları say |
        etrafına bakıp gördüklerini anlat | arkamda duran şey ne | sağımda ne duruyor | bunun rengi ne |
        what am I holding | what is on my left | what do you see around you
    """,
    # sound
    "speak": """
        şarkı söyle | müzik çal | sus sessize geç | sing a song | be quiet |
        çok gürültü yapıyorsun biraz sessiz ol | kafamı şişirdin artık konuşma | bize neşeli bir melodi mırıldan |
        bebek uyuyor sesini kıs | çok sessiz oldu bize bir şarkı mırıldan
    """,
    # pictures and the screen
    "display": """
        bana bir robot resmi çiz | yağmurlu siberpunk şehir görseli oluştur | ekranda uzay manzarası göster |
        ekranı temizle | generate a futuristic artwork on screen | draw a cybernetic owl picture |
        ekrana selam yaz | ekranda kalp göster | göz kırp
    """,
    # everyday talk, questions, what people tell: nothing the body has to do
    "system2_chat": """
        bugün nasılsın | bana bir hikaye anlat | felsefi bir sorum var | bugün hava nasıl | iyi misin |
        bana bir şiir söyle | canım çok sıkılıyor benimle sohbet et | bana ilginç bir bilimsel gerçekten bahset |
        bu konuda sen ne düşünüyorsun | mavi rengi çok seviyorum bence çok huzurlu |
        kırmızı ışık sence nasıl duruyor | ışık söndü galiba elektrikler mi kesildi |
        bugün kendimi biraz yorgun hissediyorum | yapay zeka hakkında ne düşünüyorsun | lütfen kendini tanıt |
        kendini tanıt | yaratıcını tanıt | yaratıcın kimdir | yaratıcını internette araştır | internetten araştır |
        internette ara | webde araştır | search the web | tekrar dene | yeniden dene | kişilik değiştir |
        persona değiştir | switch persona | sen kimsin ve yeteneklerin neler | neler yapabilirsin |
        merhaba nasılsın | dün gece geç yattım | bu sabah kahvaltı yapmadım | öğlen ne yesek |
        akşama misafir gelecek | canım tatlı çekti | yemeğin tuzu fazla olmuş | ablam evleniyor |
        dedem köyde yaşıyor | çocuklar okula gitti | arkadaşımla tartıştım | komşumuz taşınmış |
        öğretmenim beni övdü | patron bugün izinliydi | ödevimi bitirdim | sınavdan yüksek not aldım |
        derslerim çok yoğun | toplantı uzun sürdü | işten yeni çıktım | başım ağrıyor biraz | grip oldum galiba |
        dizim incindi | gözlerim bozulmuş gözlük alacağım | doktor dinlenmemi söyledi | hafta sonu denize gittik |
        otobüsü kaçırdım | araba yolda kaldı | uçak biletleri çok pahalı | bilgisayarım yavaşladı |
        telefonumun ekranı kırıldı | internet yine kesildi | yazıcı çalışmıyor | yeni bir oyun aldım |
        dün güzel bir dizi izledim | bu kitabı çok sevdim | bu şarkıyı çok seviyorum | sesin bugün farklı geliyor |
        dışarıdan müzik sesi geliyor | resim sergisine gittik | kar yağmış her yer bembeyaz |
        hava çok sıcak bunaldım | güneş gözümü aldı yolda | dünyanın en uzun nehri hangisi |
        Japonya'nın nüfusu kaç | yedi kere sekiz kaç eder | yüz elli bölü üç | su kaç derecede kaynar |
        ses nasıl yayılır | ışık dalga mı parçacık mı | kim icat etti bunu | bu kelime ne demek |
        hangisi daha iyi sence | en sevdiğin yemek ne | hiç korktun mu | rüya görüyor musun | seni kim yaptı |
        bana bir bilmece sor | komik bir şey söyle | bana tavsiye ver | sana bir sır vereyim | haklısın galiba |
        boş ver önemli değil | teşekkür ederim | iyi geceler | görüşürüz | özür dilerim | biraz moralim bozuk |
        heyecanlıyım yarın büyük gün | sıkıldım | çok güldüm buna | kedimiz yavruladı | balkondaki çiçekler açtı |
        ne var ne yok | Türkiye'nin başkenti ne | dün ne konuştuk | televizyonda ne var | haberlerde ne var |
        bu ne demek | kitabın konusu ne | bugün planda ne var | what does this mean |
        evi topladım | fatura çok geldi | markette indirim varmış | pil almam lazım | anahtarımı işte unuttum
    """,
}

_FEELINGS: Dict[str, str] = {
    "joy": """
        çok mutluyum harika bir gün | içim kıpır kıpır sevinçten uçuyorum |
        aferin sana harika iş çıkardın çok sevindim | yaşasın başardık süper oldu |
        keyfim çok yerinde yüzüm gülüyor
    """,
    "anger": """
        sinirlerim tepeme çıktı çok kızgınım | beni çıldırtıyorsun sabrım taştı |
        öfkeden deliye döndüm yeter artık | bu yaptığına çok sinirlendim berbat | kafamı bozma çok gerginim
    """,
    "disgust": """
        midem bulandı çok iğrenç bir şey | leş gibi kokuyor tiksindim | böyle iğrenç ve pis bir görüntü görmedim |
        kusacağım şimdi çok kötü kokuyor | tüylerim diken diken oldu ne kadar pis
    """,
    "fear": """
        ödüm koptu çok korkuyorum | içimde kötü bir his var panik oldum |
        karanlıktan ve yalnız kalmaktan ürküyorum | tehlikeli bir durum var çok endişeliyim |
        kalbim küt küt atıyor korkunç bir ses geldi
    """,
    "curiosity": """
        acaba bunun içinde ne var çok merak ediyorum | bu sistem nasıl çalışıyor çok ilginç |
        neden böyle olduğunu anlamak istiyorum | bunu ilk defa görüyorum ne işe yarıyor acaba
    """,
    "sadness": """
        içim çok daralıyor kendimi yalnız hissediyorum | bugün moralim çok bozuk üzgünüm |
        kimse beni anlamıyor çok mutsuzum | hayal kırıklığına uğradım ağlamak istiyorum
    """,
    "neutral": """
        normal bir durum her şey yolunda | saat kaç oldu acaba | standart çalışma düzeni devam ediyor |
        tamam anladım devam edebiliriz
    """,
}
FELT = {"heyecanlıyım yarın büyük gün", "çok güldüm buna", "sıkıldım", "biraz moralim bozuk", "hiç korktun mu"}  # talk, but not calm


def _split(block: str) -> List[str]:
    return [part.strip() for part in block.replace("\n", " ").split("|") if part.strip()]


class Saying(NamedTuple):
    part: str  # of the robot
    at_once: bool  # may be done without asking the language model
    words: str
    tool: Optional[str]  # when it is not the usual tool of that part


def _sayings() -> List[Saying]:
    found = []
    for key, block in _SAYINGS.items():
        part, _, tool = key.partition(":")
        found += [Saying(part, part not in _NOT_AT_ONCE and tool != _LOOK, words, tool or None) for words in _split(block)]
    return found


SAYINGS: Tuple[Saying, ...] = tuple(_sayings())
FEELINGS: Tuple[Tuple[str, str], ...] = tuple((name, said) for name, block in _FEELINGS.items() for said in _split(block))

# gorsel-durus — Ufuk çizgisinden dış sensörsüz duruş (yatış/yunuslama) kestirimi

İnsansız hava aracının **yatış (roll)** ve **yunuslama (pitch)** açılarını yalnızca kamera görüntüsündeki ufuk
çizgisinden, IMU ya da başka bir dış sensör kullanmadan kestiren bir çalışma. Üç yaklaşım karşılaştırılır:
klasik (öğrenmesiz) ufuk bulma, öğrenmeli regresyon (DINOv2 ince ayarı) ve ikisini birleştiren hibrit.

Bu depo, Baykar'ın yapay zekâ hedeflerine yönelik üç projelik dizinin üçüncüsüdür:
[gorsel-konum](https://github.com/biaZaas/gorsel-konum) (GPS'siz görsel konum),
[gorsel-inis](https://github.com/biaZaas/gorsel-inis) (görsel destekli iniş), gorsel-durus (bu depo).

> **Önemli:** Tüm sayılar Blender ile üretilmiş **sentetik** veride ölçülmüştür. Gerçek uçuş görüntülerinde
> başarım ölçülmedi (bkz. [Sınırlar](#sınırlar)).

## Sonuçlar (test kümesi, 500 görüntü)

Hata = |tahmin − gerçek|. "Açı hatası": tahmin edilen ve gerçek "yukarı" vektörleri arasındaki açı (yatış ve
yunuslamayı tek sayıda birleştirir).

| Yöntem | Yatış medyan / p90 | Yunuslama medyan / p90 | Açı medyan / p90 | Açı < 0.1° | Açı < 1° | Açı maks | Süre (medyan) |
|---|---|---|---|---|---|---|---|
| Klasik — kaba ızgara | 0.582° / 1.28° | 0.805° / 4.35° | 1.117° / 4.48° | 1.0% | 44.6% | 81.6° | 177 ms (CPU, 3 aşama toplam) |
| Klasik — ince ızgara | 0.141° / 0.69° | 0.597° / 4.12° | 0.683° / 4.21° | 6.0% | 58.6% | 83.9° | 〃 |
| Klasik — alt-piksel | **0.024°** / 0.42° | 0.537° / 3.93° | 0.558° / 4.11° | 15.6% | 65.8% | 83.2° | 〃 |
| DINOv2 ViT-S/14 ince ayar | 0.125° / 0.36° | **0.059°** / 0.16° | 0.154° / 0.40° | 28.8% | 98.8% | 1.33° | 10.2 ms (GPU, tek görüntü) |
| Hibrit (yatış klasik, yunuslama model) | 0.024° / 0.42° | 0.059° / 0.16° | 0.081° / 0.45° | 58.4% | 94.6% | 84.1° | 187 ms |
| **Hibrit + tutarlılık kapısı (1°)** | 0.024° / 0.32° | 0.059° / 0.16° | **0.081° / 0.39°** | **58.8%** | **98.2%** | **1.42°** | 187 ms |

Klasik yöntemin yüksekliğe ve pusa göre davranışı (alt-piksel aşaması, yunuslama medyanı):

| Grup | n | Klasik yunuslama medyan | DINOv2 yunuslama medyan |
|---|---|---|---|
| İrtifa < 150 m | 192 | 0.138° | 0.059° |
| İrtifa 150–800 m | 164 | 0.695° | 0.055° |
| İrtifa ≥ 800 m | 144 | 1.581° | 0.071° |
| Pus indeksi < 0.5 | 424 | 0.423° | 0.056° |
| Pus indeksi 0.5–0.9 | 68 | 2.991° | 0.078° |
| Pus indeksi ≥ 0.9 | 8 | 6.177° | 0.115° |

Tüm grup kırılımları (zemin türü, dağ, bulut, kapalı hava) `results/<yöntem>/metrics.json` içindedir.

### Yorum

1. **Pus ufku kaydırır ama döndürmez.** Klasik yöntemin yunuslama hataları %88 oranında aynı işaretlidir
   (bulunan ufuk gerçeğinin altında). Pus, yerden yükseldikçe uzak zemini gökyüzü rengine boğar; görünür sınır
   ("pus ufku") gerçek ufkun altına iner. Bu bant ufka paraleldir, dolayısıyla çizginin **açısı** (yatış) doğru
   kalırken **konumu** (yunuslama) kayar. Pilotlara öğretilen "yanlış ufuk" yanılsamasının aynısıdır.
   Klasik yatış medyanı 0.024° (≈ 0.2 piksel), yunuslama medyanı ise irtifa ≥ 800 m'de 1.58°'ye çıkar.
2. **Öğrenmeli model sapmayı istatistiksel olarak öğreniyor.** DINOv2 modelinin yunuslama hatasının işaretli
   medyanı −0.006°'dir (sapma yok) ve pus/irtifa gruplarında neredeyse sabittir (0.055–0.115°). Buna karşılık
   yatışta klasik alt-piksel uydurmasının hassasiyetine ulaşamaz (0.125° vs 0.024°).
3. **İki yöntem birbirini tamamlıyor.** Yatışı klasikten, yunuslamayı modelden alan hibrit, açı hatası medyanını
   0.154°'den 0.081°'ye indirir. Klasik yöntemin seyrek ama büyük hataları (çoğu karla kaplı zemin: kar ile kapalı
   gök rengi karışıyor) tutarlılık kapısıyla elenir: iki yatış tahmini 1°'den fazla ayrışırsa modelinki alınır
   (500 görüntünün 30'unda devreye girdi). Maksimum hata 84°'den 1.42°'ye iner. Eşik test kümesine bakılmadan,
   modelin doğrulama p90'ından (0.37°) seçildi.
4. **İniş projesiyle bağlantı.** [gorsel-inis](https://github.com/biaZaas/gorsel-inis)'te bilinen duruşun pist
   köşelerinden konum kestirimine katkı sağlaması için duruş hatasının ~0.1°'nin altında olması gerektiği ölçülmüştü
   (0.1°'de konum hatası bağıl %4.2, duruş bilinmezken %4.3). Buradaki en iyi sonuç (açı medyanı 0.081°,
   görüntülerin %58.8'inde < 0.1°) bu sınırın hemen altındadır: tek kare kestirimi o eşiği ancak yarı yarıya
   sağlıyor. Pratikte ufuk duruşu tek başına değil, IMU/zaman filtresiyle (ör. Kalman) birleştirilmelidir.

## Yöntem

### Veri (Blender, `blender_ufuk.py`)
Sahnede geometri yok; dünya tamamen bir *world* gölgelendiricisidir. Her ışın için:
- **aşağı bakıyorsa** h yüksekliğindeki sonsuz düz zeminle kesişim hesaplanır; gürültü + Voronoi (tarla) dokusu,
  7 zemin türü (çimen, kuru ot, çöl, kar, deniz, orman, kent);
- **yukarı bakıyorsa** ufuk→başucu renk geçişi, güneş parlaması, %50 olasılıkla bulut katmanı, %20 kapalı hava;
- **%30 olasılıkla** uzak dağ silueti (0.3–3°) gerçek ufkun üstünü örter;
- **fiziksel pus:** yoğunluğu yükseklikle üstel azalan atmosfer (ölçek yüksekliği Hs 0.8–2 km, sönüm uzunluğu
  V 10–200 km). Optik derinlik ışın boyunca integralle bulunur:
  zemine τ = Hs(1−e^(−h/Hs)) / (V·|dz|), gökyüzüne τ = Hs·e^(−h/Hs) / (V·dz).

Kamera: 640×360, fx ≈ 533 px (yatay görüş ≈ 62°), irtifa 20–3000 m (log-düzgün), yunuslama ±20°, yatış ±45°,
ufuk çizgisi görüntünün iki tarafında da en az %8 alan bırakacak şekilde. Etiket, dünya "yukarı" vektörünün
OpenCV kamera çerçevesindeki karşılığı **n**'den türetilir: yatış = atan2(nₓ, −n_y), yunuslama = asin(n_z).
Görüntüdeki ufuk çizgisi l = K⁻ᵀ n'dir. Bölme: 0–3999 eğitim, 4000–4499 doğrulama, 4500–4999 test.
Üretim ≈ 0.2 sn/görüntü (RTX 4060 Laptop).

### Klasik yöntem (`klasik.py`)
1. **Kaba ızgara** (160×90): her (yatış, yunuslama) adayı pikselleri gökyüzü/zemin diye ayırır; Ettinger ve ark.
   (2002) ölçütü J = 1 / (|Σg| + |Σz| + iz(Σg)² + iz(Σz)²) en büyük aday seçilir (renk kovaryansları; dağılımlar ne
   kadar sıkıysa ayrım o kadar iyi).
2. **İnce ızgara** (320×180): 0.4° × 0.2° adımla çevresinde arama.
3. **Alt-piksel:** tam çözünürlükte Fisher doğrusal ayırıcısıyla her pikselin "gökyüzülük" değeri; çizgi boyunca
   her 4 pikselde normal doğrultusunda 0.5 geçişi enterpolasyonla bulunur; kenar noktalarının ışınlarına
   başlangıçtan geçen düzlem (büyük çember) toplam en küçük karelerle oturtulur, aykırılar MAD ile atılır.

### Öğrenmeli yöntem (`ogren.py`)
DINOv2 ViT-S/14 (gorsel-konum'da da kullanılan omurga, önbellekten) 448×252 girdiyle ince ayar. Başlık, yama
ızgarasını 1×1 evrişimle 32 kanala indirip düzleştirir (konum bilgisi korunur) ve (yatış/45°, yunuslama/20°) çıkarır.
Artırma: yatay çevirme (yatışın işareti değişir; cx = W/2 olduğu için geometrik olarak doğru) ve parlaklık/kontrast.
AdamW (omurga 2e-5, başlık 1e-3), OneCycle, 15 dönem, yığın 16, bf16, Smooth-L1. Dönem başına ≈ 34 sn.
En iyi doğrulama dönemi (15.) test edildi; doğrulama açı medyanı 0.158°.

## Sınırlar

- **Sentetik veri:** gerçek görüntüye aktarım ölçülmedi. Öğrenmeli model, pus sapmasını *bu üreticinin* pus
  modelinden öğrendi; gerçek atmosferde sapma ilişkisi farklıdır. En büyük açık risk budur.
- **Düz dünya:** gerçek ufuk, dünya eğriliği yüzünden irtifayla alçalır (≈ √(2h/R); 1000 m'de ≈ 1.0°). Model
  edilmedi; gerçek kullanımda barometrik irtifayla düzeltilmesi gerekir.
- **Sapma (yaw) gözlenemez:** ufuk yalnızca yatış ve yunuslamayı verir.
- Ufuk her karede görünür (%8–92 gökyüzü); ufuksuz kareler (yere/göğe dik bakış), lens bozulması, hareket
  bulanıklığı, sis/yağmur ve gece modellenmedi. İç parametreler (K) sabit ve bilinir kabul edildi.
- Tek tohum (seed 0), tek eğitim; doğrulama hatası 15. dönemde hâlâ düşüyordu (daha uzun eğitim denenmedi).
- Klasik yöntem tek iş parçacıklı NumPy/OpenCV, model GPU'da; süreler aynı donanımda değil, doğrudan
  kıyaslanmamalı.

## Çalıştırma

```powershell
python uret.py --n 5000                                    # data/ufuk (Blender 5.3, ölçülen 1065 sn ≈ 18 dk)
python klasik.py --bolum test --ad klasik                  # results/klasik_{kaba,ince,altpiksel}
python ogren.py --ad dinov2_s --epochs 15                  # runs/dinov2_s, results/dinov2_s
python hibrit.py --ad hibrit                               # kapısız birleşim
python hibrit.py --esik 1.0 --ad hibrit_kapi1              # tutarlılık kapılı
```

Sonuç klasörleri asla üzerine yazılmaz; aynı ad verilirse betik durur.

| Dosya | Görevi |
|---|---|
| `blender_ufuk.py` | Blender içinde sahne + etiket üretimi |
| `uret.py` | Blender'ı 500'lük parçalarla çağırır, yarıda kalırsa sürdürür |
| `ortak.py` | bölmeler, açı dönüşümleri, grup bazlı değerlendirme |
| `klasik.py` | Ettinger ızgara araması + alt-piksel büyük çember uydurma |
| `ogren.py` | DINOv2 ince ayarı ve testi |
| `hibrit.py` | iki tahmini birleştirme, tutarlılık kapısı |
| `docs/tasarim.md` | tasarım kararları |

## Kaynaklar

- S. Ettinger, M. Nechyba, P. Ifju, M. Waszak, "Vision-guided flight stability and control for micro air
  vehicles", IROS 2002 — gökyüzü/zemin kovaryans ölçütü.
- M. Oquab ve ark., "DINOv2: Learning Robust Visual Features without Supervision", 2023.
- R. Hartley, A. Zisserman, *Multiple View Geometry*, 2. baskı — kaybolma çizgisi l = K⁻ᵀ n.

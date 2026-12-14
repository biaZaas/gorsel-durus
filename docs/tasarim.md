# Tasarım notları — gorsel-durus

## Amaç
Görüntüden, dış sensörsüz yatış/yunuslama kestirimi; sonucu iniş projesinde ölçülen "duruş ön bilgisi ancak
< ~0.1° ise konum kestirimine yarar" eşiğiyle ilişkilendirmek.

## Değerlendirilen yaklaşımlar
| Yaklaşım | Artı | Eksi | Karar |
|---|---|---|---|
| Klasik ufuk bulma (Ettinger kovaryans ölçütü + alt-piksel uydurma) | eğitimsiz, açıklanabilir, geometri tam | görünür sınır ≠ gerçek ufuk (pus, dağ, kar) | uygulandı |
| Kenar + Hough dönüşümü | basit | zemin/bulut kenarlarına duyarlı, alt-piksel değil | kapsam dışı (Ettinger + alt-piksel daha güçlü bir klasik taban) |
| Öğrenmeli doğrudan regresyon (DINOv2 ince ayar) | bağlamdan sapmayı öğrenebilir | eğitim verisinin dağılımına bağlı | uygulandı |
| Ufuk çizgisi parametrelerini öğrenip geometriyle çevirme | yorumlanabilir ara çıktı | doğrudan regresyonla eşdeğer bilgi | denenmedi |

ResNet gibi ImageNet ağırlıkları yerelde yoktu (indirme gerekecekti); gorsel-konum'dan önbellekte bulunan
DINOv2 ViT-S/14 kullanıldı.

## Veri kararları
- **Geometrisiz world gölgelendiricisi:** sonsuz düz zemin → gerçek ufuk tam 0° yükseklik açısında; etiket analitik
  ve kusursuz (çizim kontrolünde etiket çizgisi ufukla birebir çakıştı).
- **Pus modeli iki kez değişti.** İlk sürümde pus eğik mesafeyle doğrusal artıyordu ve yükseklikten bağımsızdı; 40 karelik
  denemede yunuslama hatası medyanı 1.2°, p90 7° çıktı. Nedeni: yüksekten bakınca uzak zemin, gerçek ufkun çok altında
  gökyüzü rengine dönüyordu. Yüksekliğe bağlı üstel yoğunluklu fiziksel modele geçildi (gökyüzüne de pus uygulanır) ve
  görüş aralığı 10–200 km'ye kaydırıldı. Etki fiziksel olarak gerçek olduğundan tamamen kaldırılmadı; her kareye
  "pus indeksi" yazılıp sonuçlar buna göre kırıldı.
- Dağ silueti, bulut, kapalı hava, kar zemin: klasik yöntemin bilinen başarısızlık durumlarını veriye katmak için.

## Hibrit ve kapı
Klasik yöntemin hatası çizginin paralel kaymasıdır (yunuslama), modelinki rastgele gürültüdür; bu yüzden yatış
klasikten, yunuslama modelden alındı. Klasik yöntemin seyrek büyük hataları (yanlış sınır) için iki yatış tahmini
1°'den fazla ayrışırsa modelin yatışı kullanılır. Eşik test kümesinden değil, modelin doğrulama p90'ından (0.37° × ~3)
seçildi.

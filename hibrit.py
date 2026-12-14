"""Hibrit: yatış klasik alt-piksel yöntemden, yunuslama öğrenmeli modelden alınır (iki tahmin dosyası birleştirilir).

Kapı (--esik): iki yatış tahmini --esik dereceden fazla ayrışırsa klasik yöntem yanılmış sayılır, modelin yatışı alınır.
Eşik 1°, test kümesine bakılmadan seçildi: modelin doğrulama kümesindeki açı hatası p90'ı (0.37°) × ~3.

Gerekçe: pus bandı ufka paralel olduğundan klasik yöntemin çizgisi kendine paralel kayar; açısı (yatış) doğru,
konumu (yunuslama) sapmalı kalır. Öğrenmeli model ise yunuslamada sapmasız ama yatışta daha gürültülüdür.

    python hibrit.py --klasik klasik_altpiksel --model dinov2_s --ad hibrit
"""
import argparse
import csv

from ortak import HERE, degerlendir, kayitlar


def oku(ad):
    with open(HERE / "results" / ad / "tahminler.csv", encoding="utf-8") as f:
        return {r["ad"]: r for r in csv.DictReader(f)}


ap = argparse.ArgumentParser()
ap.add_argument("--klasik", default="klasik_altpiksel")
ap.add_argument("--model", default="dinov2_s")
ap.add_argument("--ad", default="hibrit")
ap.add_argument("--esik", type=float, default=0.0, help="0: kapı yok")
a = ap.parse_args()
K, M = oku(a.klasik), oku(a.model)


def yatis(ad):
    rk, rm = float(K[ad]["roll_tahmin"]), float(M[ad]["roll_tahmin"])
    return rm if a.esik > 0 and abs(rk - rm) > a.esik else rk


sat = [{"ad": ad, "meta": m, "roll": yatis(ad), "pitch": float(M[ad]["pitch_tahmin"]),
        "ms": float(K[ad]["ms"]) + float(M[ad]["ms"])} for ad, m in kayitlar("test")]
degerlendir(sat, HERE / "results" / a.ad, ek={"yontem": f"yatış: {a.klasik} (kapı {a.esik}°), yunuslama: {a.model}", "bolum": "test",
                                               "not": "ms: iki yöntemin süreleri toplamı (CPU + GPU, sıralı)"})

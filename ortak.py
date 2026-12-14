"""Ortak yardımcılar: veri bölmeleri, açı dönüşümleri, değerlendirme ve sonuç yazımı."""
from __future__ import annotations

import csv
import json
import math
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
DATA = HERE / "data/ufuk"
BOLUM = {"egitim": range(0, 4000), "dogrulama": range(4000, 4500), "test": range(4500, 5000)}


def kayitlar(bolum):
    for i in BOLUM[bolum]:
        ad = f"ufuk_{i:06d}"
        yield ad, json.loads((DATA / "meta" / f"{ad}.json").read_text())


def n_to_rp(n):
    """Kamera çerçevesinde yukarı vektöründen (yatış, yunuslama) derece."""
    n = np.asarray(n, float) / np.linalg.norm(n)
    return math.degrees(math.atan2(n[0], -n[1])), math.degrees(math.asin(np.clip(n[2], -1, 1)))


def rp_to_n(roll, pitch):
    """Derece cinsinden yatış/yunuslama → yukarı vektörü; dizi de alır (son eksen 3)."""
    r, p = np.radians(roll), np.radians(pitch)
    return np.stack([np.cos(p) * np.sin(r), -np.cos(p) * np.cos(r), np.sin(p) * np.ones_like(r)], -1)


def _ozet(e):
    e = np.abs(np.asarray(e, float))
    if e.size == 0:
        return {"n": 0}
    return {"n": int(e.size), "medyan": float(np.median(e)), "ort": float(e.mean()), "p90": float(np.percentile(e, 90)),
            "maks": float(e.max()), "<0.1°": float((e < 0.1).mean()), "<0.5°": float((e < 0.5).mean()),
            "<1°": float((e < 1).mean())}


def degerlendir(satirlar, out_dir, ek=None):
    """satirlar: dict(ad, meta, roll, pitch, ms) listesi (tahmin yoksa roll=None). Sonuçları out_dir'e yazar."""
    out_dir = Path(out_dir)
    if out_dir.exists():
        raise SystemExit(f"{out_dir} zaten var; üzerine yazılmaz (yeni bir --ad verin)")
    out_dir.mkdir(parents=True)
    ok = [s for s in satirlar if s["roll"] is not None]
    for s in ok:
        m = s["meta"]
        s["e_roll"] = s["roll"] - m["roll_deg"]
        s["e_pitch"] = s["pitch"] - m["pitch_deg"]
        c = float(np.clip(rp_to_n(s["roll"], s["pitch"]) @ np.asarray(m["yukari_kamera"]), -1, 1))
        s["e_aci"] = math.degrees(math.acos(c))  # tahmin ve gerçek yukarı vektörü arasındaki açı

    def grup(f):
        g = [s for s in ok if f(s["meta"])]
        return {k: _ozet([s[f"e_{k}"] for s in g]) for k in ("roll", "pitch", "aci")}

    gruplar = {
        "tum": lambda m: True,
        "dagsiz": lambda m: m["dag_deg"] == 0, "dagli": lambda m: m["dag_deg"] > 0,
        "pus<0.5": lambda m: m["pus_indeksi"] < 0.5, "pus0.5-0.9": lambda m: 0.5 <= m["pus_indeksi"] < 0.9,
        "pus>=0.9": lambda m: m["pus_indeksi"] >= 0.9,
        "kapali_hava": lambda m: m["kapali_hava"], "bulutlu": lambda m: m["bulut"] > 0,
        "h<150m": lambda m: m["yukseklik_m"] < 150, "h150-800m": lambda m: 150 <= m["yukseklik_m"] < 800,
        "h>=800m": lambda m: m["yukseklik_m"] >= 800,
    }
    for z in sorted({s["meta"]["zemin"] for s in satirlar}):
        gruplar[f"zemin_{z}"] = lambda m, z=z: m["zemin"] == z
    metr = {"goruntu": len(satirlar), "cozulen": len(ok),
            "ms_medyan": float(np.median([s["ms"] for s in satirlar])),
            "gruplar": {k: grup(f) for k, f in gruplar.items()}}
    if ek:
        metr.update(ek)
    (out_dir / "metrics.json").write_text(json.dumps(metr, indent=1, ensure_ascii=False), encoding="utf-8")
    with open(out_dir / "tahminler.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["ad", "roll_gercek", "pitch_gercek", "roll_tahmin", "pitch_tahmin", "ms"])
        for s in satirlar:
            w.writerow([s["ad"], f"{s['meta']['roll_deg']:.4f}", f"{s['meta']['pitch_deg']:.4f}",
                        "" if s["roll"] is None else f"{s['roll']:.4f}",
                        "" if s["pitch"] is None else f"{s['pitch']:.4f}", f"{s['ms']:.2f}"])
    t = metr["gruplar"]["tum"]
    print(f"{out_dir.name}: {len(ok)}/{len(satirlar)}  yatış medyan {t['roll']['medyan']:.3f}° p90 {t['roll']['p90']:.3f}°"
          f" | yunuslama medyan {t['pitch']['medyan']:.3f}° p90 {t['pitch']['p90']:.3f}°"
          f" | <0.1° (açı) {t['aci']['<0.1°']:.1%}  | {metr['ms_medyan']:.1f} ms")
    return metr

"""Klasik (öğrenmesiz) ufuk tabanlı duruş kestirimi.

Üç aşama, her biri ayrı değerlendirilir (results/<ad>_{kaba,ince,altpiksel}/):
  1. kaba     : 160×90 görüntüde (yatış, yunuslama) ızgarası (2° × 1°). Her aday yukarı vektörü n, pikselleri
                gökyüzü (n·ışın > 0) / zemin diye ikiye ayırır; Ettinger ve ark. (2002) ölçütü
                J = 1 / (|Σg| + |Σz| + iz(Σg)² + iz(Σz)²) en büyük olan aday seçilir (renk kovaryansları).
  2. ince     : 320×180'de en iyi adayın çevresinde 0.4° × 0.2° ızgara.
  3. altpiksel: tam çözünürlükte Fisher doğrusal ayırıcısı ile piksel başına "gökyüzülük" z ∈ [0,1];
                çizgi boyunca her 4 pikselde normal doğrultusunda z = 0.5 geçişi alt-piksel bulunur;
                kenar noktalarının ışınlarına başlangıçtan geçen düzlem (büyük çember) toplam en küçük kareler
                ile oturtulur, aykırılar MAD ile atılır (2 yineleme).

    python klasik.py --bolum test --ad klasik
"""
from __future__ import annotations

import argparse
import itertools
import time

import cv2
import numpy as np

from ortak import DATA, HERE, degerlendir, kayitlar, n_to_rp, rp_to_n


def oznitelik(img):
    f = img.reshape(-1, 3)
    r, g, b = f[:, 0:1], f[:, 1:2], f[:, 2:3]
    return np.concatenate([f, r * r, g * g, b * b, r * g, r * b, g * b, np.ones_like(r)], 1).astype(np.float32)


def isinlar(K, w, h, s):
    """s kat küçültülmüş görüntünün piksel merkezlerine karşılık gelen (tam çözünürlük K ile) ışınlar."""
    u = (np.arange(w) + 0.5) * s - 0.5
    v = (np.arange(h) + 0.5) * s - 0.5
    uu, vv = np.meshgrid(u, v)
    return (np.linalg.inv(K) @ np.stack([uu.ravel(), vv.ravel(), np.ones(uu.size)])).T.astype(np.float32)


def ettinger(adaylar, R, F, parca=400):
    """Her aday n için J ölçütü. adaylar (M,3), R (N,3) ışınlar, F (N,10) öznitelikler."""
    T = F.sum(0)
    J = np.empty(len(adaylar))
    for a in range(0, len(adaylar), parca):
        S = (adaylar[a:a + parca] @ R.T > 0).astype(np.float32)
        A = S @ F
        B = T[None] - A
        dets, trs = [], []
        for X in (A, B):
            c = np.maximum(X[:, 9:10], 1.0)
            mu = X[:, :3] / c
            e2 = X[:, 3:9] / c
            cxx = e2[:, 0] - mu[:, 0] ** 2
            cyy = e2[:, 1] - mu[:, 1] ** 2
            czz = e2[:, 2] - mu[:, 2] ** 2
            cxy = e2[:, 3] - mu[:, 0] * mu[:, 1]
            cxz = e2[:, 4] - mu[:, 0] * mu[:, 2]
            cyz = e2[:, 5] - mu[:, 1] * mu[:, 2]
            dets.append(cxx * (cyy * czz - cyz ** 2) - cxy * (cxy * czz - cyz * cxz) + cxz * (cxy * cyz - cyy * cxz))
            trs.append(cxx + cyy + czz)
        j = 1.0 / (dets[0] + dets[1] + trs[0] ** 2 + trs[1] ** 2 + 1e-12)
        oran = A[:, 9] / T[9]
        j[(oran < 0.03) | (oran > 0.97)] = -np.inf
        J[a:a + parca] = j
    return J


def izgara(r0, p0, rs, ps):
    rr, pp = np.meshgrid(r0 + rs, p0 + ps)
    return rr.ravel(), pp.ravel()


def altpiksel(img, K, n0, yineleme=2, bant=8.0, adim=4.0):
    h, w = img.shape[:2]
    F = img.reshape(-1, 3).astype(np.float64)
    Rf = isinlar(K, w, h, 1).astype(np.float64)
    Kinv_T = np.linalg.inv(K).T
    n = n0.copy()
    for _ in range(yineleme):
        l = Kinv_T @ n
        l = l / np.hypot(l[0], l[1])  # piksel cinsinden işaretli uzaklık: l·[u,v,1] (> 0 gökyüzü)
        uu, vv = np.meshgrid(np.arange(w), np.arange(h))
        d = (l[0] * uu + l[1] * vv + l[2]).ravel()
        gk, zm = d > bant, d < -bant
        if gk.sum() < 50 or zm.sum() < 50:
            return n
        mg, mz = F[gk].mean(0), F[zm].mean(0)
        S = np.cov(F[gk].T) * gk.sum() + np.cov(F[zm].T) * zm.sum()
        wv = np.linalg.solve(S / (gk.sum() + zm.sum()) + 1e-6 * np.eye(3), mg - mz)  # Fisher yönü
        z = ((F @ wv - mz @ wv) / ((mg - mz) @ wv)).reshape(h, w).astype(np.float32)
        # çizgi üzerinde örnek noktalar: çizginin görüntü içindeki parçası
        yon = np.array([-l[1], l[0]])
        p0 = -l[2] * l[:2]  # çizginin orijine en yakın noktası
        ts = np.arange(-2000, 2000, adim)
        P = p0[None] + ts[:, None] * yon[None]
        P = P[(P[:, 0] >= bant) & (P[:, 0] < w - bant) & (P[:, 1] >= bant) & (P[:, 1] < h - bant)]
        if len(P) < 10:
            return n
        ss = np.arange(-bant, bant + 1e-9, 0.5)
        Q = P[:, None, :] + ss[None, :, None] * l[None, None, :2]  # normal boyunca profil
        prof = cv2.remap(z, Q[..., 0].astype(np.float32), Q[..., 1].astype(np.float32), cv2.INTER_LINEAR) - 0.5
        noktalar = []
        for k in range(len(P)):
            sg = np.sign(prof[k])
            idx = np.nonzero(sg[:-1] * sg[1:] < 0)[0]
            if idx.size == 0:
                continue
            j = idx[np.argmin(np.abs(ss[idx]))]
            a, b = prof[k, j], prof[k, j + 1]
            s_ = ss[j] + 0.5 * a / (a - b)
            noktalar.append(P[k] + s_ * l[:2])
        if len(noktalar) < 10:
            return n
        X = np.asarray(noktalar)
        r = (np.linalg.inv(K) @ np.c_[X, np.ones(len(X))].T).T
        r /= np.linalg.norm(r, axis=1, keepdims=True)
        sec = np.ones(len(r), bool)
        for _ in range(3):
            nn = np.linalg.svd(r[sec], full_matrices=False)[2][-1]
            res = np.abs(r @ nn)
            mad = 1.4826 * np.median(np.abs(res[sec] - np.median(res[sec])))
            sec = res < max(3 * mad, 2e-4)
            if sec.sum() < 10:
                break
        n = nn if nn @ n0 > 0 else -nn
    return n


def kestir(path, K):
    img = cv2.imread(str(path))[:, :, ::-1].astype(np.float32) / 255.0
    h, w = img.shape[:2]
    out = {}
    k4 = cv2.resize(img, (w // 4, h // 4), interpolation=cv2.INTER_AREA)
    rr, pp = izgara(0.0, 0.0, np.arange(-50, 50.1, 2.0), np.arange(-24, 24.1, 1.0))
    J = ettinger(rp_to_n(rr, pp).astype(np.float32), isinlar(K, w // 4, h // 4, 4), oznitelik(k4))
    i = int(np.argmax(J))
    out["kaba"] = (rr[i], pp[i])
    k2 = cv2.resize(img, (w // 2, h // 2), interpolation=cv2.INTER_AREA)
    rr, pp = izgara(rr[i], pp[i], np.arange(-2.4, 2.41, 0.4), np.arange(-1.2, 1.21, 0.2))
    J = ettinger(rp_to_n(rr, pp).astype(np.float32), isinlar(K, w // 2, h // 2, 2), oznitelik(k2))
    i = int(np.argmax(J))
    out["ince"] = (rr[i], pp[i])
    out["altpiksel"] = n_to_rp(altpiksel(img, K, rp_to_n(rr[i], pp[i])))
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--bolum", default="test")
    ap.add_argument("--ad", default="klasik")
    ap.add_argument("--limit", type=int, default=0)
    a = ap.parse_args()
    sat = {k: [] for k in ("kaba", "ince", "altpiksel")}
    for ad, meta in itertools.islice(kayitlar(a.bolum), a.limit or None):
        t0 = time.perf_counter()
        out = kestir(DATA / "images" / f"{ad}.jpg", np.array(meta["K"]))
        ms = (time.perf_counter() - t0) * 1000
        for k, (r, p) in out.items():
            sat[k].append({"ad": ad, "meta": meta, "roll": float(r), "pitch": float(p), "ms": ms})
    for k, s in sat.items():
        degerlendir(s, HERE / "results" / f"{a.ad}_{k}", ek={"yontem": f"klasik/{k}", "bolum": a.bolum,
                                                            "not": "ms, üç aşamanın toplam süresidir"})


if __name__ == "__main__":
    main()

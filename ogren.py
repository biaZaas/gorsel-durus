"""Öğrenmeli duruş kestirimi: DINOv2 ViT-S/14 omurgasına ince ayar (fine-tuning) + uzamsal regresyon başlığı.

Girdi 448×252 (32×18 yama). Başlık yama ızgarasını 1×1 evrişimle 32 kanala indirir, düzleştirir (konum bilgisi korunur)
ve (yatış/45°, yunuslama/20°) çıkarır. Artırma: yatay çevirme (yatışın işareti değişir; cx = W/2 olduğu için geçerli),
parlaklık/kontrast oynatma. Ağırlıklar torch hub önbelleğinden yüklenir (indirme yok).

    python ogren.py --ad dinov2_s --epochs 15          # eğitir, en iyi doğrulama modelini test eder
    python ogren.py --ad dinov2_s --sadece_test         # kayıtlı modeli yeniden test eder (yeni --sonuc adıyla)
"""
from __future__ import annotations

import argparse
import math
import time
from pathlib import Path

import cv2
import numpy as np
import torch
import torch.nn as nn

from ortak import DATA, HERE, degerlendir, kayitlar

GW, GH = 448, 252
OLCEK = torch.tensor([45.0, 20.0])
HUB = Path(torch.hub.get_dir()) / "facebookresearch_dinov2_main"


class Model(nn.Module):
    def __init__(self):
        super().__init__()
        self.omurga = torch.hub.load(str(HUB), "dinov2_vits14", source="local")
        self.indir = nn.Sequential(nn.Conv2d(384, 32, 1), nn.GELU())
        self.bas = nn.Sequential(nn.Flatten(), nn.Linear(32 * 18 * 32, 256), nn.GELU(), nn.Linear(256, 2))

    def forward(self, x):
        t = self.omurga.forward_features(x)["x_norm_patchtokens"]  # (B, 576, 384)
        t = t.transpose(1, 2).reshape(x.shape[0], 384, GH // 14, GW // 14)
        return self.bas(self.indir(t))


def yukle(bolum):
    adlar, metas, ims = [], [], []
    for ad, m in kayitlar(bolum):
        im = cv2.imread(str(DATA / "images" / f"{ad}.jpg"))[:, :, ::-1]
        ims.append(cv2.resize(im, (GW, GH), interpolation=cv2.INTER_AREA))
        adlar.append(ad)
        metas.append(m)
    X = torch.from_numpy(np.stack(ims)).permute(0, 3, 1, 2).contiguous()  # uint8
    Y = torch.tensor([[m["roll_deg"], m["pitch_deg"]] for m in metas], dtype=torch.float32)
    return adlar, metas, X, Y


ORT = torch.tensor([0.485, 0.456, 0.406]).view(1, 3, 1, 1)
STD = torch.tensor([0.229, 0.224, 0.225]).view(1, 3, 1, 1)


def hazirla(x, dev, artir=False, y=None):
    x = x.to(dev).float() / 255.0
    if artir:
        b = x.shape[0]
        x = x * torch.empty(b, 1, 1, 1, device=dev).uniform_(0.7, 1.3)
        m = x.mean((1, 2, 3), keepdim=True)
        x = ((x - m) * torch.empty(b, 1, 1, 1, device=dev).uniform_(0.7, 1.3) + m).clamp(0, 1)
        cev = torch.rand(b, device=dev) < 0.5
        x[cev] = x[cev].flip(-1)
        y = y.to(dev).clone()
        y[cev, 0] = -y[cev, 0]
    return (x - ORT.to(dev)) / STD.to(dev), y


@torch.no_grad()
def tahmin(model, X, dev, bs=32):
    model.eval()
    out = []
    for i in range(0, len(X), bs):
        with torch.autocast("cuda", dtype=torch.bfloat16):
            out.append(model(hazirla(X[i:i + bs], dev)[0]).float().cpu())
    return torch.cat(out) * OLCEK


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--ad", default="dinov2_s")
    ap.add_argument("--sonuc", default=None, help="results/ altındaki klasör adı (varsayılan --ad)")
    ap.add_argument("--epochs", type=int, default=15)
    ap.add_argument("--bs", type=int, default=16)
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--sadece_test", action="store_true")
    a = ap.parse_args()
    torch.manual_seed(a.seed)
    dev = "cuda"
    run = HERE / "runs" / a.ad
    model = Model().to(dev)

    if not a.sadece_test:
        if run.exists():
            raise SystemExit(f"{run} zaten var; üzerine yazılmaz")
        run.mkdir(parents=True)
        _, _, Xe, Ye = yukle("egitim")
        _, md, Xd, Yd = yukle("dogrulama")
        nd = torch.tensor([m["yukari_kamera"] for m in md])
        opt = torch.optim.AdamW([{"params": model.omurga.parameters(), "lr": 2e-5},
                                 {"params": list(model.indir.parameters()) + list(model.bas.parameters()), "lr": 1e-3}],
                                weight_decay=0.05)
        adim = a.epochs * math.ceil(len(Xe) / a.bs)
        sch = torch.optim.lr_scheduler.OneCycleLR(opt, max_lr=[2e-5, 1e-3], total_steps=adim, pct_start=0.1)
        en_iyi = 1e9
        for ep in range(a.epochs):
            model.train()
            perm = torch.randperm(len(Xe))
            t0, top = time.time(), 0.0
            for i in range(0, len(Xe), a.bs):
                idx = perm[i:i + a.bs]
                x, y = hazirla(Xe[idx], dev, True, Ye[idx])
                with torch.autocast("cuda", dtype=torch.bfloat16):
                    p = model(x).float()
                loss = nn.functional.smooth_l1_loss(p, y / OLCEK.to(dev), beta=0.02)
                opt.zero_grad(set_to_none=True)
                loss.backward()
                opt.step()
                sch.step()
                top += loss.item() * len(idx)
            P = tahmin(model, Xd, dev)
            r, pt = np.radians(P[:, 0].numpy()), np.radians(P[:, 1].numpy())
            npred = np.stack([np.cos(pt) * np.sin(r), -np.cos(pt) * np.cos(r), np.sin(pt)], 1)
            aci = np.degrees(np.arccos(np.clip((npred * nd.numpy()).sum(1), -1, 1)))
            med = float(np.median(aci))
            print(f"ep {ep + 1}/{a.epochs} kayıp {top / len(Xe):.4f} doğrulama açı medyan {med:.3f}° "
                  f"p90 {np.percentile(aci, 90):.3f}° ({time.time() - t0:.0f} sn)", flush=True)
            if med < en_iyi:
                en_iyi = med
                torch.save(model.state_dict(), run / "best.pt")

    model.load_state_dict(torch.load(run / "best.pt", map_location=dev))
    model.eval()
    adlar, metas, Xt, _ = yukle("test")
    sat = []
    with torch.no_grad():
        for i in range(len(Xt)):  # tek görüntü çıkarımı: süre klasik yöntemle karşılaştırılabilsin
            torch.cuda.synchronize()
            t0 = time.perf_counter()
            with torch.autocast("cuda", dtype=torch.bfloat16):
                p = model(hazirla(Xt[i:i + 1], dev)[0]).float().cpu()[0] * OLCEK
            torch.cuda.synchronize()
            sat.append({"ad": adlar[i], "meta": metas[i], "roll": float(p[0]), "pitch": float(p[1]),
                        "ms": (time.perf_counter() - t0) * 1000})
    degerlendir(sat, HERE / "results" / (a.sonuc or a.ad),
                ek={"yontem": "DINOv2 ViT-S/14 ince ayar", "bolum": "test", "epochs": a.epochs, "seed": a.seed,
                    "not": "ms: GPU'da tek görüntü (RTX 4060 Laptop), ön işleme hariç"})


if __name__ == "__main__":
    main()

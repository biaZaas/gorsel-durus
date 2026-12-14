"""Sentetik ufuk veri setini üretir: Blender'ı 500'lük parçalarla arka planda çağırır (yarıda kalırsa kaldığı yerden sürer).

    python uret.py --n 5000            # data/ufuk altına images/ meta/
Bölme (sabit): 0–3999 eğitim, 4000–4499 doğrulama, 4500–4999 test.
"""
import argparse
import os
import subprocess
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
BLENDER = os.environ.get("BLENDER", str(HERE.parent / "sentetik-veri/tools/blender-5.3.0-windows-x64/blender.exe"))

ap = argparse.ArgumentParser()
ap.add_argument("--n", type=int, default=5000)
ap.add_argument("--out", default=str(HERE / "data/ufuk"))
ap.add_argument("--seed", type=int, default=0)
ap.add_argument("--parca", type=int, default=500)
a = ap.parse_args()

t0 = time.time()
for s in range(0, a.n, a.parca):
    subprocess.run([BLENDER, "-b", "--factory-startup", "-P", str(HERE / "blender_ufuk.py"), "--",
                    "--out", a.out, "--start", str(s), "--count", str(min(a.parca, a.n - s)),
                    "--seed", str(a.seed)], check=True, stdout=subprocess.DEVNULL)
    print(f"{min(s + a.parca, a.n)}/{a.n}  {time.time() - t0:.0f} sn", flush=True)

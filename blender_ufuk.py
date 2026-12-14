"""Blender (bpy) içinde çalışan sentetik ufuk görüntüsü üreticisi.

Doğrudan çağrılmaz; `uret.py` Blender'ı arka planda şöyle başlatır:
    blender.exe -b --factory-startup -P blender_ufuk.py -- --out <klasör> --start 0 --count 100 --seed 0

Sahnede nesne yoktur: tüm dünya bir "world" gölgelendiricisidir (shader). Her piksel ışını için
  * aşağı bakıyorsa (yükseklik açısı < 0): kamera yüksekliği h'deki sonsuz düz zemine çarptığı nokta hesaplanır,
    o noktada gürültü + Voronoi (tarla) dokusu, yüksekliğe bağlı yoğunluklu fiziksel pus (haze) ile karıştırılır;
  * yukarı bakıyorsa: ufuk→başucu renk geçişi, güneş parlaması, bulut katmanı;
  * isteğe bağlı uzak dağ silueti: ufuk çizgisinin üstünü belli azimutlarda örter (gerçek ufku gizler).
Düz ve sonsuz zemin olduğu için gerçek ufuk tam olarak 0° yükseklik açısındadır (dünya eğriliği/ufuk alçalması
modellenmez, bkz. README "Sınırlar").

Etiket: dünya "yukarı" vektörünün OpenCV kamera çerçevesindeki karşılığı n = (nx, ny, nz)
    yatış (roll)  = atan2(nx, -ny),   yunuslama (pitch) = asin(nz)
Görüntüde ufuk çizgisi: n · K⁻¹ [u, v, 1]ᵀ = 0  (n·ışın > 0 ise gökyüzü tarafı).
"""
from __future__ import annotations

import json
import math
import random
import sys
from pathlib import Path

import bpy
import numpy as np
from mathutils import Matrix

W, H = 640, 360
LENS_MM, SENSOR_MM = 30.0, 36.0  # fx = 30/36*640 ≈ 533 px, yatay görüş ≈ 62°, dikey ≈ 37°

# zemin paletleri: (renk1, renk2, tarla_ağırlığı, ölçek_m)
PALETTES = {
    "cimen": [(0.05, 0.12, 0.03), (0.16, 0.24, 0.07), 0.6, 300],
    "kuru": [(0.22, 0.19, 0.09), (0.38, 0.32, 0.16), 0.5, 300],
    "col": [(0.45, 0.36, 0.22), (0.62, 0.52, 0.34), 0.0, 800],
    "kar": [(0.65, 0.68, 0.72), (0.85, 0.87, 0.9), 0.1, 500],
    "deniz": [(0.02, 0.06, 0.10), (0.05, 0.12, 0.17), 0.0, 150],
    "orman": [(0.02, 0.06, 0.02), (0.07, 0.12, 0.05), 0.2, 200],
    "kent": [(0.25, 0.24, 0.23), (0.42, 0.41, 0.39), 0.7, 120],
}


def parse_args():
    import argparse
    argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    ap.add_argument("--start", type=int, default=0)
    ap.add_argument("--count", type=int, default=10)
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--samples", type=int, default=16)
    return ap.parse_args(argv)


def setup_render(samples):
    sc = bpy.context.scene
    sc.render.engine = "CYCLES"
    sc.render.resolution_x, sc.render.resolution_y = W, H
    sc.render.resolution_percentage = 100
    sc.render.image_settings.file_format = "JPEG"
    sc.render.image_settings.quality = 92
    sc.cycles.samples = samples
    sc.cycles.use_denoising = False  # yalnız kenar yumuşatma için örnekleme; gürültü giderici ufku bulanıklaştırmasın
    sc.render.use_persistent_data = True
    sc.view_settings.view_transform = "Standard"
    prefs = bpy.context.preferences.addons["cycles"].preferences
    for backend in ("OPTIX", "CUDA"):
        try:
            prefs.compute_device_type = backend
            prefs.get_devices()
            if any(d.type == backend for d in prefs.devices):
                for d in prefs.devices:
                    d.use = d.type == backend
                sc.cycles.device = "GPU"
                break
        except TypeError:
            continue


class G:
    """Düğüm (node) ağacı kurmak için küçük yardımcı: sayı ya da soket alır, soketi döndürür."""

    def __init__(self, nt):
        self.N, self.L = nt.nodes, nt.links

    def _set(self, sock, v):
        if isinstance(v, bpy.types.NodeSocket):
            self.L.new(v, sock)
        else:
            sock.default_value = v

    def m(self, op, a, b=0.0):
        n = self.N.new("ShaderNodeMath")
        n.operation = op
        self._set(n.inputs[0], a)
        self._set(n.inputs[1], b)
        return n.outputs[0]

    def clamp01(self, a):
        return self.m("MINIMUM", self.m("MAXIMUM", a, 0.0), 1.0)

    def xyz(self, x, y, z):
        n = self.N.new("ShaderNodeCombineXYZ")
        for i, v in enumerate((x, y, z)):
            self._set(n.inputs[i], v)
        return n.outputs[0]

    def noise(self, vec, scale, detail=4.0, rough=0.55):
        n = self.N.new("ShaderNodeTexNoise")
        self._set(n.inputs["Vector"], vec)
        n.inputs["Scale"].default_value = scale
        n.inputs["Detail"].default_value = detail
        n.inputs["Roughness"].default_value = rough
        return n.outputs["Fac"]

    def voronoi_r(self, vec, scale):
        n = self.N.new("ShaderNodeTexVoronoi")
        self._set(n.inputs["Vector"], vec)
        n.inputs["Scale"].default_value = scale
        sep = self.N.new("ShaderNodeSeparateColor")
        self.L.new(n.outputs["Color"], sep.inputs[0])
        return sep.outputs[0]

    def mix(self, fac, a, b):
        n = self.N.new("ShaderNodeMix")
        n.data_type = "RGBA"
        self._set(n.inputs[0], fac)
        cols = [s for s in n.inputs if s.type == "RGBA"]
        for s, v in zip(cols, (a, b)):
            self._set(s, v if isinstance(v, bpy.types.NodeSocket) else (*v, 1.0))
        return [s for s in n.outputs if s.type == "RGBA"][0]

    def scale(self, col, k):
        n = self.N.new("ShaderNodeVectorMath")
        n.operation = "SCALE"
        self._set(n.inputs[0], col)
        self._set(n.inputs["Scale"], k)
        return n.outputs[0]

    def add(self, a, b):
        n = self.N.new("ShaderNodeVectorMath")
        n.operation = "ADD"
        self._set(n.inputs[0], a)
        self._set(n.inputs[1], b)
        return n.outputs[0]


def jitter(c, rng, s=0.15):
    return tuple(min(1.0, max(0.0, x * rng.uniform(1 - s, 1 + s))) for x in c)


def build_world(p, rng):
    """p: sahne parametreleri (sözlük). World düğüm ağacını sıfırdan kurar."""
    world = bpy.data.worlds.get("W") or bpy.data.worlds.new("W")
    bpy.context.scene.world = world
    world.use_nodes = True
    nt = world.node_tree
    nt.nodes.clear()
    g = G(nt)
    tc = g.N.new("ShaderNodeTexCoord")
    sep = g.N.new("ShaderNodeSeparateXYZ")
    g.L.new(tc.outputs["Generated"], sep.inputs[0])  # world'de Generated = bakış yönü (birim vektör)
    dx, dy, dz = sep.outputs[0], sep.outputs[1], sep.outputs[2]
    elev = g.m("ARCSINE", dz)

    # --- zemin: z = -h düzlemiyle kesişim ---
    t = g.m("DIVIDE", p["h"], g.m("MAXIMUM", g.m("MULTIPLY", dz, -1.0), 1e-5))  # eğik mesafe (m)
    pt = g.xyz(g.m("MULTIPLY", dx, t), g.m("MULTIPLY", dy, t), 0.0)
    pal = PALETTES[p["zemin"]]
    c1, c2 = jitter(pal[0], rng), jitter(pal[1], rng)
    n1 = g.noise(pt, 1.0 / pal[3], detail=8.0, rough=0.6)
    ground = g.mix(g.clamp01(g.m("MULTIPLY", g.m("SUBTRACT", n1, 0.35), 3.0)), c1, c2)
    n2 = g.noise(pt, 1.0 / 30.0, detail=4.0, rough=0.6)  # ince ayrıntı (≈30 m)
    ground = g.scale(ground, g.m("ADD", 0.75, g.m("MULTIPLY", n2, 0.5)))
    if pal[2] > 0:
        field = g.voronoi_r(pt, 1.0 / rng.uniform(150, 500))
        ground = g.mix(pal[2] * 0.5, ground, g.mix(field, c1, c2))
    ground = g.scale(ground, p["zemin_parlaklik"])
    # pus: yoğunluğu yükseklikle üstel azalan atmosfer, rho(z) = exp(-z/Hs); optik derinlik ışın boyunca integral.
    #   zemine giden ışın: tau = Hs(1 - e^(-h/Hs)) / (V |dz|),  gökyüzüne giden ışın: tau = Hs e^(-h/Hs) / (V dz)
    Hs, V, h = p["pus_olcek_m"], p["gorus_m"], p["h"]
    cg, cs = Hs * (1 - math.exp(-h / Hs)) / V, Hs * math.exp(-h / Hs) / V
    fog = g.m("SUBTRACT", 1.0, g.m("EXPONENT", g.m("DIVIDE", -cg, g.m("MAXIMUM", g.m("MULTIPLY", dz, -1.0), 1e-6))))
    ground = g.mix(fog, ground, p["pus_renk"])

    # --- gökyüzü ---
    up = g.m("POWER", g.m("MAXIMUM", dz, 0.0), p["gok_us"])
    sky = g.mix(up, p["ufuk_renk"], p["basucu_renk"])
    if p["bulut"] > 0:
        inv = g.m("DIVIDE", 1.0, g.m("MAXIMUM", dz, 0.02))
        cv = g.xyz(g.m("MULTIPLY", dx, inv), g.m("MULTIPLY", dy, inv), p["bulut_tohum"])
        cn = g.noise(cv, rng.uniform(0.6, 2.0), detail=6.0, rough=0.6)
        cover = g.clamp01(g.m("MULTIPLY", g.m("SUBTRACT", cn, 0.5), 4.0))
        fade = g.clamp01(g.m("MULTIPLY", dz, 8.0))
        amt = g.m("MULTIPLY", g.m("MULTIPLY", cover, fade), p["bulut"])
        sky = g.mix(amt, sky, p["bulut_renk"])
    fog_s = g.m("SUBTRACT", 1.0, g.m("EXPONENT", g.m("DIVIDE", -cs, g.m("MAXIMUM", dz, 1e-6))))
    sky = g.mix(fog_s, sky, p["pus_renk"])
    dot = g.N.new("ShaderNodeVectorMath")
    dot.operation = "DOT_PRODUCT"
    g.L.new(tc.outputs["Generated"], dot.inputs[0])
    dot.inputs[1].default_value = p["gunes_yon"]
    cosg = g.m("MAXIMUM", dot.outputs["Value"], 0.0)
    glow = g.m("ADD", g.m("MULTIPLY", g.m("POWER", cosg, 2000.0), 6.0), g.m("MULTIPLY", g.m("POWER", cosg, 12.0), 0.35))
    sky = g.add(sky, g.scale(p["gunes_renk"], glow))

    # --- uzak dağ silueti (0 <= yükseklik açısı < m(azimut)) ---
    if p["dag_deg"] > 0:
        av = g.xyz(g.m("MULTIPLY", dx, 3.0), g.m("MULTIPLY", dy, 3.0), p["dag_tohum"])
        mn = g.noise(av, 1.0, detail=6.0, rough=0.55)
        mprof = g.m("MULTIPLY", g.clamp01(g.m("MULTIPLY", g.m("SUBTRACT", mn, 0.38), 3.0)), math.radians(p["dag_deg"]))
        is_m = g.m("LESS_THAN", elev, mprof)
        sky = g.mix(is_m, sky, g.mix(p["dag_pus"], p["dag_renk"], p["pus_renk"]))

    is_g = g.m("LESS_THAN", elev, 0.0)
    col = g.mix(is_g, sky, ground)
    bg = g.N.new("ShaderNodeBackground")
    g.L.new(col, bg.inputs["Color"])
    bg.inputs["Strength"].default_value = p["parlaklik"]
    out = g.N.new("ShaderNodeOutputWorld")
    g.L.new(bg.outputs[0], out.inputs[0])


def sample_scene(rng):
    p = {}
    p["h"] = math.exp(rng.uniform(math.log(20), math.log(3000)))
    p["zemin"] = rng.choice(list(PALETTES))
    p["zemin_parlaklik"] = rng.uniform(0.7, 1.4)
    p["gorus_m"] = math.exp(rng.uniform(math.log(10000), math.log(200000)))
    p["pus_olcek_m"] = rng.uniform(800, 2000)  # aerosol ölçek yüksekliği
    overcast = rng.random() < 0.2
    if overcast:
        gray = rng.uniform(0.45, 0.75)
        p["ufuk_renk"] = jitter((gray, gray, gray * 1.02), rng, 0.05)
        p["basucu_renk"] = jitter((gray * 0.8, gray * 0.82, gray * 0.88), rng, 0.05)
    else:
        p["ufuk_renk"] = jitter((0.62, 0.72, 0.85), rng, 0.15)
        p["basucu_renk"] = jitter((0.12, 0.28, 0.62), rng, 0.25)
    p["gok_us"] = rng.uniform(0.3, 0.8)
    p["pus_renk"] = jitter(p["ufuk_renk"], rng, 0.15)
    p["bulut"] = rng.uniform(0.3, 0.95) if rng.random() < 0.5 else 0.0
    p["bulut_renk"] = jitter((0.85, 0.86, 0.88), rng, 0.1)
    p["bulut_tohum"] = rng.uniform(0, 100)
    sun_el, sun_az = math.radians(rng.uniform(3, 60)), rng.uniform(0, 2 * math.pi)
    p["gunes_yon"] = (math.cos(sun_el) * math.cos(sun_az), math.cos(sun_el) * math.sin(sun_az), math.sin(sun_el))
    p["gunes_renk"] = (1.0, 0.9, 0.75) if not overcast else (0.0, 0.0, 0.0)
    p["dag_deg"] = rng.uniform(0.3, 3.0) if rng.random() < 0.3 else 0.0
    p["dag_tohum"] = rng.uniform(0, 100)
    p["dag_renk"] = jitter((0.15, 0.17, 0.2), rng, 0.3)
    p["dag_pus"] = rng.uniform(0.3, 0.85)
    p["parlaklik"] = rng.uniform(0.7, 1.3)
    return p


def up_in_cv(R_bl):
    """Blender kamera→dünya dönüşümünden, dünya yukarı vektörünün OpenCV kamera çerçevesindeki hali."""
    R_cv = np.array(R_bl) @ np.diag([1.0, -1.0, -1.0])  # OpenCV: x sağ, y aşağı, z ileri
    return R_cv.T @ np.array([0.0, 0.0, 1.0])


def sample_camera(rng, K):
    """Ufuk çizgisi görüntüde kalacak (iki tarafta da en az %8 piksel) şekilde yönelim seçer."""
    uu, vv = np.meshgrid(np.linspace(0, W, 33), np.linspace(0, H, 19))
    rays = np.linalg.inv(K) @ np.stack([uu.ravel(), vv.ravel(), np.ones(uu.size)])
    while True:
        yaw = rng.uniform(0, 2 * math.pi)
        pitch = math.radians(rng.uniform(-20, 20))
        roll = math.radians(rng.uniform(-45, 45))
        R = Matrix.Rotation(yaw, 3, "Z") @ Matrix.Rotation(math.pi / 2 + pitch, 3, "X") @ Matrix.Rotation(roll, 3, "Z")
        n = up_in_cv(R)
        sky = (n @ rays > 0).mean()
        if 0.08 < sky < 0.92:
            return R, n, yaw


def main():
    args = parse_args()
    out = Path(args.out).resolve()
    for d in ("images", "meta"):
        (out / d).mkdir(parents=True, exist_ok=True)
    setup_render(args.samples)
    for o in list(bpy.data.objects):
        bpy.data.objects.remove(o, do_unlink=True)
    cam_data = bpy.data.cameras.new("cam")
    cam_data.lens, cam_data.sensor_width, cam_data.sensor_fit = LENS_MM, SENSOR_MM, "HORIZONTAL"
    cam_data.clip_end = 1e6
    cam = bpy.data.objects.new("cam", cam_data)
    bpy.context.scene.collection.objects.link(cam)
    bpy.context.scene.camera = cam
    fx = LENS_MM / SENSOR_MM * W
    K = np.array([[fx, 0, W / 2], [0, fx, H / 2], [0, 0, 1.0]])

    for i in range(args.start, args.start + args.count):
        name = f"ufuk_{i:06d}"
        if (out / "meta" / f"{name}.json").exists():
            continue
        rng = random.Random(args.seed * 1_000_003 + i)
        p = sample_scene(rng)
        R, n, yaw = sample_camera(rng, K)
        build_world(p, rng)
        cam.matrix_world = Matrix.Translation((0, 0, 0)) @ R.to_4x4()  # zemin world'de z=-h kabul edilir
        bpy.context.scene.render.filepath = str(out / "images" / f"{name}.jpg")
        bpy.ops.render.render(write_still=True)
        meta = {
            "K": K.tolist(), "W": W, "H": H,
            "yukari_kamera": n.tolist(),
            "roll_deg": math.degrees(math.atan2(n[0], -n[1])),
            "pitch_deg": math.degrees(math.asin(max(-1.0, min(1.0, n[2])))),
            "yaw_deg": math.degrees(yaw),
            "yukseklik_m": p["h"], "zemin": p["zemin"], "gorus_m": p["gorus_m"], "pus_olcek_m": p["pus_olcek_m"],
            # pus indeksi: gerçek ufkun 2° altındaki zemin pikselinin pus oranı (1'e yakınsa ufuk çizgisi görünmez)
            "pus_indeksi": 1 - math.exp(-p["pus_olcek_m"] * (1 - math.exp(-p["h"] / p["pus_olcek_m"]))
                                         / p["gorus_m"] / math.sin(math.radians(2))),
            "bulut": p["bulut"], "dag_deg": p["dag_deg"],
            "gunes_kamera": (np.array(R).T @ np.array(p["gunes_yon"]) * np.array([1, -1, -1])).tolist(),
            "kapali_hava": p["gunes_renk"][0] == 0.0,
        }
        (out / "meta" / f"{name}.json").write_text(json.dumps(meta))


main()

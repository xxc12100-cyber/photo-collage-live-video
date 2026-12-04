#!/usr/bin/env python3
"""把多张照片做成 ins 风拼贴 + 3 秒动态视频。

用法：
    python3 make_collage_video.py \
        --images a.jpg b.jpg c.jpg d.jpg e.jpg \
        --out ./december_collage.mp4 \
        --title "December" --subtitle "little moments" --date "12 / 2026" \
        --cjk "十二月的温柔碎片" \
        --bg-index 0 --duration 3 --ratio 3:4

只依赖 Pillow、numpy、ffmpeg。
"""

import argparse
import math
import os
import random
import shutil
import subprocess
import sys

import numpy as np
from PIL import Image, ImageDraw, ImageEnhance, ImageFilter, ImageFont

SS = 2  # 涂鸦超采样倍数

# ---------------------------------------------------------------- 字体探测
FONT_CANDIDATES = {
    "hand": [
        "/usr/share/fonts/opentype/urw-base35/Z003-MediumItalic.otf",
        "/usr/share/fonts/opentype/urw-base35/URWBookman-DemiItalic.otf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSerif-Italic.ttf",
    ],
    "serif": [
        "/usr/share/fonts/truetype/dejavu/DejaVuSerif.ttf",
        "/usr/share/fonts/opentype/urw-base35/NimbusRoman-Regular.otf",
    ],
    "serif_i": [
        "/usr/share/fonts/truetype/dejavu/DejaVuSerif-Italic.ttf",
        "/usr/share/fonts/opentype/urw-base35/NimbusRoman-Italic.otf",
    ],
    "cjk": [
        "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
        "/usr/share/fonts/truetype/arphic/uming.ttc",
    ],
}


def pick_font(kind):
    for p in FONT_CANDIDATES[kind]:
        if os.path.exists(p):
            return p
    return None


F_HAND = pick_font("hand") or pick_font("serif")
F_SERIF = pick_font("serif")
F_SERIF_I = pick_font("serif_i")
F_CJK = pick_font("cjk")


# ---------------------------------------------------------------- 工具
def clamp(v, a, b):
    return max(a, min(b, v))


def ease_out_back(p, s=1.42):
    p -= 1
    return p * p * ((s + 1) * p + s) + 1


def load_rgb(path):
    return Image.open(path).convert("RGB")


# ---------------------------------------------------------------- 背景层
def build_background(img, w, h):
    """把一张照片裁切填满画布，压暗上下边缘、加暗角，让叠加内容清楚。"""
    bw, bh = int(w * 1.12), int(h * 1.12)
    s = max(bw / img.width, bh / img.height)
    nw, nh = int(img.width * s + 1), int(img.height * s + 1)
    bg = img.resize((nw, nh), Image.LANCZOS)
    left = (nw - bw) // 2
    top = int((nh - bh) * 0.42)
    bg = bg.crop((left, top, left + bw, top + bh))

    bg = bg.filter(ImageFilter.GaussianBlur(1.1))
    bg = ImageEnhance.Brightness(bg).enhance(1.04)
    bg = ImageEnhance.Color(bg).enhance(1.03)

    bg = Image.alpha_composite(bg.convert("RGBA"),
                               Image.new("RGBA", bg.size, (255, 252, 248, 26)))

    # 上下渐变
    grad = Image.new("L", (1, bg.height), 0)
    gd = ImageDraw.Draw(grad)
    for y in range(bg.height):
        t = y / bg.height
        v = 0
        if t < 0.42:
            v = int(58 * (1 - t / 0.42) ** 1.6)
        if t > 0.58:
            v = int(96 * ((t - 0.58) / 0.42) ** 1.3)
        gd.point((0, y), v)
    grad = grad.resize(bg.size)
    dark = Image.new("RGBA", bg.size, (26, 18, 14, 255))
    dark.putalpha(grad)
    bg = Image.alpha_composite(bg, dark)

    # 暗角
    vig = Image.new("L", bg.size, 0)
    vd = ImageDraw.Draw(vig)
    vd.ellipse([-int(bg.width * 0.28), -int(bg.height * 0.22),
                bg.width + int(bg.width * 0.28), bg.height + int(bg.height * 0.22)], fill=110)
    vig = vig.filter(ImageFilter.GaussianBlur(180))
    vg = Image.new("RGBA", bg.size, (30, 20, 16, 255))
    vg.putalpha(vig.point(lambda v: int((110 - v) * 1.15) if v < 110 else 0))
    bg = Image.alpha_composite(bg, vg)
    return bg.convert("RGB")


# ---------------------------------------------------------------- 卡片
def make_card(img, out_w, border=14, radius=3):
    h = int(out_w * img.height / img.width)
    inner = img.resize((out_w, h), Image.LANCZOS)
    inner = ImageEnhance.Color(inner).enhance(1.05)
    cw, ch = out_w + 2 * border, h + 2 * border
    card = Image.new("RGBA", (cw, ch), (0, 0, 0, 0))
    d = ImageDraw.Draw(card)
    d.rounded_rectangle([0, 0, cw - 1, ch - 1], radius=radius, fill=(253, 252, 250, 255))
    card.paste(inner.convert("RGBA"), (border, border))
    d.rectangle([border - 1, border - 1, cw - border, ch - border], outline=(0, 0, 0, 22), width=1)
    return card


def card_shadow(size, radius=3, alpha=115):
    sh = Image.new("L", size, 0)
    d = ImageDraw.Draw(sh)
    d.rounded_rectangle([0, 0, size[0] - 1, size[1] - 1], radius=radius, fill=alpha)
    return sh.filter(ImageFilter.GaussianBlur(max(8, int(min(size) * 0.055))))


# ---------------------------------------------------------------- 版式
def layout_for(n, w, h):
    """按卡片数量返回 [(cx, cy, card_w, angle, delay), ...]，避开中间文案带。"""
    top_y, bot_y = int(h * 0.28), int(h * 0.71)
    mid_y = int(h * 0.50)
    if n <= 0:
        return []
    if n == 1:
        return [(w // 2, mid_y, int(w * 0.52), -2.0, 0.06)]
    if n == 2:
        return [(int(w * 0.30), mid_y, int(w * 0.34), -3.5, 0.04),
                (int(w * 0.72), mid_y + int(h * 0.02), int(w * 0.28), 3.0, 0.20)]
    if n == 3:
        return [(int(w * 0.24), top_y, int(w * 0.30), -4.0, 0.03),
                (int(w * 0.76), top_y - int(h * 0.02), int(w * 0.26), 3.4, 0.15),
                (int(w * 0.50), bot_y + int(h * 0.02), int(w * 0.30), 2.0, 0.27)]
    if n == 4:
        return [(int(w * 0.22), top_y, int(w * 0.28), -4.0, 0.02),
                (int(w * 0.78), top_y - int(h * 0.01), int(w * 0.24), 3.2, 0.10),
                (int(w * 0.21), bot_y, int(w * 0.25), 2.4, 0.18),
                (int(w * 0.78), bot_y + int(h * 0.01), int(w * 0.21), -3.6, 0.26)]
    # 5 张及以上：四角 + 中心小卡
    base = [
        (int(w * 0.20), top_y - int(h * 0.02), int(w * 0.26), -4.2, 0.02),
        (int(w * 0.80), top_y - int(h * 0.035), int(w * 0.22), 3.4, 0.09),
        (int(w * 0.19), bot_y + int(h * 0.01), int(w * 0.23), 2.6, 0.16),
        (int(w * 0.80), bot_y + int(h * 0.025), int(w * 0.20), -3.8, 0.23),
        (int(w * 0.50), int(h * 0.885), int(w * 0.17), 1.8, 0.30),
    ]
    if n <= 5:
        return base[:n]
    extra = []
    for k in range(n - 5):
        extra.append((int(w * (0.34 + 0.16 * (k % 3))), mid_y + int(h * 0.16), int(w * 0.15),
                       random.uniform(-6, 6), 0.34 + 0.05 * k))
    return base + extra


# ---------------------------------------------------------------- 涂鸦路径
class Stroke:
    def __init__(self, pts, color, width, t0, t1, close=False):
        self.pts = list(pts) + ([pts[0]] if close else [])
        self.color = color
        self.width = width
        self.t0, self.t1 = t0, t1
        self.lens = [0.0]
        for i in range(1, len(self.pts)):
            self.lens.append(self.lens[-1] + math.dist(self.pts[i - 1], self.pts[i]))
        self.total = self.lens[-1] or 1.0

    def draw(self, d, t):
        if t <= self.t0:
            return
        p = 1.0 if t >= self.t1 else (t - self.t0) / (self.t1 - self.t0)
        p = 1 - (1 - p) ** 2
        target = self.total * p
        out = [self.pts[0]]
        for i in range(1, len(self.pts)):
            if self.lens[i] <= target:
                out.append(self.pts[i])
            else:
                seg = (self.lens[i] - self.lens[i - 1]) or 1
                r = (target - self.lens[i - 1]) / seg
                out.append((self.pts[i - 1][0] + (self.pts[i][0] - self.pts[i - 1][0]) * r,
                            self.pts[i - 1][1] + (self.pts[i][1] - self.pts[i - 1][1]) * r))
                break
        if len(out) < 2:
            return
        d.line([(x * SS, y * SS) for x, y in out], fill=self.color,
               width=int(self.width * SS), joint="curve")


def heart_pts(cx, cy, size, rot=0.0):
    pts = []
    for i in range(74):
        t = i / 73 * 2 * math.pi
        x = 16 * math.sin(t) ** 3
        y = -(13 * math.cos(t) - 5 * math.cos(2 * t) - 2 * math.cos(3 * t) - math.cos(4 * t))
        x *= size / 32
        y *= size / 32
        pts.append((x * math.cos(rot) - y * math.sin(rot) + cx,
                    x * math.sin(rot) + y * math.cos(rot) + cy))
    return pts


def star_pts(cx, cy, r):
    return [(cx + (r if i % 2 == 0 else r * 0.4) * math.cos(-math.pi / 2 + i * (2 * math.pi / 5)),
             cy + (r if i % 2 == 0 else r * 0.4) * math.sin(-math.pi / 2 + i * (2 * math.pi / 5)))
            for i in range(11)]


def squiggle_pts(x1, y1, x2, y2, amp, waves, n=54):
    return [(x1 + (x2 - x1) * (i / (n - 1)),
             y1 + (y2 - y1) * (i / (n - 1)) + amp * math.sin((i / (n - 1)) * waves * 2 * math.pi))
            for i in range(n)]


def arrow_pts(x1, y1, x2, y2, curve=0.0, head=18, hang=0.5):
    mx, my = (x1 + x2) / 2, (y1 + y2) / 2
    nx, ny = -(y2 - y1), (x2 - x1)
    ln = math.hypot(nx, ny) or 1
    cx, cy = mx + nx / ln * curve, my + ny / ln * curve
    pts = [((1 - t) ** 2 * x1 + 2 * (1 - t) * t * cx + t ** 2 * x2,
            (1 - t) ** 2 * y1 + 2 * (1 - t) * t * cy + t ** 2 * y2) for t in
           [i / 39 for i in range(40)]]
    ang = math.atan2(y2 - cy, x2 - cx)
    for da in (hang, -hang):
        pts += [(x2, y2),
                (x2 - head * math.cos(ang + da), y2 - head * math.sin(ang + da)),
                (x2, y2)]
    return pts


def sparkle_pts(cx, cy, s):
    return [(cx, cy - s), (cx, cy + s), (cx, cy), (cx - s, cy), (cx + s, cy), (cx, cy),
            (cx - s * .55, cy - s * .55), (cx + s * .55, cy + s * .55), (cx, cy),
            (cx - s * .55, cy + s * .55), (cx + s * .55, cy - s * .55)]


def cloud_pts(cx, cy, w):
    return [(cx - w / 2 + w * 0.5 * (1 + math.cos(math.pi + i / 29 * math.pi)) * 0.55,
             cy - w * 0.16 * math.sin(math.pi + i / 29 * math.pi)) for i in range(30)]


def build_doodles(w, h):
    white = (255, 253, 248, 235)
    soft = (255, 252, 245, 175)
    pink = (245, 196, 200, 225)
    P = [
        Stroke(heart_pts(w * 0.055, h * 0.164, w * 0.039, -0.15), white, 4.0, 0.26, 0.42, close=True),
        Stroke(star_pts(w * 0.932, h * 0.149, w * 0.024), white, 3.4, 0.30, 0.44, close=True),
        Stroke(heart_pts(w * 0.943, h * 0.393, w * 0.030, 0.2), pink, 3.6, 0.34, 0.48, close=True),
        Stroke(arrow_pts(w * 0.111, h * 0.414, w * 0.219, h * 0.458, curve=24, head=16), soft, 3.4, 0.34, 0.50),
        Stroke(squiggle_pts(w * 0.363, h * 0.543, w * 0.648, h * 0.539, 7, 2.0), white, 4.2, 0.40, 0.58),
        Stroke(star_pts(w * 0.867, h * 0.844, w * 0.016), white, 2.8, 0.46, 0.58, close=True),
        Stroke(sparkle_pts(w * 0.139, h * 0.486, 14), white, 2.6, 0.38, 0.50),
        Stroke(sparkle_pts(w * 0.815, h * 0.338, 12), soft, 2.4, 0.44, 0.56),
        Stroke(cloud_pts(w * 0.228, h * 0.914, w * 0.102), white, 3.6, 0.50, 0.66),
        Stroke(squiggle_pts(w * 0.780, h * 0.924, w * 0.937, h * 0.919, 6, 1.0), soft, 3.2, 0.54, 0.68),
        Stroke(star_pts(w * 0.061, h * 0.619, w * 0.018), soft, 3.0, 0.48, 0.60, close=True),
    ]
    for k, y in enumerate((0.083, 0.106, 0.128)):
        P.append(Stroke([(w * 0.935, h * y), (w * 0.981, h * y - 6)], white, 3.0,
                        0.42 + k * 0.03, 0.54 + k * 0.03))
    for p in P:
        p.t0 = max(0.05, p.t0 * 0.66)
        p.t1 = max(0.12, p.t1 * 0.74)
    return P


# ---------------------------------------------------------------- 文字
def build_texts(w, h, args):
    items = []
    if args.date:
        items.append(dict(text=args.date, font=F_SERIF_I, size=int(h * 0.021), pos=(int(w * 0.054), int(h * 0.067)),
                          color=(255, 252, 246, 225), t0=0.30, t1=0.52, sp=0))
    if args.title:
        items.append(dict(text=args.title, font=F_HAND, size=int(h * 0.122), pos=(int(w * 0.34), int(h * 0.42)),
                          color=(255, 253, 247, 240), t0=0.34, t1=0.78, sp=2))
    if args.subtitle:
        items.append(dict(text=args.subtitle, font=F_HAND, size=int(h * 0.043), pos=(int(w * 0.378), int(h * 0.564)),
                          color=(255, 250, 242, 225), t0=0.56, t1=0.80, sp=1))
    if args.cjk and F_CJK:
        items.append(dict(text=args.cjk, font=F_CJK, size=int(h * 0.022), pos=(int(w * 0.054), int(h * 0.872)),
                          color=(255, 252, 246, 228), t0=0.62, t1=0.84, sp=3))
    if args.tag:
        items.append(dict(text=args.tag, font=F_SERIF_I, size=int(h * 0.021), pos=(int(w * 0.874), int(h * 0.872)),
                          color=(255, 250, 242, 200), t0=0.68, t1=0.86, sp=0))
    for it in items:
        it["t0"] = max(0.04, it["t0"] * 0.62)
        it["t1"] = max(0.12, it["t1"] * 0.72)
    return items


def draw_texts(layer, texts, t):
    d = ImageDraw.Draw(layer)
    for it in texts:
        if t <= it["t0"]:
            continue
        p = 1.0 if t >= it["t1"] else (t - it["t0"]) / (it["t1"] - it["t0"])
        pr = 1 - (1 - p) ** 1.6
        f = ImageFont.truetype(it["font"], it["size"])
        txt = it["text"]
        nshow = max(0, int(round(len(txt) * pr)))
        if nshow <= 0:
            continue
        x, y = it["pos"]
        sh = Image.new("RGBA", layer.size, (0, 0, 0, 0))
        sd = ImageDraw.Draw(sh)
        sx = x
        for ch in txt[:nshow]:
            sd.text((sx + 3, y + 4), ch, font=f, fill=(22, 12, 6, 176))
            sx += sd.textlength(ch, font=f) + it["sp"]
        sh = sh.filter(ImageFilter.GaussianBlur(max(2.0, it["size"] * 0.055)))
        layer.alpha_composite(sh)
        for ch in txt[:nshow]:
            d.text((x, y), ch, font=f, fill=it["color"])
            x += d.textlength(ch, font=f) + it["sp"]


# ---------------------------------------------------------------- 雨滴
def drop_sprite(r):
    n = int(r * 2 + 10)
    im = Image.new("RGBA", (n, n), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    cx = cy = n / 2
    d.ellipse([cx - r, cy - r, cx + r, cy + r], fill=(232, 240, 248, 46))
    d.ellipse([cx - r, cy - r, cx + r, cy + r], outline=(255, 255, 255, 190), width=max(1, int(r * 0.15)))
    d.arc([cx - r, cy - r, cx + r, cy + r], 28, 152, fill=(60, 48, 40, 90), width=max(1, int(r * 0.24)))
    d.ellipse([cx - r * 0.56, cy - r * 0.64, cx - r * 0.1, cy - r * 0.16], fill=(255, 255, 255, 225))
    return im.filter(ImageFilter.GaussianBlur(0.4))


# ---------------------------------------------------------------- 主流程
def render(args):
    rnd = random.Random(args.seed)
    random.seed(args.seed)
    np.random.seed(args.seed)

    rw, rh = [int(x) for x in args.ratio.split(":")]
    H = args.height
    W = int(H * rw / rh)
    W -= W % 2
    H -= H % 2

    paths = args.images
    if len(paths) == 1 and os.path.isdir(paths[0]):
        exts = (".jpg", ".jpeg", ".png", ".webp", ".bmp", ".heic")
        paths = sorted(os.path.join(paths[0], f) for f in os.listdir(paths[0]) if f.lower().endswith(exts))
    if not paths:
        sys.exit("没有找到输入照片")
    paths = [p for p in paths if os.path.exists(p)]
    if len(paths) < 1:
        sys.exit("输入照片全部不存在")

    # 背景图选择
    if args.bg_image:
        bg_path = args.bg_image
        cards_src = [p for p in paths if p != bg_path]
    else:
        idx = args.bg_index if 0 <= args.bg_index < len(paths) else 0
        if len(paths) > 1 and args.auto_bg:
            # 选竖构图、色彩最浓的一张当背景
            best, best_score = 0, -1
            for i, p in enumerate(paths):
                im = load_rgb(p)
                ar = im.height / im.width
                stat = np.asarray(im.resize((64, 64)), dtype=np.float32)
                sat = float(stat.max(axis=2).mean() - stat.min(axis=2).mean())
                score = min(ar, 1.8) * 40 + sat
                if score > best_score:
                    best, best_score = i, score
            idx = best
        bg_path = paths[idx]
        cards_src = [p for i, p in enumerate(paths) if i != idx]

    if not cards_src:
        sys.exit("至少需要 2 张照片：1 张做背景，其余做拼贴")

    bg_big = build_background(load_rgb(bg_path), W, H)
    BW, BH = bg_big.size

    FPS = args.fps
    N = max(2, int(FPS * args.duration))

    cards = []
    for k, (cx, cy, cw, angle, delay) in enumerate(layout_for(len(cards_src), W, H)):
        img = load_rgb(cards_src[k])
        card = make_card(img, cw, border=max(8, int(cw * 0.045)))
        rot = card.rotate(angle, expand=True, resample=Image.BICUBIC)
        sh = card_shadow(rot.size)
        shim = Image.new("RGBA", rot.size, (24, 16, 12, 0))
        shim.putalpha(sh)
        cards.append(dict(rot=rot, shim=shim, center=(cx, cy), delay=delay, ph=rnd.uniform(0, 6.28)))

    doodles = build_doodles(W, H) if not args.no_doodle else []
    texts = build_texts(W, H, args)

    sprites = {r: drop_sprite(r) for r in (5, 6, 8, 10, 13, 17, 22, 28)}
    drops = []
    if args.rain:
        for _ in range(24):
            drops.append(dict(s=rnd.choice([5, 6, 8, 10, 13]), x=rnd.uniform(0, W), y=rnd.uniform(0, H),
                              spd=rnd.uniform(30, 95) * H / 1440, ph=rnd.uniform(0, 6.28),
                              amp=rnd.uniform(2, 7), a=rnd.uniform(0.5, 0.9)))
        for _ in range(3):
            drops.append(dict(s=rnd.choice([22, 28]), x=rnd.uniform(80, W - 80), y=rnd.uniform(0, H),
                              spd=rnd.uniform(18, 34) * H / 1440, ph=rnd.uniform(0, 6.28), amp=2.0, a=0.45))

    tmp = os.path.join(os.path.dirname(os.path.abspath(args.out)) or ".", "_frames_tmp")
    shutil.rmtree(tmp, ignore_errors=True)
    os.makedirs(tmp, exist_ok=True)

    for i in range(N):
        t = i / (N - 1)

        z = 1.0 + args.zoom * (t ** 0.85)
        cw2, ch2 = int(BW / z), int(BH / z)
        ox = int((BW - cw2) * (0.5 + 0.02 * t))
        oy = int((BH - ch2) * (0.5 - 0.03 * t))
        frame = bg_big.crop((ox, oy, ox + cw2, oy + ch2)).resize((W, H), Image.BICUBIC).convert("RGBA")

        # 卡片入场 + 漂浮
        for c in cards:
            lp = clamp((t - c["delay"]) / 0.27, 0, 1)
            if lp <= 0:
                continue
            e = ease_out_back(lp)
            sc = 0.86 + 0.14 * e
            alpha = clamp(lp * 1.6, 0, 1)
            fx = math.cos(t * 4.4 + c["ph"]) * 3.0 * W / 1080
            fy = math.sin(t * 5.6 + c["ph"]) * 4.2 * H / 1440
            w2 = max(2, int(c["rot"].width * sc))
            h2 = max(2, int(c["rot"].height * sc))
            card = c["rot"].resize((w2, h2), Image.BICUBIC)
            shim = c["shim"].resize((w2, h2), Image.BICUBIC)
            if alpha < 1:
                card.putalpha(card.getchannel("A").point(lambda v: int(v * alpha)))
                shim.putalpha(shim.getchannel("A").point(lambda v: int(v * alpha * 0.9)))
            px = int(c["center"][0] - w2 / 2 + fx)
            py = int(c["center"][1] - h2 / 2 + fy - (1 - e) * 26 * H / 1440)
            frame.alpha_composite(shim, (px + 4, py + 9))
            frame.alpha_composite(card, (px, py))

        # 涂鸦
        if doodles:
            dl = Image.new("RGBA", (W * SS, H * SS), (0, 0, 0, 0))
            dd = ImageDraw.Draw(dl)
            for pth in doodles:
                pth.draw(dd, t)
            frame = Image.alpha_composite(frame, dl.resize((W, H), Image.LANCZOS))

        # 文字
        if texts:
            tl = Image.new("RGBA", (W, H), (0, 0, 0, 0))
            draw_texts(tl, texts, t)
            frame = Image.alpha_composite(frame, tl)

        # 雨滴
        for dp in drops:
            y = (dp["y"] + dp["spd"] * t * args.duration) % (H + 80) - 40
            x = dp["x"] + math.sin(t * 4.0 + dp["ph"]) * dp["amp"]
            spr = sprites[dp["s"]]
            a = int(255 * dp["a"] * (0.8 + 0.2 * math.sin(t * 6 + dp["ph"])))
            if a <= 3:
                continue
            s2 = spr.copy()
            s2.putalpha(s2.getchannel("A").point(lambda v: min(255, int(v * a / 255))))
            frame.alpha_composite(s2, (int(x - spr.width / 2), int(y - spr.height / 2)))

        # 颗粒 + 微曝光
        arr = np.array(frame.convert("RGB")).astype(np.float32)
        arr += np.random.normal(0, 4.0, (H, W, 1))
        arr = np.clip(arr * (1.0 + 0.010 * math.sin(t * 3.0)), 0, 255).astype(np.uint8)
        Image.fromarray(arr).save(os.path.join(tmp, f"{i:03d}.png"))

    os.makedirs(os.path.dirname(os.path.abspath(args.out)) or ".", exist_ok=True)
    cmd = ["ffmpeg", "-y", "-framerate", str(FPS), "-i", os.path.join(tmp, "%03d.png"),
           "-c:v", "libx264", "-profile:v", "high", "-crf", str(args.crf),
           "-pix_fmt", "yuv420p", "-movflags", "+faststart", "-t", f"{args.duration}", args.out]
    subprocess.run(cmd, check=True, capture_output=True)

    cover = os.path.splitext(args.out)[0] + "_cover.jpg"
    Image.open(os.path.join(tmp, f"{N - 1:03d}.png")).save(cover, quality=95)
    shutil.rmtree(tmp, ignore_errors=True)

    print(f"视频: {args.out} ({os.path.getsize(args.out) // 1024} KB, {W}x{H}, {args.duration}s)")
    print(f"封面: {cover}")


def main():
    ap = argparse.ArgumentParser(description="多张照片 → ins 风拼贴动态短视频")
    ap.add_argument("--images", nargs="+", required=True, help="照片路径，或一个目录")
    ap.add_argument("--out", required=True, help="输出 mp4 路径")
    ap.add_argument("--bg-index", type=int, default=0, help="用第几张当背景（0 开始，默认第一张）")
    ap.add_argument("--bg-image", default=None, help="直接指定背景图路径，优先级高于 bg-index")
    ap.add_argument("--auto-bg", action="store_true", default=False, help="自动挑最合适的背景图（默认用 --bg-index 指定的那张）")
    ap.add_argument("--no-auto-bg", dest="auto_bg", action="store_false")
    ap.add_argument("--title", default="December", help="主标题（手写英文）")
    ap.add_argument("--subtitle", default="little moments", help="副标题")
    ap.add_argument("--date", default="12 / 2026", help="左上角日期戳")
    ap.add_argument("--cjk", default="", help="底部中文文案（需要中文字体）")
    ap.add_argument("--tag", default="", help="右下角编号")
    ap.add_argument("--duration", type=float, default=3.0, help="时长秒")
    ap.add_argument("--fps", type=int, default=30)
    ap.add_argument("--height", type=int, default=1440, help="画面高度，宽度按比例算")
    ap.add_argument("--ratio", default="3:4", help="画面比例，如 3:4 / 9:16 / 1:1")
    ap.add_argument("--zoom", type=float, default=0.055, help="背景推近幅度")
    ap.add_argument("--crf", type=int, default=20, help="x264 质量，越小越清晰")
    ap.add_argument("--seed", type=int, default=1212)
    ap.add_argument("--no-doodle", action="store_true", help="不画涂鸦")
    ap.add_argument("--no-rain", dest="rain", action="store_false", default=True, help="不加雨滴")
    render(ap.parse_args())


if __name__ == "__main__":
    main()

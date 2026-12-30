"""Frame composition for the 52-second cut, loaded only for proof and render."""

from functools import lru_cache
from math import pi, sin

import cv2 as cv
import numpy as np
import slow as s
from cut import FONT_DIR, H, W, blend, e, emblem, fence, stock
from PIL import Image, ImageDraw, ImageFont

network = cv.dnn.readNetFromONNX("midas.onnx")


# Estimate inverse depth locally. Combine both orientations to stabilize the 3-D scene.
@lru_cache(4)
def scene(name):
    b = s.read(name)
    dep = []
    for flip in (False, True):
        inb = cv.flip(b, 1) if flip else b
        x = cv.dnn.blobFromImage(inb, 1 / 255, (256, 256), swapRB=True)
        x = (x - np.float32([0.485, 0.456, 0.406])[None, :, None, None]) / np.float32(
            [0.229, 0.224, 0.225]
        )[None, :, None, None]
        network.setInput(x)
        z = network.forward().squeeze()
        lo, hi = np.percentile(z, [2, 98])
        z = np.clip((z - lo) / max(hi - lo, 1e-8), 0, 1).astype("f")
        dep.append(cv.flip(z, 1) if flip else z)
    d = cv.resize((dep[0] + dep[1]) * 0.5, (640, 360), interpolation=cv.INTER_CUBIC)
    d = cv.bilateralFilter(d, 15, 0.14, 6.0)
    if name == "his05":
        # The wet pavement is a single receding ground plane.
        y = np.arange(360, dtype="f")[:, None] / 360
        x = np.arange(640, dtype="f")[None, :] / 640
        f = np.clip((y - 0.735) * 14, 0, 1)
        d = d * (1 - f) + np.clip(0.15 + 3.5 * (y - 0.735), 0, 1) * f
        # Keep the two gateposts planar through the entire height of the signs.
        gate = np.maximum(
            np.clip((0.242 - x) * 11, 0, 1), np.clip((x - 0.747) * 12, 0, 1)
        )
        gate = gate * (1 - np.clip((y - 0.862) * 11, 0, 1))
        d = d * (1 - gate) + 0.73 * gate
    return b, cv.GaussianBlur(d, (11, 11), 3)


gy, gx = np.indices((270, 480), dtype="f")
xx = (gx + 0.5) * 4 - 960
yy = (gy + 0.5) * 4 - 540


def camera(name, u, mag, ox, oy, dx, dz):
    image, inv = scene(name)
    h, w = image.shape[:2]
    factor = min(w / W, h / H) / mag
    # Pinhole camera translated sideways and forwards. Solve inverse projection
    # on a depth surface with a short fixed-point inversion.
    ax = max(w * 0.5 - (W * 0.5) * factor, 0)
    ay = max(h * 0.5 - (H * 0.5) * factor, 0)
    x0 = w * 0.5 + ax * ox
    y0 = h * 0.5 + ay * oy
    a = float(s.drive(u))
    tx = dx * (a - 0.5)
    ty = 8 * sin(pi * u)
    cx = x0 + factor * (xx - tx * 0.04)
    cy = y0 + factor * (yy - ty * 0.04)
    for k in range(3):
        zinv = 0.30 + 0.94 * cv.remap(
            inv,
            cx * (640 / w),
            cy * (360 / h),
            cv.INTER_LINEAR,
            borderMode=cv.BORDER_REPLICATE,
        )
        cx = x0 + factor * (xx * (1 - a * dz * zinv) + tx * zinv)
        cy = y0 + factor * (yy * (1 - a * dz * zinv) + ty * zinv)
    rx = cv.resize(cx, (W, H))
    ry = cv.resize(cy, (W, H))
    return cv.remap(image, rx, ry, cv.INTER_CUBIC, borderMode=cv.BORDER_REFLECT_101)


def type_line(text, font, size, tracking=0):
    ft = ImageFont.truetype(str(FONT_DIR / font), size * 2)
    width = int(sum(ft.getlength(ch) / 2 + tracking for ch in text) + 14 - tracking)
    m = Image.new("L", (width * 2, size * 4))
    d = ImageDraw.Draw(m)
    x = 12
    for ch in text:
        d.text((x, size * 2), ch, font=ft, fill=255, anchor="lm")
        x += ft.getlength(ch) + tracking * 2
    return np.asarray(m.resize((width, size * 2), Image.Resampling.LANCZOS))


def label(im, g, px, py, ink, f):
    w, h = g.shape[1], g.shape[0]
    y = round(py - h / 2)
    x = round(px)
    s.tint(im[y : y + h, x : x + w], g.astype("f") * (f / 255.0), ink)


archive = [
    (0.0, "his00", "1937", "陕北公学开学典礼会场", 1.04, -0.12, -0.79, 36, 0.066),
    (2.5, "his01", "华北联大", "同学们在学习时事政治", 1.05, 0.15, -0.50, -44, 0.046),
    (5.5, "his03", "1948", "华北大学成立典礼会场", 1.025, -0.05, -0.98, 32, 0.055),
    (8.5, "his05", "1978", "中国人民大学复校时的校门", 1.012, 0.0, 0.22, -16, 0.042),
    (11.5, "p3_14", "今天", "中国人民大学", 1.06, -0.08, -0.2, 49, 0.08),
    (13.5, "p3_18", "", "", 1.055, 0.4, -0.9, -72, 0.06),
    (16.0, None, "", "", 0, 0, 0, 0, 0),
]
slugs = [
    (
        type_line(
            d,
            "times.ttf" if d.isdigit() else "STSONG.TTF",
            78 if d.isdigit() else 59,
            5,
        ),
        cv.dilate(type_line(l, "STSONG.TTF", 49, 4), np.ones((2, 2), np.uint8)),
    )
    for i, _, d, l, *_ in archive[:5]
]
# Film border vignette, a moving highlight and fine emulsion grain in the historical prologue.
matte = np.exp(-(((s.X + 0.63) * 0.84) ** 2)) * np.clip((s.Y - 0.14) * 1.35, 0, 1)
random = np.random.default_rng(1978)
grain = [random.normal(0, 3.1, (H, W)).astype(np.int16) for _ in range(6)]
filmLUT = np.stack(
    [
        np.clip(np.arange(256) * 0.91 + 10, 0, 255),
        np.clip(np.arange(256) * 0.96 + 9, 0, 255),
        np.clip(np.arange(256) * 1.00 + 8, 0, 255),
    ],
    1,
).astype("uint8")[:, None, :]


def aged(a, t, u, n):
    a = cv.LUT(a, filmLUT)
    grainfield = grain[int(t * 30) % 6]
    g = cv.cvtColor(grainfield.view(np.uint16), cv.COLOR_GRAY2BGR).view(np.int16)
    cv.add(a, g, dst=a, dtype=cv.CV_8U)
    return a


def intro_scene(t, j):
    st, key, _year, _text, mag, ox, oy, dx, dz = archive[j]
    en = archive[j + 1][0]
    u = s.lin((t - st + 0.18) / (en - st + 0.36))
    im = camera(key, u, mag, ox, oy, dx, dz)
    if j < 4:
        im = aged(im, t, u, j)
    if j == 4:
        s.leaves(im, t)
        s.flare(im, (1500, 180), 310, 0.3)
    if j == 5:
        s.flare(im, (750 + 395 * u, 208), 475, 0.38)
    if j < 5:
        f = e(t, st + 0.04, st + 0.56) * (1 - e(t, en - 0.46, en - 0.07))
        shade = 1 - 0.88 * matte - 0.19 * s.X**2 - 0.036 * s.Y**2
        if j < 4:
            shade += 0.034 * np.exp(-(((s.X + 1.5 - 3 * u) / 0.46) ** 2))
        m = cv.resize(np.uint8(np.clip(229 * shade, 0, 255)), (W, H))
        cv.multiply(im, cv.cvtColor(m, cv.COLOR_GRAY2BGR), dst=im, scale=1 / 229)
        if f > 0:
            x = 112
            y = 941 + int(14 * (1 - f))
            a, b = slugs[j]
            label(im, a, x, y - 5, (210, 237, 255), f)
            x += a.shape[1] + 30
            reg = im[y - 31 : y + 30, x : x + 4]
            reg[:] = reg * (1 - f) + np.array([64, 61, 196]) * f
            label(im, b, x + 31, y, (234, 246, 255), f)
    return im


def prologue(t):
    j = max(k for k, v in enumerate(archive[:-1]) if t >= v[0])
    a = intro_scene(t, j)
    for k in [j, j + 1]:
        if k == 0 or k >= 6:
            continue
        pos = archive[k][0]
        if abs(t - pos) < 0.18:
            # dissolve around common vanishing points
            b = intro_scene(t, k if j < k else k - 1)
            alpha = e(t, pos - 0.18, pos + 0.18)
            a = blend(a, b, alpha if j < k else 1 - alpha)
    if t < 0.56:
        a = cv.convertScaleAbs(a, alpha=e(t, 0, 0.56))
    return a


big = type_line("万物皆有「人」", "STSONG.TTF", 70, 8)
motto = type_line("实事求是", "STKAITI.TTF", 65, 25)


def card(t):
    a = stock.copy()
    u = e(t, 48.07, 49.12)
    r = 210
    yy = round(380 - 24 * u)
    a[yy - r : yy + r, 960 - r : 960 + r] = cv.resize(
        emblem, (r * 2, r * 2), interpolation=cv.INTER_AREA
    )
    label(a, big, 960 - big.shape[1] / 2, 723 + 14 * (1 - u), (45, 34, 42), u)
    g = e(t, 48.73, 49.66)
    if g:
        label(a, motto, 960 - motto.shape[1] / 2, 901 + 11 * (1 - g), (48, 12, 167), g)
        for side in [-1, 1]:
            l = round(125 * g)
            x = 960 + side * (motto.shape[1] // 2 + 36)
            cv.line(a, (x, 900), (x + side * l, 900), (134, 135, 193), 1, cv.LINE_AA)
    return a


def stone(t):
    u = s.lin((t - 45.6) / 2.84)
    a = camera("intro21", u, 1.04, 0.50, 0.85, 41, 0.084)
    s.tone(a, 0.98)
    s.flare(a, (1310 - 157 * u, 100 + 30 * u), 447, 0.32)
    return a


def final(t):
    if t < 16:
        return prologue(t)
    if 28 <= t < 30:
        if t < 29:
            im = camera("p3_20", t - 28, 1.14, -0.85, 0.04, 42, 0.06)
        else:
            im = camera("p3_25", t - 29, 1.35, 0.91, -0.84, -54, 0.065)
        s.tone(im, 0.88)
        s.leaves(im, t - 14.5)
        s.seal_edge(im, t - 14.5, 0.87)
        s.cutmask(im, 1, 0.89)
        return im
    if t < 45.52:
        return s.film(t - 14.5)
    if t < 46.16:
        return blend(
            fence(float(np.interp(t, [45.52, 46.16], [24.89, 25.62]))),
            stone(t),
            e(t, 45.52, 46.16),
        )
    if t < 47.86:
        return stone(t)
    if t < 48.48:
        return blend(stone(t), card(t), e(t, 47.86, 48.48))
    return card(t)

"""生成「生图工坊」图标：多尺寸 ICO（小尺寸 BMP 格式，256 用 PNG）+ 各尺寸 PNG + 预览图。

设计：紫→品红渐变的圆角方块底，上面一张白色相框（里面是太阳和两座山 = 图片），
右上角一颗金白色四角星（AI 生成的“魔法”）压在相框角上。小尺寸用简化版，保证 16px 也看得清。

用法：python make_icon.py <输出目录> [预览图路径]
"""
import io
import os
import struct
import sys

import numpy as np
from PIL import Image, ImageDraw, ImageFilter

M = 2048  # 母版分辨率


def grad_image(w, h, stops, angle_deg=45.0):
    """线性渐变 RGBA。stops=[(位置0~1, (r,g,b,a)), ...]，angle 0=从左到右，90=从上到下。"""
    a = np.deg2rad(angle_deg)
    ys, xs = np.mgrid[0:h, 0:w].astype(np.float32)
    d = (xs / max(w - 1, 1)) * np.cos(a) + (ys / max(h - 1, 1)) * np.sin(a)
    d = (d - d.min()) / max(d.max() - d.min(), 1e-6)
    pos = np.array([p for p, _ in stops], np.float32)
    cols = np.array([c for _, c in stops], np.float32)
    out = np.empty((h, w, 4), np.float32)
    for ch in range(4):
        out[..., ch] = np.interp(d, pos, cols[:, ch])
    return Image.fromarray(out.clip(0, 255).astype(np.uint8), "RGBA")


def radial_image(w, h, cx, cy, r, stops):
    ys, xs = np.mgrid[0:h, 0:w].astype(np.float32)
    d = np.sqrt((xs - cx) ** 2 + (ys - cy) ** 2) / r
    pos = np.array([p for p, _ in stops], np.float32)
    cols = np.array([c for _, c in stops], np.float32)
    out = np.empty((h, w, 4), np.float32)
    for ch in range(4):
        out[..., ch] = np.interp(d, pos, cols[:, ch])
    return Image.fromarray(out.clip(0, 255).astype(np.uint8), "RGBA")


def squircle_pts(cx, cy, rx, ry, n=5.0, k=720):
    t = np.linspace(0, 2 * np.pi, k, endpoint=False)
    c, s = np.cos(t), np.sin(t)
    x = cx + rx * np.sign(c) * np.abs(c) ** (2.0 / n)
    y = cy + ry * np.sign(s) * np.abs(s) ** (2.0 / n)
    return list(zip(x.tolist(), y.tolist()))


def star_pts(cx, cy, r, n=0.62, k=720, rot=0.0):
    """四角星：|x|^n+|y|^n=r^n（n<1 为内凹的尖角星）。"""
    t = np.linspace(0, 2 * np.pi, k, endpoint=False)
    c, s = np.cos(t), np.sin(t)
    x = r * np.sign(c) * np.abs(c) ** (2.0 / n)
    y = r * np.sign(s) * np.abs(s) ** (2.0 / n)
    if rot:
        cr, sr = np.cos(rot), np.sin(rot)
        x, y = x * cr - y * sr, x * sr + y * cr
    return list(zip((cx + x).tolist(), (cy + y).tolist()))


def mask_from(draw_fn, size=M):
    m = Image.new("L", (size, size), 0)
    draw_fn(ImageDraw.Draw(m))
    return m


def paste_fill(base, fill_img, mask):
    layer = fill_img.copy()
    a = np.asarray(layer.split()[3], np.float32) * (np.asarray(mask, np.float32) / 255.0)
    layer.putalpha(Image.fromarray(a.astype(np.uint8), "L"))
    base.alpha_composite(layer)


def solid(color):
    return Image.new("RGBA", (M, M), color)


def shadow(base, mask, offset, blur, color, opacity):
    sh = Image.new("L", (M, M), 0)
    sh.paste(mask, (int(offset[0]), int(offset[1])))
    sh = sh.filter(ImageFilter.GaussianBlur(blur))
    sh = sh.point(lambda v: int(v * opacity))
    layer = Image.new("RGBA", (M, M), color)
    layer.putalpha(sh)
    base.alpha_composite(layer)


def rounded_rect_pts(x0, y0, x1, y1, r, k=48):
    pts = []
    for (cx, cy, a0) in ((x1 - r, y0 + r, -90), (x1 - r, y1 - r, 0), (x0 + r, y1 - r, 90), (x0 + r, y0 + r, 180)):
        for t in np.linspace(np.deg2rad(a0), np.deg2rad(a0 + 90), k):
            pts.append((cx + r * np.cos(t), cy + r * np.sin(t)))
    return pts


def rotate_pts(pts, cx, cy, deg):
    a = np.deg2rad(deg)
    c, s = np.cos(a), np.sin(a)
    return [(cx + (x - cx) * c - (y - cy) * s, cy + (x - cx) * s + (y - cy) * c) for x, y in pts]


def render(variant="full", back_card=True):
    simple = variant == "simple"
    U = M  # 归一化坐标 × U
    img = Image.new("RGBA", (M, M), (0, 0, 0, 0))

    # ---------- 底座：圆角方块 + 渐变 ----------
    margin = 0.045 if simple else 0.055
    half = 0.5 - margin
    sq = mask_from(lambda d: d.polygon(squircle_pts(0.5 * U, 0.5 * U, half * U, half * U, 5.0), fill=255))
    if not simple:
        shadow(img, sq, (0, 0.012 * U), 0.014 * U, (40, 10, 80, 255), 0.35)
    base = grad_image(M, M, [(0.0, (88, 70, 255, 255)), (0.48, (150, 64, 255, 255)), (1.0, (255, 84, 160, 255))], 50)
    paste_fill(img, base, sq)
    # 左上角柔光
    glow = radial_image(M, M, 0.28 * U, 0.18 * U, 0.75 * U,
                        [(0.0, (255, 255, 255, 70)), (0.6, (255, 255, 255, 12)), (1.0, (255, 255, 255, 0))])
    paste_fill(img, glow, sq)
    # 右下角暖光
    warm = radial_image(M, M, 0.92 * U, 0.95 * U, 0.6 * U,
                        [(0.0, (255, 170, 90, 120)), (1.0, (255, 170, 90, 0))])
    paste_fill(img, warm, sq)
    if not simple:
        # 内描边：让深色背景上边缘更清楚
        inner = mask_from(lambda d: d.polygon(squircle_pts(0.5 * U, 0.5 * U, (half - 0.008) * U, (half - 0.008) * U, 5.0), fill=255))
        ring = Image.fromarray(np.clip(np.asarray(sq, np.int16) - np.asarray(inner, np.int16), 0, 255).astype(np.uint8), "L")
        paste_fill(img, solid((255, 255, 255, 46)), ring)

    # ---------- 相框 ----------
    if simple:
        card = (0.13, 0.33, 0.71, 0.85); rad = 0.075; frame = 0.055
    else:
        card = (0.165, 0.355, 0.695, 0.805); rad = 0.06; frame = 0.036
    cx0, cy0, cx1, cy1 = [v * U for v in card]
    cmask = mask_from(lambda d: d.rounded_rectangle((cx0, cy0, cx1, cy1), radius=rad * U, fill=255))
    if back_card and not simple:
        bx, by = -0.035 * U, -0.075 * U
        bpts = rotate_pts(rounded_rect_pts(cx0 + bx, cy0 + by, cx1 + bx, cy1 + by, rad * U),
                          (cx0 + cx1) / 2 + bx, (cy0 + cy1) / 2 + by, -9)
        bmask = mask_from(lambda d: d.polygon(bpts, fill=255))
        shadow(img, bmask, (0.0, 0.012 * U), 0.02 * U, (45, 8, 90, 255), 0.25)
        paste_fill(img, solid((255, 255, 255, 92)), bmask)
    shadow(img, cmask, (0.0, 0.022 * U), 0.03 * U, (45, 8, 90, 255), 0.45 if not simple else 0.3)
    paste_fill(img, grad_image(M, M, [(0.0, (255, 255, 255, 255)), (1.0, (243, 236, 255, 255))], 90), cmask)

    # 画面区域
    ix0, iy0, ix1, iy1 = cx0 + frame * U, cy0 + frame * U, cx1 - frame * U, cy1 - frame * U
    imask = mask_from(lambda d: d.rounded_rectangle((ix0, iy0, ix1, iy1), radius=max(rad - frame, 0.012) * U, fill=255))
    sky = grad_image(M, M, [(0.0, (255, 214, 226, 255)), (1.0, (232, 222, 255, 255))], 90)
    paste_fill(img, sky, imask)
    iw, ih = ix1 - ix0, iy1 - iy0

    def P(u, v):  # 画面内归一化坐标
        return (ix0 + u * iw, iy0 + v * ih)

    # 太阳
    sun_c = P(0.27, 0.30)
    sun_r = (0.15 if simple else 0.125) * iw
    sun_mask = mask_from(lambda d: d.ellipse((sun_c[0] - sun_r, sun_c[1] - sun_r, sun_c[0] + sun_r, sun_c[1] + sun_r), fill=255))
    sun_mask = Image.fromarray(np.minimum(np.asarray(sun_mask), np.asarray(imask)), "L")
    paste_fill(img, grad_image(M, M, [(0.0, (255, 196, 70, 255)), (1.0, (255, 120, 80, 255))], 70), sun_mask)

    # 山：后面一座浅紫，前面一座深紫，平滑山顶
    def mountain(peak_u, peak_v, left_u, right_u, roundness):
        pts = []
        for u in np.linspace(left_u, right_u, 160):
            if u <= peak_u:
                t = (u - left_u) / (peak_u - left_u)
            else:
                t = (right_u - u) / (right_u - peak_u)
            # smoothstep 型轮廓，顶部略圆
            h = t ** 1.15
            h = h - roundness * (h ** 6)
            pts.append(P(u, 1.05 - (1.05 - peak_v) * h / (1 - roundness)))
        pts += [P(right_u, 1.1), P(left_u, 1.1)]
        return pts

    if not simple:
        back = mask_from(lambda d: d.polygon(mountain(0.68, 0.30, 0.30, 1.15, 0.18), fill=255))
        back = Image.fromarray(np.minimum(np.asarray(back), np.asarray(imask)), "L")
        paste_fill(img, grad_image(M, M, [(0.0, (176, 150, 255, 255)), (1.0, (140, 110, 245, 255))], 90), back)
    front = mask_from(lambda d: d.polygon(mountain(0.36 if not simple else 0.45, 0.50 if not simple else 0.42,
                                                   -0.2, 0.95 if not simple else 1.2, 0.16), fill=255))
    front = Image.fromarray(np.minimum(np.asarray(front), np.asarray(imask)), "L")
    paste_fill(img, grad_image(M, M, [(0.0, (104, 66, 232, 255)), (1.0, (72, 40, 190, 255))], 90), front)

    # ---------- 四角星 ----------
    if simple:
        stars = [(0.715, 0.305, 0.235, 0.78)]
    elif variant == "mid":
        stars = [(0.70, 0.315, 0.195, 0.66), (0.855, 0.57, 0.07, 0.7)]
    else:
        stars = [(0.70, 0.315, 0.185, 0.62), (0.855, 0.565, 0.062, 0.62), (0.555, 0.165, 0.032, 0.62)]
    for i, (sx, sy, sr, sn) in enumerate(stars):
        smask = mask_from(lambda d: d.polygon(star_pts(sx * U, sy * U, sr * U, sn), fill=255))
        # 金色光晕
        if not simple:
            g = smask.filter(ImageFilter.GaussianBlur(sr * U * 0.11))
            layer = Image.new("RGBA", (M, M), (255, 210, 120, 255))
            layer.putalpha(g.point(lambda v: int(v * 0.55)))
            img.alpha_composite(layer)
        fill = radial_image(M, M, sx * U, sy * U, sr * U,
                            [(0.0, (255, 255, 255, 255)), (0.35, (255, 252, 240, 255)), (1.0, (255, 226, 150, 255))])
        paste_fill(img, fill, smask)
    return img


def downsample(master, size):
    im = master
    # 逐级缩小，避免一次缩太多导致细线发灰
    while im.width // 2 >= size * 2:
        im = im.resize((im.width // 2, im.height // 2), Image.LANCZOS)
    im = im.resize((size, size), Image.LANCZOS)
    if size <= 48:
        im = im.filter(ImageFilter.UnsharpMask(radius=0.6, percent=60, threshold=1))
    return im


def bmp_entry(im):
    w, h = im.size
    a = np.asarray(im.convert("RGBA"))
    bgra = a[..., [2, 1, 0, 3]][::-1].tobytes()  # 自下而上
    row = ((w + 31) // 32) * 4
    andmask = bytearray()
    alpha = a[..., 3][::-1]
    for y in range(h):
        bits = bytearray(row)
        for x in range(w):
            if alpha[y, x] == 0:
                bits[x // 8] |= 0x80 >> (x % 8)
        andmask += bits
    header = struct.pack("<IiiHHIIiiII", 40, w, h * 2, 1, 32, 0, len(bgra) + len(andmask), 0, 0, 0, 0)
    return header + bgra + bytes(andmask)


def write_ico(path, images):
    sizes = sorted(images, reverse=True)
    blobs = []
    for s in sizes:
        if s >= 256:
            buf = io.BytesIO()
            images[s].save(buf, "PNG", optimize=True)
            blobs.append(buf.getvalue())
        else:
            blobs.append(bmp_entry(images[s]))
    out = struct.pack("<HHH", 0, 1, len(sizes))
    off = 6 + 16 * len(sizes)
    for s, b in zip(sizes, blobs):
        wb = 0 if s >= 256 else s
        out += struct.pack("<BBBBHHII", wb, wb, 0, 0, 1, 32, len(b), off)
        off += len(b)
    with open(path, "wb") as f:
        f.write(out + b"".join(blobs))


def main():
    out_dir = sys.argv[1] if len(sys.argv) > 1 else "."
    preview = sys.argv[2] if len(sys.argv) > 2 else None
    os.makedirs(out_dir, exist_ok=True)
    back = os.environ.get("ICON_BACK_CARD", "1") == "1"
    full = render("full", back)
    mid = render("mid", back)
    simple = render("simple", back)
    sizes = [256, 128, 96, 64, 48, 40, 32, 24, 20, 16]
    imgs = {}
    for s in sizes:
        imgs[s] = downsample(simple if s <= 32 else (mid if s <= 48 else full), s)
    write_ico(os.path.join(out_dir, "icon.ico"), imgs)
    for s in (16, 32, 48, 64, 128, 256):
        imgs[s].save(os.path.join(out_dir, f"icon_{s}.png"))
    downsample(full, 512).save(os.path.join(out_dir, "icon_512.png"))
    if preview:
        # 预览：浅色、深色、任务栏紫灰三种背景
        W = 40 + sum(s + 24 for s in sizes) + 300
        sheet = Image.new("RGBA", (W, 3 * 320), (0, 0, 0, 255))
        bgs = [(243, 243, 243, 255), (32, 32, 32, 255), (16, 40, 72, 255)]
        for r, bg in enumerate(bgs):
            band = Image.new("RGBA", (W, 320), bg)
            band.alpha_composite(downsample(full, 256), (20, 32))
            x = 300
            for s in sizes:
                band.alpha_composite(imgs[s], (x, 160 - s // 2))
                x += s + 24
            sheet.alpha_composite(band, (0, r * 320))
        sheet.convert("RGB").save(preview)
    print("ok", out_dir)


if __name__ == "__main__":
    main()

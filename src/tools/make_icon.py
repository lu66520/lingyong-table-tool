# -*- coding: utf-8 -*-
"""生成应用图标 app.ico（麻将牌 + “俑”字）。"""
from PIL import Image, ImageDraw, ImageFont, ImageFilter
from pathlib import Path


def make_icon(out_path: Path):
    S = 512
    img = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)

    # 渐变背景圆角方块
    bg = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    bd = ImageDraw.Draw(bg)
    top, bottom = (18, 132, 118), (8, 74, 70)
    for y in range(S):
        t = y / (S - 1)
        col = tuple(int(top[i] + (bottom[i] - top[i]) * t) for i in range(3)) + (255,)
        bd.line([(0, y), (S, y)], fill=col)
    mask = Image.new("L", (S, S), 0)
    ImageDraw.Draw(mask).rounded_rectangle([8, 8, S - 8, S - 8], radius=112, fill=255)
    img.paste(bg, (0, 0), mask)

    # 牌面阴影
    shadow = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    ImageDraw.Draw(shadow).rounded_rectangle([140, 108, 388, 424], radius=40, fill=(0, 0, 0, 90))
    shadow = shadow.filter(ImageFilter.GaussianBlur(14))
    img = Image.alpha_composite(img, shadow)

    # 牌面
    tile = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    td = ImageDraw.Draw(tile)
    td.rounded_rectangle([132, 96, 380, 408], radius=40, fill=(250, 250, 246, 255))
    td.rounded_rectangle([132, 96, 380, 408], radius=40, outline=(224, 228, 218, 255), width=4)
    td.rounded_rectangle([148, 112, 364, 392], radius=30, outline=(232, 236, 228, 255), width=3)
    img = Image.alpha_composite(img, tile)

    # “俑”字
    fd = ImageDraw.Draw(img)
    font = None
    for fp in (r"C:\Windows\Fonts\msyhbd.ttc", r"C:\Windows\Fonts\simhei.ttf", r"C:\Windows\Fonts\msyh.ttc"):
        try:
            font = ImageFont.truetype(fp, 205)
            break
        except Exception:
            continue
    if font is None:
        font = ImageFont.load_default()
    text = "俑"
    bbox = fd.textbbox((0, 0), text, font=font)
    tw, th = bbox[2] - bbox[0], bbox[3] - bbox[1]
    fd.text(((S - tw) / 2 - bbox[0], (S - th) / 2 - bbox[1] - 12), text, font=font, fill=(15, 118, 110, 255))

    # 顶部小点缀（红色小方块，像牌面的花点）
    fd.rounded_rectangle([240, 52, 272, 84], radius=8, fill=(224, 122, 95, 255))

    out_path.parent.mkdir(parents=True, exist_ok=True)
    sizes = [16, 24, 32, 48, 64, 128, 256]
    img.save(out_path, format="ICO", sizes=[(s, s) for s in sizes])
    # 同时存一张 PNG 便于预览
    img.resize((256, 256), Image.LANCZOS).save(out_path.with_suffix(".png"))


if __name__ == "__main__":
    here = Path(__file__).resolve().parent
    make_icon(here.parent / "assets" / "app.ico")
    print("icon ->", here.parent / "assets" / "app.ico")

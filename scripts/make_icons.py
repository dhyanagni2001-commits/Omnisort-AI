"""Draw the app icon and menu bar icon. Run once; the results are committed."""
import os
import subprocess
import tempfile

from PIL import Image, ImageDraw, ImageFilter

ASSETS = os.path.join(os.path.dirname(__file__), "../electron-app/assets")


def app_icon():
    """A manila folder with index tabs, on a pale tile."""
    icon = Image.new("RGBA", (1024, 1024), (0, 0, 0, 0))
    draw = ImageDraw.Draw(icon)
    draw.rounded_rectangle((100, 100, 924, 924), 185, fill="#f4f1ea")
    for i, color in enumerate(("#c8553d", "#3f6c8f", "#6d8f4e")):
        left, top = 250 + i * 178, 300
        draw.rounded_rectangle((left, top, left + 160, top + 200), 22, fill=color)
    shadow = Image.new("RGBA", icon.size, (0, 0, 0, 0))
    ImageDraw.Draw(shadow).rounded_rectangle((212, 372, 812, 752), 40, fill=(80, 55, 10, 90))
    icon.alpha_composite(shadow.filter(ImageFilter.GaussianBlur(14)))
    ImageDraw.Draw(icon).rounded_rectangle((212, 366, 812, 746), 40, fill="#e3b75f")
    ImageDraw.Draw(icon).rounded_rectangle((212, 366, 812, 386), 10, fill="#edc97f")
    return icon


def menu_icon(size):
    """The same folder in one colour."""
    big = Image.new("RGBA", (576, 576), (0, 0, 0, 0))
    draw = ImageDraw.Draw(big)
    for i in range(3):
        draw.rounded_rectangle((64 + i * 156, 110, 200 + i * 156, 260), 24, fill="black")
    draw.rectangle((40, 196, 536, 226), fill=(0, 0, 0, 0))
    draw.rounded_rectangle((48, 226, 528, 490), 44, fill="black")
    return big.resize((size, size), Image.LANCZOS)


def main():
    os.makedirs(ASSETS, exist_ok=True)
    big = app_icon()
    with tempfile.TemporaryDirectory() as temp:
        iconset = os.path.join(temp, "icon.iconset")
        os.makedirs(iconset)
        for size in (16, 32, 128, 256, 512):
            for scale in (1, 2):
                name = f"icon_{size}x{size}{'@2x' if scale == 2 else ''}.png"
                big.resize((size * scale,) * 2, Image.LANCZOS).save(os.path.join(iconset, name))
        subprocess.run(["iconutil", "-c", "icns", iconset, "-o", os.path.join(ASSETS, "icon.icns")], check=True)
    menu_icon(18).save(os.path.join(ASSETS, "trayTemplate.png"))
    menu_icon(36).save(os.path.join(ASSETS, "trayTemplate@2x.png"))


if __name__ == "__main__":
    main()

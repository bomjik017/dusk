from PIL import Image, ImageDraw

size = 512
img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
draw = ImageDraw.Draw(img)

# Чёрный скруглённый фон с тонкой золотистой рамкой
draw.rounded_rectangle(
    (16, 16, size - 16, size - 16),
    radius=112,
    fill=(5, 6, 8, 255),
    outline=(251, 191, 36, 90),
    width=10,
)

# Полумесяц на отдельном слое
moon = Image.new("RGBA", (size, size), (0, 0, 0, 0))
md = ImageDraw.Draw(moon)
md.ellipse((116, 116, 396, 396), fill=(251, 191, 36, 255))
md.ellipse((186, 86, 430, 330), fill=(0, 0, 0, 0))

img = Image.alpha_composite(img, moon)
img.save(
    "dusk.ico",
    format="ICO",
    sizes=[(16, 16), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)],
)
print("dusk.ico готов")
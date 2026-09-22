from PIL import Image
from pathlib import Path

BASE = Path(__file__).resolve().parent.parent / 'public' / 'static' / 'img'
INPUT = BASE / 'logo.png'

sizes = {
    'logo-180.png': (180, 180),
    'logo-32.png': (32, 32),
    'logo-16.png': (16, 16),
}

if not INPUT.exists():
    print(f"Input not found: {INPUT}")
    raise SystemExit(1)

im = Image.open(INPUT).convert('RGBA')
for name, size in sizes.items():
    out = BASE / name
    im_resized = im.copy()
    im_resized.thumbnail(size, Image.LANCZOS)
    # Create exact-size canvas and paste centered
    canvas = Image.new('RGBA', size, (255,255,255,0))
    w, h = im_resized.size
    canvas.paste(im_resized, ((size[0]-w)//2, (size[1]-h)//2), im_resized)
    canvas.save(out, format='PNG')
    print(f"Wrote {out}")

print('Done')

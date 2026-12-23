"""Renders assets/images/summon/spin.mp4: the wheel turning, shown in the bot before a prize of «احضار انحصاری».
Run by hand after the wheel's art changes: python design/summon_spin.py   (needs Pillow and imageio-ffmpeg)."""
import os
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "telgame_site.settings")
import django  # noqa: E402

django.setup()
import imageio_ffmpeg  # noqa: E402
from PIL import Image  # noqa: E402

from game import skin_card, skin_wheel  # noqa: E402

SIZE, FPS, FRAMES = 640, 30, 80
back = skin_card._rays(1080, 1080, 540, 540).resize((SIZE, SIZE), Image.Resampling.LANCZOS)


def frame(i: int) -> bytes:
    k = i / (FRAMES - 1)
    turn = 360 * 4 * (1 - (1 - k) ** 2.4)
    wheel = skin_card.draw_summon_wheel(580, list(skin_wheel.ART), set(), turn, lamps=i // 3 % 2)
    im = back.copy()
    im.paste(wheel, ((SIZE - 580) // 2, 14), wheel)
    if k > .9:   # it ends in light; the prize's picture takes over from here
        im = Image.blend(im, Image.new("RGB", im.size, "#ffe9a8"), (k - .9) * 9)
    return im.tobytes()


out = ROOT / "assets/images/summon/spin.mp4"
out.parent.mkdir(exist_ok=True)
with ThreadPoolExecutor(4) as pool:
    data = b"".join(pool.map(frame, range(FRAMES)))
subprocess.run([imageio_ffmpeg.get_ffmpeg_exe(), "-y", "-loglevel", "error", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{SIZE}x{SIZE}", "-r", str(FPS), "-i", "-",
                "-c:v", "libx264", "-preset", "slow", "-crf", "25", "-pix_fmt", "yuv420p", "-movflags", "+faststart", "-an", str(out)], input=data, check=True)
print(out, out.stat().st_size // 1024, "KB")

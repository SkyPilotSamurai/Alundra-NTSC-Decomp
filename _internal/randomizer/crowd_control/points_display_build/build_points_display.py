"""Builds Crowd Control Points Display.exe into the crowd_control folder, with its icon (a Gilder)."""
import subprocess, sys
from pathlib import Path
from PIL import Image
HERE = Path(__file__).resolve().parent; CC = HERE.parent
g = Image.open(CC / 'item_sprites' / 'Gilder.png').convert('RGBA'); g = g.crop(g.getbbox())   # (the Gilder alone, user 2026-12-22)
im = Image.new('RGBA', (max(g.size), max(g.size)), (0, 0, 0, 0)); im.alpha_composite(g, ((im.width - g.width) // 2, (im.height - g.height) // 2))
im = im.resize((256, 256), Image.NEAREST); im.save(HERE / 'points_display.ico', sizes=[(16, 16), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)])
subprocess.run([sys.executable, '-m', 'PyInstaller', '--noconfirm', '--onefile', '--windowed', '--name', 'Crowd Control Points Display',
                '--icon', str(HERE / 'points_display.ico'), '--add-data', f'{HERE / "points_display.ico"};.', '--collect-submodules', 'tkinter', '--collect-submodules', 'PIL', '--distpath', str(CC), '--workpath', str(HERE / 'build'), '--specpath', str(HERE / 'build'),
                str(HERE / 'points_display_exe.py')], check=True)

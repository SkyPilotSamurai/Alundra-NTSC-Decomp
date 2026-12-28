"""Builds Alundra Item Tracker.exe (its own program, the game's visual_tracker.py) with its icon: run from this folder."""
import subprocess, sys
from pathlib import Path
from PIL import Image
HERE = Path(__file__).resolve().parent; GAME = HERE.parent / 'game'
SPR = Path(sys.argv[1]) if len(sys.argv) > 1 else HERE.parent.parent / 'assets' / 'tracker' / 'item_sprites'
# the icon: the sword, on nothing (user 2026-12-22)
s = Image.open(SPR / 'Sword.png').convert('RGBA'); s = s.crop(s.getbbox())
im = Image.new('RGBA', (max(s.size), max(s.size)), (0, 0, 0, 0)); im.alpha_composite(s, ((im.width - s.width) // 2, (im.height - s.height) // 2))
im = im.resize((256, 256), Image.NEAREST)
im.save(HERE / 'visual_tracker.png'); im.save(HERE / 'visual_tracker.ico', sizes=[(16, 16), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)])
subprocess.run([sys.executable, '-m', 'PyInstaller', '--noconfirm', '--onefile', '--windowed', '--name', 'Alundra Item Tracker',
                '--icon', str(HERE / 'visual_tracker.ico'), '--add-data', f'{HERE / "visual_tracker.png"};.',
                '--distpath', str(HERE), '--workpath', str(HERE / 'build'), '--specpath', str(HERE / 'build'),
                '--exclude-module', 'tkinter.test', str(GAME / 'visual_tracker.py')], check=True)

"""CROWD CONTROL's own programs, started with the game (ccbridge.CrowdControl): the chat bot (Alundra_Crowd_Control.py,
reading the chosen Twitch channel's chat; --no-buffed turns its Buffed Spawn commands off, --free makes commands cost nothing,
--earn=N gives each user N points a minute) and the Points Display (Points_Display.pyw), both from
_internal/randomizer/crowd_control, run unchanged apart from the bot's channel line.
    ccbot.py --bot <channel> [--buffed | --no-buffed] [--free] [--earn=N] [--spawns=N] [--spawn-window=S] [--spawn-all] [--no-shrine] [--no-spawns]      ccbot.py --points"""
import re, sys, types
from pathlib import Path

DIR = Path(__file__).resolve().parent.parent / 'randomizer' / 'crowd_control'


def run(name, channel=None, buffed=True, free=False, earn=0, spawns=3, spawn_all=False, window=60, shrine=True, allow=True):
    src = (DIR / name).read_text(encoding='utf-8')
    if channel is not None:
        src = re.sub(r"(?m)^TWITCH_CHANNEL = .*$", lambda m: f'TWITCH_CHANNEL = {channel.lower()!r}', src, count=1)
        src = re.sub(r"(?m)^buffed_spawns = .*$", lambda m: f'buffed_spawns = {bool(buffed)}', src, count=1)
        src = re.sub(r"(?m)^free_redeems = .*$", lambda m: f'free_redeems = {bool(free)}', src, count=1)
        src = re.sub(r"(?m)^auto_earn_points = .*$", lambda m: f'auto_earn_points = {int(earn)}', src, count=1)
        src = re.sub(r"(?m)^SPAWN_LIMIT = .*$", lambda m: f'SPAWN_LIMIT = {max(0, int(spawns))}', src, count=1)
        src = re.sub(r"(?m)^SPAWN_WINDOW = .*$", lambda m: f'SPAWN_WINDOW = {max(1, int(window))}', src, count=1)
        src = re.sub(r"(?m)^SHRINE_SPAWNS = .*$", lambda m: f'SHRINE_SPAWNS = {bool(shrine)}', src, count=1)
        src = re.sub(r"(?m)^ALLOW_SPAWNS = .*$", lambda m: f'ALLOW_SPAWNS = {bool(allow)}', src, count=1)
        src = re.sub(r"(?m)^SPAWN_SHARED = .*$", lambda m: f'SPAWN_SHARED = {bool(spawn_all)}', src, count=1)
    try: import requests  # noqa: F401  (only the bot's YouTube connection uses it)
    except ImportError: sys.modules['requests'] = types.ModuleType('requests')
    sys.path.insert(0, str(DIR))
    sys.argv = [str(DIR / name)]
    exec(compile(src, str(DIR / name), 'exec'), {'__name__': '__main__', '__file__': str(DIR / name), '__builtins__': __builtins__})



def alone(role):
    """(user 2026-12-22: "multi spawn", "false redeems") One bot and one Points Display: a game that crashed or was
    closed by force never ran its atexit, so its programs kept running and the next start added more - every one
    answered the same chat (each redeem done again by each).  The others of this role started from this game's files
    end here, and this one ends when the game that started it does."""
    import os, subprocess, threading, time, ctypes
    me = os.getpid(); exe = sys.executable.lower(); flag = f'--{role}'
    try:
        out = subprocess.run(['wmic', 'process', 'where', "name='" + Path(sys.executable).name + "'", 'get', 'ProcessId,CommandLine', '/format:csv'],
                             capture_output=True, text=True, timeout=20, creationflags=0x08000000).stdout
        for line in out.splitlines():
            parts = line.rsplit(',', 1)
            if len(parts) < 2 or not parts[1].strip().isdigit(): continue
            pid, cmdline = int(parts[1]), parts[0].lower().replace('/', '\\')
            if pid != me and 'ccbot.py' in cmdline and flag in cmdline.split() and str(Path(__file__).resolve()).lower() in cmdline:
                subprocess.run(['taskkill', '/F', '/PID', str(pid)], capture_output=True, creationflags=0x08000000)
    except (OSError, subprocess.SubprocessError): pass
    parent = os.getppid(); k = ctypes.windll.kernel32
    h = k.OpenProcess(0x00100000, False, parent)                 # (SYNCHRONIZE)
    def watch():
        while True:
            if not h or k.WaitForSingleObject(h, 0) != 0x102: os._exit(0)   # (the game is gone: so is this)
            time.sleep(2)
    threading.Thread(target=watch, daemon=True).start()


if __name__ == '__main__':
    a = sys.argv[1:]
    if a[:1] in (['--bot'], ['--points']) and sys.platform == 'win32': alone(a[0][2:])
    if a[:1] == ['--bot'] and len(a) > 1:
        earn = next((int(x.split('=', 1)[1]) for x in a if x.startswith('--earn=') and x.split('=', 1)[1].isdigit()), 0)
        spawns = next((int(x.split('=', 1)[1]) for x in a if x.startswith('--spawns=') and x.split('=', 1)[1].isdigit()), 3)
        window = next((int(x.split('=', 1)[1]) for x in a if x.startswith('--spawn-window=') and x.split('=', 1)[1].isdigit()), 60)
        run('Alundra_Crowd_Control.py', a[1], '--no-buffed' not in a, '--free' in a, earn, spawns, '--spawn-all' in a, window, '--no-shrine' not in a, '--no-spawns' not in a)
    elif a[:1] == ['--points']: run('Points_Display.pyw')

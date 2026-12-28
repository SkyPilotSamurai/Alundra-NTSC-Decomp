"""Options > Add to Steam Library (user 2026-12-24): this game as a non-Steam game, with its pictures, the same way
Steam's own "Add a Non-Steam Game" keeps one.  Asks for the Steam folder (the one Windows knows, or the usual one, is
offered; else the player finds it).  Steam keeps every non-Steam game of an account in one file,
userdata/<account>/config/shortcuts.vdf, and writes it itself when it closes: so Steam must be closed first, the
other games' entries go back byte for byte, and the file before the change stays beside it (.alundra-backup).
Not under Wine / Proton (the real Steam folder is not in reach there)."""
import json, os, re, struct, sys, zlib
from pathlib import Path
from home import HOME

NAME = 'Alundra'
ART = {'p': 'cover', '': 'wide_cover', '_hero': 'background', '_logo': 'logo'}      # grid/<appid><key>.png: game/steam/<name>.png
PICS = Path(__file__).resolve().parent / 'steam'
CONFIG = HOME / 'steam.json'                      # {'steam': the folder used}
USUAL = Path('C:/Program Files (x86)/Steam')


def exe(): return Path(sys.executable).resolve() if getattr(sys, 'frozen', False) else HOME / 'Alundra PC.exe'


def under_wine():
    if any(k in os.environ for k in ('STEAM_COMPAT_DATA_PATH', 'WINEPREFIX', 'WINELOADER')): return True
    try:
        import ctypes
        return hasattr(ctypes.WinDLL('ntdll'), 'wine_get_version')
    except (OSError, AttributeError): return True


# ---- where Steam is
def is_steam(p): return (Path(p) / 'steam.exe').is_file()


def _reg(root, key, name):
    try:
        import winreg
        with winreg.OpenKey(getattr(winreg, root), key) as k: return winreg.QueryValueEx(k, name)[0]
    except (OSError, ImportError): return None


def find():
    """The Steam folder: the last one used, Windows' own record of it, the usual one (None: the player finds it)."""
    try: last = json.loads(CONFIG.read_text(encoding='utf-8')).get('steam')
    except (OSError, ValueError, AttributeError): last = None
    for p in (last, _reg('HKEY_CURRENT_USER', r'Software\Valve\Steam', 'SteamPath'),
              _reg('HKEY_LOCAL_MACHINE', r'SOFTWARE\WOW6432Node\Valve\Steam', 'InstallPath'), USUAL):
        if p and is_steam(p): return Path(p)
    return None


def running(steam):
    import tracker_link
    return tracker_link.running(Path(steam) / 'steam.exe')


def account(steam):
    """The folder of the account last signed in (None: nobody has signed in here)."""
    base = Path(steam) / 'userdata'
    try: users = {d.name: d for d in base.iterdir() if d.is_dir() and d.name.isdigit() and d.name != '0'}
    except OSError: return None
    try: text = (Path(steam) / 'config' / 'loginusers.vdf').read_text(encoding='utf-8', errors='replace')
    except OSError: text = ''
    seen = []
    for sid, body in re.findall(r'"(\d{17})"\s*\{([^}]*)\}', text):
        v = {k.lower(): x for k, x in re.findall(r'"(\w+)"\s+"([^"]*)"', body)}
        seen.append((v.get('mostrecent') == '1', int(v['timestamp']) if v.get('timestamp', '').isdigit() else 0, str(int(sid) - 76561197960265728)))
    for _, _, a in sorted(seen, reverse=True):
        if a in users: return users[a]
    return next(iter(users.values())) if len(users) == 1 else None


# ---- the file: Valve's binary KeyValues.  [type, key, value] in order; 0 a list of them, 1 text (bytes), 2 four bytes
SIZES = {2: 4, 3: 4, 4: 4, 6: 4, 7: 8, 10: 8}


def parse(b):
    at = 0
    def text():
        nonlocal at
        e = b.index(b'\0', at); s = b[at:e]; at = e + 1
        return s
    def items():
        nonlocal at
        out = []
        while True:
            t = b[at]; at += 1
            if t == 8: return out
            k = text()
            if t == 0: v = items()
            elif t == 1: v = text()
            else: v = b[at:at + SIZES[t]]; at += SIZES[t]
            out.append([t, k, v])
    r = items()
    if at != len(b): raise ValueError('more after the end')
    return r


def pack(items):
    return b''.join(bytes((t,)) + k + b'\0' + (pack(v) if t == 0 else v + b'\0' if t == 1 else v) for t, k, v in items) + b'\x08'


def read(user):
    """(the file's tree, its list of games); a file this does not read back the same is not touched (ValueError)."""
    try: b = (user / 'config' / 'shortcuts.vdf').read_bytes()
    except FileNotFoundError: b = b''
    if not b: tree = [[0, b'shortcuts', []]]; return tree, tree[0][2]
    tree = None
    for data in (b, b + b'\x08'):                  # (some lists lack the very last end mark; Steam reads them all the same)
        try: t = parse(data)
        except (IndexError, KeyError, ValueError): continue
        if pack(t) == data: tree = t; break
    if not tree or tree[0][0] != 0 or tree[0][1].lower() != b'shortcuts' or any(e[0] != 0 for e in tree[0][2]):
        raise ValueError("Steam's list could not be read.")
    return tree, tree[0][2]


def write(user, tree):
    f = user / 'config' / 'shortcuts.vdf'; f.parent.mkdir(parents=True, exist_ok=True)
    data = pack(tree)
    if pack(parse(data)) != data: raise ValueError("Steam's list could not be written.")
    if f.exists(): f.with_name('shortcuts.vdf.alundra-backup').write_bytes(f.read_bytes())
    t = f.with_name('shortcuts.vdf.alundra-new'); t.write_bytes(data); os.replace(t, f)


def get(e, key): return next((v for _, k, v in e[2] if k.lower() == key), b'')


def put(e, key, t, v):
    for x in e[2]:
        if x[1].lower() == key.lower(): x[0], x[2] = t, v; return
    e[2].append([t, key, v])


def target(e): return get(e, b'exe').decode('utf-8', 'replace').strip().strip('"')


def same(a, b): return os.path.normcase(os.path.normpath(a)) == os.path.normcase(os.path.normpath(str(b)))


def appid(e):
    v = get(e, b'appid')
    return struct.unpack('<I', v)[0] if len(v) == 4 else 0


def listed(steam=None):
    """Is this game in the library already?"""
    try:
        steam = steam or find(); user = steam and account(steam)
        return bool(user) and any(same(target(e), exe()) for e in read(user)[1])
    except (OSError, ValueError): return False


def _ready(steam):
    if not is_steam(steam): return None, 'No steam.exe in that folder.'
    if running(steam): return None, 'Close Steam first, then try again.'
    user = account(steam)
    return user, None if user else 'Sign in to Steam once first.'


def add(steam):
    """Adds the game (or puts right its entry).  Returns the line to show."""
    user, why = _ready(steam)
    if why: return why
    try:
        tree, games = read(user); me = exe()
        e = next((g for g in games if same(target(g), me)), None)
        if e is None:                              # (this game's folder was moved: its old entry, and its play time, stays)
            e = next((g for g in games if os.path.basename(target(g)).lower() == me.name.lower() and not os.path.exists(target(g))), None)
        if e is None:
            ids = {appid(g) for g in games}; n = zlib.crc32((f'"{me}"' + NAME).encode('utf-8')) | 0x80000000
            while n in ids: n = (n + 1) | 0x80000000
            blank = struct.pack('<I', 0); on = struct.pack('<I', 1); w = lambda s: str(s).encode('utf-8')
            e = [0, w(len(games)), [[2, b'appid', struct.pack('<I', n)], [1, b'AppName', w(NAME)], [1, b'Exe', b''], [1, b'StartDir', b''], [1, b'icon', b''],
                 [1, b'ShortcutPath', b''], [1, b'LaunchOptions', b''], [2, b'IsHidden', blank], [2, b'AllowDesktopConfig', on], [2, b'AllowOverlay', on],
                 [2, b'OpenVR', blank], [2, b'Devkit', blank], [1, b'DevkitGameID', b''], [2, b'DevkitOverrideAppID', blank], [2, b'LastPlayTime', blank],
                 [1, b'FlatpakAppID', b''], [1, b'sortas', b''], [0, b'tags', []]]]
            games.append(e)
        put(e, b'Exe', 1, f'"{me}"'.encode('utf-8')); put(e, b'StartDir', 1, f'{me.parent}{os.sep}'.encode('utf-8')); put(e, b'icon', 1, str(me).encode('utf-8'))
        write(user, tree)
        grid = user / 'config' / 'grid'; grid.mkdir(exist_ok=True)
        for k, name in ART.items():
            f = grid / f'{appid(e)}{k}.png'
            if not any(f.with_suffix(x).exists() for x in ('.png', '.jpg')): f.write_bytes((PICS / f'{name}.png').read_bytes())   # (the player's own picture stays)
        CONFIG.write_text(json.dumps({'steam': str(steam)}), encoding='utf-8')
        return 'Added. Start Steam to see it.'
    except ValueError as x: return str(x)
    except OSError: return "Steam's files could not be written."


def ask(tr=lambda s: s):
    """The Steam folder, asked for: the one found is offered, another can be picked (None: cancelled)."""
    import tkinter as tk
    from tkinter import filedialog, messagebox
    r = tk.Tk(); r.withdraw(); r.attributes('-topmost', True)
    title = tr('Add to Steam Library')
    try:
        p = find()
        if p is not None:
            a = messagebox.askyesnocancel(title, f"{tr('Is this your Steam folder?')}\n\n{os.path.normpath(p)}\n\n{tr('No: choose another folder.')}", parent=r)
            if a is None: return None
            if a: return p
        while True:
            q = filedialog.askdirectory(title=tr('Find your Steam folder (it has steam.exe in it)'), initialdir=str(p or USUAL.parent), mustexist=True, parent=r)
            if not q: return None
            if is_steam(q): return Path(q)
            messagebox.showwarning(title, tr('No steam.exe in that folder.'), parent=r)
    finally: r.destroy()

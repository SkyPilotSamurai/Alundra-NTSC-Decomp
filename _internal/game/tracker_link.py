"""The Alundra Rando Tracker's BizHawk script (Alundra_Rando_Tracker_Bizhawk.lua), run by the game itself: the same
reads every frame and the same files in the script's folder (log.txt, location.txt, tracker.txt), so the tracker app
works with this game as with BizHawk.  Randomizer > Seeds > Connect tracker picks the tracker (its exe or this script;
kept in tracker.json); the script's map names and item addresses are read from it.  Seeds > Tracker turns it on or
off; on, a seed that starts also starts the tracker with the seed's file loaded (its --json).  Item counts and the play check are the same RAM words; a boss's life is
its entity slot's (the script's slot +0x14)."""
import json, re, time
from pathlib import Path
from home import HOME, ASSETS

CONFIG = HOME / 'tracker.json'
BUILTIN = ASSETS / 'tracker'                     # the tracker that comes with the game (Seeds > Use built-in tracker)

LOCATIONS = {
    "Overworld (Indoors)": ["Watermill", "Left Cave", "Upper Mines", "D2 (Cavern)", "Olen's House", "Lutas's House", "Blue Chest",
                            "House Near Coal", "Cave Next To Underground", "Cave To Lake", "Cabin", "House Basement", "Mimics Cave",
                            "Circle Of Fishes", "Cave Before Fire", "Well"],
    "Overworld": ["A3", "A4", "B1", "B2", "B3", "B4", "C1", "C2", "C4", "D1", "D2", "D3", "D4"],
    "Tarn's Manor": "Tarn's Manor", "Coal Mine": "Coal Mine:", "Lars Crypt": "Lars Crypt", "Cliffs of Madness": "E4",
    "Desert": ["E3", "E2"], "Ancient Shrine": "Ancient Shrine", "Coastal Cave": "Coastal Cave", "Reptile Lair": "Reptile Lair",
    "Magyscar": "Magyscar", "Fire-Ice Manor": ["Fire Manor", "Ice Manor"], "Underground Waterway": "Underground Waterway",
    "Nirude's Lair-Site": ["Nirude's Lair", "E1"], "Murgg Woods": "A2", "Murgg Tree": "Great Tree", "Fairy Pond": "Fairy Pond",
    "Torla Mountain": "Torla Mountain", "Nava's Keep": "Nava's Keep", "Shops": ["Naomi's Shop", "Merrick's Shop", "Lurvy's Shop"],
    "Lake Shrine": "Lake Shrine", "Casino": "Casino",
    # (2026-11-11, user: an area combines all its maps, as Lars Crypt 1-5 are Lars Crypt - the nightmares too)
    "Wendell's Dream": "Wendell's Dream", "Bonaire's Dream": "Bonaire's Dream", "Giles' Dream": "Giles's Dream",
    "Kline's Dream": "Kline's Dream", "Twins' Dream": "Nestus's Dream", "Elene's Dream": "Elene's Dream",
    "Meia's Dream": "Meia's Dream", "Olen's Dream": "Olen's Dream"}
# an area's other words in the tracker's lines (a nightmare's checks are 'Dream <who> - map M chest K')
SUBS = {'overworld d2': ['d2 (cavern)'], "olen's house": ['house basement'], 'circle of fishes': ['cave before fire'],
        'burning pillars': ['(sluice key)'],
        "wendell's dream": ['dream wendell - '], "bonaire's dream": ['dream bonaire - '], "giles's dream": ['dream giles - '],
        "kline's dream": ['dream kline - '], "nestus's dream": ['dream twins - '], "elene's dream": ['dream elene - '],
        "meia's dream": ['dream meia - '], "olen's dream": ['dream olen - ']}
# the tracker's names for the nightmares
DREAM_NAMES = {"Wendell's Dream": "Wendell's Nightmare", "Bonaire's Dream": "Bonaire's Nightmare", "Giles's Dream": "Giles's Nightmare",
               "Kline's Dream": "Kline's Nightmare", "Nestus's Dream": "Twins' Nightmare", "Elene's Dream": "Elene's Nightmare",
               "Meia's Dream": "Meia's Dream", "Olen's Dream": "Olen's Nightmare"}
BOSS_SLOT, WATCHER_SLOT, WORM_SLOT = 1, 4, 2          # 0x1AC9A0, 0x1AD15C, 0x1ACC34: slot +0x14 of 0x1AC6F8 + slot * 0x294
HINTS = ('Ruby Hint', 'Sapphire Hint', 'Topaz Hint', 'Agate Hint', 'Garnet Hint', 'Emerald Hint', 'Diamond Hint', 'Fire Wand Hint')

link = None
MAP_NAMES, ADDRESSES, WORDS = [], {}, {}


SCRIPT, EXE = 'Alundra_Rando_Tracker_Bizhawk.lua', 'Alundra_Rando_Tracker.exe'
started = None                                    # the tracker this game started (Popen)
on, asked = True, 0


def config():
    try: return json.loads(CONFIG.read_text(encoding='utf-8'))
    except (OSError, ValueError): return {}


def builtin(o=None):
    import seedgen
    return (seedgen.load_options() if o is None else o).get('builtin-tracker', 1) == 0


def chosen(o=None):
    """The tracker script in use: the built-in one, or the linked one (None: none linked, or it is gone)."""
    p = BUILTIN / SCRIPT if builtin(o) else config().get('lua')
    return Path(p) if p and Path(p).is_file() else None


def choose(path):
    """The menu's pick (the tracker's exe or its script): checks the script has what the link reads, keeps both."""
    global link
    path = Path(path); folder = path.parent
    lua = path if path.suffix.lower() == '.lua' else folder / SCRIPT
    if not lua.is_file(): raise ValueError(f'No {SCRIPT} next to it.')
    read_script(lua)
    exe = path if path.suffix.lower() == '.exe' else folder / EXE
    CONFIG.write_text(json.dumps({'lua': str(lua), 'exe': str(exe) if exe.is_file() else None}), encoding='utf-8')
    link = None


def enabled():
    import seedgen
    return chosen() is not None and seedgen.load_options().get('tracker', 0) % 2 == 0


def exe_path(o=None):
    """The tracker's exe in use (None: none linked, or it is gone)."""
    p = BUILTIN / EXE if builtin(o) else config().get('exe')
    return Path(p) if p and Path(p).is_file() else None


def open_tracker(json_path=None):
    """Starts the linked tracker (with a seed's file: --json); one already open is left as it is.  True: started."""
    global started
    exe = exe_path()
    if exe is None or running(exe): return False
    for name in ('log.txt', 'tracker.txt', 'location.txt'):          # (the tracker reads them before it writes them)
        if not (exe.parent / name).exists(): (exe.parent / name).write_text('', encoding='utf-8')
    import subprocess
    started = subprocess.Popen([str(exe)] + (['--json', str(json_path)] if json_path else []), cwd=str(exe.parent))
    __import__('refocus').after(started)                            # (the game keeps the focus)
    return True


def start(root):
    """A seed starts (seedgen.activate): with the tracker linked and on, its file goes to the tracker - pc_seed.txt in
    the tracker's folder, which an open tracker loads (unless it has that file loaded); a closed one starts with it."""
    try:
        exe = exe_path()
        sp = Path(root) / 'spoiler.json'
        if exe is None or not enabled() or 'itemSources' not in json.loads(sp.read_text(encoding='utf-8')): return
        (exe.parent / 'pc_seed.txt').write_text(str(sp), encoding='utf-8')
        open_tracker(sp)
    except Exception:
        pass


def running(exe):
    """Is this exe running (by its path: a tracker of the same name in another folder is not this one)?"""
    import ctypes, os
    from ctypes import wintypes
    k = ctypes.windll.kernel32; want = os.path.normcase(os.path.abspath(exe))
    ids = (wintypes.DWORD * 8192)(); got = wintypes.DWORD()
    if not k.K32EnumProcesses(ids, ctypes.sizeof(ids), ctypes.byref(got)): return False
    buf = ctypes.create_unicode_buffer(32768)
    for pid in ids[:got.value // 4]:
        h = k.OpenProcess(0x1000, False, pid)                   # (PROCESS_QUERY_LIMITED_INFORMATION)
        if not h: continue
        try:
            n = wintypes.DWORD(32768)
            if k.QueryFullProcessImageNameW(h, 0, buf, ctypes.byref(n)) and os.path.normcase(buf.value) == want: return True
        finally: k.CloseHandle(h)
    return False


def read_script(path):
    """map_IDs (map n is entry n, as Lua's 1-based array) and memory_addresses (a repeated name: the last address)."""
    global MAP_NAMES, ADDRESSES
    s = path.read_text(encoding='utf-8', errors='replace')
    m = re.search(r'map_IDs\s*=\s*\{(.*?)\}\s*\n', s, re.S); a = re.search(r'memory_addresses\s*=\s*\{(.*?)\n\}', s, re.S)
    if not m or not a: raise ValueError('That is not the tracker script (no map_IDs / memory_addresses).')
    MAP_NAMES = re.findall(r'"([^"]*)"', m.group(1))
    ADDRESSES = {}
    for k, v in re.findall(r'(\w+)\s*=\s*(0x[0-9A-Fa-f]+)', a.group(1)): ADDRESSES[k] = int(v, 16)
    WORDS.clear()                                 # address -> its names, the item's first (not an _upgrade / _magic one)
    for k, v in ADDRESSES.items(): WORDS.setdefault(v, []).append(k)
    for names in WORDS.values(): names.sort(key=lambda k: bool(re.search(r'_(upgrade|magic)(_\d)?$', k)))


def tick(g):
    """Once a frame (Game.update): the script's loop body.  Never stops the game: a failure turns the link off."""
    global link, on, asked
    import seedgen
    if seedgen.active is not None and seedgen.active.get('archipelago'): link = None; return   # (Archipelago: visual_tracker.py's window instead)
    asked = (asked + 1) % 120
    if asked == 1:
        now = chosen()                               # (linked: the script's files are written; Auto boot only starts it)
        if now != on: on = now; link = None
    if link is False or not on: return
    try:
        if link is None:
            lua = chosen()
            if lua is None: link = False; return
            read_script(lua); link = Link(lua.parent)
        link.frame(g)
    except Exception:
        link = False


begun = None                                      # 'new' / 'continue': a game started, the tracker's files not made right yet


def begin(kind):
    """A new game or a continue (Game.begin_new_game / begin_continue): the counts are read afresh - the last game's are
    not this one's - and the seed's lists are put as this game has them (Link.sync).  (user 2026-12-24: a seed loaded
    again wrote the difference to the lists)"""
    global begun
    begun = kind
    if link: link.prev = None; link.sync_until = 0


def format_item(name):
    name = re.sub(r'_\d', '', name).replace('_', ' ')
    name = re.sub(r'([a-z])([A-Z])', r'\1 \2', name)
    return name[:1].upper() + name[1:]


def camel(s):
    return re.sub(r"([A-Za-z])([A-Za-z0-9']*)", lambda m: m.group(1).upper() + m.group(2).lower(), s)


def check_location(loc):
    if not loc: return 'Unknown Location'
    loc = loc.replace(':', '').lower()
    for value in LOCATIONS.values():
        for sub in (value if isinstance(value, list) else [value]):
            if sub.replace(':', '').lower() in loc: return sub
    return loc


class Link:
    def __init__(self, folder):
        self.dir = folder; self.prev = None; self.frames = 0; self.counter = 0; self.saved = 0; self.shown = None
        self.formatted = ''; self.loc = 'location'; self.sync_until = 0; self.gone = set()
        self.flags = dict.fromkeys(('LarsGolem', 'Watcher', 'Worm', 'Maximus', 'Nirude', 'Zazan', 'Wilda', 'Zorgia'), False)
        self.hints = dict.fromkeys(HINTS, False)

    def path(self, name): return self.dir / name

    def read(self, name):
        try: return self.path(name).read_text(encoding='utf-8').splitlines()
        except OSError: return None

    def write(self, name, text, mode='w'):
        with open(self.path(name), mode, encoding='utf-8') as f: f.write(text)

    # -- the RAM reads ------------------------------------------------------------
    def byte(self, g, a): return g.mem.u8(0x80000000 | a)

    def playing(self, g): return g.mem.u16(0x801DD810) == 0x1EE

    def boss(self, g, slot):
        e = g.ent[slot] if slot < len(g.ent) else None
        return max(0, getattr(e, 'hp', 0) or 0) & 0xFF if e is not None else 0

    # -- the script's functions ---------------------------------------------------
    def log(self, text):
        loc = 'Bean Cave' if self.formatted == 'Bean Cave & Magyscar Alter' else self.formatted
        self.write('log.txt', f"{time.strftime('[%Y-%m-%d %H:%M:%S]')} [Location: {loc}] Obtained: {text}\n", 'a')

    def unlog(self, item):
        lines = self.read('log.txt')
        if lines is None: return
        low = format_item(item).lower(); found = False; out = []
        protected = any(k in low for k in ('crest', 'gem', 'bouquet', 'small key', 'broken armor'))
        for line in lines:
            if not found and low in line.lower() and not protected: found = True; continue
            out.append(line)
        self.write('log.txt', ''.join(l + '\n' for l in out))

    def remove_obtained(self, item):
        """Crosses off the current area's first check of this item.  True: one was there."""
        lines = self.read('tracker.txt')
        self.loc = check_location(self.loc)
        if lines is None: return False
        name = format_item(item).lower() + ' '
        if re.match(r'^charm\s*$', name): name = "nava's charm "
        if name == 'olgas ring ': name = "olga's ring "
        if self.loc == 'Top-Left Cave': self.loc = 'Left Cave'
        cur = self.loc.lower(); keep = []; hit = None
        for line in lines:
            low = line.lower()
            if hit is None and name in low and any(k in low for k in [cur] + SUBS.get(cur, [])):
                hit = line
            elif line != hit: keep.append(line)
        if hit is not None: self.write('tracker.txt', '\n'.join(keep) + '\n')
        return hit is not None

    def check_items(self, g):
        """Each RAM word once: an upgrade's word has the item's name and the upgrade's (iron_flail, flail_upgrade): one
        line in the log (the item's) for one item, its check crossed off under either name."""
        if not self.playing(g): return
        for a, names in WORDS.items():
            v = self.byte(g, a); item = names[0]
            if v > self.prev[a]:
                any(self.remove_obtained(n) for n in names); self.log(format_item(item))
            if v < self.prev[a] and item != 'gilded_falcon': self.unlog(item)          # (falcons: Merrick zeroes the carried count)
            self.prev[a] = v

    KEEP = ('crest', 'gem', 'bouquet', 'small key', 'broken armor')          # (used up in the game, still obtained)
    KINDS = {'magic': ('Earth', 'Water', 'Fire Magic', 'Wind'), 'misc': ('Ring', 'Armlet', 'Charm'), 'sword': ('Sword',),
             'armor': ('Armor upgrade',), 'seeds': ('Magic Seed',)}          # the tracker's own options (its settings.json)

    def sync(self, g, kind):
        """The tracker's lists for the game just started.  tracker.txt: every check of the seed still open; log.txt: a new
        game's is empty, a continued one's has what Alundra holds (the lines already there stay, with their places)."""
        import seedgen, area_checks as A
        if seedgen.active is None or not enabled(): return
        sp = seedgen.root / 'spoiler.json'
        try: same = Path((self.path('pc_seed.txt')).read_text(encoding='utf-8').strip()) == sp
        except OSError: same = False
        if not same: return                                    # (another seed's file in the tracker)
        if kind == 'new':
            try: (seedgen.root / 'area_checks.json').unlink()  # (Show area checks' shop checks: the last game's)
            except OSError: pass
            A.state = None
        checks = A.Checks(seedgen.root, seedgen.root / 'assets')
        try: opt = json.loads(self.path('settings.json').read_text(encoding='utf-8'))
        except (OSError, ValueError): opt = {}
        off = {w for k, ws in self.KINDS.items() if not opt.get(k, True) for w in ws}
        words = [w for w in A.KEYWORDS if w not in off]
        had = self.read('tracker.txt') or []; ours = {c[0].replace("Nirude's Lair: Boss reward", 'Overworld E1: Nirude Boss reward') for c in checks.checks}
        known = bool(ours & set(had)) and kind != 'new'
        left = set(); done = []; self.gone = set()
        for line, bit, addrs in checks.checks:
            shown = line.replace("Nirude's Lair: Boss reward", 'Overworld E1: Nirude Boss reward')
            if not any(w in line.split(" found in '")[0] for w in words): continue
            if kind == 'new': got = False
            elif bit is not None: got = bool(g.mem.u8(0x80000000 | bit[0]) & bit[1])
            else: got = (line in checks.taken or (known and shown not in had)) and any(self.byte(g, a) for a in addrs)   # (no flag of its own)
            if got: done.append((line, addrs)); self.gone.add(shown)
            else: left.add(shown)
        self.write('tracker.txt', ''.join(l + '\n' for l in sorted(left)))
        if kind == 'new': self.write('log.txt', ''); return
        start = [str(i).lower() for i in (json.loads(sp.read_text(encoding='utf-8')).get('randomizerSettings') or {}).get('startingInventory') or []]
        old = self.read('log.txt') or []; out = []; want = {}; where = {}
        for a, names in WORDS.items():
            name = format_item(names[0]); n = self.byte(g, a) - start.count(name.lower())
            mine = [line for line, addrs in done if a in addrs]
            if any(k in name.lower() for k in self.KEEP): n = max(n, len(mine))
            want[name] = max(0, min(n, 99)); where[name] = [l.split(" found in '", 1)[1].split(':')[0].rstrip("'") for l in mine]
        for line in old:
            name = line.split('Obtained:', 1)[-1].strip()
            if name not in want: out.append(line)              # (a boss's hint)
            elif want[name] > 0: want[name] -= 1; out.append(line); where[name] = where[name][1:]
        stamp = time.strftime('[%Y-%m-%d %H:%M:%S]')
        for name, n in want.items():
            for i in range(n): out.append(f"{stamp} [Location: {where[name][i] if i < len(where[name]) else 'Save'}] Obtained: {name}")
        self.write('log.txt', ''.join(l + '\n' for l in out))

    def count_lines(self, loc):
        lines = self.read('tracker.txt')
        if lines is None: return 0
        main = loc.lower(); keys = [main] + SUBS.get(main, [])
        seen = set(); n = 0
        for line in lines:
            low = line.lower()
            if line not in seen and any(k in low for k in keys): seen.add(line); n += 1
        return n

    def display_location(self):
        loc = self.loc
        loc = {'Inoa Village': 'Inoa', 'Top-Left Cave': 'Left Cave', 'Burning Pillars': '(Sluice Key)'}.get(loc, loc)
        loc = check_location(loc)
        if loc.lower().startswith('inoa village'): loc = 'Inoa'      # (Inoa's numbered rooms: the village, as its outside is)
        count = self.count_lines(loc)
        loc = camel(DREAM_NAMES.get(loc, loc))
        loc = {'Inoa': 'Inoa Village', 'Blue Chest': "Jess's House", "Olen's House": "Olen's House - Cephas's Basement",
               'Cabin': "Nava's Cabin", 'Left Cave': 'Bean Cave & Magyscar Alter', 'House Near Coal': 'House Near Coal Mine',
               'Well': "Lurvy's Well", 'Cave (Sand Cape)': 'Sand Cape Cave', 'Great Tree': 'Murgg Tree', 'A2': 'Murgg Woods',
               'E1': 'Nirude Site', 'E2': 'Desert (Upper)', 'E3': 'Desert (Lower)', 'E4': 'Cliffs of Madness',
               'Circle Of Fishes': 'Beach Caves', '(Sluice Key)': 'Burning Pillar Cave'}.get(loc, loc)
        if len(loc) == 2: loc = 'Overworld ' + loc
        self.loc = loc; self.formatted = loc
        text = f'{loc} ({count})\n'
        if text != self.shown or self.frames - self.saved >= 30:      # (a change at once, as the Lua's every frame)
            self.write('location.txt', text); self.saved = self.frames; self.shown = text

    def frame(self, g):
        global begun
        self.frames += 1
        if begun and self.playing(g):
            kind = begun; begun = None; self.prev = None; self.sync(g, kind)
            self.sync_until = self.frames + 3600 if kind == 'continue' and self.gone else 0
        elif self.frames < self.sync_until and self.frames % 20 == 0 and self.gone & set(self.read('tracker.txt') or ()):
            self.sync(g, 'continue')                             # (the tracker, still opening, put its whole list there after)
        if self.prev is None: self.prev = {a: self.byte(g, a) for a in WORDS}
        m = g.cur_map
        self.loc = MAP_NAMES[m - 1] if 1 <= m <= len(MAP_NAMES) else None
        loc = self.loc; f = self.flags; h = self.hints
        boss = self.boss(g, BOSS_SLOT)
        if self.counter == 20: self.check_items(g); self.counter = 0
        def log_has_entries(): return bool(self.read('log.txt'))
        if loc == 'Lars Crypt 5':
            if boss > 0: f['LarsGolem'] = True
            if f['LarsGolem'] and boss == 0: h['Ruby Hint'] = True
        if loc == 'Ancient Shrine 5': h['Fire Wand Hint'] = h['Topaz Hint'] = True
        if loc == 'Coastal Cave 8':
            boss = self.boss(g, WATCHER_SLOT)
            if boss > 0: f['Watcher'] = True
            if f['Watcher'] and boss == 0:
                if not log_has_entries(): h['Fire Wand Hint'] = True
                if log_has_entries(): h['Agate Hint'] = True
        if loc == 'Reptile Lair 6':
            if boss > 0: f['Maximus'] = True
            if f['Maximus'] and boss == 0: h['Sapphire Hint'] = True
        if loc in ('Corpse Worm Boss Room', 'Magyscar 10'):
            boss = self.boss(g, WORM_SLOT)
            if boss > 0: f['Worm'] = True
            if f['Worm'] and boss == 0:
                if not log_has_entries(): h['Fire Wand Hint'] = True
                if log_has_entries(): h['Garnet Hint'] = True
        if loc == 'Nirude Boss Room': f['Nirude'] = True
        if f['Nirude'] and loc == 'Overworld E1 (Nirude sector)': h['Topaz Hint'] = True
        if loc == 'Great Tree 6':
            if boss > 0: f['Zazan'] = True
            if f['Zazan'] and boss == 0: h['Agate Hint'] = h['Garnet Hint'] = True
        if loc == 'Wilda Boss Room':
            if boss > 0: f['Wilda'] = True
            if f['Wilda'] and boss == 0: h['Emerald Hint'] = True
        if loc == 'Zorgia Boss Room':
            if boss > 0: f['Zorgia'] = True
            if f['Zazan'] and boss == 0: h['Diamond Hint'] = True
        if any(h.values()):
            for k in HINTS:
                if h[k]: self.log(k)
            for k in f: f[k] = False
            for k in h: h[k] = False
        self.display_location()
        self.counter += 1



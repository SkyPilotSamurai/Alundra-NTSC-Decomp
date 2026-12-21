"""The RANDOMIZER page: a seed made from the exported game by _internal/randomizer (build_seed.py) into
seeds/<hash sentence>/assets (the changed files; everything else is a junction or link to assets/), and
what the randomizer's injected code does, as hooks for the engine.  Nothing here runs unless a seed is active.
Worker:  seedgen.py --worker <options.json>"""
import json, os, shutil, struct, subprocess, sys, threading, time, traceback
from pathlib import Path
from home import HOME, CODE

SEEDS = HOME / 'seeds'
TOOL = CODE.parent / 'randomizer' if (CODE.parent / 'randomizer').is_dir() else HOME / '_internal' / 'randomizer'
OPTIONS = SEEDS / 'options.json'
CURRENT = SEEDS / 'current.txt'
PROGRESS = SEEDS / 'progress.txt'
STOCK = HOME / 'assets'
NO_WINDOW = 0x08000000

active = None                                   # the running seed's seed.json, or None
root = None                                     # its folder
bridge = None                                   # ARCHIPELAGO: the running connector (apbridge.py)


# tab, label, flag, values shown, values passed (None: the shown ones in lower case)
TABS = (
    ('Preset', (
        ('Early Lake Shrine', 'lake-shrine', ('No', 'Yes'), ('N', 'Y')),
        ('Mode', 'mode', ('Classic (Dreams Off)', 'Nightmare (Dreams On)'), ('classic', 'nightmare')),
        ('Dream priority', 'dream-priority', ('Low', 'Default', 'High'), None),
        ('Remove cutscenes', 'dream-cutscenes', ('No', 'Yes'), ('N', 'Y')),
        ("Olen's dream", 'olen-dream', ('Yes', 'No'), ('Y', 'N')),
        ('Preset', 'preset', ('Default',), None),
        ('Armor in item pool', 'remove-armor', ('Yes', 'No'), ('N', 'Y')),
        ('Armor strength', 'armor-strength', ('Full', 'Half', 'Quarter'), None),
    )),
    ('Enemies', (
        ('Random Enemies', 'enemies', ('Off', 'Shuffle', 'Switch'), None),
        ('Random stats', 'random-stats', ('Enemies', 'Enemies & Bosses', 'Off'), ('enemies', 'both', 'off')),
        ('Stat changes', 'stat-changes', ('Mixed', 'Buffs'), None),
        ('Stat types', 'stat-types', ('HP, ATK, SPD', 'HP, ATK', 'HP', 'ATK', 'SPD', 'None'), ('hp,atk,spd', 'hp,atk', 'hp', 'atk', 'spd', 'none')),
        ('Stat colours', 'stat-colors', ('No Change', 'Changed', 'Random'), ('no-change', 'changed', 'random')),
    )),
)
DEFAULTS = {'remove-armor': 0, 'armor-strength': 0, 'enemies': 2, 'random-stats': 0, 'stat-changes': 1, 'stat-types': 0,
            'stat-colors': 0, 'mode': 0, 'dream-priority': 1, 'dream-cutscenes': 1, 'olen-dream': 1, 'preset': 0}   # (Randomizer/randomizer_ui.ini)


ABOUT = {'lake-shrine': 'Bridge up, in logic with its gear.', 'mode': 'Whether nightmares hold shuffled items.', 'dream-priority': 'Share of key items in dream chests.',
         'dream-cutscenes': 'Removes the scenes inside nightmares.', 'olen-dream': "Includes Olen's nightmare in the seed.",
         'preset': 'The base settings for the seed.', 'remove-armor': 'Armor can be found, or Herbs instead.',
         'armor-strength': 'How much armor reduces damage.', 'enemies': 'How enemies are randomized.',
         'random-stats': 'Who gets changed stats.', 'stat-changes': 'Mixed can weaken; Buffs only boost.',
         'stat-types': 'Which stats can change.', 'stat-colors': 'The tint of buffed enemies.'}
GENERATE_ABOUT = 'Makes the seed and starts a new game.'


def load_options():
    o = dict(DEFAULTS)
    try: o.update(json.loads(OPTIONS.read_text()))
    except (OSError, ValueError): pass
    o.pop('appatch', None)
    return o


def save_options(o):
    SEEDS.mkdir(exist_ok=True); OPTIONS.write_text(json.dumps(o))


def shown(flag, o):
    """A row that needs another row's choice is there only with that choice (as Options' Load Delay)."""
    if flag in ('stat-changes', 'stat-types'): return o.get('random-stats', 0) != 2
    if flag == 'armor-strength': return o.get('remove-armor', 0) == 0
    if flag == 'olen-dream': return o.get('mode', 0) == 1
    return True


def flags(o):
    out = []
    for _, rows in TABS:
        for _, flag, shown, passed in rows:
            i = o.get(flag, 0) % len(shown) if flag != 'armor-strength' or o.get('remove-armor', 0) == 0 else 0
            out.append(f'--{flag}={(passed or [s.lower() for s in shown])[i]}')
    return out + ['--instant-text=N', '--fast-loads=N']


# ------------------------------------------------------------------- the game side --
def latest():
    try:
        d = SEEDS / CURRENT.read_text(encoding='utf-8').strip()
        return d if (d / 'seed.json').exists() else None
    except OSError:
        return None


def _modules():
    return [m for n, m in list(sys.modules.items()) if m is not None and (n in ('__main__', 'alundra_remake', 'frontend', 'history_book', 'speedrun', 'combat', 'inventory_ui', 'jp_text', 'bizhawk_state', 'home') or n.startswith('engine.'))]


def _point_at(base, saves):
    from engine import rodata
    rodata._IMG = None
    for m in _modules():
        if hasattr(m, 'ASSETS'): m.ASSETS = base
        if hasattr(m, 'SAVES'): m.SAVES = saves
        sp = getattr(m, 'Sprite', None)
        if sp is not None and hasattr(sp, 'cache'): sp.cache.clear()
        if hasattr(m, 'GLOBAL_HEADERS'):
            m.GLOBAL_HEADERS = json.loads((base / 'sprites' / 'global_headers.json').read_text()).get('sprite_headers', {})
        if hasattr(m, 'MAP_SIZES'):
            m.MAP_SIZES = {int(k): v for k, v in json.loads((base / 'maps' / 'map_sizes.json').read_text()).items()}
        if isinstance(getattr(m, 'ITEMS', None), dict) and (base / 'text' / 'etc_usa.json').exists():
            m.ITEMS = json.loads((base / 'text' / 'etc_usa.json').read_text(encoding='utf-8')).get('items', {})
        game = getattr(m, 'Game', None)
        if game is not None and hasattr(game, '_EU'): game._EU = {}


def activate(folder):
    global active, root
    root = Path(folder); active = json.loads((root / 'seed.json').read_text(encoding='utf-8'))
    (root / 'saves').mkdir(exist_ok=True)
    _point_at(root / 'assets', root / 'saves')
    global bridge
    if bridge is not None: bridge.stop(); bridge = None
    if active.get('archipelago'):
        import apbridge
        bridge = apbridge.Bridge(root)


def deactivate():
    global active, root
    global bridge
    if bridge is not None: bridge.stop(); bridge = None
    if active is None: return
    active = root = None
    _point_at(STOCK, HOME / 'saves')


def exe_data():
    return (root / 'assets' if active else STOCK) / 'exe_data.bin'


def new_game_start():
    TW, TH = 24, 16
    return active['map'], (active['x'] * TW + TW // 2, active['y'] * TH + TH // 2, 0)


def after_flags_reset(g):
    """The injected init (PatchNewGame): the starting flags, the map variants, the item objects' physics."""
    if active is None: return
    m = g.mem
    for a, v in active['writes']: m.w16(a, v)
    for a in range(0x800CC004, 0x800CC168, 4):
        p = m.u32(a)
        if p != 0xFFFFFFFF and 0x80000000 <= p < 0x801FFFF8:
            m.w32(p, 0x800FEFB4); m.w32(p + 4, 0x800FEFFC)


def new_game(g, calls, x, y, z):
    """A new game's map, respawn point and starting stats (the patched immediates)."""
    if active is None: return x, y, z
    m = g.mem; c = active
    m.w32(0x801DD324, c['map']); m.w32(0x801DD328, c['x']); m.w32(0x801DD32C, c['y']); m.w32(0x801DD330, 0)
    calls.call(g, 0x8004F2DC, c['hp']); calls.call(g, 0x8004F3A8, c['hp'])
    calls.call(g, 0x8004F474, c['mp']); calls.call(g, 0x8004F540, c['mp']); calls.call(g, 0x8004F60C, c['gold'])
    return c['x'], c['y'], 0


def progressive(g, n):
    """PatchProgressiveItems' injected function: an upgrade gives the next tier of its slot."""
    if active is None or not active.get('progressive'): return n
    if active.get('split_boots'):
        if n > 0x18 or 0x19 <= n <= 0x1C: return n
    elif n > 0x1D: return n
    from engine import rodata as R, menu
    REC = 0x800BBE50
    slot = g.mem.s16(REC + 10 * n)
    best = menu.best_of_group(g, slot)
    tier = 0 if best < 0 else g.mem.s16(REC + 10 * best + 4) + 1
    for k in range(61):
        if g.mem.s16(REC + 10 * k) == slot and g.mem.s16(REC + 10 * k + 4) == tier: return k
    return n


DREAM_ROOMS = {r: i for i, rooms in enumerate(((44, 45, 46), (41, 42, 43, 47), (100, 101, 102, 103, 104, 105, 106, 107, 108, 449),
               (123, 124, 125, 126, 127, 128), (109, 110, 111, 112, 113, 114), (48, 49, 50, 51, 52, 53, 54, 435, 436, 437, 438, 469),
               (308, 309, 310, 440, 441, 442, 468), (362, 363))) for r in rooms}
DREAM_TARGETS = {179: 0, 196: 1, 240: 2, 229: 3, 147: 4, 270: 5, 393: 6, 366: 7}
DREAM_DOORS = ((5, 33), (15, 52), (12, 33), (46, 52), (5, 33), (47, 35), (26, 54), (20, 18))


def dream_warp(g):
    """PatchDreamDungeon's wrapper of op 53: a nightmare's completion warp lands outside its door in
    Inoa (map 241) with movement unlocked."""
    if active is None or not active.get('dreams'): return
    i = DREAM_ROOMS.get(g.cur_map)
    if i is None or DREAM_TARGETS.get(g.warp_map) != i: return
    x, y = DREAM_DOORS[i]
    g.warp_map = 241; g.warp_x = (x * 24 + 12) << 16; g.warp_y = ((y + 1) * 16 + 8) << 16; g.warp_z = 0
    g.mem.w32(0x801F0060, g.mem.u32(0x801F0060) & 0xFFFFFFFB)


def install_ops(handlers):
    """The injected event instructions: C5 (5 bytes) and C6 (3 bytes) do nothing."""
    stock5, stock6 = handlers.get(0xC5), handlers.get(0xC6)
    def c5(vm, lg, ow, v, st, row): return 5 if active is not None else stock5(vm, lg, ow, v, st, row)
    def c6(vm, lg, ow, v, st, row): return 3 if active is not None else stock6(vm, lg, ow, v, st, row)
    def c7(vm, lg, ow, v, st, row):                     # (a seed's door to Melzas: has all of these items)
        from engine import menu
        st.result = int(all(menu.has_item(vm.g, i) > 0 for i in v[1:10] if i))
        return 10
    handlers[0xC5] = c5; handlers[0xC6] = c6; handlers[0xC7] = c7


class Generator:
    """The worker process, seen from the menu."""
    def __init__(self, options):
        SEEDS.mkdir(exist_ok=True)
        OPTIONS.write_text(json.dumps(options)); PROGRESS.write_text('Starting')
        cmd = [sys.executable, '--run-script'] if getattr(sys, 'frozen', False) else [sys.executable, '-u']
        self.p = subprocess.Popen([*cmd, str(Path(__file__).resolve()), '--worker'], cwd=str(SEEDS), creationflags=NO_WINDOW,
                                  stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    def status(self):
        try: return PROGRESS.read_text(encoding='utf-8')
        except OSError: return ''

    def finished(self): return self.p.poll() is not None


def find_patch():
    import tkinter as tk
    from tkinter import filedialog
    r = tk.Tk(); r.withdraw()
    p = filedialog.askopenfilename(title='Your Archipelago patch', filetypes=[('Alundra patch', '*.apalundra')])
    r.destroy()
    return Path(p) if p else None


# --------------------------------------------------------------------- the worker --
def say(t):
    PROGRESS.write_text(t, encoding='utf-8')


def merge(stock, over):
    """Whatever the seed did not keep comes from assets/: junctions for folders it lacks, hard links for
    files, at every depth (a folder's frames are read from its pack when it has one: game/packs.py)."""
    import _winapi
    packed = (stock / '_pack.bin').exists()
    for e in stock.iterdir():
        if packed and e.suffix == '.png' and e.name[0].isdigit(): continue
        t = over / e.name
        if e.is_dir():
            if not t.exists(): _winapi.CreateJunction(str(e), str(t))
            elif not os.stat(t, follow_symlinks=False).st_reparse_tag: merge(e, t)
        elif not t.exists():
            try: os.link(e, t)
            except OSError: shutil.copyfile(e, t)


def worker():
    sys.path.insert(0, str(TOOL))
    import build_seed
    patch = json.loads(OPTIONS.read_text()).get('appatch')
    work = SEEDS / 'work'; shutil.rmtree(work, ignore_errors=True); (work / 'out').mkdir(parents=True)
    names = {}
    if patch:
        placements, names, settings = read_patch(patch)
        (work / 'placements.json').write_text(json.dumps(placements))
        args = [*patch_flags(settings), f"--placements={work / 'placements.json'}"]
    else:
        args = flags(load_options())
    try:
        spoiler, seed = build_seed.build(args, STOCK, work / 'out', say)
        name = spoiler['hashSentence']
        if patch:
            seed['foreign'] = build_seed.chest_names(STOCK, names); seed['archipelago'] = True; name = seed['name'] = 'AP ' + Path(patch).stem
            spoiler = {'archipelago': str(patch), 'gameSettings': spoiler['gameSettings']}
        say('Finishing')
        folder = SEEDS / name; shutil.rmtree(folder, ignore_errors=True); folder.mkdir()
        shutil.move(str(work / 'out'), str(folder / 'assets'))
        merge(STOCK, folder / 'assets')
        import packs                                     # the maps the seed changed: their own map packs
        for d in (folder / 'assets' / 'maps').glob('[0-9][0-9][0-9]'):
            if d.is_dir() and not os.stat(d, follow_symlinks=False).st_reparse_tag: packs.make_map(d)
        (folder / 'spoiler.json').write_text(json.dumps(spoiler, indent=1), encoding='utf-8')
        (folder / 'seed.json').write_text(json.dumps(seed), encoding='utf-8')
        CURRENT.write_text(name, encoding='utf-8')
    finally:
        shutil.rmtree(work, ignore_errors=True)
    say('Done')


AP_NAMES = {'Mining Bomb': 'Bomb', 'Magic Elixir': 'Magic Elixyr', 'Strength Elixir': 'Strength Elixyr', 'Earth Magic': 'Earth Magic upgrade', 'Water Magic': 'Water Magic upgrade',
            'Fire Magic': 'Fire Magic upgrade', 'Wind Magic': 'Wind Magic upgrade', 'Sword Upgrade': 'Sword upgrade', 'Flail Upgrade': 'Flail upgrade', 'Bow Upgrade': 'Bow upgrade', 'Armor Upgrade': 'Armor upgrade'}


def read_patch(patch):
    """The .apalundra's placements (in the randomizer's item names), other players' names and options."""
    import zipfile
    with zipfile.ZipFile(patch) as z:
        get = lambda n: json.loads(z.read(n)) if n in z.namelist() else {}
        placements = get('placements.json')['placements']
        return {k: AP_NAMES.get(v, v) for k, v in placements.items()}, get('foreign.json'), get('settings.json')


def patch_flags(settings):
    """The yaml's port options as the randomizer's arguments."""
    types = {'hp_atk_spd': 'hp,atk,spd', 'hp_atk': 'hp,atk'}
    g = settings.get
    return ['--preset=default', '--mode=classic', '--instant-text=N', '--remove-armor=N', '--fast-loads=N', f"--armor-strength={g('armor_strength', 'full')}",
            f"--enemies={g('random_enemies', 'off')}", f"--random-stats={g('random_stats', 'off')}", f"--stat-changes={g('stat_changes', 'buffs')}",
            f"--stat-types={types.get(g('stat_types'), g('stat_types', 'hp,atk,spd'))}", f"--stat-colors={g('stat_colors', 'no_change').replace('_', '-')}"]


def foreign_text(g, msg, flag):
    """ARCHIPELAGO: the chest's Sluice Key text names what the other player gets."""
    t = active.get('foreign', {}).get(str(flag & 0xFFFF)) if active is not None else None
    if not t: return
    from engine import message
    old = message._cstr(g, msg)
    key = message._cstr(g, g.mem.u32(0x800C7DE4 + 8 * 73))        # (item 73 in the language being played)
    if key not in old: return
    t = t.encode('ascii', 'replace')[:44]
    if len(t) > 22 and b"'s " in t: t = t.replace(b"'s ", b"'s\\N", 1)     # (two lines, as the game's own long names)
    message._write_str(g, msg, old.replace(key, t))


if __name__ == '__main__':
    if '--worker' in sys.argv:
        try:
            worker()
        except BaseException:
            SEEDS.mkdir(exist_ok=True)
            (SEEDS / 'error.log').write_text(traceback.format_exc(), encoding='utf-8')
            say('Failed: see seeds/error.log')
            sys.exit(1)

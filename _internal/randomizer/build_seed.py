"""Makes a seed from the exported game alone: alundra-randomizer.exe chooses the placements (it reads no game
file), and everything else is edits to copies of the files in assets/.  tables/ holds the edits and the numbers
the randomizer's patches need.  A seed folder keeps the files it changed; merge() links the rest."""
import gzip, json, re, shutil, struct, subprocess, tempfile
from collections import Counter
from pathlib import Path

HERE = Path(__file__).resolve().parent
NO_WINDOW = 0x08000000


def tables():
    return json.loads(gzip.decompress((HERE / 'tables' / 'tables.json.gz').read_bytes()))


def edits():
    return json.loads(gzip.decompress((HERE / 'tables' / 'edits.json.gz').read_bytes()))


def seed_preset(base, edit, args, all_doors):
    """The preset a seed is made with: the menu's preset rows (edit) on the base preset, and the port's own changes.  (One
    place: seedgen's short seed codes rebuild it from the menu choices on the other player's game.)"""
    p = edit_preset(base, edit)
    dist = p.setdefault('randomizerSettings', {}).setdefault('itemsDistribution', {})   # (Naomi's armor slot, the 292nd item source:
    dist['Herbs'] = dist.get('Herbs', 0) + 1                                         #  one more item, user 2026-12-20)
    rs = p.setdefault('randomizerSettings', {})              # (Merrick's 30 to 50 Falcon trades: never progression,
    rs['itemSourcesWithoutProgression'] = sorted(set(rs.get('itemSourcesWithoutProgression', [])) | set(LATE_MERRICK))   #  user 2026-12-20)
    if '--remove-armor=Y' in args:                     # (No armor: 1 Gilder for each armor, not the randomizer's Herbs -
        dist = p['randomizerSettings']['itemsDistribution']   #  user 2026-12-20; it adds a Herbs per armor, taken back here)
        n = sum(dist.get(a, 0) for a in ('Leather Armor', 'Ancient Armor', 'Silver Armor', 'Armor upgrade'))
        take = min(n, dist.get('Herbs', 0)); dist['Herbs'] = dist.get('Herbs', 0) - take; dist['1 Gilder'] = dist.get('1 Gilder', 0) + take
    if '--lake-shrine=Y' in args and '--outer-shrine=Y' not in args:   # (Outer Lake Shrine off: its 6 chests hold nothing needed,
        rs['itemSourcesWithoutProgression'] = sorted(set(rs['itemSourcesWithoutProgression']) | set(outer_shrine()))   #  user 2026-12-25)
    if all_doors:                                          # (All Doors: no progression where the door logic never gets)
        import alldoors
        rs = p.setdefault('randomizerSettings', {})
        rs['itemSourcesWithoutProgression'] = sorted(set(rs.get('itemSourcesWithoutProgression', [])) | set(alldoors.never_reached('--mode=nightmare' in args)))
    return p


def outer_shrine():
    """The outer Lake Shrine's chests (4 on the ramparts, 2 in the garden), as a preset names them."""
    return ['%s (%s)' % (x['name'], x['vanillaItem']) for x in json.loads((HERE / 'item_source.json').read_text(encoding='utf-8'))
            if x['name'].startswith('Lake Shrine Exterior')]


def run_logic(args, work, accept=None, many=1):
    """Placements, hints and settings: the randomizer's --only-logic reads no game file.  --preset-edit=<json> (the
    menu's preset rows) is not the randomizer's: it is applied to a copy of the preset (edit_preset)."""
    work = Path(work); shutil.copytree(HERE / 'presets', work / 'presets', dirs_exist_ok=True)
    own = next((a.split('=', 1)[1] for a in args if a.startswith('--user-presets=')), None)   # (the player's saved presets)
    args = [a for a in args if not a.startswith(('--user-presets=', '--vessel-heal=', '--sluice-warp=', '--drops=', '--shop=', '--boss-resist=', '--weapon-balance=', '--twin-puzzles=', '--nava-sword=', '--balance=', '--stat-chance=', '--palette-saturation=', '--boss-spawns='))]   # (the remake's: build)
    if own:
        for f in Path(own).glob('*.json'): shutil.copyfile(f, work / 'presets' / f.name)
    all_doors = '--doors=A' in args
    args = ['--doors=N' if a == '--doors=A' else a for a in args]   # (All Doors: the randomizer places with its own doors; alldoors.py shuffles)
    edit = next((json.loads(a.split('=', 1)[1]) for a in args if a.startswith('--preset-edit=')), None)
    args = [a for a in args if not a.startswith('--preset-edit=')]
    if edit and edit.get('startWeapon') in START_WEAPONS:      # (Preset > Weapon Start: a random one chosen once, here)
        import random
        edit['startWeapon'] = random.SystemRandom().choice(START_WEAPONS[edit['startWeapon']])
    if edit is not None:
        name = next((a.split('=', 1)[1] for a in args if a.startswith('--preset=')), 'default')
        p = seed_preset(read_preset(work / 'presets' / f'{name}.json'), edit, args, all_doors)
        (work / 'presets' / '_seed.json').write_text(json.dumps(p, indent=1), encoding='utf-8')
        args = [a for a in args if not a.startswith('--preset=')] + ['--preset=_seed']
    args = [a for a in args if not a.startswith('--outer-shrine=')]   # (seed_preset's, not the randomizer's)
    # (money drops off: a world the found money cannot pay for is made again, another seed; Nightmare: one that misses the
    #  dream gates; accept (All Doors: the original doors beat it) one it refuses.  user 2026-12-21: these runs go several
    #  at once, the first good one in order is kept - a seed took minutes of one run after another)
    fixed = any(a.startswith(('--permalink=', '--placements=')) or a == '--preset=_shared' for a in args)   # (a seed code or an Archipelago patch: the same placement every time)
    unsolved_ok = '--doors=Y' in args
    def once(i):
        w = work if i == 0 else work / f'run{i}'
        if i: shutil.copytree(work / 'presets', w / 'presets', dirs_exist_ok=True)
        r = subprocess.run([str(HERE / 'alundra-randomizer.exe'), '--pause=false', '--only-logic', *args, '--outputlog=spoiler.json'], cwd=str(w),
                           creationflags=NO_WINDOW, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, errors='replace')
        sp = json.loads((w / 'spoiler.json').read_text(encoding='utf-8')) if r.returncode == 0 else None
        return r, sp, w
    def good(sp):
        if fixed: return True
        if '--mode=nightmare' in args and not dream_gates_met(sp): return False      # (apply_dream_doors' gates)
        return accept is None or accept(sp)
    import os
    from concurrent.futures import ThreadPoolExecutor
    W = 1 if fixed else max(1, min(8, (os.cpu_count() or 4) - 1))
    k = 0; r = sp = None; failed = None; w = work; found = []      # (many: up to that many good ones, from the same batches)
    with ThreadPoolExecutor(W) as ex:
        while k < 300 and failed is None:
            for r, sp, w in ex.map(once, range(k, min(300, k + W))):
                if r.returncode == 0:
                    if good(sp):
                        found.append((sp, w))
                        if len(found) >= many: break
                elif not ('Not enough money' in r.stdout or unsolved_ok) or fixed: failed = r; break
            else:
                k += W
                if found: break
                continue
            break
    if found and failed is None: sp, w = found[0]; r = subprocess.CompletedProcess((), 0, '')
    if failed is not None: r = failed
    if r.returncode == 0 and not found and not good(sp):
        raise RuntimeError('No placement met the nightmare gates (Kline, twins, Meia, Bonaire) in 300 tries.' if '--mode=nightmare' in args and not dream_gates_met(sp)
                           else 'No placement the original doors can beat in 300 tries.')
    if r.returncode != 0:
        why = [l[7:].strip() for l in r.stdout.splitlines() if l.startswith('ERROR:')]
        raise RuntimeError(why[-1] if why else r.stdout[-400:])
    global LAST_PRESET
    name = next((a.split('=', 1)[1] for a in args if a.startswith('--preset=')), None)
    LAST_PRESET = read_preset(w / 'presets' / f'{name}.json') if name and (w / 'presets' / f'{name}.json').exists() else None
    if fixed and '--mode=nightmare' in args and not any(a.startswith('--placements=') for a in args): set_twins(not twins_wand_first(sp))
    return [f[0] for f in found] if many > 1 else sp


LATE_MERRICK = tuple(f"Merrick's Shop: Item traded for {n} Gilded Falcons ({v})" for n, v in   # (regular randomizer: 30+, user 2026-12-20)
                     ((30, 'Silver Armlet'), (35, 'Life Vessel'), (40, 'Recovery Ring'), (45, 'Life Vessel'), (50, 'Spirit Wand')))
LAST_PRESET = None             # the preset the last run_logic used, as the randomizer read it (seedgen's share codes)


def read_preset(path):
    """A preset file: JSON with // comment lines (and the commas they leave before a closing bracket)."""
    t = re.sub(r'^\s*//.*$', '', Path(path).read_text(encoding='utf-8'), flags=re.M)
    return json.loads(re.sub(r',(\s*[}\]])', r'\1', t))


START_WEAPONS = {'sfb': ('Dagger', 'Iron Flail', "Hunter's Bow"),
                 'random': ('Dagger', 'Iron Flail', "Hunter's Bow", 'Ice Wand', 'Fire Wand')}
START_WEAPONS.update({k + '-ns': tuple(w for w in v if w != 'Dagger') for k, v in list(START_WEAPONS.items())})   # (No sword start)   # (a type, its first tier;
                                                                                                # never the Spirit Wand)
def start_weapon(p, name):
    """Preset > Weapon Start: the weapon owned at the start instead of the Dagger (a bow or a wand too: the shoulder
    dash hits ground switches); one fewer in the pool, and a fixed source of it given up when the pool no longer has it."""
    rs = p.setdefault('randomizerSettings', {}); inv = rs.setdefault('startingInventory', ['Dagger', 'Cloth Armor', 'Short Boots'])
    if name == 'Dagger' or name in inv: return
    inv[:] = [x for x in inv if x != 'Dagger'] + [name]
    dist = rs.setdefault('itemsDistribution', {})
    if dist.get(name, 0) > 0: dist[name] -= 1
    fixed = rs.get('fixedItemSources', {})
    for src in [k for k, v in fixed.items() if v == name][dist.get(name, 0):]: del fixed[src]


FILLER = ('Herbs', '1 Gilder', '5 Gilder', '10 Gilder', '30 Gilder', 'Strength Tonic', 'Wonder Essence', 'Magic Elixyr',
          'Strength Elixyr', 'Gilded Falcon')     # (never Life Vessels, Magic Seeds or gear)


def edit_preset(p, edit):
    """The menu's edits: game settings, and item pool counts.  The pool keeps the preset's size (the randomizer
    needs one item per chest): what the counts add is taken from the filler the menu did not set, in FILLER's order,
    until enough is free; what they take is added to the first of those."""
    gs = p.setdefault('gameSettings', {}); rs = p.setdefault('randomizerSettings', {})
    for k in ('progressiveItems', 'splitBootsEffects', 'startingHealth', 'startingMana', 'startingGold', 'moneyDrops'):
        if k in edit: gs[k] = edit[k]
    if edit.get('itemGilderValues'): rs['itemGilderValues'] = {**rs.get('itemGilderValues', {}), **edit['itemGilderValues']}
    dist = rs.setdefault('itemsDistribution', {}); before = sum(dist.values())
    for item, n in edit.get('pool', {}).items(): dist[item] = n
    if edit.get('startWeapon') and edit['startWeapon'] not in START_WEAPONS: start_weapon(p, edit['startWeapon'])
    over = sum(dist.values()) - before
    free = [f for f in FILLER if f not in edit.get('pool', {})]
    for f in free:
        if over <= 0: break
        take = min(over, dist.get(f, 0)); dist[f] = dist.get(f, 0) - take; over -= take
    if over < 0 and free: dist[free[0]] = dist.get(free[0], 0) - over
    elif over > 0: raise RuntimeError(f'The item pool has {over} more items than there are chests.')
    return p


def permalink_seed(link):
    """The permalink's seed: after the prefix and option markers, base64 of a version number (a zero count, a one,
    that many bits) and then the 32-bit seed, low byte first."""
    import base64
    body = re.sub(r'^.(?:~\d|!|\^|-|\*\d|%\d|&\d|#\d|@\d)*', '', link)[:-1]
    bits = ''.join(f'{x:08b}' for x in base64.b64decode(body + '=' * (-len(body) % 4))[:12])
    n = bits.index('1')
    return int.from_bytes(int(bits[2 * n + 1:2 * n + 33], 2).to_bytes(4, 'big'), 'little')


class Files:
    """The seed's copies of exported files, read when first changed and written at the end."""
    def __init__(self, stock):
        self.stock = Path(stock); self.docs = {}; self.raw = {}; self.texture_growth = {}; self.block_size = {}

    def doc(self, rel):
        d = self.docs.get(rel)
        if d is None: d = self.docs[rel] = json.loads((self.stock / rel).read_text(encoding='utf-8'))
        return d

    def bin(self, rel):
        d = self.raw.get(rel)
        if d is None: d = self.raw[rel] = bytearray((self.stock / rel).read_bytes())
        return d

    def map(self, m): return self.doc(f'maps/{m:03d}/map.json')
    def data(self, m): return self.doc(f'maps/{m:03d}/data.json')
    def info(self, m): return self.bin(f'maps/{m:03d}/sprite_info.bin')

    def write(self, out):
        from concurrent.futures import ThreadPoolExecutor
        out = Path(out)
        def text(f, t): f.parent.mkdir(parents=True, exist_ok=True); f.write_text(t, encoding='utf-8')
        def data(f, b): f.parent.mkdir(parents=True, exist_ok=True); f.write_bytes(b)
        with ThreadPoolExecutor(8) as pool:      # (file system waits: on threads; a file in both is written as raw, as before)
            done = [pool.submit(text, out / rel, json.dumps(d, separators=(',', ':'))) for rel, d in self.docs.items() if rel not in self.raw]
            done += [pool.submit(data, out / rel, d) for rel, d in self.raw.items()]
            for x in done: x.result()


def set_path(d, path, *value):
    for k in path[:-1]: d = d[k]
    if value: d[path[-1]] = value[0]
    else: del d[path[-1]]


def apply_bytes(b, runs):
    for run in runs:
        raw = bytes.fromhex(run[1]); at = run[0]
        if len(run) > 2:
            del b[run[2]:]
            if len(b) < at: b.extend(bytes(at - len(b)))
        b[at:at + len(raw)] = raw


def apply_layer(files, layer):
    for m, e in layer.get('maps', {}).items():
        for key, name in (('map', 'map.json'), ('data', 'data.json'), ('warps', 'warps.json')):
            for x in e.get(key, ()): set_path(files.doc(f'maps/{m}/{name}'), x[0], *x[1:])
        if 'info' in e: apply_bytes(files.bin(f'maps/{m}/sprite_info.bin'), e['info'])
        if e.get('map'): split_injected(files, m)
    for rel, runs in layer.get('files', {}).items():
        if rel.endswith('.json'):
            for x in runs: set_path(files.doc(rel), x[0], *x[1:])
        else: apply_bytes(files.bin(rel), runs)


def entity_from_record(e, row):
    e.update(rect=list(row[:4]), enabled=row[4], flags=row[5], catalogue=row[6] + (256 if row[5] & 128 else 0), x=row[7], y=row[8], z=row[9],
             programs=dict(zip('ABCDEF', row[10:16])), collection_flag=struct.unpack_from('<H', row, 16)[0], contents=struct.unpack_from('<H', row, 18)[0])


def poke_row(files, p, value, size):
    """The operand's bytes, wherever the map's listings show them (the edits can re-cut a listing's rows)."""
    at = p['offset'] + p['byte']; new = value.to_bytes(size, 'little')
    for rows in files.map(p['map'])['scripts'].values():
        for r in rows:
            n = len(r['bytes']) // 2
            if r['offset'] <= at and at + size <= r['offset'] + n:
                b = bytearray.fromhex(r['bytes']); b[at - r['offset']:at - r['offset'] + size] = new; r['bytes'] = b.hex()
    if p.get('rel') is not None: files.info(p['map'])[p['rel']:p['rel'] + size] = new


def poke_entity(files, p, set_bytes):
    info = files.info(p['map'])
    for at, v in set_bytes: info[p['rel'] + at] = v
    first = struct.unpack_from('<I', info, 0)[0]
    rec = (p['rel'] - first) // 20
    entity_from_record(files.map(p['map'])['entities'][rec], info[first + rec * 20:first + rec * 20 + 20])


ARCHERY = 'Lake Shrine Interior (1F): Chest inside archery trial with 9 orbs'
VESSEL_GILDER = (('5 Gilder', 24), ('10 Gilder', 12), ('30 Gilder', 4))   # (Vesselless: common 5, slightly rare 10, rare 30)


def vesselless(spoiler):
    """A preset with no Life Vessels in its pool (Vesselless, user 2026-11-08): the vessels the randomizer still places
    (a nightmare chest keeps its own item in the pool) become gilder, 5 / 10 / 30 by those weights, drawn from the
    permalink (a seed code makes the same).  spoiler['vesselGilder'] lists them (source_items' count)."""
    import random
    if LAST_PRESET is None or LAST_PRESET.get('randomizerSettings', {}).get('itemsDistribution', {}).get('Life Vessel', 1) != 0: return
    rng = random.Random(str(spoiler.get('permalink', spoiler.get('hashSentence', ''))))
    names, weights = zip(*VESSEL_GILDER); swapped = {}
    for region in spoiler['itemSources'].values():
        for name in sorted(region):
            if region[name] == 'Life Vessel': region[name] = swapped[name] = rng.choices(names, weights)[0]
    if swapped: spoiler['vesselGilder'] = swapped


def source_items(spoiler, items=None):
    """{source name: item name}; the spoiler adds the vanilla item to a name, the tables have both.  Early Lake
    Shrine's archery chest is in a node of its own that the spoiler does not list: it holds the one item of the
    pool left over.  The spoiler's distribution is the one before the world's changes to it: progressive seeds place
    an upgrade for each tier, no-armor seeds Herbs for each armor, and each nightmare chest adds its own item (in its
    name).  Crests are placed apart from the distribution."""
    placed = {name: item for region in spoiler['itemSources'].values() for name, item in region.items()}
    if not spoiler['gameSettings'].get('lakeShrineEarly') or any(n.startswith(ARCHERY) for n in placed): return placed
    items = items or json.loads((HERE / 'item.json').read_text(encoding='utf-8'))
    slots = {x['name']: x.get('slot') for x in items}
    upgrade = {x.get('slot'): x['name'] for x in items if x['name'].endswith(' upgrade')} if spoiler['gameSettings'].get('progressiveItems') else {}
    if spoiler['gameSettings'].get('splitBootsEffects'): upgrade = {k: v for k, v in upgrade.items() if v != 'Boots upgrade'}
    no_armor = spoiler['gameSettings'].get('removeArmor')
    left = Counter()
    for name, n in spoiler['randomizerSettings']['itemsDistributions'].items():
        name = upgrade.get(slots.get(name), name)
        if no_armor and name in ('Leather Armor', 'Ancient Armor', 'Silver Armor', 'Armor upgrade'): name = 'Herbs'
        left[name] += n
    for name in placed:
        if name.startswith('Dream '): left[name[name.rindex('(') + 1:-1]] += 1
    for name, gilder in spoiler.get('vesselGilder', {}).items(): left['Life Vessel'] -= 1; left[gilder] += 1
    left.subtract(Counter(placed.values()))
    rest = [i for i, n in left.items() for _ in range(n) if n > 0 and not i.endswith(' Crest')]
    if len(rest) != 1: raise RuntimeError(f'Lake Shrine archery chest: {sorted(rest)} left over')
    placed[ARCHERY] = rest[0]
    return placed


UPGRADE_LOOK = {'Sword upgrade': 'Sword', 'Flail upgrade': 'Iron Flail', 'Bow upgrade': "Hunter's Bow", 'Armor upgrade': 'Ancient Armor',
                'Earth Magic upgrade': 'Earth Scroll', 'Water Magic upgrade': 'Water Scroll', 'Fire Magic upgrade': 'Fire Scroll',
                'Wind Magic upgrade': 'Wind Scroll', 'Boots upgrade': 'Short Boots'}   # (an upgrade shows its first tier's picture, user 2026-11-03)


def look(items, i):
    """The item whose picture item i shows."""
    t = UPGRADE_LOOK.get(items[i]['name'])
    return next(k for k, x in enumerate(items) if x['name'] == t) if t else i


def upgrade_pictures(files, items):
    """The upgrades' item records (+8: the picture, global sprite record n; exe_data 0x9BE58 + id * 10) take their
    first tier's.  So do their global sprites (item + 0x1E): what a chest lets rise and a drop pops up (0x80082554,
    0x800332A8), whose headers stay their own (user 2026-11-10)."""
    exe = files.bin('exe_data.bin')
    for i, x in enumerate(items):
        if x['name'] in UPGRADE_LOOK:
            at = 0x9BE58 + i * 10; struct.pack_into('<h', exe, at, struct.unpack_from('<h', exe, 0x9BE58 + look(items, i) * 10)[0])
            src = files.stock / f'sprites/global/{look(items, i) + 0x1E:03d}'
            packed = (src / '_pack.bin').exists()
            for f in src.iterdir():
                if packed and f.suffix == '.png' and f.name[0].isdigit(): continue   # (read from the pack: game/packs.py)
                files.raw[f'sprites/global/{i + 0x1E:03d}/{f.name}'] = bytearray(f.read_bytes())


def ap_picture(files, items):
    """ARCHIPELAGO: an other player's item (placed as the Book of Elna: seedgen.AP_HOLDER) shows the Archipelago picture (ap_item.png,
    24 x 32 as the herb's): its item record's picture and its global sprite (item + 0x1E), what a chest lets rise
    (user 2026-12-20)."""
    PACK = '_pack.bin'                                             # (packs.py: u32 index length, JSON index, the files)
    i = next(k for k, x in enumerate(items) if x['name'] == 'Book of Elna'); n = i + 0x1E
    struct.pack_into('<h', files.bin('exe_data.bin'), 0x9BE58 + i * 10, n)
    png = (HERE / 'ap_item.png').read_bytes(); folder = files.stock / f'sprites/global/{n:03d}'
    pics = {f.name: f.read_bytes() for f in folder.iterdir() if f.suffix.lower() == '.png'}
    if (folder / PACK).exists():                                   # (the loose ones are gone, but for portrait.png)
        data = (folder / PACK).read_bytes(); m = struct.unpack_from('<I', data, 0)[0]
        pics.update((k, data[4 + m + o:4 + m + o + l]) for k, (o, l) in json.loads(data[4:4 + m]).items())
    pics = {k: png for k in pics}
    index, blobs, at = {}, [], 0
    for k in sorted(pics): index[k] = [at, len(pics[k])]; blobs.append(pics[k]); at += len(pics[k])
    head = json.dumps(index, separators=(',', ':')).encode()
    files.raw[f'sprites/global/{n:03d}/{PACK}'] = bytearray(struct.pack('<I', len(head)) + head + b''.join(blobs))
    for k in pics:
        if not k[0].isdigit(): files.raw[f'sprites/global/{n:03d}/{k}'] = bytearray(png)


# Naomi's armor slot (user 2026-12-20: "all shop items to be rando spots"): the Silver Armor on her counter (map 258
# entity 8, B 7: "not for sale") sells as slot #5 - B 7 becomes a copy of the Life Vessel slot's B 5 (one time: deactivated
# once bought) on entity 8, its own prompt / Received lines (strings 58, 59) and sold flag NAOMI_ARMOR_FLAG, which the
# room's B 1 checks as it does 0x2C4 for the Life Vessel.  The new rows sit at fresh offsets (the listing runs by offset).
NAOMI_ARMOR = "Naomi's Shop: Item #5"
NAOMI_ARMOR_FLAG = 0x7EF                 # (SHOP_FLAG 0x7E0 + slot number stays below it: 13 slots)
NAOMI_ARMOR_STR = (58, 59)               # (the prompt, the Received line)


def naomi_armor_slot(files, T):
    """map 258 B 7 as a shop slot; T['places'] / T['text_ops'] get its entries.  Returns the place."""
    m = 258; sc = files.map(m)['scripts']
    if NAOMI_ARMOR in T['places']: return T['places'][NAOMI_ARMOR]
    b5 = sorted(sc['B 5'], key=lambda r: r['offset']); s5 = b5[0]['offset']
    own = {r['bytes'][:2]: r['bytes'] for r in sc['B 7']}
    assert b5[1]['bytes'] == '07060307292b0202' and own.get('64', '').startswith('6408'), 'Naomi B 5 / B 7'
    sub = {'07060307292b0202': '07080307292b0202', '4306': '4308', '2e06': '2e08', '2d06': '2d08', '590600': '590800',
           '5d06': '5d08', '64065c01b802a000': own['64'], '5c018401': '5c01%02x01' % (0x80 + NAOMI_ARMOR_STR[0]),
           '5c81b901': '5c81%02x01' % (0x80 + NAOMI_ARMOR_STR[1]), '8253': '8214', '05c402': '05%04x' % int.from_bytes(NAOMI_ARMOR_FLAG.to_bytes(2, 'big'), 'little')}
    base = max(r['offset'] + len(r['bytes']) // 2 for rows in sc.values() for r in rows) + 0x40
    rows = [dict(r, offset=base + r['offset'] - s5, bytes=sub.get(r['bytes'], r['bytes'])) for r in b5]
    sc['B 7'] = rows
    rel = {r['offset'] - base: r for r in rows}
    give = next(r for r in rows if r['bytes'][:2] == '82'); prices = [r for r in rows if r['bytes'][:2] in ('9a', '99')]
    assert len(prices) == 2, 'Naomi B 5 prices'
    b1 = sorted(sc['B 1'], key=lambda r: r['offset'])            # (the room coming in: sold, the slot's item deactivated)
    assert [r['bytes'] for r in b1] == ['30c4020700', '2d06', 'ff'], 'Naomi B 1'
    end = b1[2]['offset']; more = base + len(b''.join(bytes.fromhex(r['bytes']) for r in rows)) + 0x10
    b1[2].update(op=0x02, bytes='02' + ((more - end) & 0xFFFF).to_bytes(2, 'little').hex())
    flag = NAOMI_ARMOR_FLAG.to_bytes(2, 'little').hex()
    b1 += [{'offset': more, 'op': 0x30, 'bytes': '30' + flag + '0700'}, {'offset': more + 5, 'op': 0x2D, 'bytes': '2d08'},
           {'offset': more + 7, 'op': 0xFF, 'bytes': 'ff'}]
    sc['B 1'] = b1
    info = files.info(m); first = struct.unpack_from('<I', info, 0)[0]
    assert info[first + 8 * 20 + 5] & 64 and not info[first + 6 * 20 + 5] & 64, 'Naomi entity 8 / 6 flags'
    poke_entity(files, {'map': m, 'rel': first + 8 * 20}, [(5, info[first + 8 * 20 + 5] & ~64)])   # (not placed as the room loads: B 1 spawns it (op 2D) while unsold, as entity 6)
    place = {'address': [{'kind': 'script', 'map': m, 'script': 'B 7', 'offset': give['offset'], 'byte': 1, 'rel': None}],
             'spriteAddress': [{'kind': 'entity', 'map': m, 'index': 8, 'field': 6, 'rel': first + 8 * 20 + 6}],
             'priceAddress': [{'kind': 'script', 'map': m, 'script': 'B 7', 'offset': r['offset'], 'byte': 1, 'rel': None} for r in prices]}
    T['places'][NAOMI_ARMOR] = place
    return place


def naomi_armor_text(T, placed):
    key = next((k for k in placed if k.startswith(NAOMI_ARMOR)), None)
    if key is None: return
    T['text_ops'] += [{'map': 258, 'str': NAOMI_ARMOR_STR[0], 'parts': ['\\D', ['name', key], '? That will be ', ['price', key], ' Gilder. Ok?\\0100\\Y'], 'format': True},
                      {'map': 258, 'str': NAOMI_ARMOR_STR[1], 'parts': ['\\BReceived ', ['name', key], '.'], 'format': False}]


def apply_placements(files, spoiler, T, items):
    ids = {x['name']: i for i, x in enumerate(items)}
    places = T['places']
    for name, item in source_items(spoiler, items).items():
        i = ids[item]
        chest = re.match(r'Dream \w+ - map (\d+) chest (\d+)', name)
        if chest:                                   # (a nightmare's chest: the record's item byte)
            m, n = int(chest[1]), int(chest[2]); info = files.info(m); first = struct.unpack_from('<I', info, 0)[0]
            flag = files.map(m)['entities'][n]['collection_flag']
            for k, rec in enumerate(files.map(m)['entities']):
                if k == n or (rec['collection_flag'] == flag and [m, k] in T['dream_chests']):
                    info[first + k * 20 + 18] = i; rec['contents'] = i
            continue
        e = places.get(name) or places[re.sub(r' \([^()]*\)$', '', name)]
        for p in e.get('address', ()):
            if p['kind'] == 'entity': poke_entity(files, p, [(0, i)])
            else: poke_row(files, p, i, 1)
        for p in e.get('spriteAddress', ()):
            poke_entity(files, p, ([(k, 0) for k in range(4, 14)] if i == 0 else []) + [(0, (look(items, i) + 0x1E) & 255)])
        for p in e.get('priceAddress', ()):
            poke_row(files, p, items[i].get('goldValue', 0), 2)
        if 'merrick' in e:
            struct.pack_into('<I', files.bin('exe_data.bin'), e['merrick'], 0x800C7DE4 + 8 * i)


# ---------------------------------------------------------------- text --
WIDTHS = {'w': 24, 'm': 24, 'n': 18, 'H': 18, 'h': 16, 'a': 16, 'A': 16, 'p': 16, 'i': 10, 'I': 10, 't': 10, 'l': 10, ' ': 10, '!': 8, '.': 6, ',': 6, '\\': 0}


def text_words(s):
    words, cur, i = [], '', 0
    while i < len(s):
        c = s[i]
        if cur and c in ' \\\n\r': words.append(cur); cur = ''
        if c == '\\':
            cur = '\\' + s[i + 1]; i += 1
            if cur == '\\W': cur += s[i + 1]; i += 1
            if cur == '\\0':
                end = s.index('\\Y', i + 1); cur += s[i + 1:end + 2]; i = end + 1
            words.append(cur); cur = ''
        elif c in '\n\r':
            if c == '\r' and s[i + 1:i + 2] == '\n': i += 1
            words.append('\\N')
        elif c != ' ': cur += c
        i += 1
    if cur: words.append(cur)
    return words


def format_text(s):
    """TextboxFormatter: 500 pixels wide, three lines."""
    out, width, lines, spaced = [], 0, 0, False
    def newline():
        nonlocal width, lines
        if lines < 2: out.append('\\N'); lines += 1
        else: out.append('\\A'); lines = 0
        width = 0
    size = lambda w: sum(WIDTHS.get(c, 14) for c in w)
    for word in text_words(s):
        if word.startswith('\\'):
            if word[1] == 'N': newline()
            elif word[1] == 'A': out.append('\\A'); lines = 0; width = 0
            else: out.append(word)
            spaced = False; continue
        n = size(word); m = n + (10 if spaced else 0)
        if width + m <= 500:
            if spaced: out.append(' ')
            out.append(word); width += m
        elif n <= 500:
            newline(); out.append(word); width += n
        else:
            if width: newline()
            for c in word:
                if width + WIDTHS.get(c, 14) > 500: newline()
                out.append(c); width += WIDTHS.get(c, 14)
        spaced = True
    return ''.join(out)


FOREIGN_NAMES = {}


def apply_text(files, spoiler, T, items):
    placed = source_items(spoiler, items); gold = {x['name']: x.get('goldValue', 0) for x in items}
    hints = {T['hint_ids'][k]: v for k, v in spoiler.get('hints', {}).items() if k in T['hint_ids']}
    def part(p):
        if isinstance(p, str): return p
        if p[0] == 'hint': return hints.get(p[1], '')
        if p[0] == 'name' and p[1] in FOREIGN_NAMES:              # (an other player's item: its own name, not the holder's)
            return str(FOREIGN_NAMES[p[1]]).encode('ascii', 'replace').decode()[:44]
        return placed[p[1]] if p[0] == 'name' else str(gold[placed[p[1]]])
    for op in T['text_ops']:
        if any(isinstance(p, list) and p[0] != 'hint' and p[1] not in placed for p in op['parts']): continue
        strings = files.data(op['map'])['strings']; k = str(op['str'])
        text = ''.join(part(p) for p in op['parts'])
        if op['format']: text = format_text(text)
        strings[k] = strings[k].replace(op['find'], text, 1) if 'find' in op else text


# Nightmare mode: each nightmare's completion program and the hint Septimus gives once it is over (the randomizer's
# "Septimus (after ...)" hint sources).  The program's change of map (op 53) becomes a jump to a few added commands:
# Septimus' text box with the hint, wait for it to close, then that same change of map.  With the nightmare's own
# scenes kept the box comes after them; with them removed it is the only one.
DREAM_ENDS = {"Wendell's Dream": [(44, 'B 5')], "Bonaire's Dream": [(47, 'B 1')], "Giles' Dream": [(449, 'B 1'), (107, 'B 2')],
              "Kline's Dream": [(123, 'B 1')], "Twins' Dream": [(109, 'B 1')],
              "Elene's Dream": [(435, 'B 2'), (436, 'B 2'), (437, 'B 2'), (438, 'B 2')], "Meia's Dream": [(442, 'B 6')],
              "Olen's Dream": [(362, 'B 2')]}


def split_rows(rows):
    """A listing row holding several commands (an edit's bytes after an injected one) as one row per command, by the
    game's command lengths (C5 / C6: the injected 5- and 3-byte ones); an unknown length keeps the rest as it was."""
    sizes = {int(k): v for k, v in json.loads((HERE.parent / 'extractor' / 'data' / 'event-instruction-lengths.json')
                                              .read_text(encoding='utf-8'))['sizes'].items() if v}
    sizes.update({0xC5: 5, 0xC6: 3}); split_rows.sizes = sizes
    out = []
    for r in rows:
        b = bytes.fromhex(r['bytes']); at = 0
        while at < len(b):
            n = sizes.get(b[at])
            if at == 0 and (n is None or n >= len(b)): out.append(r); at = len(b); break
            if n is None or at + n > len(b): n = len(b) - at
            out.append({'offset': r['offset'] + at, 'op': b[at], 'bytes': b[at:at + n].hex()}); at += n
    return out


def split_injected(files, m):
    """An edit's row of an injected C5 / C6 holds the program's next commands after it (the boss rooms' map remaps made
    no-ops: Lars Crypt 5's B 2 "c5a200c100055c016781a511ff"), cut at 32 bytes with the rows after it dropped (Bonaire's
    room 30 B 3).  The port runs the listing, where those commands start no row, so the program ended at the C5 (Lars
    Crypt: flag 0x15C, the camera back on Alundra and his control never came).  From the C5 to the end of the stock
    program, one row per command, read from sprite_info.bin (what the game runs) by the game's command lengths."""
    doc = files.doc(f'maps/{m}/map.json'); blob = files.bin(f'maps/{m}/sprite_info.bin'); stock = None
    for key, rows in doc.get('scripts', {}).items():
        if not isinstance(rows, list): continue
        for r in [r for r in rows if r['op'] in (0xC5, 0xC6) and len(r['bytes']) // 2 > (5 if r['op'] == 0xC5 else 3)]:
            o = r['offset']; before = b''; at = o
            for q in sorted((q for q in rows if q['offset'] < o), key=lambda q: -q['offset']):
                if q['offset'] + len(q['bytes']) // 2 != at or len(before) >= 64: break
                before = bytes.fromhex(q['bytes']) + before; at = q['offset']
            head = before + bytes.fromhex(r['bytes'])[:5 if r['op'] == 0xC5 else 3]
            rel = blob.find(head); assert rel >= 0 and blob.find(head, rel + 1) < 0, ('injected row', m, key, o)
            rel += len(before)
            if stock is None: stock = json.loads((files.stock / f'maps/{m}/map.json').read_text(encoding='utf-8'))['scripts']
            end = max([q['offset'] + len(q['bytes']) // 2 for q in stock.get(key, ())] + [o + len(r['bytes']) // 2])
            if not hasattr(split_rows, 'sizes'): split_rows([])     # (the game's command lengths)
            sizes = split_rows.sizes
            out = []; at = o
            while at < end:
                op = blob[rel + at - o]; n = sizes.get(op)
                assert n, ('injected row: command length', m, key, at, op)
                out.append({'offset': at, 'op': op, 'bytes': bytes(blob[rel + at - o:rel + at - o + n]).hex()}); at += n
            assert ''.join(x['bytes'] for x in out).startswith(r['bytes'][:2 * min(len(r['bytes']) // 2, at - o)]), ('injected row bytes', m, key, o)
            rows[:] = [q for q in rows if not o <= q['offset'] < end] + out
            rows.sort(key=lambda q: q['offset'])
    split_cut(files, m)


def split_cut(files, m):
    """An edit's listing cut short: a jump written over a command (op 02, Lurvy's shop C 2: "020800" over the 8-byte
    spawn of template 8) leaves that command's other bytes, read on as one 32-byte row of no command, the rows after
    it dropped.  The port runs the listing, so a jump past the cut (+26 -> +34) or a branch to a later row (the chimney
    scene, row 130) found nothing and the program ended (Alundra locked, Lurvy never at his counter, user 2026-11-11).
    From the stock row holding the first row that is no single command to the end of the stock program: the stock
    rows' spans read from sprite_info.bin (what the game runs), one row per command, dead bytes as one row."""
    doc = files.doc(f'maps/{m}/map.json'); blob = files.bin(f'maps/{m}/sprite_info.bin'); stock = None
    if not hasattr(split_rows, 'sizes'): split_rows([])
    sizes = split_rows.sizes
    for key, rows in doc.get('scripts', {}).items():
        if not isinstance(rows, list) or not rows: continue
        bad = next((r for r in rows if sizes.get(r['op']) != len(r['bytes']) // 2 and r['op'] not in (0xC5, 0xC6)), None)
        if bad is None: continue
        if stock is None: stock = json.loads((files.stock / f'maps/{m}/map.json').read_text(encoding='utf-8'))['scripts']
        srows = sorted(stock.get(key, ()), key=lambda q: q['offset'])
        if not srows: continue
        end = srows[-1]['offset'] + len(srows[-1]['bytes']) // 2
        if max(q['offset'] + len(q['bytes']) // 2 for q in rows) >= end: continue   # (not cut: left as edited)
        start = max((q['offset'] for q in srows if q['offset'] <= bad['offset']), default=None)
        if start is None: continue
        head = b''; at = start                                 # (the listed commands before it: where it is in the file)
        for q in sorted((q for q in rows if q['offset'] < start), key=lambda q: -q['offset']):
            if q['offset'] + len(q['bytes']) // 2 != at or len(head) >= 64: break
            head = bytes.fromhex(q['bytes']) + head; at = q['offset']
        if len(head) < 8: continue
        rel = blob.find(head); assert rel >= 0 and blob.find(head, rel + 1) < 0, ('cut listing', m, key, start)
        base = rel - at                                        # (file position = offset + base)
        out = []
        for q in srows:
            o = q['offset']
            if o < start: continue
            b = bytes(blob[o + base:o + base + len(q['bytes']) // 2]); i = 0
            while i < len(b):
                n = sizes.get(b[i])
                if n is None or i + n > len(b): n = len(b) - i
                out.append({'offset': o + i, 'op': b[i], 'bytes': b[i:i + n].hex()}); i += n
        rows[:] = [q for q in rows if q['offset'] < start] + out


def apply_meia_memories(files, ending=True):
    """Remove cutscenes: the memories shown in Meia's dream (maps 441 / 442 -> 308-310) do not play (user 2026-12-26).
    Where the program locked him, hid the HUD and changed map, it sets the memory's flag and plays the puzzle solved
    sound (BD 0002, as 40 rooms do; user 2026-12-28) instead.  Coming back loaded the room anew, which takes away the objects whose
    program A asks that flag: they are taken away here (2E).  The rows keep their length, in sprite_info.bin too."""
    for m, key, flag, gone in ((441, 'B 1', 0x20E, ()), (441, 'B 2', 0x20B, ()), (441, 'B 3', 0x20D, (16, 31, 32)),
                               (441, 'B 4', 0x20C, ()), (442, 'B 2', 0x20F, ()), (442, 'B 5', 0x210, (29, 30))):
        rows = files.map(m)['scripts'][key]
        i = next(k for k, r in enumerate(rows) if r['op'] == 0x10); old = rows[i:i + 5]
        assert [r['op'] for r in old] == [0x10, 0x1A, 0x05, 0x06, 0x53], ('memory', m, key)
        was = bytes.fromhex(''.join(r['bytes'] for r in old)); assert was[3:6] == bytes([5, flag & 255, flag >> 8])
        new = [bytes([5, flag & 255, flag >> 8]), b'\xbd\x02\x00'] + [bytes([0x2E, n]) for n in gone]
        new += [b'\0'] * (len(was) - sum(map(len, new)))
        blob = files.bin(f'maps/{m}/sprite_info.bin'); at = blob.find(was)
        assert at >= 0 and blob.find(was, at + 1) < 0, ('memory bytes', m, key)
        blob[at:at + len(was)] = b''.join(new)
        o = old[0]['offset']; out = []
        for n in new: out.append({'offset': o, 'op': n[0], 'bytes': n.hex()}); o += len(n)
        rows[i:i + 5] = out
    if not ending: return
    # The dream's end (442 B 6) showed the mill (393), which set flag 0x6FD and went on to Inoa (387, square 34,9): it goes
    # there at once with that flag (user 2026-12-28).  Nightmare mode keeps the move to 393: seedgen.dream_warp turns it
    # into the way out to Inoa's door, so the mill never shows there.
    rows = files.map(442)['scripts']['B 6']; i = next(k for k, r in enumerate(rows) if r['op'] == 0x10)
    old = rows[i:i + 5]; was = bytes.fromhex(''.join(r['bytes'] for r in old))
    assert was.hex() in ('101a00051102067e065389012433010000', '101a00051102057e065389012433010000'), ('ending', was.hex())   # (06: the game's own, the HUD away)
    new = [bytes.fromhex(x) for x in ('10', '1a00', '051102', '05fd06', '5383012209020000')]
    blob = files.bin('maps/442/sprite_info.bin'); at = blob.find(was); assert at >= 0 and blob.find(was, at + 1) < 0
    blob[at:at + len(was)] = b''.join(new)
    rows[i:i + 5] = [{'offset': r['offset'], 'op': n[0], 'bytes': n.hex()} for r, n in zip(old, new)]


def apply_dream_hints(files, spoiler):
    hints = spoiler.get('hints', {})
    for dream, programs in DREAM_ENDS.items():
        hint = hints.get(f'Septimus (after {dream})')
        if not hint: continue                                  # (a nightmare left out of the seed)
        for m, key in programs:
            doc = files.map(m); rows = doc['scripts'][key] = split_rows(doc['scripts'][key])
            warp = next(r for r in rows if r['op'] == 0x53)
            strings = files.data(m)['strings']
            free = next(k for k in sorted(strings, key=int) if not strings[k])
            strings[free] = format_text(f'\\CAlundra, it is I, Septimus. Listen well: {hint}.')
            files.__dict__.setdefault('new_lines', {})[(m, int(free))] = ('septimus', hint)
            new = max(r['offset'] + len(bytes.fromhex(r['bytes'])) for rr in doc['scripts'].values() for r in rr) + 16
            text_id = 0x180 + int(free)
            added = [(0x00, '00'), (0x0D, '0d' + text_id.to_bytes(2, 'little').hex()), (0x39, '39'), (0x53, warp['bytes']),
                     (0x00, '00'), (0x00, '00'), (0xFF, 'ff')]
            at = new
            for op, b in added:
                rows.append({'offset': at, 'op': op, 'bytes': b}); at += len(bytes.fromhex(b))
            jump = new - warp['offset']
            warp.update(op=0x02, bytes='02' + (jump & 0xFFFF).to_bytes(2, 'little').hex())
            for k in ('group', 'action', 'settings'): warp.pop(k, None)


# Nightmare mode: the door Wendell's and the twins' nightmares share (Inoa 241, square 5,33; its program's first rows
# are listed, the twins' question follows in sprite_info.bin) is asked again with a gate on each (user 2026-11-03):
# Wendell's needs Tarn's Manor's basement cleared: TARN_BASEMENT, the collection flag of the basement's Life Vessel
# chest (right room coming back from the underground, map 115 entity 10; user 2026-11-11), the twins' the Fire
# Wand (user 2026-12-24; was two crests).  The program's first command becomes a jump to the new one; a gate not met shows
# what is needed, as the other nightmares' doors do.
CRESTS = (0x3E, 0x3F, 0x40, 0x41, 0x42, 0x43, 0x44)
TARN_BASEMENT = 0x293
SHARED_DOOR = '3b0505212100ff'


def emit_need(add, labels, code, need, fail, tag):
    """Commands that go on when need is met and jump to label fail when not.  need: ('flag', f) set; ('any', items)
    one of them held; ('crests', n) n different crests held (1 or 2)."""
    for k, r in enumerate(need):
        ok = f'{tag}ok{k}'
        if r[0] == 'flag':
            add(b'\x31' + r[1].to_bytes(2, 'little') + b'\x00\x00', fail, 3); continue
        if r[0] == 'any' or (r[0] == 'crests' and r[1] == 1):
            for item in (r[1] if r[0] == 'any' else CRESTS): add(bytes((0x83, item, 1))); add(b'\x03\x00\x00', ok)
        else:                                                   # (two crests: some pair)
            for i, a in enumerate(CRESTS[:-1]):
                add(bytes((0x83, a, 1))); add(b'\x04\x00\x00', f'{tag}skip{k}_{i}')
                for b in CRESTS[i + 1:]: add(bytes((0x83, b, 1))); add(b'\x03\x00\x00', ok)
                labels[f'{tag}skip{k}_{i}'] = len(code)
        add(b'\x02\x00\x00', fail); labels[ok] = len(code)


def put_program(doc, rows, code, fix, labels):
    """The program becomes a jump to code, placed after every listed program (16 bytes apart)."""
    new = max(r['offset'] + len(bytes.fromhex(r['bytes'])) for rr in doc['scripts'].values() for r in rr) + 16
    offs = [new]
    for c in code: offs.append(offs[-1] + len(c))
    for i, target, at in fix: code[i][at:at + 2] = ((offs[labels[target]] - offs[i]) & 0xFFFF).to_bytes(2, 'little')
    start = rows[0]['offset']
    rows[:] = [{'offset': start, 'op': 0x02, 'bytes': '02' + ((new - start) & 0xFFFF).to_bytes(2, 'little').hex()}]
    rows += [{'offset': o, 'op': c[0], 'bytes': c.hex()} for o, c in zip(offs, code)]


def gate_text(files, strings, who, t):
    k = next(k for k in sorted(strings, key=int) if not strings[k]); strings[k] = format_text(t)
    files.__dict__.setdefault('new_lines', {})[(241, int(k))] = ('gate', who)
    return int(k)


# The way to Melzas (user 2026-12-22: "there should be a locked gate stating the need for all 7 crests and Fire Wand";
# "That gate should also exist to other seeds where fire wand wasn't obtained" - other: no early Lake Shrine).  Melzas's
# scene (Lake Shrine Inside 11, 347 B 1: his talk, then the Dark Dragon) first asks for the Fire Wand and, with an early
# Lake Shrine, all seven crests unless the bridge was raised by them (flag 0x4B7).  Opening takes the crests ("Opening
# the gate removes all crests unless multiworld doesn't allow you to lose them": mwbridge's Keep Crests gives used ones
# back) and marks them placed (0x4B0-0x4B6) and the bridge raised (0x4B7), so it stays open.  Not met: the line, then
# back to Lake Shrine Inside 1, below the door.  Once the Dark Dragon is beaten (0x47A) the scene's own skip is kept.
FIRE_WAND, CREST_PLACED, BRIDGE_RAISED, DRAGON_BEATEN = 0x10, 0x4B0, 0x4B7, 0x47A
LAKE_BACK = '535101' + bytes((10, 15, 0, 2, 0)).hex()          # (to 337, square 10,15: below the door to Melzas)


def _lake_text(files, m, who):
    """The line (LAKE_GATE[who]) in map m's texts, once per map."""
    have = files.__dict__.setdefault('lake_lines', {})
    if (m, who) in have: return have[(m, who)]
    strings = files.data(m)['strings']
    k = next(k for k in sorted(strings, key=int) if not strings[k] and int(k) < 0x80)
    strings[k] = format_text(LAKE_GATE[who]); files.__dict__.setdefault('new_lines', {})[(m, int(k))] = ('gate', who)
    have[(m, who)] = int(k); return int(k)


def _lake_patch(files, m, key, at, early, open_rows, cont, mode='door', skip=None, shut=None):
    """Program m key: its row at offset start + at becomes a jump to the gate: met -> open_rows, then on at start + cont
    (early: the crests taken, unless the bridge flag says they were); not met -> the line naming what is missing (the
    crests, the Fire Wand or both), then by mode: 'door' he stays and it is said each time he pushes the shut door (Lake
    Shrine Inside 1, squares 10-11,14-15); 'scene' (the last lamp's, user 2026-12-22: "When the scene show when the door
    would normally open state was is still needed") the scene goes on at start + shut, the door shut; 'hall' back to
    that square."""
    doc = files.map(m); rows = doc['scripts'][key]; start = rows[0]['offset']
    idx = next(n for n, r in enumerate(rows) if r['offset'] == start + at)
    new = max(r['offset'] + len(bytes.fromhex(r['bytes'])) for rr in doc['scripts'].values() for r in rr) + 16
    code, fix, ext, labels = [], [], [], {}
    def add(b, target=None, at=1, absolute=None):
        if target is not None: fix.append((len(code), target, at))
        if absolute is not None: ext.append((len(code), absolute, at))
        code.append(bytearray(b))
    if skip: add(b'\x30' + skip[0].to_bytes(2, 'little') + b'\x00\x00', at=3, absolute=start + skip[1])   # (beaten: no gate)
    labels['test'] = len(code)
    if early:
        add(b'\x30' + BRIDGE_RAISED.to_bytes(2, 'little') + b'\x00\x00', 'wand', 3)
        for c in CRESTS: add(bytes((0x83, c, 1))); add(b'\x04\x00\x00', 'nocrest')
        add(bytes((0x83, FIRE_WAND, 1))); add(b'\x04\x00\x00', 'lake')
        for c in CRESTS: add(bytes((0x84, c)))
        for f in range(CREST_PLACED, BRIDGE_RAISED + 1): add(b'\x05' + f.to_bytes(2, 'little'))
        add(b'\x02\x00\x00', 'open')
        labels['nocrest'] = len(code); add(bytes((0x83, FIRE_WAND, 1))); add(b'\x04\x00\x00', 'lake_early'); add(b'\x02\x00\x00', 'lake_crests')
    labels['wand'] = len(code); add(bytes((0x83, FIRE_WAND, 1))); add(b'\x04\x00\x00', 'lake')
    labels['open'] = len(code)
    for b in open_rows: add(bytes.fromhex(b))
    add(b'\x02\x00\x00', absolute=start + cont)
    for who in (('lake', 'lake_crests', 'lake_early') if early else ('lake',)):
        k = _lake_text(files, m, who); labels[who] = len(code); say = bytes((0x0D, 0x80 | k, 0x00))
        if mode == 'scene':
            add(say); add(b'\x39'); add(b'\x02\x00\x00', absolute=start + shut)
        elif mode == 'door':
            add(b'\x00'); add(bytes.fromhex('3b0a0b0e0f00ff')); add(b'\x04\x00\x00', who)
            add(b'\x6e'); add(b'\x04\x00\x00', who); add(bytes.fromhex('2f001000')); add(b'\x04\x00\x00', who)
            add(b'\x10'); add(say); add(b'\x39'); add(b'\x11')
            add(bytes.fromhex('6581000010000000')); add(b'\x02\x00\x00', 'test')
        else:
            add(b'\x10'); add(say); add(b'\x39'); add(b'\x11'); add(bytes.fromhex(LAKE_BACK)); add(b'\x00'); add(b'\xff')
    offs = [new]
    for c in code: offs.append(offs[-1] + len(c))
    for n, target, a in fix: code[n][a:a + 2] = ((offs[labels[target]] - offs[n]) & 0xFFFF).to_bytes(2, 'little')
    for n, target, a in ext: code[n][a:a + 2] = ((target - offs[n]) & 0xFFFF).to_bytes(2, 'little')
    r = rows[idx]; rows[idx] = {'offset': r['offset'], 'op': 0x02, 'bytes': '02' + ((new - r['offset']) & 0xFFFF).to_bytes(2, 'little').hex()}
    rows += [{'offset': o, 'op': c[0], 'bytes': c.hex()} for o, c in zip(offs, code)]


DOOR_OPEN = '850b360402090d'


def apply_lake_gate(files, early):
    """Inside 1 (337): B 1 opens the door each visit once the six seals are broken (at +370: the open-door copy, or
    with an early Lake Shrine a jump to its item test C7); B 2 (early only) after the last seal's scene (+333: C7).
    Melzas's scene (347 B 1, +0: the Dark Dragon skip) asks too, should the hall be reached another way."""
    rows = files.map(337)['scripts']['B 1']; s0 = rows[0]['offset']
    at370 = next(r['bytes'] for r in rows if r['offset'] == s0 + 370)
    assert at370 == ('0298fe' if early else DOOR_OPEN), ('Lake Shrine door', at370)
    _lake_patch(files, 337, 'B 1', 370, early, [DOOR_OPEN], 377)
    if early:
        rows = files.map(337)['scripts']['B 2']; s0 = rows[0]['offset']
        assert next(r['bytes'] for r in rows if r['offset'] == s0 + 333).startswith('c7'), 'Lake Shrine seals'
        _lake_patch(files, 337, 'B 2', 333, early, [], 346, mode='scene', shut=368)   # (the last lamp's scene: as its own C7 failing)
    rows = files.map(347)['scripts']['B 1']
    assert rows[0]['bytes'] == '307a046800' and rows[1]['bytes'] == '10', 'Melzas scene'
    _lake_patch(files, 347, 'B 1', 0, early, [], 5, mode='hall', skip=(DRAGON_BEATEN, 0x68))


LAKE_GATE = {'lake': 'The way to Melzas is sealed. You need the Fire Wand.',
             'lake_crests': 'The way to Melzas is sealed. You need all seven crests.',
             'lake_early': 'The way to Melzas is sealed. You need all seven crests and the Fire Wand.'}


def apply_dream_gates(files):
    doc = files.map(241); key = next((k for k, rows in doc['scripts'].items() if len(rows) > 1 and rows[1]['bytes'] == SHARED_DOOR), None)
    if key is None: return
    rows = doc['scripts'][key] = split_rows(doc['scripts'][key]); info = files.info(241)
    old = b''.join(bytes.fromhex(r['bytes']) for r in rows); at = info.find(old)
    assert at >= 0, 'shared nightmare door'
    choices = []
    p = at + sum(len(bytes.fromhex(r['bytes'])) for r in rows[:rows.index(next(r for r in rows if r['bytes'] == '06de83'))])
    while info[p:p + 4] == bytes.fromhex('06de830d'):
        choices.append((bytes(info[p + 3:p + 6]), bytes(info[p + 21:p + 29]))); p += 30
    strings = files.data(241)['strings']
    gates = {0x8501: ('Wendell', [('flag', TARN_BASEMENT)], "Wendell is lost in a nightmare, but you are not ready to enter it. You need to clear the basement of Tarn's Manor."),
             0x8601: ('twins2' if TWINS_CRESTS else 'twins', twins_need(), "The twins are lost in a nightmare, but you are not ready to enter it. You need %s." % ('two crests' if TWINS_CRESTS else 'the Fire Wand'))}
    code, fix = [], []                                         # commands (bytes); (command index, target label, where its offset is)
    labels = {}
    def add(b, target=None, at=1):
        if target is not None: fix.append((len(code), target, at))
        code.append(bytearray(b))
    labels['wait'] = 0; add(b'\x00'); add(bytes.fromhex(SHARED_DOOR)); add(b'\x04\x00\x00', 'off')
    add(b'\x6e'); add(b'\x04\x00\x00', 'wait'); add(bytes.fromhex('2f001000')); add(b'\x04\x00\x00', 'wait')
    add(b'\x10'); add(b'\x1a\x00')
    for n, (q, warp) in enumerate(choices):
        gate = gates.get(int.from_bytes(q[1:], 'big'))
        if gate: emit_need(add, labels, code, gate[1], f'refused{n}', f'g{n}')
        labels[f'ask{n}'] = len(code)
        for b in ('06de83', q.hex(), '5004', '36de83', '06de83', '44', '51', '39'): add(bytes.fromhex(b))
        add(b'\x04\x00\x00', f'no{n}'); add(b'\x11'); add(warp); add(b'\xff')
        labels[f'refused{n}'] = len(code)
        if gate: add(bytes((0x0D, 0x80 | gate_text(files, strings, gate[0], gate[2]), 0x00))); add(b'\x39')
        labels[f'no{n}'] = len(code)
    add(b'\x11'); labels['release'] = len(code); add(b'\x00'); add(bytes.fromhex('2f001000'))
    add(b'\x03\x00\x00', 'release'); add(b'\x02\x00\x00', 'wait'); labels['off'] = len(code); add(b'\xff')
    put_program(doc, rows, code, fix, labels)


# Nightmare mode (user 2026-11-08): Kline's nightmare needs a crest, Meia's dream a flail and Merman Boots; asked at
# their doors as the others' gates are (the randomizer's own door programs: squares 46,52 and 26,54).  Each gated
# door stays shut (its open-door tiles, op A2, wait for the gate) as Bonaire's and Giles' do; the shared door (5,33)
# opens once either nightmare behind it can be entered.  Kline's house keeps the game's own locked-door program (B 5:
# square 46,52 -> "It's locked."), which answered before the nightmare's question: its test of that square is moved
# off the map (same length; its other door, 23,41, is kept).
FLAILS, MERMAN = (0x09, 0x0A), 0x1B
DOOR_GATES = {'3b2e2e343400ff': ('Kline', [('crests', 1)], 'a2055c0448031000',
                                 "Kline is lost in a nightmare, but you are not ready to enter it. You need a crest."),
              '3b1a1a363600ff': ('Meia', [('any', FLAILS), ('any', (MERMAN,))], 'a2057c0268031000',
                                 "Meia is lost in a dream, but you are not ready to enter it. You need Iron Flail or Steel Flail and Merman Boots.")}
# Bonaire's dream (user 2026-12-23): its wall switches (maps 41 B 3, 42 B 2: op 95) only take attack type 1 - the Dagger
# and every sword; the flails are type 2, the bows 3, bombs 4, the wands 6 / 7, the spells 8-11.  A seed that starts
# without the Dagger asks for one of them at the door, before the Bomb.
SWORDS = {'Dagger': 0x01, 'Sword': 0x02, 'Fiend Blade': 0x03, 'Holy Sword': 0x04, 'Legend Sword': 0x08}
BONAIRE_GATE = {'3b0f0f343400ff': ('Bonaire', [('any', tuple(SWORDS.values())), ('any', (0x23,))], 'a205740148031000',
                                   "Bonaire is lost in a nightmare, but you are not ready to enter it. You need a Sword and Bomb.")}
SHARED_OPEN = 'a20584001802a000'


def is_sword(name): return name in SWORDS or name == 'Sword upgrade'


def starts_with_sword(spoiler):
    return any(is_sword(x) for x in spoiler.get('randomizerSettings', {}).get('startingInventory', ('Dagger',)))


KLINE_LOCK, KLINE_LOCK_OFF = '3b2e2e34340101', '3bffffffff0101'


def apply_dream_doors(files, gated=True, sword_start=True):
    """gated False (Random Door & Warps: All Doors): no door is locked - only Kline's house's own locked-door test
    moved off (unlock_dream_doors opens the dream layer's equipment checks)."""
    doc = files.map(241); strings = files.data(241)['strings']
    def program(pred):
        k = [k for k, rows in doc['scripts'].items() if pred(rows)]
        assert len(k) == 1, k
        return k[0]
    def build(rows, body):
        code, fix, labels = [], [], {}
        def add(b, target=None, at=1):
            if target is not None: fix.append((len(code), target, at))
            code.append(bytearray(b))
        body(add, code, labels)
        put_program(doc, rows, code, fix, labels)
    for door, (who, need, open_row, line) in ({**DOOR_GATES, **({} if sword_start else BONAIRE_GATE)}.items() if gated else ()):
        key = program(lambda rows: len(rows) > 1 and rows[1]['bytes'] == door)
        rows = doc['scripts'][key]
        q = next(rows[i + 1]['bytes'] for i, r in enumerate(rows[:-1]) if r['bytes'] == '06de83' and rows[i + 1]['op'] == 0x0D)
        warp = next(r['bytes'] for r in rows if r['op'] == 0x53)
        def body(add, code, labels, door=door, need=need, q=q, warp=warp, who=who, line=line):
            labels['wait'] = 0; add(b'\x00'); add(bytes.fromhex(door)); add(b'\x04\x00\x00', 'off')
            add(b'\x6e'); add(b'\x04\x00\x00', 'wait'); add(bytes.fromhex('2f001000')); add(b'\x04\x00\x00', 'wait')
            add(b'\x10'); add(b'\x1a\x00')
            emit_need(add, labels, code, need, 'refused', 'g')
            for b in ('06de83', q, '5004', '36de83', '06de83', '44', '51', '39'): add(bytes.fromhex(b))
            add(b'\x04\x00\x00', 'no'); add(b'\x11'); add(bytes.fromhex(warp)); add(b'\xff')
            labels['refused'] = len(code); add(bytes((0x0D, 0x80 | gate_text(files, strings, who, line), 0x00))); add(b'\x39')
            labels['no'] = len(code); add(b'\x11'); labels['release'] = len(code); add(b'\x00'); add(bytes.fromhex('2f001000'))
            add(b'\x03\x00\x00', 'release'); add(b'\x02\x00\x00', 'wait'); labels['off'] = len(code); add(b'\xff')
        build(rows, body)
        key = program(lambda rows, open_row=open_row: len(rows) < 10 and any(r['bytes'] == open_row for r in rows))
        def opener(add, code, labels, need=need, open_row=open_row):
            labels['loop'] = 0; emit_need(add, labels, code, need, 'idle', 'g'); add(b'\x02\x00\x00', 'open')
            labels['idle'] = len(code); add(b'\x00'); add(b'\x02\x00\x00', 'loop')
            labels['open'] = len(code); add(bytes.fromhex(open_row)); add(b'\xff')
        build(doc['scripts'][key], opener)
    key = program(lambda rows: len(rows) < 8 and any(r['bytes'] == SHARED_OPEN for r in rows))
    def shared(add, code, labels):
        labels['loop'] = 0; add(b'\x30' + TARN_BASEMENT.to_bytes(2, 'little') + b'\x00\x00', 'open', 3)   # (Wendell's: Tarn's basement)
        emit_need(add, labels, code, twins_need(), 'idle', 'g'); add(b'\x02\x00\x00', 'open')
        labels['idle'] = len(code); add(b'\x00'); add(b'\x02\x00\x00', 'loop')
        labels['open'] = len(code); add(bytes.fromhex(SHARED_OPEN)); add(b'\xff')
    if gated: build(doc['scripts'][key], shared)
    key = program(lambda rows: any(r['bytes'] == KLINE_LOCK for r in rows))
    def unlock(rows):
        for r in rows:
            if r['bytes'] == KLINE_LOCK: r['bytes'] = KLINE_LOCK_OFF
    set_rows(files, 241, key, unlock)


def elene_no_long_boots(files):
    """Elene's nightmare door asks no Long Boots (user 2026-12-25): the dream layer's door program and its opener test
    them last (83 1A 01, then 03: go on when he has them) - that branch becomes a jump, same length - and the refusal
    line leaves them out."""
    doc = files.map(241); n = 0
    def pair(rows): return [b for a, b in zip(rows, rows[1:]) if a['bytes'] == '831a01' and b['op'] == 0x03]
    def change(rows):
        for b in pair(rows): b['op'] = 0x02; b['bytes'] = '02' + b['bytes'][2:]
    for key, rows in doc['scripts'].items():
        if isinstance(rows, list) and pair(rows): set_rows(files, 241, key, change); n += 1
    assert n == 2, n
    strings = files.data(241)['strings']
    k = [k for k, s in strings.items() if s.startswith('Elene is lost')]
    assert len(k) == 1, k
    strings[k[0]] = format_text('Elene is lost in a nightmare, but you are not ready to enter it. You need Iron Flail or Steel Flail, Bomb, Merman Boots and Sand Cape.')


def unlock_dream_doors(files):
    """Random Door & Warps: All Doors locks no nightmare door (user 2026-11-11: "All door shouldn't lock doors, just have
    logic based on if a room is beatable"; alldoors.DREAM_DOORS: the equipment each nightmare needs).  The dream layer's
    door programs and Bonaire's door opener test items (op 83) and branch past the refusal (op 03): each such branch
    becomes a jump to the same place (same length), so the next test or the question / opening always follows."""
    import alldoors
    doc = files.map(241); dreams = set(alldoors.DREAM_ENTRY.values())
    def door(rows):
        if any(r['op'] == 0x53 and int(r['bytes'][2:6][2:] + r['bytes'][2:6][:2], 16) in dreams for r in rows): return True
        return len(rows) < 12 and any(r['op'] == 0xA2 for r in rows)
    for key, rows in doc['scripts'].items():
        if not isinstance(rows, list) or not door(rows): continue
        if not any(a['op'] == 0x83 and b['op'] == 0x03 for a, b in zip(rows, rows[1:])): continue
        def change(rows):
            for a, b in zip(rows, rows[1:]):
                if a['op'] == 0x83 and b['op'] == 0x03: b['op'] = 0x02; b['bytes'] = '02' + b['bytes'][2:]
        set_rows(files, 241, key, change)


def plain_dream_doors(files):
    """Random Door & Warps: All Doors with Nightmare mode: the dreamers' doors in Inoa (241) are regular doors, shuffled
    as every door is, no question (user 2026-11-17); the dreams' rooms are woven into the shuffle (alldoors
    DREAM_LEFT_OUT).  Each dream door program ends at once, so the square's own door warp takes him."""
    doc = files.map(241)
    for key, rows in list(doc['scripts'].items()):
        if not isinstance(rows, list) or len(rows) < 2 or not rows[1]['bytes'].startswith('3b'): continue
        if not any(r['op'] == 0x53 for r in rows) or not any(r['bytes'] == '06de83' for r in rows): continue
        put_program(doc, rows, [bytearray(b'\xff')], [], {})


# The randomizer's logic has no gate on these nightmares: a placement whose playthrough reaches one of them (its first
# progression item there) before the gate's items is made again (run_logic).
DREAM_NEEDS = {'Dream kline': (('crests', 1),), 'Dream twins': (('name', 'Fire Wand'),),
               'Dream meia': (('name', 'Flail'), ('name', 'Merman Boots')),
               'Dream bonaire': (('name', 'Bomb'),)}      # (and a sword: alldoors.sword_first)


# (a seed code or an Archipelago patch from before 2026-12-24: placed for the twins' old gate, two crests - the Fire Wand
# may be in that very nightmare.  Such a seed keeps the old gate)
TWINS_CRESTS = False


def twins_need(): return [('crests', 2)] if TWINS_CRESTS else [('any', (FIRE_WAND,))]


def set_twins(crests):
    global TWINS_CRESTS
    import alldoors
    TWINS_CRESTS = crests; alldoors.set_twins(crests); DREAM_UNITS[(5, 33)] = (DREAM_UNITS[(5, 33)][0], ('The twins', 6, twins_need()))


def twins_wand_first(spoiler):
    """Is the Fire Wand had before the twins' first item (or at the start)?"""
    if 'Fire Wand' in spoiler.get('randomizerSettings', {}).get('startingInventory', []): return True
    for loc, item in spoiler.get('playthrough', {}).items():
        if loc.startswith('Dream twins'): return False
        if item == 'Fire Wand': return True
    return True


def dream_gates_met(spoiler):
    have = Counter(spoiler.get('randomizerSettings', {}).get('startingInventory', []))
    def met(r):
        if r[0] == 'crests': return sum(n for i, n in have.items() if i.endswith(' Crest')) >= r[1]
        if r[1] == 'Merman Boots' and have['Boots upgrade'] >= 2: return True     # (Progressive Boots: the second)
        return any(n for i, n in have.items() if r[1] in i)
    for loc, item in spoiler.get('playthrough', {}).items():
        need = DREAM_NEEDS.get(loc.split(' - ')[0])
        if need and not all(met(r) for r in need): return False
        have[item] += 1
    if starts_with_sword(spoiler): return True
    import alldoors                                     # (no Dagger at the start: a sword he can get before Bonaire's dream)
    return alldoors.sword_first(spoiler)


# Dreams > Twins' puzzles: Random.  Each puzzle's answer in one twin's room is shown by the other room's demo at the
# mirrored place (x -> 102 - x); both change together.  (map, slot, entities in answer order, first program id)
TWIN_ORDERS = ((110, 'CD', (20, 21, 22, 23), 149), (111, 'C', (11, 12, 13, 14), 140))
TWIN_DEMOS = ((111, 'C 1', (10, 12, 14, 16, 19, 21, 23, 25), (0, 1, 2, 3)), (110, 'C 25', (8, 10, 12, 14), (24, 25, 26, 27)))
TWIN_STEPS, TWIN_STEP_DEMO, TWIN_STEP_PAIR = (111, 'C 6', range(1, 10), (20, 26)), (110, 'C 5', range(9, 61, 6)), (33, 19)


def set_rows(files, m, key, change):
    """change(rows) edits some rows' bytes (same lengths); the program's bytes are changed in sprite_info.bin too,
    at every copy of it (the game's listing falls back to that file)."""
    rows = files.map(m)['scripts'][key]
    old = b''.join(bytes.fromhex(r['bytes']) for r in rows)
    change(rows)
    new = b''.join(bytes.fromhex(r['bytes']) for r in rows)
    info = files.info(m); at = info.find(old)
    assert at >= 0 and len(new) == len(old), (m, key)
    while at >= 0: info[at:at + len(new)] = new; at = info.find(old, at + 1)


TARN_TABLE = (117, 'B 1', 20)          # Tarn's Manor final room: the program, the table item's template


def apply_lurvy_door(files):
    """Lurvy's shop (map 398 C 2), entering by the doorway once welcomed: he walks to his counter while Alundra moves
    at once (user 2026-11-11: "just a randomizer thing ... move right away after going in the doorway entrence").  Its
    lock (+25, op 10) becomes a yield (00), and the jump after his walk (+57: to +67, the player's facing / animation)
    goes to +86 (back on Lurvy, the camera on Alundra).  The first doorway visit too (user: "get rid of it for
    randomizer"): +20's branch to the welcome while flag 0x0452 is clear becomes setting 0x0452 and two yields (same 5
    bytes; only this program reads the flag).  The chimney scene is as before."""
    def change(rows):
        s = rows[0]['offset']; at = {r['offset'] - s: r for r in rows}
        assert at[20]['bytes'] == '3152044d00' and at[25]['bytes'] == '10' and at[57]['bytes'] == '020a00' and 86 in at, 'Lurvy doorway'
        i = rows.index(at[20])
        rows[i:i + 1] = [{'offset': s + 20, 'op': 0x05, 'bytes': '055204'}, {'offset': s + 23, 'op': 0x00, 'bytes': '00'},
                         {'offset': s + 24, 'op': 0x00, 'bytes': '00'}]
        at[25].update(op=0x00, bytes='00')
        at[57]['bytes'] = '02%02x00' % (86 - 57)
    set_rows(files, 398, 'C 2', change)


def apply_tarn_table(files):
    """Tarn's Manor's table item (map 117 template 20) shows the placed item: an item sprite, whose built-in A 255 makes
    it not collidable and C 255 picks it up on touch, so its talk program (F 2: temp flag 0x83E8) never runs.  The final
    room's B 1 waited for that flag, gave the Book of Elna, and only then ran Melzas' scene, which sets flags 0x6C and 0xCB.  Its rows 3-7 (same 9 bytes)
    now wait until the item is gone (picked up) and jump past the Book's hand-over to the walk into Melzas' scene."""
    m, key, t = TARN_TABLE
    if files.map(m)['entities'][t]['catalogue'] >= 256: return            # (the book itself still there: as the game)
    def change(rows):
        s = rows[0]['offset']; at = {r['offset'] - s: i for i, r in enumerate(rows)}
        i = at[8]
        assert ''.join(r['bytes'] for r in rows[i:i + 5]) == '36e8830010' + '1a00' + '8258' and at[17] == i + 5, 'Tarn table'
        rows[i:i + 5] = [{'offset': s + 8, 'op': 0x00, 'bytes': '00'},
                         {'offset': s + 9, 'op': 0x2C, 'bytes': '2c%02x' % t},          # no character of template 20
                         {'offset': s + 11, 'op': 0x04, 'bytes': '04fdff'},             # still there: back to the yield
                         {'offset': s + 14, 'op': 0x02, 'bytes': '021700'}]             # gone: to +37 (row 20)
    set_rows(files, m, key, change)


def set_programs(files, m, i, programs):
    info = files.info(m); first = struct.unpack_from('<I', info, 0)[0]
    for slot, v in programs.items(): info[first + i * 20 + 10 + 'ABCDEF'.index(slot)] = v
    entity_from_record(files.map(m)['entities'][i], info[first + i * 20:first + i * 20 + 20])


def apply_twin_puzzles(files, seed):
    """New answers: the order of the hit pillars (map 110) and of the floor switches (map 111), and the 9 presses
    of map 111's two switches; their demos in the other room show the same.  Returns the answers for the spoiler."""
    import random
    rnd = random.Random(seed ^ 0x7417); out = {}
    for (m, slots, ents, first), (dm, key, lines, shown) in zip(TWIN_ORDERS, TWIN_DEMOS):
        order = list(range(4)); rnd.shuffle(order)               # answer step j: entity ents[order[j]]
        for j, k in enumerate(order): set_programs(files, m, ents[k], {s: first + j for s in slots})
        def demo(rows):
            for n, line in enumerate(lines):
                b = bytearray.fromhex(rows[line]['bytes']); b[1] = shown[order[n % 4]]; rows[line]['bytes'] = b.hex()
        set_rows(files, dm, key, demo)
        out[f'Map {m}'] = [ents[k] for k in order]
    m, key, lines, targets = TWIN_STEPS; dm, dkey, dlines = TWIN_STEP_DEMO
    presses = [rnd.randrange(2) for _ in lines]
    def steps(rows):
        for n, line in zip(presses, lines):
            r = rows[line]; rel = rows[targets[n]]['offset'] - (r['offset'] + 1)
            r['bytes'] = '78' + (rel & 0xFFFF).to_bytes(2, 'little').hex()
    def step_demo(rows):
        for n, line in zip(presses, dlines):
            for at in (line, line + 3):
                b = bytearray.fromhex(rows[at]['bytes']); b[1] = TWIN_STEP_PAIR[n]; rows[at]['bytes'] = b.hex()
    set_rows(files, m, key, steps); set_rows(files, dm, dkey, step_demo)
    out['Map 111 presses'] = [(25, 26)[n] for n in presses]
    return out


# Story changes for every seed (user 2026-11-03).
# * Coal Mine: leaving it no longer plays the cave-in (map 6 B 9: its first command now jumps to its end), so flag
#   0x21D is never set and map 6 B 10 (as the base layer has it: 0x21D clear -> line 11) never spawns the rocks on
#   the two mine entrances.  Only these two programs use 0x21D.  The villagers' talk outside the mine afterwards (map 6
#   B 2: in seeds it waits for 0x30D, set at the mine's end) is skipped too: once it may run, it only sets 0x678, which
#   removes the boulder on Overworld B3 (map 7 C 4) as the talk did.
# * Nirude's Lair: after Nirude, the scene (map 451 C 9) remapped Overworld E1 439 (the one with the lair's doors) to
#   17 and warped to 17; it now keeps 17 -> 439 and warps to 439, so the lair can be entered again.  The boss room's
#   load (map 324 B 1) also set 17 -> 17; it keeps 17 -> 439 too: the lair's doors never close.
# * Nava's Keep needs Bomb and Merman Boots (the logic's ap_nava_s_keep): Nava's cabin (map 144) program B 1, which
#   places Nava beside the passage to the keep, ends in a loop instead.  Without both, the warps are off while
#   Alundra is next to the passage (op 9B; on again, 9C, when he steps away).
#   Nava says the line when Alundra talks to him (user 2026-11-07): while one is lacking B 1 places him beside the
#   passage (template 1, the stock spot), and his talk (C 1) has only the line.
# * Torla Mountain: once Wilda is beaten (flag 0xDE: only her end scene, map 325 B 2, sets it; clear at a seed's start)
#   her room (map 325) sends Alundra out to the mountain's entrance on Overworld D1 (map 13, 42,14: where leaving the
#   mountain, map 443 warp 10, puts him).  Its load program's first command (B 1) jumps to the added check.
#   (user 2026-12-25) Regular randomizer and Dungeon Rando: a sword or the Dagger too (nothing else lights the keep's lamps);
#   his line names it only while he holds none.  Not in All Doors, nor a seed whose blade may be in the keep (nava_asks_blade).
NAVA_LINE = '\\CYou need Bomb and Merman Boots if you hope to enter my keep.'
NAVA_SWORD_LINE = '\\CYou need a Sword, Bomb and Merman Boots if you hope to enter my keep.'


def row_jump(rows, i, target):
    """Row i (5 bytes) becomes a jump to the row at offset target, then two yields (same length)."""
    r = rows[i]; o = r['offset']; assert len(bytes.fromhex(r['bytes'])) == 5
    rows[i:i + 1] = [{'offset': o, 'op': 0x02, 'bytes': '02' + ((target - o) & 0xFFFF).to_bytes(2, 'little').hex()},
                     {'offset': o + 3, 'op': 0x00, 'bytes': '00'}, {'offset': o + 4, 'op': 0x00, 'bytes': '00'}]


def apply_story_edits(files, nava_sword=False):
    def coal(rows):
        assert rows[0]['bytes'].startswith('301d02') and rows[-1]['bytes'] == 'ff', rows[0]['bytes']
        row_jump(rows, 0, rows[-1]['offset'])
    set_rows(files, 6, 'B 9', coal)
    def talk(rows):
        assert rows[4]['bytes'].startswith('3b') and rows[29]['bytes'] == '057806', 'Coal Mine talk'
        r = rows[4]; o = r['offset']
        rows[4:5] = [{'offset': o, 'op': 0x02, 'bytes': '02' + ((rows[29]['offset'] - o) & 0xFFFF).to_bytes(2, 'little').hex()}] + \
                    [{'offset': o + k, 'op': 0x00, 'bytes': '00'} for k in range(3, 7)]
    set_rows(files, 6, 'B 2', talk)
    def nirude(rows):
        new = {'3811001100': '381100b701', '38b7011100': '38b701b701', '531100192825054a': '53b701192825054a'}
        for r in rows[72:76]:
            if r['bytes'] in new: r['bytes'] = new[r['bytes']]; r['op'] = int(r['bytes'][:2], 16)
        assert [r['bytes'] for r in rows[73:76]] == list(new.values()), 'Nirude scene'
    set_rows(files, 451, 'C 9', nirude)
    def nirude_room(rows):                         # (2026-12-09, user: the lair's doors "should never close") the boss
        for r in rows:                             # room's load (map 324 B 1, the randomizer layer's) set slot 17 back to 17
            if r['bytes'] == '3811001100': r['bytes'] = '381100b701'   # (the copy without them): it keeps 17 -> 439
    set_rows(files, 324, 'B 1', nirude_room)
    def tarn_melzas(rows):                         # (2026-12-22, user: the Melzas scene "made the game go back into story logic")
        at = [r['bytes'] for r in rows]           # Tarn's Manor's Melzas scene (map 117 C 20) cleared chapter flag 0xCA, set
        i = at.index('06ca00'); end = at.index('19', i)   # 0xCB and remapped Inoa (slot 162 -> 176): the Coal Mine's B2 side and
        assert at[i:end] == ['06ca00', '05cb00', '38a200b000'] and at[i - 2:i] == ['056c00', '06e983'], 'Melzas scene'   # the town went
        o = rows[i]['offset']                       # to the story's later state.  It still sets 0x6C (seen) and clears
        rows[i] = {'offset': o, 'op': 0x02, 'bytes': '02' + ((rows[end]['offset'] - o) & 0xFFFF).to_bytes(2, 'little').hex()}
    set_rows(files, 117, 'C 20', tarn_melzas)       # 0x3E9; the chapter writes are jumped over (the seed keeps its own)
    def twins_house(rows):   # (2026-12-22, user: "check ... for any rogue flag behaviour") Great Tree House 147 B 1, the
        at = [r['bytes'] for r in rows]                      # twins' scene once Nestus's dream set 0x231: cleared 0xDE
        i = at.index('38a2002501')                            # (Wilda beaten), set 0xDF and sent Inoa (slot 162) to
        assert at[i - 3:i + 1] == ['06de00', '05df00', '057b03', '38a2002501'], 'twins scene'   # story copy 293 - now
        for j, op in ((i - 3, 'c6'), (i - 2, 'c6'), (i, 'c5')):                        # only its own flag 0x37B (the
            rows[j] = dict(rows[j], op=int(op, 16), bytes=op + rows[j]['bytes'][2:])   # seed's C5 / C6 do nothing)
    set_rows(files, 147, 'B 1', twins_house)
    doc = files.map(325); rows = doc['scripts']['B 1']; first = rows[0]
    assert first['bytes'] == '30a2062b00' and rows[1]['offset'] == first['offset'] + 5, 'Wilda room B 1'
    new = max(r['offset'] + len(bytes.fromhex(r['bytes'])) for rr in doc['scripts'].values() for r in rr) + 16
    block = [bytes.fromhex('31de000e00'),                       # Wilda not beaten: on to the room's own first command
             bytes.fromhex('530d002a0e000000'), b'\xff',      # beaten: out to the mountain's entrance
             bytes.fromhex('30a206') + bytes(2), bytes(3), b'\xff']
    offs = [new]
    for b in block: offs.append(offs[-1] + len(b))
    block[3] = block[3][:3] + ((offs[5] - offs[3]) & 0xFFFF).to_bytes(2, 'little')                 # 0x6A2 set: its end
    block[4] = b'\x02' + ((rows[1]['offset'] - offs[4]) & 0xFFFF).to_bytes(2, 'little')          # else line 1
    o = first['offset']
    rows[0:1] = [{'offset': o, 'op': 0x02, 'bytes': '02' + ((new - o) & 0xFFFF).to_bytes(2, 'little').hex()},
                 {'offset': o + 3, 'op': 0x00, 'bytes': '00'}, {'offset': o + 4, 'op': 0x00, 'bytes': '00'}]
    rows += [{'offset': a, 'op': b[0], 'bytes': b.hex()} for a, b in zip(offs, block)]
    nava_cabin(files, nava_sword)


def nava_asks_blade(spoiler, args):
    """Does Nava ask for a blade too?  An Archipelago patch says so itself (its other players may hold the sword); a seed
    code from before is asked: only where one can be had without the keep."""
    if '--doors=A' in args: return False
    if any(a.startswith('--placements=') for a in args): return '--nava-sword=Y' in args
    if starts_with_sword(spoiler): return True
    import alldoors
    return alldoors.blade_before_keep(spoiler, dungeon_nodes())


def nava_cabin(files, sword=False):
    doc = files.map(144); rows = doc['scripts']['B 1']; end = rows[-1]
    assert end['bytes'] == 'ff', 'Nava cabin B 1'
    strings = files.data(144)['strings']; k = next(k for k in sorted(strings, key=int) if not strings[k])
    strings[k] = format_text(NAVA_LINE); files.__dict__.setdefault('new_lines', {})[(144, int(k))] = ('nava',)
    if sword:
        ks = next(n for n in sorted(strings, key=int) if not strings[n])
        strings[ks] = format_text(NAVA_SWORD_LINE); files.new_lines[(144, int(ks))] = ('nava_sword',)
    need = [('any', tuple(SWORDS.values()))] if sword else []
    near = bytes((0x3B, 9, 10, 6, 9, 0, 255))
    code, fix, labels = [], [], {}
    def add(b, target=None, at=1):
        if target is not None: fix.append((len(code), target))
        code.append(bytearray(b))
    add(bytes((0x83, 0x23, 1))); add(b'\x04\x00\x00', 'spawn')         # Nava beside the passage (stock template 1, where
    add(bytes((0x83, 0x1B, 1))); add(b'\x04\x00\x00', 'spawn')         # B 1's stages put him) while one is lacking
    emit_need(add, labels, code, need, 'spawn', 'a')
    add(b'\x02\x00\x00', 'loop')
    labels['spawn'] = len(code); add(bytes.fromhex('8a01b40088001000'))
    labels['loop'] = len(code); add(b'\x00')
    add(bytes((0x83, 0x23, 1))); add(b'\x04\x00\x00', 'lacking')       # Bomb
    add(bytes((0x83, 0x1B, 1))); add(b'\x04\x00\x00', 'lacking')       # Merman Boots
    emit_need(add, labels, code, need, 'lacking', 'b')
    add(b'\x02\x00\x00', 'loop')
    labels['lacking'] = len(code); add(near); add(b'\x04\x00\x00', 'loop')
    add(b'\x9b')
    labels['near'] = len(code); add(b'\x00'); add(near); add(b'\x04\x00\x00', 'leave')
    add(b'\x02\x00\x00', 'near')                                   # (off while he is there; Nava's line: talk to him)
    labels['leave'] = len(code); add(b'\x9c'); add(b'\x02\x00\x00', 'loop')
    new = max(r['offset'] + len(bytes.fromhex(r['bytes'])) for rr in doc['scripts'].values() for r in rr) + 16
    offs = [new]
    for c in code: offs.append(offs[-1] + len(c))
    for i, target in fix: code[i][1:3] = ((offs[labels[target]] - offs[i]) & 0xFFFF).to_bytes(2, 'little')
    end.update(op=0x02, bytes='02' + ((new - end['offset']) & 0xFFFF).to_bytes(2, 'little').hex())
    for key in ('group', 'action', 'settings'): end.pop(key, None)
    rows += [{'offset': o, 'op': c[0], 'bytes': c.hex()} for o, c in zip(offs, code)]
    talk = doc['scripts']['C 1']; b = [r['bytes'] for r in talk]               # Nava says only the line: his first message
    assert b[12:16] == ['30af050900', '0d8001', '39', '0d8101'], 'Nava C 1'      # is it, the 0x5AF skip and the second go
    talk[12].update(op=0xC5, bytes='c500000000'); talk[13].update(bytes='0d' + (0x180 + int(k)).to_bytes(2, 'little').hex())
    talk[15].update(op=0x02, bytes='020400')                                  # (a jump over itself and its wait)
    if sword:                                      # (no blade in hand: the line that names one, then on as after the other)
        at = max(r['offset'] + len(bytes.fromhex(r['bytes'])) for rr in doc['scripts'].values() for r in rr) + 16
        o = talk[12]['offset']; talk[12].update(op=0x02, bytes='02' + ((at - o) & 0xFFFF).to_bytes(2, 'little').hex() + '0000')
        block = []; p = at
        for i, item in enumerate(SWORDS.values()):
            block.append(bytes((0x83, item, 1)))
            block.append(b'\x03' + ((talk[13]['offset'] - (at + 6 * i + 3)) & 0xFFFF).to_bytes(2, 'little'))   # (held: the other line)
        end = at + 6 * len(SWORDS)
        block += [b'\x0d' + (0x180 + int(ks)).to_bytes(2, 'little'), b'\x39', b'\x02' + ((talk[17]['offset'] - (end + 4)) & 0xFFFF).to_bytes(2, 'little')]
        for c in block: talk.append({'offset': p, 'op': c[0], 'bytes': c.hex()}); p += len(c)


# Map changes for every seed (user 2026-11-03; places from the user's editor screenshots).
# * Magyscar 1 (map 86): a torch (a copy of the map's own torches, catalogue 393) on the upper-left floor above the
#   vines, square (5,23) height 10; and a ladder on the cliff face of (15,29) (height 8 down to 5, left of the stone
#   statue): that square's wall column becomes the ladder tiles the map's other ladders use (33318 top, 33328, 33358
#   foot - as (24,23)), and the square at its foot (15,30) gets the ladders' ground bits 0x0C (as (24,24), (50,23)).
#   The ladder tiles are see-through, so the column gets new tiles: each ladder tile over the cliff tile it replaces
#   (ladder_on_cliff).
# * Overworld A3 (map 3): the two fence pieces (16,26) and (17,26), right of the ruin with the chest, become the plain
#   grass floor around them (height 3, not blocked, tile 37170).
# * Despair Desert Cave (map 402): a Rock (catalogue 293, the liftable rock; Maker's "Rock 0058") at the end of the
#   upper-right ledge, square (13,11) height 1.  The map has no sprite of its own, so 293 comes from map 404 (another
#   desert cave) as the randomizer brings enemies in: its 252-byte sprite record (slot 37) and its one palette into the
#   map's block, its header into data.json, its folder linked; the object's 20-byte record goes at the end of the
#   block's entity list (index 2) and into map.json.
ROCK_DONOR, ROCK = 404, 293
#   And a stone floor in the sand below the ledge: those squares (height 1) get the map's own stone walkway tile 12687
#   with the walkway's bits (walk 0, ground 16 - as (8,12), (8,13)) instead of sand (walk 24, ground 6).
STONE_FLOOR = ((12, 13), (13, 13), (11, 14), (12, 14), (13, 14), (11, 15), (12, 15), (13, 15), (12, 16), (13, 16))
def ladder_on_cliff(files, m, cliff, ladder):
    """New tiles in the map's tiles.png / tiles.json: each ladder tile drawn over the cliff tile it replaces (the
    ladder tiles are see-through, user 2026-11-07: the cliff behind the ladder was black).  Codes from 0xF000 up,
    unused and outside the animated pages; their codes for the wall column."""
    import io
    from PIL import Image
    tiles = files.doc(f'maps/{m:03d}/tiles.json'); raw = files.bin(f'maps/{m:03d}/tiles.png')
    im = Image.open(io.BytesIO(bytes(raw))).convert('RGBA')
    pages = {a['page'] for a in files.data(m).get('tile_animations', [])}
    def box(i): return (i % 32 * 24, i // 32 * 16, i % 32 * 24 + 24, i // 32 * 16 + 16)
    nxt = max(tiles.values()) + 1; code = 0xF000; out = []
    for c, l in zip(cliff, ladder):
        while str(code) in tiles or (code & 1023) // 160 in pages: code += 1
        if box(nxt)[3] > im.height:
            grown = Image.new('RGBA', (im.width, box(nxt)[3]), (0, 0, 0, 0)); grown.paste(im, (0, 0)); im = grown
        t = im.crop(box(tiles[str(c)])); t.alpha_composite(im.crop(box(tiles[str(l)])))
        im.paste(t, box(nxt)[:2]); tiles[str(code)] = nxt; out.append(code); nxt += 1; code += 1
    b = io.BytesIO(); im.save(b, 'PNG'); files.raw[f'maps/{m:03d}/tiles.png'] = bytearray(b.getvalue())
    return out


def apply_map_edits(files):
    doc = files.map(86); W = doc['width']; cells = doc['cells']
    top, foot = cells[29 * W + 15], cells[30 * W + 15]
    assert top[3] == 8 and len(top[5]) == 3 and foot[3] == 5, 'Magyscar 1 cliff'
    top[5] = ladder_on_cliff(files, 86, top[5], [33318, 33328, 33358]); foot[1] |= 0x0C
    torch = dict(next(e for e in doc['entities'] if e['catalogue'] == 393), programs=dict.fromkeys('ABCDEF', 0))
    torch.update(index=len(doc['entities']), x=10, y=46, z=20)
    doc['entities'].append(torch)
    doc = files.map(3); W = doc['width']; cells = doc['cells']
    for x in (16, 17):
        c = cells[26 * W + x]
        assert c[3] == 5 and c[4] == 0xFFFF and c[0] & 1, 'Overworld A3 fence'
        cells[26 * W + x] = [0, 0, 4, 3, 37088 if x == 16 else 37170, [], 0]   # (16: grass with the wall's shadow, as (16,25), user 2026-11-07)
    import enemies
    m, slot = 402, ROCK - 256
    W = files.map(m)['width']; cells = files.map(m)['cells']
    for x, y in STONE_FLOOR:
        c = cells[y * W + x]; assert c[3] == 1 and c[4] in (776, 777, 786, 787, 796, 797), ('Despair Desert Cave sand', x, y)
        c[0], c[1], c[4] = 0, 16, 12687
    ds = (files.stock / f'maps/{ROCK_DONOR:03d}/sprite_info.bin').read_bytes(); dh = enemies.header(ds)
    rel = struct.unpack_from('<i', ds, dh[3] + slot * 4)[0]
    ends = sorted(p for p in {struct.unpack_from('<i', ds, dh[3] + i * 4)[0] for i in range(257)} if p > rel)
    payload = bytearray(ds[rel:ends[0] if ends else len(ds)])
    s = bytes(files.info(m)); th = enemies.header(s)
    assert (th[6] - th[5]) // 32 == 0 and struct.unpack_from('<i', s, th[3] + slot * 4)[0] < 48, 'Despair Desert Cave block'
    ee = th[0]
    while not (s[ee + 2] == 0 and s[ee + 3] == 0): ee += 20
    doc = files.map(m); index = len(doc['entities']); assert (ee - th[0]) // 20 == index
    record = bytes((0, 0, 0x33, 0x3B, 1, 0xC0, slot, 26, 22, 2)) + bytes(10)
    s = s[:ee] + record + s[ee:]; th = [v + 20 if v > ee else v for v in th]
    out = bytearray(s)
    while len(out) % 4: out.append(0)
    start = len(out)
    for k in range(4): struct.pack_into('<I', payload, k * 4, struct.unpack_from('<I', payload, k * 4)[0] - rel + start)
    out += payload
    while len(out) % 4: out.append(0)
    files.raw[f'maps/{m:03d}/sprite_info.bin'] = enemies.rebuild_block(s, th, out, [ds[dh[5]:dh[5] + 32]], [(slot, start)])
    enemies.room_for_block(files, m); grown_maps(files, files.stock)          # (the load pause reads the grown block)
    files.data(m).setdefault('sprite_headers', {})[str(ROCK)] = enemies._donor_data(files.stock, ROCK_DONOR)['sprite_headers'][str(ROCK)]
    rock = {'index': index, 'rect': [0, 0, 0x33, 0x3B]}
    entity_from_record(rock, record)
    doc['entities'].append(rock)
    files.map_folders = {m: {ROCK: ROCK_DONOR}}


# ---------------------------------------------------------------- Lars Crypt's door --
# The crypt shuts behind him the first time only (user 2026-11-05): 0x2C6 (the grave opened: the bouquet scene's own
# flag, never set in seeds) is set when Lars Crypt 1's door shuts (map 21 B 12).  Once it is set the door stays open
# when he comes in from outside, and Overworld C2's rocks (map 10 and its copy 331, B 5: the scene closing them behind
# him, then entities 8 and 23) stay away, so its door square (warp 12) takes him in.  The added commands are after
# every program in the listing (what the port runs, as apply_dream_hints), reached by a jump in a command's place.
# 0x15C (Lars Crypt 5's boss scene done) counts as 0x2C6: a crypt beaten without coming in by the grave stays open
# too (user 2026-11-06: the rocks closed behind him on the way out).
def _rel(o, to): return ((to - o) & 0xFFFF).to_bytes(2, 'little').hex()


def _branch(doc, rows, i, cmds):
    """rows[i] becomes a jump to cmds [(bytes, jump target or None)] added after every program (the rest of the
    command's bytes: 00, never reached)."""
    at = max(r['offset'] + len(r['bytes']) // 2 for rr in doc['scripts'].values() for r in rr) + 16
    r = rows[i]; o = r['offset']; n = len(r['bytes']) // 2
    rows[i:i + 1] = [{'offset': o, 'op': 0x02, 'bytes': '02' + _rel(o, at)}] + [{'offset': o + k, 'op': 0, 'bytes': '00'} for k in range(3, n)]
    for b, to in cmds:
        h = b + (_rel(at, to) if to is not None else '')
        rows.append({'offset': at, 'op': int(h[:2], 16), 'bytes': h}); at += len(h) // 2


def apply_crypt_door(files):
    for m in (10, 331):
        doc = files.map(m); rows = doc['scripts']['B 5']
        assert [r['bytes'] for r in rows[:3] + rows[-3:]] == ['31d0004500', '3b2b2c0f0f0303', '043900', '2d08', '2d17', 'ff'], ('Overworld C2 rocks', m)
        box, spawn, end = rows[1]['offset'], rows[-3]['offset'], rows[-1]['offset']
        # (2026-12-24: another door may lead here, Dungeon Rando / All Doors - he came up inside the rocks and could not
        # move.  Standing on the door square as the map loads, he came out of the grave: it is open from then on.)
        at = max(r['offset'] + len(r['bytes']) // 2 for rr in doc['scripts'].values() for r in rr) + 16
        cont = at + 5 + 5 + 7 + 3 + 3 + 3
        _branch(doc, rows, 0, [('30c602', end), ('305c01', end), (rows[1]['bytes'], None), ('04', cont), ('05c602', None), ('02', end),
                               ('31d000', spawn), ('02', box)])
        rows.sort(key=lambda r: r['offset'])
    doc = files.map(21); rows = doc['scripts']['B 12']; at = {r['bytes']: r['offset'] for r in rows}
    assert rows[1]['bytes'] == '3b05060f100a0a' and rows[2]['bytes'] == '043d00' and '021100' in at and '31d0000c00' in at, 'Lars Crypt 1 door'
    after, opened, end = rows[2]['offset'], at['31d0000c00'], rows[-1]['offset']
    _branch(doc, rows, 1, [('30c602', opened), ('305c01', opened), ('3b05060f100a0a', None), ('02', after)])
    _branch(doc, rows, next(i for i, r in enumerate(rows) if r['bytes'] == '021100'), [('05c602', None), ('02', end)])
    rows.sort(key=lambda r: r['offset'])


def open_grave(files):
    """(2026-12-24, All Doors) The bouquet scene on Overworld C2 opens the grave and leaves him in front of it: it took him
    to Lars Crypt 1 itself, whatever the grave's door led to.  0x2C6 set, both rocks gone, the door's own warp takes him."""
    for m in (10, 331):
        doc = files.map(m); rows = doc['scripts']['C 7']
        i = next(i for i, r in enumerate(rows) if r['bytes'].startswith('5315'))
        end = next(r['offset'] for r in rows[i:] if r['bytes'] == 'ff')
        _branch(doc, rows, i, [('05c602', None), ('2e08', None), ('02', end)])
        rows.sort(key=lambda r: r['offset'])


def open_story_walls(files):
    """(2026-12-25, All Doors, walked in the port) Two doors a story scene walls up from the other side.  Reptile Lair 6's
    door to Reptile Lair 1 (map 85 W4) is solid rock until the rock in front of its far end (map 80) is blown up (0x2E4,
    0x2E8): shuffled, he would land in the wall, or find it for no reason he can see - the opening is always there (its far
    end keeps its rock, a bomb check).  Nava's cabin (map 144 B 4) falls shut for good once the keep's boss scene is done
    (0x3D0, 0x3D1): it stays open."""
    doc = files.map(85); rows = doc['scripts']['A 19']
    assert [r['bytes'] for r in rows[:2]] == ['31e4021400', '30e8020f00'], 'Reptile Lair 6 opening'
    for r in rows[:2]: r['op'] = 0x02; r['bytes'] = '0205000000'                  # (on to the next command)
    doc = files.map(144); rows = doc['scripts']['B 4']
    assert [r['bytes'] for r in rows[2:4]] == ['30d1037900', '31d0037b00'], "Nava's cabin"
    end = rows[-1]['offset']; r = rows[2]; assert rows[-1]['bytes'] == 'ff'
    r['op'] = 0x02; r['bytes'] = '02' + _rel(r['offset'], end) + '0000'
    # Kline's Dream 2 (map 124 B 1): the doors W0 and W2 open once their switch in map 128 was used (0x327, 0x328) - in the
    # game he always comes from there.  Shuffled, he came out of one and stood locked in: they are open.
    rows = [r for r in files.map(124)['scripts']['B 1'] if r['bytes'] in ('3127030c00', '3128030c00')]
    assert len(rows) == 2, "Kline's Dream 2 doors"
    for r in rows: r['op'] = 0x02; r['bytes'] = '0205000000'


# (Megalith Portal Chamber, map 381: {its program: (the portal's flag, where he comes out of it)})
PORTALS = {2: ('9105', 15, 36), 3: ('9205', 12, 38), 4: ('9305', 12, 45), 5: ('9405', 15, 48), 6: ('9505', 20, 48),
           7: ('ac05', 23, 45), 8: ('ad05', 23, 38), 9: ('ae05', 20, 36)}


def light_portals(files):
    """(2026-12-25, All Doors, walked in the port) A portal of the chamber is dead until its megalith on the overworld was
    stood at: shuffled, he came out of one with all eight dead and could not leave.  The one he comes out of lights up."""
    doc = files.map(381)
    for b, (flag, x, y) in PORTALS.items():
        rows = doc['scripts']['B %d' % b]; r = rows[0]
        assert r['bytes'] == '30%s3000' % flag and rows[1]['bytes'].startswith('55'), ('Portal Chamber', b)
        lit, dead = r['offset'] + 0x30, rows[1]['offset']
        at = max(q['offset'] + len(q['bytes']) // 2 for rr in doc['scripts'].values() for q in rr) + 16
        out = at + 5 + 7 + 3 + 3 + 3                                                       # (past what is added)
        _branch(doc, rows, 0, [('30' + flag, lit), ('3b%02x%02x%02x%02x0101' % (x - 1, x + 1, y - 1, y + 1), None), ('04', out),
                               ('05' + flag, None), ('02', lit), ('02', dead)])
        rows.sort(key=lambda q: q['offset'])


def apply_thorn_landing(files):
    """(2026-12-24) Ice Manor's way out set him down inside the Burning Thorns on its door on Overworld D1 (map 13, entity
    27): stuck without the Fire Wand when he came by another way than that door.  Two squares further down, clear of them."""
    w = warp_record(files, 304, 0)
    assert (w['map'], w['x'], w['y']) == (13, 7, 45), 'Ice Manor way out'
    w['y'] = 47


# ---------------------------------------------------------------- Random Door & Warps --
# The randomizer's spoiler "doors" (shuffle_doors): {"doors": {door: area behind it}, "bossWarps": {boss: landing}}.
# A door is its way in from the overworld (portal records of warps.json, and a scene's op 53 for Lars Crypt's
# bouquet) and the area's way out (portal records).  Door A to area B: A's ways in take B's arrival (map, x, y, z,
# arrival facing: what B's own first way in had), and B's way out takes A's (where A's area let him out), so he
# leaves by the door he came in.  A portal keeps its own rectangle, facing and flags (the transition and sound).
# Boss warps (op 53 after the fight) land where the landing door's area lets him out, or at Jess's house as before;
# Wilda's beaten-room warp (apply_story_edits) lands with hers.  The boulder on Overworld B3 (map 7 C 4: removed when
# 0x678 is set, after the Coal Mine) is gone from the start: its flag check becomes no-ops (user 2026-11-03).
# Lars Crypt's way in on Overworld C2 is the bouquet scene (map 10, and its copy 331: entity 8's C 7, after talking
# to the grave): in seeds its 0x2C6 (op C6, a no-op) is never set, so the scene and its op 53 can be used again.
DOORS = {   # area: (ways in: (map, warp index) or (map, script, old op-53 destination)), (ways out: (map, warp index))
    'lars_crypt': (((10, 12), (10, 'C 7', (21, 5, 16, 10)), (331, 3), (331, 'C 7', (21, 5, 16, 10))), ((21, 0),)),
    'tarn_s_manor': (((15, 0),), ((115, 0),)),
    'coastal_cave': (((407, 5),), ((69, 29),)),
    'torla_mountain': (((13, 8),), ((443, 10),)),
    'ice_manor': (((13, 4),), ((304, 0),)),
    'nava_s_keep': (((8, 11),), ((144, 8),)),
    'coal_mine': (((6, 11),), ((61, 5),)),
    'mimics_cave': (((3, 9),), ((380, 0),)),
}
BOSS_WARPS = {   # boss: (map, script, old op-53 destination)
    'magyscar': ((95, 'B 2', (242, 39, 9, 2)),),
    'wilda': ((325, 'B 2', (242, 39, 9, 2)), (325, 'B 1', (13, 42, 14, 0))),
    'nirude': ((324, 'B 1', (17, 25, 40, 0)), (451, 'C 9', (439, 25, 40, 37))),
}
JESS_HOUSE = (242, 39, 9, 2, 0)


def warp_record(files, m, i):
    return next(w for w in files.doc(f'maps/{m:03d}/warps.json') if w['index'] == i)


def retarget_op53(files, m, key, old, new):
    """The program's op 53 to old (map, x, y, z) now goes to new; its effect and sound stay."""
    a = ('53' + old[0].to_bytes(2, 'little').hex() + bytes(old[1:4]).hex())
    b = ('53' + new[0].to_bytes(2, 'little').hex() + bytes(new[1:4]).hex())
    hits = []
    def change(rows):
        for r in rows:
            h = r['bytes']; at = h.find(a)
            while at >= 0:
                if at % 2 == 0: h = h[:at] + b + h[at + len(b):]; hits.append(at)
                at = h.find(a, at + 2)
            r['bytes'] = h
    rows = files.map(m)['scripts'][key]
    if files.info(m).find(b''.join(bytes.fromhex(r['bytes']) for r in rows)) >= 0: set_rows(files, m, key, change)
    else: change(rows)                     # (a program with code added after it, as Wilda's room: the listing only)
    assert hits, ('no op 53', m, key, old)


def retarget_row53(files, m, key, i, old, new):
    """Program key's op 53 at row i (to old (map, x, y, z)) now goes to new; its effect and sound stay (All Doors)."""
    a = '53' + old[0].to_bytes(2, 'little').hex() + bytes(old[1:4]).hex()
    b = '53' + new[0].to_bytes(2, 'little').hex() + bytes(new[1:4]).hex()
    rows = files.map(m)['scripts'][key]
    if not (i < len(rows) and rows[i]['bytes'].startswith(a)):
        hits = [j for j, r in enumerate(rows) if r['bytes'].startswith(a)]        # (an earlier edit split the rows)
        if not hits and i < len(rows) and rows[i]['bytes'].startswith('53'): hits = [i]   # (or re-aimed it already)
        assert hits, ('no op 53', m, key, i, old)
        i = min(hits, key=lambda j: abs(j - i))
    def change(rs): rs[i]['bytes'] = b + rs[i]['bytes'][len(b):]
    if files.info(m).find(b''.join(bytes.fromhex(r['bytes']) for r in rows)) >= 0: set_rows(files, m, key, change)
    else: change(rows)


def size(w): return (w['rect'][2] - w['rect'][0] + 1, w['rect'][3] - w['rect'][1] + 1)


def split_portal(files, m, w, fits):
    """The game lands Alundra at the record's destination plus his place inside its rectangle (0x80031898).  A door
    wider (or taller) than the one whose landing it now takes would land him beside it, in the wall (the Coal Mine's
    2-square door to Tarn's Manor's 1-square one, user 2026-11-08): it becomes one record per square, each landing
    on the destination itself."""
    if size(w)[0] <= fits[0] and size(w)[1] <= fits[1]: return
    recs = files.doc(f'maps/{m:03d}/warps.json'); x1, y1, x2, y2 = w['rect']; n = max(r['index'] for r in recs)
    w['rect'] = [x1, y1, x1, y1]
    for y in range(y1, y2 + 1):
        for x in range(x1, x2 + 1):
            if (x, y) != (x1, y1): n += 1; recs.append(dict(w, index=n, rect=[x, y, x, y]))


def clear_boulder(files):
    def boulder(rows):
        assert rows[0]['bytes'] == '3178060700' and rows[1]['bytes'] == '2e80', 'Overworld B3 boulder'
        o = rows[0]['offset']; rows[0:1] = [{'offset': o + k, 'op': 0x00, 'bytes': '00'} for k in range(5)]
    set_rows(files, 7, 'C 4', boulder)


def apply_doors(files, plan):
    def arrival(w): return (w['map'], w['x'], w['y'], w['z'], w['arrive_facing'])
    inside = {a: arrival(warp_record(files, *ins[0])) for a, (ins, outs) in DOORS.items()}     # (before any change)
    outside = {a: arrival(warp_record(files, *outs[0])) for a, (ins, outs) in DOORS.items()}
    in_size = {a: size(warp_record(files, *ins[0])) for a, (ins, outs) in DOORS.items()}       # (the doors that land there)
    out_size = {a: size(warp_record(files, *outs[0])) for a, (ins, outs) in DOORS.items()}
    later = []
    for door, area in plan['doors'].items():
        ins, _ = DOORS[door]; _, outs = DOORS[area]
        to = inside[area]
        for way in ins:
            if len(way) == 2:
                w = warp_record(files, *way); w.update(map=to[0], x=to[1], y=to[2], z=to[3], arrive_facing=to[4])
                later.append((way[0], w, in_size[area]))
            else: retarget_op53(files, way[0], way[1], way[2], to[:4])
        back = outside[door]
        for way in outs:
            w = warp_record(files, *way); w.update(map=back[0], x=back[1], y=back[2], z=back[3], arrive_facing=back[4])
            later.append((way[0], w, out_size[door]))
    for m, w, fits in later: split_portal(files, m, w, fits)      # (after: DOORS finds records by index)
    clear_boulder(files)
    for boss, landing in plan['bossWarps'].items():
        to = JESS_HOUSE if landing == 'inoa' else outside[landing]
        for m, key, old in BOSS_WARPS[boss]: retarget_op53(files, m, key, old, to[:4])


# Dungeon Rando in Nightmare mode (user 2026-12-23: "lock nightmares the same way, but where the new entrance is"): the
# dreamers' doors in Inoa are entrances too (alldoors.dungeon_plan: {entrance: what is behind it}, a dungeon's name or a
# dreamer's door square).  The question, the item check and its line go with the nightmare to the door that now leads to
# it, as a program on that door's squares (their door bit off, as Inoa's own); a dreamer's door with a dungeon behind it
# is a plain door.  A nightmare's end, and a dungeon's way out, set him down outside the door he came in by.
DREAM_UNITS = {(5, 33): (('Wendell', 5, [('flag', TARN_BASEMENT)]), ('The twins', 6, [('any', (FIRE_WAND,))])),   # (who, question, needs)
               (12, 33): (('Giles', 9, [('any', FLAILS), ('any', (0x23,))]),),
               (15, 52): (('Bonaire', 7, [('any', (0x23,))]),),
               (46, 52): (('Kline', 11, [('crests', 1)]),),
               (47, 35): (('Elene', 12, [('any', FLAILS), ('any', (0x23,)), ('any', (MERMAN,)), ('any', (0x20,))]),),
               (26, 54): (('Meia', 14, [('any', FLAILS), ('any', (MERMAN,))]),)}
DREAM_INDEX = {'Wendell': 0, 'Bonaire': 1, 'Giles': 2, 'Kline': 3, 'The twins': 4, 'Elene': 5, 'Meia': 6}   # (seedgen.DREAM_ROOMS)
OPEN_ROWS = {(5, 33): SHARED_OPEN, (12, 33): 'a2052c011802a000', (15, 52): 'a205740148031000', (46, 52): 'a2055c0448031000',
             (26, 54): 'a2057c0268031000', (47, 35): 'a205740438023000', (20, 18): 'a205ec012801a000'}   # (the door's open tiles)
AREA_NAMES = {'lars_crypt': "Lars' Crypt", 'tarn_s_manor': "Tarn's Manor", 'coastal_cave': 'Coastal Cave', 'torla_mountain': 'Torla Mountain',
              'ice_manor': 'Ice Manor', 'nava_s_keep': "Nava's Keep", 'coal_mine': 'Coal Mine', 'mimics_cave': "Mimic's Cave",
              (5, 33): "Wendell's and the twins' nightmares", (12, 33): "Giles' nightmare", (15, 52): "Bonaire's nightmare",
              (46, 52): "Kline's nightmare", (47, 35): "Elene's nightmare", (26, 54): "Meia's dream"}


def dungeon_nodes():
    """alldoors.dungeon_plan's doors: {area: (way in, way out, other ways in)} as the door logic names them."""
    import alldoors
    dest = alldoors.the_world()[0].dest; out = {}
    for a, (ins, outs) in DOORS.items():
        maps = {i[0] for i in ins}; first = (ins[0][0], 'W%d' % ins[0][1]); inner = dest[first][0]
        out[a] = (first, (outs[0][0], 'W%d' % outs[0][1]), tuple(sorted(k for k, v in dest.items() if k != first and k[0] in maps and v[0] == inner)))
    return out


class _DreamKit:
    """What Dungeon Rando and All Doors put the nightmares' questions on doors with."""


def dream_kit(files, sword_start, olen=False):
    """After apply_dream_gates / apply_dream_doors (their lines are used)."""
    import alldoors
    house = {sq: int(w[1:]) for sq, w in alldoors.HOUSE_DOORS.items()}
    if olen: house[(20, 18)] = 7
    inoa = files.map(241); lines = files.data(241)['strings']; key_at = {}; warps = {}
    for ev in inoa['events']:
        x, y = ev['rect'][:2]
        if (x, y) in house and ev['rect'] == [x, y, x, y]: key_at[(x, y)] = 'B %d' % (ev['program'] - 128)
    assert set(key_at) == set(house), 'dreamers\' doors'
    for sq, key in key_at.items():                 # (each question's own warp into its nightmare)
        q = None
        for r in inoa['scripts'][key]:
            if r['op'] == 0x0D and r['bytes'][4:] == '01': q = int(r['bytes'][2:4], 16) & 0x7F
            elif r['op'] == 0x53 and q is not None: warps[q] = r['bytes']; q = None
    def refusal(who): return max((k for k, t in lines.items() if t and re.sub(r'\\N|\\A', ' ', t).startswith(who + (' are lost' if who == 'The twins' else ' is lost'))), key=int)
    def needs(who, need): return ([('any', tuple(SWORDS.values()))] + need) if who == 'Bonaire' and not sword_start else need
    def line(m, k):                                # (the line's number in map m: Inoa's own, or a copy of it in a free one)
        if m == 241: return int(k)
        strings = files.data(m)['strings']
        used = {int(r['bytes'][2:4], 16) & 0x7F for rows in files.map(m)['scripts'].values() for r in rows if r['op'] == 0x0D}
        n = next(n for n in sorted(strings, key=int, reverse=True) if int(n) not in used and strings[n] in ('', '#Disuse'))
        strings[n] = lines[str(k)]; files.__dict__.setdefault('new_lines', {})[(m, int(n))] = ('inoa', int(k)); return int(n)
    def program(doc, rows, m, box, units):
        code, fix, labels = [], [], {}
        def add(b, target=None, at=1):
            if target is not None: fix.append((len(code), target, at))
            code.append(bytearray(b))
        labels['wait'] = 0; add(b'\x00'); add(bytes((0x3B, box[0], box[2], box[1], box[3], 0, 255))); add(b'\x04\x00\x00', 'off')
        add(b'\x6e'); add(b'\x04\x00\x00', 'wait'); add(bytes.fromhex('2f001000')); add(b'\x04\x00\x00', 'wait')
        add(b'\x10'); add(b'\x1a\x00')
        for n, (who, q, need) in enumerate(units):
            no = line(m, refusal(who)) if need else 0   # (Olen's nightmare asks for nothing)
            if need: rows.append({'offset': rows[0]['offset'], 'op': 0x0D, 'bytes': '0d%02x00' % (0x80 | no)})   # (taken)
            ask = line(m, q); rows.append({'offset': rows[0]['offset'], 'op': 0x0D, 'bytes': '0d%02x01' % (0x80 | ask)})
            emit_need(add, labels, code, needs(who, need), f'refused{n}', f'g{n}')
            for b in ('06de83', '0d%02x01' % (0x80 | ask), '5004', '36de83', '06de83', '44', '51', '39'): add(bytes.fromhex(b))
            add(b'\x04\x00\x00', f'no{n}'); add(b'\x11'); add(bytes.fromhex(warps[q])); add(b'\xff')
            labels[f'refused{n}'] = len(code)
            if need: add(bytes((0x0D, 0x80 | no, 0x00))); add(b'\x39')
            labels[f'no{n}'] = len(code)
        add(b'\x11'); labels['release'] = len(code); add(b'\x00'); add(bytes.fromhex('2f001000'))
        add(b'\x03\x00\x00', 'release'); add(b'\x02\x00\x00', 'wait'); labels['off'] = len(code); add(b'\xff')
        put_program(doc, rows, code, fix, labels)
    def opener(sq, units):                         # (the door's open tiles: at once for a dungeon, else once one of its nightmares can be entered)
        if sq not in OPEN_ROWS: return
        rows = next(rows for rows in inoa['scripts'].values() if any(r['bytes'] == OPEN_ROWS[sq] for r in rows))
        code, fix, labels = [], [], {}
        def add(b, target=None, at=1):
            if target is not None: fix.append((len(code), target, at))
            code.append(bytearray(b))
        labels['loop'] = 0
        for n, (who, q, need) in enumerate(units):
            emit_need(add, labels, code, needs(who, need), f'not{n}', f'o{n}'); add(b'\x02\x00\x00', 'open'); labels[f'not{n}'] = len(code)
        if units: add(b'\x00'); add(b'\x02\x00\x00', 'loop')
        labels['open'] = len(code); add(bytes.fromhex(OPEN_ROWS[sq])); add(b'\xff')
        put_program(inoa, rows, code, fix, labels)
    def door_bit(m, rect, on):
        doc = files.map(m)
        for y in range(rect[1], rect[3] + 1):
            for x in range(rect[0], rect[2] + 1):
                cell = doc['cells'][y * doc['width'] + x]; cell[1] = cell[1] | 0x80 if on else cell[1] & ~0x80
    mine = set()
    def ask(m, rect, units):                       # (the question on a door of any map)
        doc = files.map(m); door_bit(m, rect, False)
        assert m == 241 or not any('de83' in r['bytes'] for k, rows in doc['scripts'].items() for r in rows if (m, k) not in mine), ('flag 0x3DE in use', m)
        n = 1 + max([0] + [int(k[2:]) for k in doc['scripts'] if k.startswith('B ')] + [ev['program'] - 128 for ev in doc['events']])
        mine.add((m, 'B %d' % n)); top = max((r['offset'] + len(r['bytes']) // 2 for rows in doc['scripts'].values() for r in rows), default=0) + 16
        rows = doc['scripts']['B %d' % n] = [{'offset': top, 'op': 0xFF, 'bytes': 'ff'}]
        program(doc, rows, m, rect, units); doc['events'].append({'rect': rect, 'program': 128 + n})
    def plain(e):                                  # (a dreamer's door, a plain door again)
        put_program(inoa, inoa['scripts'][key_at[e]], [bytearray(b'\xff')], [], {}); opener(e, ()); door_bit(241, e + e, True)
        if e == (46, 52):                          # (Kline's house shuts its door as Inoa loads: it opens it instead)
            set_rows(files, 241, next(k for k, rows in inoa['scripts'].items() if any(r['bytes'] == '552e340080' for r in rows)),
                     lambda rows: [r.update(op=0x54, bytes='542e340080') for r in rows if r['bytes'] == '552e340080'])
    k = _DreamKit(); k.house, k.key_at, k.ask, k.plain, k.opener, k.program, k.door_bit, k.inoa = house, key_at, ask, plain, opener, program, door_bit, inoa
    return k


def apply_dream_weave(files, layout, sword_start=True, olen=True):
    """All Doors in Nightmare mode (HARD RULE, user 2026-12-23: "ALL DOOR MEANS ALL DOOR"): the nightmares are behind the
    doors the shuffle paired them with (layout 'units'), each with its question, item check and line there; the houses the
    dream layer shut are open again, their doors shuffled as any other.  After alldoors.apply.  Returns {nightmare's index:
    [map, x, y, z]}: outside its door, where its end sets him down."""
    kit = dream_kit(files, sword_start, olen); one = {}
    for us in DREAM_UNITS.values():
        for u in us: one[u[0]] = u
    one['Olen'] = ('Olen', 15, [])
    at = {}; ends = {}
    for u in layout['units'].values():
        at[u['at']] = one[u['who']]; ends[u['index']] = list(u['outside'])
    for sq, w in sorted(kit.house.items()):
        u = at.pop((241, 'W%d' % w), None)
        if u is None: kit.plain(sq)
        else: kit.program(kit.inoa, kit.inoa['scripts'][kit.key_at[sq]], 241, sq + sq, (u,)); kit.opener(sq, (u,))
    stock = json.loads((files.stock / 'maps/241/map.json').read_text(encoding='utf-8'))
    for r in list(files.doc('maps/241/warps.json')):   # (the other doors the dream layer shut: as the game has them)
        x1, y1, x2, y2 = r['rect']
        if (x1, y1) in kit.house or (241, 'W%d' % r['index']) in alldoors_shut(): continue
        for y in range(y1, y2 + 1):
            for x in range(x1, x2 + 1):
                c, o = (d['cells'][y * d['width'] + x] for d in (kit.inoa, stock)); c[0] |= o[0] & 4; c[1] |= o[1] & 0x80
    for (m, w), u in sorted(at.items()): kit.ask(m, list(warp_record(files, m, int(w[1:]))['rect']), (u,))
    return ends


def alldoors_shut():
    import alldoors
    return alldoors.SHUT


def apply_dungeon_swap(files, at, sword_start=True):
    """at: {entrance: what is behind it}.  After apply_dream_gates / apply_dream_doors (their lines are used).
    Returns {nightmare's index: [map, x, y, z]}: where the moved ones' ends set him down."""
    def arrival(w): return (w['map'], w['x'], w['y'], w['z'], w['arrive_facing'])
    kit = dream_kit(files, sword_start); house = kit.house
    inside = {a: arrival(warp_record(files, *v[0][0])) for a, v in DOORS.items()}              # (all read before any change)
    in_size = {a: size(warp_record(files, *v[0][0])) for a, v in DOORS.items()}
    outside = {a: arrival(warp_record(files, *v[1][0])) for a, v in DOORS.items()}
    out_size = {a: size(warp_record(files, *v[1][0])) for a, v in DOORS.items()}
    outside.update({sq: (241, sq[0], sq[1] + 1, 0, 0) for sq in house}); out_size.update(dict.fromkeys(house, (1, 1)))
    later = []; ends = {}
    for e, c in at.items():
        if e == c: continue
        ins = [w for w in DOORS[e][0]] if e in DOORS else [(241, house[e])]
        if c in DOORS:
            for w in ins:
                if len(w) == 2:
                    r = warp_record(files, *w); to = inside[c]
                    r.update(map=to[0], x=to[1], y=to[2], z=to[3], arrive_facing=to[4]); later.append((w[0], r, in_size[c]))
                else: retarget_op53(files, w[0], w[1], w[2], inside[c][:4])
            for w in DOORS[c][1]:
                r = warp_record(files, *w); to = outside[e]
                r.update(map=to[0], x=to[1], y=to[2], z=to[3], arrive_facing=to[4]); later.append((w[0], r, out_size[e]))
            if e in house: kit.plain(e)
            continue
        units = DREAM_UNITS[c]
        for who, _, _ in units: ends[DREAM_INDEX[who]] = list(outside[e][:4])
        if e in house: kit.program(kit.inoa, kit.inoa['scripts'][kit.key_at[e]], 241, e + e, units); kit.opener(e, units); continue
        for w in ins:
            assert len(w) == 2, ('a scene cannot ask', e)
            kit.ask(w[0], list(warp_record(files, *w)['rect']), units)
    for m, w, fits in later: split_portal(files, m, w, fits)
    torla = next(e for e, c in at.items() if c == 'torla_mountain')
    if torla != 'torla_mountain':                  # (Wilda's end: outside the door Torla Mountain is behind)
        for m, key, old in BOSS_WARPS['wilda']: retarget_op53(files, m, key, old, outside[torla][:4])
    clear_boulder(files)
    return ends


# ---------------------------------------------------------------- build --
def layers_for(gs):
    names = ['base']
    if gs.get('lakeShrineEarly'): names.append('lake')
    if gs.get('armorStrength') in ('half', 'quarter'): names.append('armor_' + gs['armorStrength'])
    if gs.get('removeArmor'): names.append('no_armor')
    if gs.get('dreamDungeonMode'):
        names.append(('dream_cut' if gs.get('removeDreamCutscenes') else 'dream') + ('_olen' if gs.get('olenDream') else ''))
    return names


def chest_names(stock, names):
    """{collection flag: "Player's Item"}: an other player's item in a chest, from the exported records."""
    T = tables(); out = {}
    for loc, text in names.items():
        for p in T['places'].get(loc, {}).get('address', ()):
            if p['kind'] == 'entity':
                doc = json.loads((Path(stock) / f"maps/{p['map']:03d}/map.json").read_text(encoding='utf-8'))
                out[str(doc['entities'][p['index']]['collection_flag'])] = text
    return out


def apply_random(files, spoiler, T, stock, out, colours, chance=100, sat=100, boss_spawns='default'):
    """Random enemies and stats: what gs asks for; {map: {sprite: donor}} for the folders to bring in."""
    import enemies
    gs = spoiler['gameSettings']; seed = permalink_seed(spoiler['permalink']); folders = {}
    mode = gs.get('enemyRandomization', 'off')
    files.block_size = {rel: len(b) for rel, b in files.raw.items()}
    if mode and mode != 'off':
        folders, changes = enemies.apply_enemies(files, Path(stock), T, seed, mode)
        spoiler['enemies'] = enemies.spoiler_lines(T, changes)      # (what this build placed: more than the exe's own list)
        if boss_spawns == 'random':                                   # (Enemies > Boss spawns)
            enemies.boss_spawns(files, Path(stock), T, seed, mode, changes, folders)
        grown_maps(files, stock)
    stats = gs.get('randomStats', 'off')
    if stats and stats != 'off':
        types = sum(b for n, b in (('hp', 1), ('atk', 2), ('spd', 4)) if n in gs.get('statTypes', ()))
        roll = enemies.rolls(T, stats, seed, gs.get('statChanges') == 'buffs', chance)
        bosses = set(T['stat_bosses']) | {int(k) for k in T['boss_owner']}
        roll = {e: v for e, v in roll.items() if e in bosses}             # (bosses: one roll for the type;
        rolled = enemies.instance_rolls(files, T, seed, stats, gs.get('statChanges') == 'buffs', chance, types)   # enemies: each its own)
        speeds = enemies.stat_speeds(stats, gs.get('statChanges') == 'buffs', types)
        files.instance_make = enemies.instance_folders(files, Path(stock), Path(out), T, seed, rolled, colours, folders, speeds, sat / 100)
        files.stats = {'chance': chance, 'buffs': gs.get('statChanges') == 'buffs', 'types': types, 'colours': colours in ('changed', 'random'),
                       'chosen': sorted(enemies.stat_chosen(T)) if stats in ('enemies', 'both') else [],
                       'murgg': [list(enemies.MURGG_SCENE_MAPS), list(enemies.MURGG_TYPES)]}   # (seed.json: the spawned enemies' rolls)
        spoiler['buffedEnemies'] = sorted(f"Map {m} #{i} {T['names'].get(str(c), c)} {p}%" for m, i, c, p in rolled)
        enemies.apply_balance(files, T, roll, types)
        if types & 4: enemies.apply_speed(files, Path(stock), T, roll, range(483), folders)
        if colours in ('changed', 'random'):
            enemies.apply_colours(files, Path(stock), T, roll, seed, colours == 'random', folders, Path(out), sat / 100)
            grown_maps(files, stock)
        if stats in ('enemies', 'both'):
            enemies.clone_headers(files, Path(stock), T, enemies.stat_speeds(stats, gs.get('statChanges') == 'buffs', types))
            grown_maps(files, stock)
    return folders


def grown_maps(files, stock):
    """A map's block on the disc is what its load pause reads.  Each patch that grows a block writes it back in whole
    sectors, so each step here rounds up what that step added (the edits' own growth is in their map_sizes)."""
    for rel, new in list(files.raw.items()):
        if not rel.endswith('sprite_info.bin'): continue
        m = int(rel.split('/')[1])
        last = files.block_size.get(rel)
        if last is None: last = (Path(stock) / rel).stat().st_size
        files.block_size[rel] = len(new)
        grew = len(new) - last + files.texture_growth.pop(m, 0)
        if not grew: continue
        sizes = files.doc('maps/map_sizes.json')
        if str(m) in sizes: sizes[str(m)] = -(-(sizes[str(m)] + grew) // 2048) * 2048


SKIP_LAST_DUNGEON = ((0xD3B2, 7), (0xD3C1, 7), (0xD3C2, 0), (0xD3C2, 6), (0xD3B3, 2), (0xD3B3, 3), (0xD3B3, 4), (0xD3B3, 5),
                     (0xD3B3, 6), (0xD3B3, 7), (0xD3B4, 0), (0xD3B4, 1))   # (GameData::apply_options: gates, buttons, scenes, seals)


def new_game(files, spoiler, seed, items):
    """PatchNewGame's preset values: starting HP / MP / Gilders, the items owned at start (the 0x80 bit of each
    item's second info record, EXE 0xA85EA + id * 8 = exe_data 0xA7DEA + id * 8), and without skipLastDungeon
    (nor an early Lake Shrine) none of the Lake Shrine starting flags."""
    gs = spoiler['gameSettings']
    for k, g in (('hp', 'startingHealth'), ('mp', 'startingMana'), ('gold', 'startingGold')):
        if g in gs: seed[k] = gs[g]
    owned = set(spoiler.get('randomizerSettings', {}).get('startingInventory', ('Dagger', 'Cloth Armor', 'Short Boots')))
    exe = None
    for i, x in enumerate(items[1:], 1):
        at = 0xA7DEA + i * 8
        if exe is None: exe = files.bin('exe_data.bin')
        if at >= len(exe): break
        v = exe[at] & 0x7F | (0x80 if x['name'] in owned else 0)
        if v != exe[at]: exe[at] = v
    if not gs.get('skipLastDungeon', True) and not gs.get('lakeShrineEarly'):
        writes = {a: v for a, v in seed['writes']}
        for off, bit in SKIP_LAST_DUNGEON:
            a = 0x801D0000 + (off & ~1)
            if a in writes: writes[a] &= ~(1 << (bit + 8 * (off & 1)))
        seed['writes'] = [[a, v] for a, v in writes.items() if v]


SHOP_MODEL, SHOP_ITEMS = 113, range(31, 120)


def _stream(gi, base, rel):
    """One direction's frame stream (5-byte frames while bit 7 is set, then the end code), as the extractor reads it."""
    if rel < 0:
        if rel == -1: return None
        raise ValueError('negative stream offset')
    p = base + rel; frames = []
    while True:
        b = gi[p]
        if b & 0x80:
            frames.append((b, struct.unpack_from('<h', gi, p + 1)[0], struct.unpack_from('<H', gi, p + 3)[0])); p += 5; continue
        end = gi[p:p + 2] if b == 0 else gi[p:p + 1]
        if not frames: raise ValueError('empty stream')
        if end == b'\x01': return frames, 'loop', None
        if len(end) == 2 and end[0] == 0: return (frames, 'hold', None) if end[1] & 128 else (frames, 'change', end[1])
        if len(end) == 1 and 1 < end[0] < 128: return frames, 'change', 0
        return frames, 'unknown', None


def _sets(gi, sets_off, streams_off):
    """A sprite's animation sets (14 bytes each) and the 8 the game can read past them (remake_overflow_anims)."""
    count = (streams_off - sets_off) // 14; out = []
    for i in range(count + 8):
        o = sets_off + i * 14
        if o + 14 > len(gi): break
        dirs = struct.unpack_from('<4h', gi, o); speed = struct.unpack_from('<H', gi, o + 8)[0]; unk, flags, sfx, accel = gi[o + 10:o + 14]
        st = []
        for d in dirs:
            try: st.append(_stream(gi, streams_off, d))
            except (ValueError, IndexError): st.append(None)
        if i >= count and all(s is None for s in st): break
        z = (flags << 8) | unk; z -= 0x10000 if z & 0x8000 else 0
        out.append((i, i >= count, speed, st, {'z_force': z, 'set_flags': flags, 'sfx': sfx + (0x100 if flags & 0x20 else 0), 'accel': accel & 15, 'anim_flags': accel}))
    return out


def shop_items(files, stock):
    """PatchNewGame's copy of a shop item's animation sets and streams (header +0, +4: sprite 113's) into every item
    object's header (sprites 31-119): items no shop sells can then be carried as shop items are.  The game does it
    in RAM (seedgen.after_flags_reset); the remake animates sprites from animations.json, so each item's is made
    again with those sets, its own pictures (frame table, header +0xC) and its own boxes (collision area, +8)."""
    gi = (Path(stock) / 'sprites/global_info.bin').read_bytes()
    u32 = lambda o: struct.unpack_from('<I', gi, o)[0]
    tab = u32(0xC); h = u32(tab + 4 * SHOP_MODEL); model = (u32(h), u32(h + 4))
    sets = _sets(gi, *model)
    for c in SHOP_ITEMS:
        v = u32(tab + 4 * c)
        if v in (0, 0xFFFFFFFF) or (u32(v), u32(v + 4)) == model: continue
        rel = f'sprites/global/{c:03d}/animations.json'
        if not (Path(stock) / rel).exists(): continue
        meta = files.doc(rel)
        own = {fr['image']: (fr['left'], fr['top'], fr['sort']) for a in meta['animations'] for d in a['directions'] if d for fr in d['frames'] if fr['image'] is not None}
        anims = []
        for i, overflow, speed, st, tail in sets:
            a = {'index': i, 'speed': speed, 'directions': []}
            if overflow: a['overflow'] = True
            for s in st:
                if s is None: a['directions'].append(None); continue
                frames = []
                for b, col, key in s[0]:
                    left, top, sort = own.get(key, (0, 0, 0))
                    frames.append({'image': key if key in own else None, 'left': left, 'top': top, 'ticks': max(1, b & 127), 'collision': col, 'sort': sort})
                a['directions'].append({'frames': frames, 'end': s[1], 'next': s[2]})
            a.update(tail); anims.append(a)
        meta['animations'] = anims
        coll = u32(v + 8)
        raws = sorted({fr['collision'] for a in anims for d in a['directions'] if d for fr in d['frames'] if fr['collision'] not in (-1, None, 0xFFFF)})
        meta['boxes'] = {str(r): list(struct.unpack_from('<3b3B', gi, coll + r)) for r in raws}


SHOP_RESTOCK = {"Naomi's Shop: Item #4": 0x2C4, "Naomi's Shop: Item #5": 0x7EF}      # (a one-time slot's own sold flag, cleared for Can repurchase all)
MERRICK_TABLE = ((15, 0x599), (25, 0x59B), (35, 0x59D), (45, 0x59F))   # (the trades his table's entity 17 stands for)


def shop_slots(files, T, spoiler, items, mode):
    """seed.json 'shop' (seedgen.shop_given / on_spawn / shop_map): Naomi's and Lurvy's slots that sell (their
    display entity, the offset of their script's give row in the seed's map.json - the VM's position there -,
    repeatable or not) and Item > Shop Restock; 'merrick_table': (flag, sprite) for Merrick's table, trade by trade."""
    src = {s['name']: s for s in json.loads((HERE / 'item_source.json').read_text(encoding='utf-8'))}
    slots = []
    for name, e in T['places'].items():
        if not name.startswith(("Naomi's Shop: Item #", "Lurvy's Shop: Item #")): continue
        a = e['address'][0]; at = a['offset'] + a['byte']
        rows = files.map(a['map'])['scripts'][a['script']]
        give = next(r['offset'] for r in rows if r['offset'] <= at < r['offset'] + len(r['bytes']) // 2)
        slots.append({'name': name, 'map': a['map'], 'entity': e['spriteAddress'][0]['index'], 'give': give,
                      'repeatable': bool(src.get(name, {}).get('forbidPreciousItems')), 'restock': SHOP_RESTOCK.get(name),
                      'restock_maps': [298, 302] if name == "Naomi's Shop: Item #4" else []})   # (Naomi's shop later: the same flag 0x2C4)
    slots.sort(key=lambda s: s['name'])
    placed = source_items(spoiler, items); ids = {x['name']: i for i, x in enumerate(items)}
    table = []
    for falcons, flag in MERRICK_TABLE:
        item = next((v for k, v in placed.items() if k.startswith(f"Merrick's Shop: Item traded for {falcons} Gilded Falcons")), None)
        if item is not None: table.append([flag, (look(items, ids.get(item, 0)) + 0x1E) & 255])
    return {'mode': mode, 'slots': slots}, table


def link_folders(folders, stock, out):
    """A sprite brought in from another map: its folder is a junction to that map's (real, with links, when the
    seed changed a file in it)."""
    import _winapi, os
    stock, out = Path(stock), Path(out)
    for m, cats in folders.items():
        for cat, donor in cats.items():
            src = stock / f'maps/{donor:03d}/sprites/{cat}'; t = out / f'maps/{m:03d}/sprites/{cat}'
            if not src.exists(): continue
            if t.exists():
                packed = (src / '_pack.bin').exists()
                for e in src.iterdir():
                    if not (t / e.name).exists() and not (packed and e.suffix == '.png' and e.name[0].isdigit()): os.link(e, t / e.name)
            else:
                t.parent.mkdir(parents=True, exist_ok=True); _winapi.CreateJunction(str(src), str(t))


def changed_strings(files):
    """{(map, string): line} of every US map string the build changed or added."""
    out = {}
    for rel, d in files.docs.items():
        if not (rel.startswith('maps/') and rel.endswith('/data.json')) or 'strings' not in d: continue
        old = json.loads((files.stock / rel).read_text(encoding='utf-8')).get('strings', {})
        for k, v in d['strings'].items():
            if old.get(k) != v: out[(int(rel[5:8]), int(k))] = v
    return out


def apply_languages(files, spoiler, T, items):
    """The randomizer's lines in every Dialogue & font language (lang_text.py, user 2026-11-07)."""
    import lang_text
    lang_text.apply(files, spoiler, T, items, source_items(spoiler, items), {x['name']: x.get('goldValue', 0) for x in items},
                    format_text, changed_strings(files), getattr(files, 'new_lines', {}))


def build(args, stock, out, say=lambda t, p=None: None):
    """Writes the seed's changed files into out; returns (spoiler, seed dict).  say(text, percent): the menu's
    loading bar (the percents: each step's share of a seed's time, timed 2026-11-09; Finishing is the worker's)."""
    global FOREIGN_NAMES                                       # (ARCHIPELAGO: --foreign-names=file - {source: "Player's Item"},
    fn = next((a.split('=', 1)[1] for a in args if a.startswith('--foreign-names=')), None)   #  the shops' texts name it, user 2026-12-22)
    FOREIGN_NAMES = json.loads(Path(fn).read_text(encoding='utf-8')) if fn else {}
    old_twins = '--twins=crests' in args; set_twins(old_twins)   # (an older Archipelago patch: seedgen.worker)
    args = [a for a in args if not a.startswith(('--foreign-names=', '--twins='))]
    layout = swap = None
    with tempfile.TemporaryDirectory() as work:
        say('Randomizing the world', 0)
        fixed = any(a.startswith('--permalink=') or a == '--preset=_shared' for a in args)
        def lake_ok(sp):                               # (early Lake Shrine: exactly one item left for the archery chest - a placement
            try: source_items(sp); return True         #  with none left over was seen twice in 2026-12-21's tests: another placement)
            except RuntimeError: return False
        def by_nava(sp, f):                            # (what f proves holds with Nava asking for a blade, where he does)
            import alldoors
            with alldoors.nava_blade(nava_asks_blade(sp, args)): return f()
        if '--doors=A' in args and not fixed:          # (All Doors: only a placement the original doors beat - checked as the runs come in)
            import alldoors
            spoiler = run_logic(args, work, accept=lambda sp: lake_ok(sp) and alldoors.beatable_unshuffled(sp, full=True))
        elif '--doors=Y' in args and '--mode=nightmare' in args:   # (Dungeon Rando with nightmares: placed with the game's own doors,
            import alldoors                                #  shuffled by alldoors.dungeon_plan, user 2026-12-23)
            own = ['--doors=N' if a == '--doors=Y' else a for a in args]
            try:
                spoiler = run_logic(own, work, accept=None if fixed else lambda sp: lake_ok(sp) and nava_asks_blade(sp, args) and by_nava(sp, lambda: alldoors.beatable_unshuffled(sp, full=True)))
                say('Shuffling the dungeons', 7)
                swap = by_nava(spoiler, lambda: alldoors.dungeon_plan(spoiler, spoiler['permalink'], dungeon_nodes(), say))
            except RuntimeError as x:                      # (a code from before: the randomizer's own dungeon shuffle, as it was made)
                if not fixed or 'conflict' not in str(x): raise
                spoiler = run_logic(args, work)
        else: spoiler = run_logic(args, work, accept=None if fixed else lambda sp: lake_ok(sp) and nava_asks_blade(sp, args))   # (no blade to start with: one outside Nava's Keep)
        if '--doors=A' in args:                    # (All Doors: a placement the door logic cannot prove is made again)
            import alldoors
            fixed = any(a.startswith('--permalink=') or a == '--preset=_shared' for a in args)
            # (2026-11-12, user: seeds must always generate) a placement the door logic cannot play through with the
            # original doors is made again; a shuffle that stops improving too (7 placements), then the 8th's plan()
            # grows a layout from the original one, which never fails on such a placement
            # (user 2026-12-01: 'all doors resets over and over') one placement the original doors already prove (grow()'s
            # own test), then one search: a shuffle that stops improving grows a layout from the original one for that same
            # placement at once - no new world is made 7 more times
            say('Shuffling every door', 5)
            layout = alldoors.plan(spoiler, spoiler.get('permalink') or spoiler.get('hashSentence'), tries=200,   # (a seed code: the same search as its maker's, so the same doors)
                                   say=say, last=True)
    vesselless(spoiler)
    say('Writing the seed', 30 if layout is not None else 7)
    gs = spoiler['gameSettings']; T = tables(); E = edits()
    prices = spoiler.get('randomizerSettings', {}).get('itemGilderValues', {})     # (Shop prices: the shops' prices and texts)
    items = [dict(x, goldValue=prices.get(x['name'], x.get('goldValue', 0))) for x in json.loads((HERE / 'item.json').read_text(encoding='utf-8'))]
    files = Files(stock); seed = {}
    for name in layers_for(gs):
        layer = E[name]; apply_layer(files, layer); seed.update(layer.get('seed', {}))
        w = layer.get('writes')
        if w: seed['writes'] = [x for x in seed['writes'] if x not in w['drop']] + w['add']
    seed['balance'] = 'us' if '--balance=us' in args else 'jp'   # (Enemies > Balance: the layers' records are JP; US & EU: the disc's)
    if seed['balance'] == 'us': files.docs['balance.json'] = json.loads((Path(stock) / 'balance.json').read_text(encoding='utf-8'))
    say('Writing the seed', 33 if layout is not None else 10)
    new_game(files, spoiler, seed, items)
    upgrade_pictures(files, items)
    if any(x.startswith('--placements=') for x in args): ap_picture(files, items)
    shop_items(files, stock)
    if any(k.startswith(NAOMI_ARMOR) for k in source_items(spoiler, items)):    # (Naomi's armor slot: placed only by a logic / patch that has it)
        naomi_armor_slot(files, T); naomi_armor_text(T, source_items(spoiler, items))
    apply_placements(files, spoiler, T, items)
    apply_tarn_table(files)
    apply_lurvy_door(files)
    apply_text(files, spoiler, T, items)
    apply_story_edits(files, nava_sword=nava_asks_blade(spoiler, args))
    apply_lake_gate(files, bool(spoiler['gameSettings'].get('lakeShrineEarly')))
    apply_map_edits(files)
    apply_crypt_door(files)
    apply_thorn_landing(files)
    if layout is not None: open_grave(files); open_story_walls(files); light_portals(files)
    if spoiler.get('doors'): apply_doors(files, spoiler['doors'])
    if layout is not None:                                     # (Random Door & Warps: All Doors - alldoors.py)
        alldoors.apply(files, layout, warp_record, split_portal, size, retarget_row53)
        named = lambda e: ("%s nightmare" % (layout['units'][e]['who'] + ("'" if layout['units'][e]['who'].endswith('s') else "'s"))) if e in layout['units'] else '%d:%s' % e
        spoiler['allDoors'] = sorted('%s -> %s' % (named(a), named(b)) for a, b in layout['to'].items())
        spoiler['allDoorsOneWay'] = sorted('%d:%s => %d:%s' % (a[0], a[1], b[0], b[1]) for a, b in layout.get('fall', {}).items())
        spoiler['allDoorsKept'] = [named(e) for e in layout.get('kept', [])]       # (original pair: a one-sided door)
        spoiler['allDoorsStrandingKept'] = ['%d:%s -> %d:%s' % (a + b) for a, b in layout.get('stranding_kept', [])]
    def nirude_exit(rows):                         # (2026-12-09, user: the lair's doors "should never close") the boss
        for r in rows:                             # room's way out, when still to Overworld E1 (25,40), loads 439 - the
            if r['bytes'][:12] == '531100192800':  # copy with them - at the height the scene's own warp uses (z 37);
                r['bytes'] = '53b701192825' + r['bytes'][12:]   # op 53 loads its map as is, not through the door table
    set_rows(files, 324, 'B 1', nirude_exit)
    if gs.get('removeDreamCutscenes'): apply_meia_memories(files, not gs.get('dreamDungeonMode'))
    if spoiler['gameSettings'].get('dreamDungeonMode'):
        apply_dream_hints(files, spoiler)
        elene_no_long_boots(files); apply_dream_gates(files); apply_dream_doors(files, sword_start=starts_with_sword(spoiler))    # (All Doors, user 2026-12-01: the dream doors ask and check items as in Nightmare mode)
        if layout is not None:                                 # (the nightmares' locks at their new doors, their ends outside them)
            seed['dream_exits'] = {str(k): v for k, v in apply_dream_weave(files, layout, starts_with_sword(spoiler), bool(spoiler['gameSettings'].get('olenDream'))).items()}
    if swap is not None:
        seed['dream_exits'] = {str(k): v for k, v in apply_dungeon_swap(files, swap, starts_with_sword(spoiler)).items()}
        spoiler['dungeonDoors'] = {AREA_NAMES[e] + ' entrance' if e in DOORS else re.match(r"\w+'s?", AREA_NAMES[e]).group() + ' door (Inoa)': AREA_NAMES[c]
                                   for e, c in swap.items()}
    if spoiler['gameSettings'].get('dreamDungeonMode') and '--twin-puzzles=Y' in args:
        spoiler['twinPuzzles'] = apply_twin_puzzles(files, permalink_seed(spoiler['permalink']))
    colours = next((a.split('=', 1)[1] for a in args if a.startswith('--stat-colors=')), 'no-change')
    chance = int(next((a.split('=', 1)[1] for a in args if a.startswith('--stat-chance=')), '100'))   # (Enemies > Stat chance)
    say('Writing the seed', 35 if layout is not None else 20)
    sat = int(next((a.split('=', 1)[1] for a in args if a.startswith('--palette-saturation=')), '100'))   # (Enemies > Palette Saturation)
    seed['palette_saturation'] = sat
    spawns = next((a.split('=', 1)[1] for a in args if a.startswith('--boss-spawns=')), 'default')   # (Enemies > Boss spawns)
    folders = apply_random(files, spoiler, T, stock, out, colours, chance, sat, spawns)
    if getattr(files, 'stats', None): seed['stats'] = files.stats
    if spawns == 'random': seed['bosses'] = sorted(set(T['stat_bosses']) | {int(k) for k in T['boss_owner']} | set(T['boss_owner'].values()))
    say('Writing the seed', 55 if layout is not None else 50)
    for m, cats in getattr(files, 'map_folders', {}).items(): folders.setdefault(m, {}).update(cats)
    apply_languages(files, spoiler, T, items)
    say('Writing the seed', 57 if layout is not None else 53)
    files.write(out)
    say('Writing the seed', 63 if layout is not None else 60)
    link_folders(folders, stock, out)
    if getattr(files, 'instance_make', None): seed['variants'] = files.instance_make() or {}   # (each rolled enemy's own pictures; a map's shared one: its path)
    seed['donors'] = {str(m): sorted(set(cats.values())) for m, cats in folders.items() if cats}   # (their sounds: sound_system.resolve)
    seed.update(foreign={}, name=spoiler['hashSentence'], progressive=gs.get('progressiveItems'), split_boots=gs.get('splitBootsEffects'), dreams=gs.get('dreamDungeonMode'),
                instant_text=gs.get('instantText'), archipelago=False, vessel_heal='--vessel-heal=N' not in args, sluice_warp='--sluice-warp=Y' in args)
    on = next((a.split('=', 1)[1].split(',') for a in args if a.startswith('--drops=')), ('healing', 'magic', 'money'))
    seed['drops'] = {k: k in on for k in ('healing', 'magic', 'money')}
    inv = spoiler.get('randomizerSettings', {}).get('startingInventory', [])
    weapons = [x for x in inv if x in START_WEAPONS['random'] + START_WEAPONS['sfb'] and x != 'Dagger'] or ['Dagger']
    seed['weapon_group'] = next((x.get('slot', 1) for x in items if x['name'] == weapons[0]), 1)   # (new game equips it)
    seed['boss_resist'] = '--boss-resist=Y' in args            # (Late Game Boss Resistance: Adjusted, combat.seed_adjust)
    seed['weapon_balance'] = '--weapon-balance=Y' in args      # (Preset > Weapon Balance: Adjusted, seedgen.weapon_power / weapon_hit)
    shop = next((a.split('=', 1)[1] for a in args if a.startswith('--shop=')), 'consume')
    seed['shop'], seed['merrick_table'] = shop_slots(files, T, spoiler, items, shop)
    return spoiler, seed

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


def run_logic(args, work):
    """Placements, hints and settings: the randomizer's --only-logic reads no game file."""
    work = Path(work); shutil.copytree(HERE / 'presets', work / 'presets', dirs_exist_ok=True)
    r = subprocess.run([str(HERE / 'alundra-randomizer.exe'), '--pause=false', '--only-logic', *args, '--outputlog=spoiler.json'], cwd=str(work),
                       creationflags=NO_WINDOW, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, errors='replace')
    if r.returncode != 0: raise RuntimeError(r.stdout[-400:])
    return json.loads((work / 'spoiler.json').read_text(encoding='utf-8'))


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
        out = Path(out)
        for rel, d in self.docs.items():
            f = out / rel; f.parent.mkdir(parents=True, exist_ok=True)
            f.write_text(json.dumps(d, separators=(',', ':')), encoding='utf-8')
        for rel, d in self.raw.items():
            f = out / rel; f.parent.mkdir(parents=True, exist_ok=True)
            f.write_bytes(d)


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
    files.info(p['map'])[p['rel']:p['rel'] + size] = new


def poke_entity(files, p, set_bytes):
    info = files.info(p['map'])
    for at, v in set_bytes: info[p['rel'] + at] = v
    first = struct.unpack_from('<I', info, 0)[0]
    rec = (p['rel'] - first) // 20
    entity_from_record(files.map(p['map'])['entities'][rec], info[first + rec * 20:first + rec * 20 + 20])


ARCHERY = 'Lake Shrine Interior (1F): Chest inside archery trial with 9 orbs'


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
    left.subtract(Counter(placed.values()))
    rest = [i for i, n in left.items() for _ in range(n) if n > 0 and not i.endswith(' Crest')]
    if len(rest) != 1: raise RuntimeError(f'Lake Shrine archery chest: {sorted(rest)} left over')
    placed[ARCHERY] = rest[0]
    return placed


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
            poke_entity(files, p, ([(k, 0) for k in range(4, 14)] if i == 0 else []) + [(0, (i + 0x1E) & 255)])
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


def apply_text(files, spoiler, T, items):
    placed = source_items(spoiler, items); gold = {x['name']: x.get('goldValue', 0) for x in items}
    hints = {T['hint_ids'][k]: v for k, v in spoiler.get('hints', {}).items() if k in T['hint_ids']}
    def part(p):
        if isinstance(p, str): return p
        if p[0] == 'hint': return hints.get(p[1], '')
        return placed[p[1]] if p[0] == 'name' else str(gold[placed[p[1]]])
    for op in T['text_ops']:
        if any(isinstance(p, list) and p[0] != 'hint' and p[1] not in placed for p in op['parts']): continue
        strings = files.data(op['map'])['strings']; k = str(op['str'])
        text = ''.join(part(p) for p in op['parts'])
        if op['format']: text = format_text(text)
        strings[k] = strings[k].replace(op['find'], text, 1) if 'find' in op else text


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


def apply_random(files, spoiler, T, stock, out, colours):
    """Random enemies and stats: what gs asks for; {map: {sprite: donor}} for the folders to bring in."""
    import enemies
    gs = spoiler['gameSettings']; seed = permalink_seed(spoiler['permalink']); folders = {}
    mode = gs.get('enemyRandomization', 'off')
    files.block_size = {rel: len(b) for rel, b in files.raw.items()}
    if mode and mode != 'off':
        folders = enemies.apply_enemies(files, Path(stock), T, seed, mode)[0]
        grown_maps(files, stock)
    stats = gs.get('randomStats', 'off')
    if stats and stats != 'off':
        types = sum(b for n, b in (('hp', 1), ('atk', 2), ('spd', 4)) if n in gs.get('statTypes', ()))
        roll = enemies.rolls(T, stats, seed, gs.get('statChanges') == 'buffs')
        enemies.apply_balance(files, T, roll, types)
        if types & 4: enemies.apply_speed(files, Path(stock), T, roll, range(483), folders)
        if colours in ('changed', 'random'):
            enemies.apply_colours(files, Path(stock), T, roll, seed, colours == 'random', folders, Path(out))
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


def build(args, stock, out, say=lambda t: None):
    """Writes the seed's changed files into out; returns (spoiler, seed dict)."""
    with tempfile.TemporaryDirectory() as work:
        say('Randomizing the world')
        spoiler = run_logic(args, work)
    say('Writing the seed')
    gs = spoiler['gameSettings']; T = tables(); E = edits()
    items = json.loads((HERE / 'item.json').read_text(encoding='utf-8'))
    files = Files(stock); seed = {}
    for name in layers_for(gs):
        layer = E[name]; apply_layer(files, layer); seed.update(layer.get('seed', {}))
        w = layer.get('writes')
        if w: seed['writes'] = [x for x in seed['writes'] if x not in w['drop']] + w['add']
    apply_placements(files, spoiler, T, items)
    apply_text(files, spoiler, T, items)
    colours = next((a.split('=', 1)[1] for a in args if a.startswith('--stat-colors=')), 'no-change')
    folders = apply_random(files, spoiler, T, stock, out, colours)
    files.write(out)
    link_folders(folders, stock, out)
    seed.update(foreign={}, name=spoiler['hashSentence'], progressive=gs.get('progressiveItems'), split_boots=gs.get('splitBootsEffects'), dreams=gs.get('dreamDungeonMode'),
                instant_text=gs.get('instantText'), archipelago=False)
    return spoiler, seed

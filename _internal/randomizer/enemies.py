"""Random enemies and random stats on exported files.  The choices follow the randomizer's own rules and random
numbers (enemy_randomizer.hpp, random_stats.hpp), so a permalink makes the same enemies as ever."""
import io, json, math, os, struct
from concurrent.futures import ThreadPoolExecutor

_DIRS = {}
def _has(p):
    """p exists, for a stock file or folder: one listing per folder, kept (user 2026-12-21: a seed asked tens of
    thousands of single questions of the disk; stock files do not change while a seed is made)."""
    d = str(p.parent); n = _DIRS.get(d)
    if n is None:
        try: n = set(os.listdir(d))
        except OSError: n = set()
        _DIRS[d] = n
    return p.name in n


def disk_cached(cache, key, build):
    """build()'s bytes, kept under cache by key (a tinted picture: the same input, hue and saturation give the same
    bytes, user 2026-12-21)."""
    import hashlib
    k = hashlib.sha1(repr(key).encode() if not isinstance(key, bytes) else key).hexdigest(); c = cache / k[:2] / k
    try: return c.read_bytes()
    except OSError: pass
    b = build()
    try: c.parent.mkdir(parents=True, exist_ok=True); t = c.with_suffix('.tmp'); t.write_bytes(b); t.replace(c)
    except OSError: pass
    return b


class MT:
    """std::mt19937, raw output."""
    def __init__(self, seed):
        s = [seed & 0xFFFFFFFF]
        for i in range(1, 624): s.append((1812433253 * (s[-1] ^ (s[-1] >> 30)) + i) & 0xFFFFFFFF)
        self.s = s; self.i = 624

    def __call__(self):
        if self.i == 624:
            s = self.s
            for k in range(624):
                y = (s[k] & 0x80000000) | (s[(k + 1) % 624] & 0x7FFFFFFF)
                s[k] = s[(k + 397) % 624] ^ (y >> 1) ^ (0x9908B0DF if y & 1 else 0)
            self.i = 0
        y = self.s[self.i]; self.i += 1
        y ^= y >> 11; y ^= (y << 7) & 0x9D2C5680; y ^= (y << 15) & 0xEFC60000
        return y ^ (y >> 18)


def bits(m): return bin(m).count('1')


def fits(T, m, shown):
    t = T['targets'].get(str(m))
    if t is None: return False
    kept, palettes, pages = t['pinned'], t['palettes'], 0
    for c, mask in t['own'].items():
        if int(c) in shown: kept |= mask
    pool = T['pools'][str(m)]
    for c in shown:
        if c in pool: continue
        i = t['incoming'].get(str(c))
        if i is None: return False
        palettes += i['palettes']
        pages += bits(T['donors'][f"{c}:{i['donor']}"]['pages']) - len(i['shared'])
    if IGNORE_PAGES: return palettes <= 255                     # (a quad's palette number is a byte)
    return palettes <= 41 and pages + bits(kept & 31) <= 5


# The PS1 loads a map's enemy pictures into 5 texture pages, shared with the scenery; the overworld maps (the
# windmill's, outside the Reptile Lair...) fill them, so no type could come in and their enemies never changed.
# The PC port draws each type from its own picture folder: no page limit, nor the 41 palettes of the PS1's
# colour table space (user 2026-12-19).
IGNORE_PAGES = True


FLYING = {428, 455, 473}     # Ghost, Wasp, Firebird: no 0x100 in their sprite headers' flags, they never land
HIDERS = {437, 441}          # Rock Turtle Lv.1 / Lv.2 (AI C3): in their shell while Alundra is within 2 squares, a hit
                             # only flips them; they come out when he moves off - in a cramped spot never (user 2026-11-10)


def cramped(files, T):
    """{(map, record)} of the enemies placed where they stand (flag 0x40) in a floor area at their own height no square
    of which is 4 or more squares from them: Alundra cannot get far enough for a Rock Turtle to come out."""
    out = set(); docs = {}
    for m, i, _ in T['records']:
        rel = f'maps/{m:03d}/map.json'
        doc = docs.get(m) or docs.setdefault(m, files.docs.get(rel) or json.loads((files.stock / rel).read_text(encoding='utf-8')))
        e = doc['entities'][i]
        if not e['flags'] & 0x40: continue
        W, H = doc['width'], doc['height']
        cell = lambda x, y: doc['cells'][y * W + x] if 0 <= x < W and 0 <= y < H else None
        tx, ty = e['x'] // 2, e['y'] // 2; c = cell(tx, ty)
        if c is None or c[0] & 0x40: out.add((m, i)); continue
        seen = {(tx, ty)}; todo = [(tx, ty)]; far = 0
        while todo and far < 4:
            x, y = todo.pop(); far = max(far, abs(x - tx), abs(y - ty))
            for nx, ny in ((x + 1, y), (x - 1, y), (x, y + 1), (x, y - 1)):
                q = cell(nx, ny)
                if (nx, ny) not in seen and q and not q[0] & 0x40 and q[3] == c[3]: seen.add((nx, ny)); todo.append((nx, ny))
        if far < 4: out.add((m, i))
    return out


def landing(files, T):
    """{(map, record)} of the enemies whose own map programs wait until on the ground (op 25: Tarn's Manor's falling
    templates, C 7 / C 25 of map 115); a type that never lands would hang there, out of reach (user 2026-11-03)."""
    out = set(); docs = {}
    for m, i, _ in T['records']:
        rel = f'maps/{m:03d}/map.json'                   # (read, not taken into the seed's files)
        doc = docs.get(m) or docs.setdefault(m, files.docs.get(rel) or json.loads((files.stock / rel).read_text(encoding='utf-8')))
        progs = doc['entities'][i]['programs']
        if any(r['op'] == 0x25 for slot, v in progs.items() if v >= 128 for r in doc['scripts'].get(f'{slot} {v - 128}', ())):
            out.add((m, i))
    return out


def plan(T, seed, mode, lands=frozenset(), tight=frozenset()):
    """[(map, record, from type, to type)]."""
    rng = MT((seed ^ 0x454E454D) & 0xFFFFFFFF)
    below = lambda n: rng() % n
    records = T['records']; types = [0] * len(records); order = list(range(len(records))); shown = {}
    def able(k, c): return able_type(T, records[k], c, lands, tight)
    def can(m, c):
        s = shown.setdefault(m, set())
        if c in s: return True
        return fits(T, m, s | {c})
    def shuffle(v):
        for k in range(len(v), 1, -1):
            j = below(k); v[k - 1], v[j] = v[j], v[k - 1]
    first = lambda k: (records[k][0], records[k][1]) not in SCENE_ACTORS   # (the scenes' Murggs take their pages first)
    if mode == 'switch':
        shuffle(order); order.sort(key=first)
        for k in order:
            m = records[k][0]
            ok = [c for c in T['types'] if able(k, c) and can(m, c)]
            types[k] = ok[below(len(ok))] if ok else records[k][2]
            shown.setdefault(m, set()).add(types[k])
    elif mode == 'swap':
        types = [c if able_type(T, r, c, lands, tight) else r[2] for r, c in zip(records, swap_types(T, records, below))]
    else:
        bag = [r[2] for r in records]
        shuffle(bag); shuffle(order)
        def room(m):
            t = T['targets'].get(str(m))
            if t is None: return 0
            own = 0
            for mask in t['own'].values(): own |= mask
            return 5 - bits(t['pinned'] & ~own & 31) if t['incoming'] else 0
        order.sort(key=lambda k: (first(k), room(records[k][0])))
        taken = [False] * len(bag)
        for k in order:
            m = records[k][0]; types[k] = 0
            for b, c in enumerate(bag):
                if not taken[b] and able(k, c) and can(m, c): taken[b] = True; types[k] = c; break
            if not types[k]:
                types[k] = records[k][2]
                if not can(m, types[k]) and shown.get(m) and first(k):
                    types[k] = min((c for c in shown[m] if (c not in FLYING or (m, records[k][1]) not in lands)
                                    and not (c in HIDERS and c != records[k][2] and (m, records[k][1]) in tight)), default=types[k])
            shown.setdefault(m, set()).add(types[k])
    return [(r[0], r[1], r[2], types[k]) for k, r in enumerate(records)]


def able_type(T, record, c, lands=frozenset(), tight=frozenset()):
    """Can type c replace this enemy?  A scripted one only becomes a type with every animation its scripts play (needs);
    one whose program waits until on the ground (lands) never a flying type; one in a cramped spot (tight) never a Rock
    Turtle unless it was one."""
    if (record[0], record[1]) in SCENE_ACTORS: return c == record[2]
    if c in FLYING and (record[0], record[1]) in lands: return False
    if c in HIDERS and c != record[2] and (record[0], record[1]) in tight: return False
    need = T.get('needs', {}).get(f'{record[0]}:{record[1]}')
    return need is None or T['anims'][str(c)] > need


def spoiler_lines(T, changes):
    """The spoiler's 'enemies': per map, '#record Old -> New' for each enemy that changed."""
    out = {}
    for m, i, old, new in changes:
        if new != old: out.setdefault(f'Map {m}', []).append(f"#{i} {T['names'][str(old)]} -> {T['names'][str(new)]}")
    return out


def swap_types(T, records, below):
    """Mode::SWAP: one type-for-type mapping for the whole game, the one of 12 random starts (each improved by 600
    random two-type exchanges, kept when no fewer enemies change) that changes the most enemies; in a map without
    room for a new type its enemies keep their own.  The same steps and random numbers as enemy_randomizer.hpp
    (a map's part of the count is kept by the new types of its own types, so each exchange recounts only what moved)."""
    per_map = {}
    for m, _, c in records:
        v = per_map.setdefault(m, [])
        if c not in v: v.append(c)
    per_map = dict(sorted(per_map.items()))
    count = {}           # (enemy_randomizer.hpp keys it map << 16 | type in a std::map<uint16_t, ...>: the map is cut off,
    for m, _, c in records: count[c] = count.get(c, 0) + 1    # so it counts a type's enemies in the whole game; the same here)
    frm = sorted({c for _, _, c in records})
    def allowed_in(m, own, to):
        if fits(T, m, {to[c] for c in own}): return set(own)
        ok = set()
        for c in own:
            if fits(T, m, {to[d] if (d in ok or d == c) else d for d in own}): ok.add(c)
        return ok
    memo = {}
    def part(m, own, to):
        key = (m,) + tuple(to[c] for c in own)
        v = memo.get(key)
        if v is None: v = memo[key] = sum(count[c] for c in allowed_in(m, own, to) if to[c] != c)
        return v
    def changed(to): return sum(part(m, own, to) for m, own in per_map.items())
    best, best_score = None, 0
    for _ in range(12):
        target = list(frm)
        for k in range(len(target), 1, -1):
            j = below(k); target[k - 1], target[j] = target[j], target[k - 1]
        to = dict(zip(frm, target)); score = changed(to)
        for _ in range(600):
            x = frm[below(len(frm))]; y = frm[below(len(frm))]
            if x == y: continue
            to[x], to[y] = to[y], to[x]
            v = changed(to)
            if v >= score: score = v
            else: to[x], to[y] = to[y], to[x]
        if best is None or score > best_score: best_score, best = score, dict(to)
    allowed = {m: allowed_in(m, own, best) for m, own in per_map.items()}
    return [best[c] if c in allowed[m] else c for m, _, c in records]


def header(block):
    return list(struct.unpack_from('<12I', block, 0))


def rebuild_block(s, th, out, palettes, slots):
    """The block's lists again after new sprite records and palettes (enemy_import.hpp): palettes, then the script
    tables and code as one piece, the entity, effect and event lists; the roots and slots point at them."""
    trailer = s[th[6] - 4:th[6]]; roots = list(th)
    roots[5] = len(out)
    for p in palettes: out += p
    out += trailer
    shift = len(out) - th[6]
    out += s[th[6]:th[0]]
    for i in range(6, 12): roots[i] = th[i] + shift
    ee = th[0]
    while not (s[ee + 2] == 0 and s[ee + 3] == 0): ee += 20
    ee += 4
    roots[0] = len(out); out += s[th[0]:ee]
    roots[1] = len(out); out += s[th[1]:th[2]]
    ev = th[2]
    while struct.unpack_from('<I', s, ev)[0]: ev += 8
    ev += 4
    roots[2] = len(out); out += s[th[2]:ev]
    while len(out) % 4: out.append(0)
    struct.pack_into('<12I', out, 0, *roots)
    for slot, at in slots: struct.pack_into('<I', out, th[3] + slot * 4, at)
    return out


def import_steps(T, m, shown, classes):
    """enemy_import::swap_entry: each type's records and which of the map's free texture pages their quads get."""
    t = T['targets'][str(m)]; kept = t['pinned']; steps = []
    for c, mask in t['own'].items():
        if int(c) in shown: kept |= mask
    for c in sorted(shown):
        i = t['incoming'].get(str(c))
        if i is None: continue
        d = T['donors'][f"{c}:{i['donor']}"]
        pages = {a: b for a, b in i['shared']}
        for frm in range(8):
            if d['pages'] & (1 << frm) and frm not in pages:
                to = 0
                while to < 5 and kept & (1 << to): to += 1
                kept |= 1 << to; pages[frm] = to
        if c in classes: steps += [(c, st, pages) for st in d['steps']]
    return steps


def import_sprites(files, stock, T, m, steps):
    """The donors' sprite records into their slots of this map's block, with their palettes; returns {sprite: donor}."""
    s = files.info(m); th = header(s)
    tcount = (th[6] - th[5]) // 32
    palettes = [bytes(s[th[5] + i * 32:th[5] + i * 32 + 32]) for i in range(tcount)]
    out = bytearray(s)
    while len(out) % 4: out.append(0)
    slots = []; folders = {}; data = files.data(m)
    for c, (slot, donor, rel, size, quads, mask), pages in steps:
        ds = (stock / f'maps/{donor:03d}/sprite_info.bin').read_bytes(); dh = header(ds)
        payload = bytearray(ds[rel:rel + size]); start = len(out)
        for k in range(4):
            struct.pack_into('<I', payload, k * 4, struct.unpack_from('<I', payload, k * 4)[0] - rel + start)
        for q in quads:
            page, pal = payload[q] & 7, payload[q + 1]
            colours = ds[dh[5] + pal * 32:dh[5] + pal * 32 + 32]
            if colours not in palettes: palettes.append(colours)
            payload[q] = (payload[q] & 0xF8) | pages[page]; payload[q + 1] = palettes.index(colours)
        out += payload
        while len(out) % 4: out.append(0)
        slots.append((slot, start))
        cat = 256 + slot; head = _donor_data(stock, donor)['sprite_headers'].get(str(cat))
        if head is not None: data['sprite_headers'][str(cat)] = head
        folders[cat] = donor
    new = rebuild_block(s, th, out, palettes, slots)
    files.raw[f'maps/{m:03d}/sprite_info.bin'] = new
    # the texture pages they bring: the block's size on the disc, for the load pause (the pictures are in the folders)
    sizes = T['page_sizes']; to_page = {}
    for c, (slot, donor, rel, size, quads, mask), pages in steps:
        for frm, to in pages.items():
            if mask & (1 << frm): to_page[to] = (donor, frm)
    old = sizes.get(str(m), [])
    files.texture_growth[m] = sum(sizes[str(d)][frm] - (old[to] if to < len(old) else 0) for to, (d, frm) in to_page.items())
    return folders


_donors = {}


def _donor_data(stock, donor):
    d = _donors.get(donor)
    if d is None:
        d = _donors[donor] = json.loads((stock / f'maps/{donor:03d}/data.json').read_text(encoding='utf-8'))
    return d


def apply_enemies(files, stock, T, seed, mode):
    """Returns {map: {sprite number: donor map}}: the sprite folders the seed's map takes from other maps."""
    from build_seed import entity_from_record
    changes = plan(T, seed, mode, landing(files, T), cramped(files, T))
    shown, needed = {}, {}
    for m, i, old, new in changes:
        shown.setdefault(m, set()).add(new)
        if new not in T['pools'][str(m)]: needed.setdefault(m, set()).add(new)
    for m, i, old, new in changes:
        if new == old: continue
        info = files.info(m); first = struct.unpack_from('<I', info, 0)[0]
        info[first + i * 20 + 6] = (new - 256) & 255
        entity_from_record(files.map(m)['entities'][i], info[first + i * 20:first + i * 20 + 20])
    folders = {}
    for m, classes in sorted(needed.items()):
        folders[m] = import_sprites(files, stock, T, m, import_steps(T, m, shown[m], classes))
        room_for_block(files, m)
    return folders, changes


def boss_spawns(files, stock, T, seed, mode, changes, folders, picks=6):
    """Enemies > Boss spawns: Randomized (user 2026-12-19): the enemies a boss calls in in play take Random Enemies'
    rule - Switch (swap): each type its one new type of the whole game (changes: the placed enemies' new types);
    Shuffle / Random: a random type at each call.  Each map with a boss gets the types it can call in (its table's
    enemy types) and the types they can become, brought into its block (import_sprites, the donors' records; the
    port has no texture page limit).  data.json 'boss_spawns': {type: [types]}; the game (spawn_entity_in_slot)
    picks from them when the spawner is a boss."""
    rng = MT((seed ^ 0xB055B055) & 0xFFFFFFFF)
    bosses = set(T['stat_bosses']) | {int(k) for k in T['boss_owner']} | set(T['boss_owner'].values())
    enemy = set(T['stat_enemies']) - bosses; pool = sorted(T['types'])
    to = {}
    for _, _, old, new in changes:
        if new != old: to.setdefault(old, {}).setdefault(new, 0); to[old][new] += 1
    swap = {old: max(v, key=v.get) for old, v in to.items()}
    donor_of = {}
    for k in T['donors']:
        c, d = map(int, k.split(':')); donor_of.setdefault(c, d)
    for m in range(483):
        rel = f'maps/{m:03d}/map.json'
        if rel not in files.docs and not (stock / rel).exists(): continue
        doc = files.docs.get(rel) or json.loads((stock / rel).read_text(encoding='utf-8'))
        if not {e['catalogue'] for e in doc['entities']} & bosses: continue
        s = bytes(files.info(m)); th = header(s); cap = (th[4] - th[3]) // 4
        tab = [struct.unpack_from('<I', s, th[3] + k * 4)[0] for k in range(cap)]
        n = next((k for k, v in enumerate(tab) if v == 0), cap)
        have = {256 + k for k in range(n) if tab[k] != 0xFFFFFFFF}
        st0 = (stock / f'maps/{m:03d}/sprite_info.bin').read_bytes(); h0 = header(st0)    # (the boss's own: the stock table's)
        tab0 = [struct.unpack_from('<I', st0, h0[3] + k * 4)[0] for k in range((h0[4] - h0[3]) // 4)]
        n0 = next((k for k, v in enumerate(tab0) if v == 0), len(tab0))
        callers = sorted({256 + k for k in range(n0) if tab0[k] != 0xFFFFFFFF} & enemy)
        if not callers: continue
        def can(c): return c in have or (c & 255) < n and tab[c & 255] == 0xFFFFFFFF and c in donor_of
        out = {}
        for c in callers:
            if mode == 'swap':
                if c not in swap: swap[c] = pool[rng() % len(pool)]
                v = [x for x in (swap[c],) if can(x)]
            else:
                v = [x for x in pool if can(x)]
                for k in range(len(v), 1, -1):
                    j = rng() % k; v[k - 1], v[j] = v[j], v[k - 1]
                v = sorted(v[:picks])
            if v: out[str(c)] = v
        if not out: continue
        need = sorted({x for v in out.values() for x in v} - have)
        steps = []
        for c in need:
            t = T['targets'].get(str(m), {}).get('incoming', {}).get(str(c))
            d = T['donors'][f"{c}:{t['donor'] if t else donor_of[c]}"]
            pages = {frm: frm % 5 for frm in range(8) if d['pages'] & (1 << frm)}
            steps += [(c, st, pages) for st in d['steps']]
        if steps:
            folders.setdefault(m, {}).update(import_sprites(files, stock, T, m, steps)); room_for_block(files, m)
        files.data(m)['boss_spawns'] = out


def room_for_block(files, m):
    """A grown block must not reach the map's strings in the game's memory."""
    d = files.data(m); end = d['sprite_info_addr'] + len(files.info(m))
    if d.get('strings_addr') and end > d['strings_addr']: d['strings_addr'] = (end + 3) & ~3


# ---------------------------------------------------------------- stats --
def instance_rolls(files, T, seed, mode, buffs_only, chance, types):
    """Enemies > Random Stats, per enemy (user 2026-12-19): each placed enemy rolls on its own - one of 3 Pukus in a
    map can be buffed at 33%, the others not.  The roll goes in its map.json record as 'stat': [hp %, attack %,
    speed %, what a buffed 1-damage attack becomes]; the game scales that enemy's own copy of its record.
    Bosses keep one roll for the type (rolls).  Returns [(map, record, type, percent)]."""
    if mode not in ('enemies', 'both'): return []
    chosen = stat_chosen(T); types_ = set(T['types'])
    placed = {(m, i) for m, i, _ in T['records']}
    rng = MT((seed ^ 0x1A57A9CE) & 0xFFFFFFFF); out = []
    for m in range(483):
        rel = f'maps/{m:03d}/map.json'
        if rel not in files.docs and not (files.stock / rel).exists(): continue
        doc = files.docs.get(rel) or json.loads((files.stock / rel).read_text(encoding='utf-8'))
        for i, e in enumerate(doc['entities']):
            c = e['catalogue']
            if c not in chosen: continue
            if c in types_ and (m, i) not in placed: continue         # (a cutscene's actor of an enemy's sprite)
            a, b, k = rng(), rng(), rng()
            if a % 100 >= chance: continue
            pct = 150 if buffs_only or b & 1 else 50
            st = [pct if types & 1 else 100, pct if types & 2 else 100, pct if types & 4 else 100, 2 + (k & 1)]
            if st[:3] == [100, 100, 100]: continue
            if m in MURGG_SCENE_MAPS and c in MURGG_TYPES: st[2] = 100
            files.map(m)['entities'][i]['stat'] = st; out.append((m, i, c, pct))
    return out


def stat_chosen(T):
    """The types that roll per enemy: Random Stats' enemies, not the bosses (one roll for the type)."""
    return set(T['stat_enemies']) - {int(k) for k in T['boss_owner']} - set(T['stat_bosses'])


def stat_speeds(stats, buffs_only, types):
    return sorted({150, 100} if buffs_only else {150, 50, 100}) if types & 4 else [100]


def clone_headers(files, stock, T, speeds):
    """Each rolled speed of each type in a map's block: a copy of the type's sprite record with its move speeds and
    frame delays scaled (apply_speed's rule), in a free slot of the block's sprite table.  An enemy that rolls that
    speed points its header (Entity +0x64) at the copy; its type, records and balance stay its own (user
    2026-12-19: a buff is one enemy's).  data.json 'stat_clones': {"type:speed": catalogue of the copy}."""
    chosen = stat_chosen(T); speeds = [v for v in speeds if v != 100]
    if not speeds: return
    for m in range(483):
        name = f'maps/{m:03d}/sprite_info.bin'
        if name not in files.raw and not (stock / name).exists(): continue
        s = bytes(files.info(m)); th = header(s)
        if len(s) < 48: continue
        cap = (th[4] - th[3]) // 4
        tab = [struct.unpack_from('<I', s, th[3] + k * 4)[0] for k in range(cap)]
        n = next((k for k, v in enumerate(tab) if v == 0), cap)
        free = [k for k in range(n) if tab[k] == 0xFFFFFFFF] + list(range(n, cap - 1))
        tcount = (th[6] - th[5]) // 32
        palettes = [s[th[5] + k * 32:th[5] + k * 32 + 32] for k in range(tcount)]
        out = bytearray(s)
        while len(out) % 4: out.append(0)
        slots = []; made = {}
        for cls in sorted(chosen):
            slot = cls & 255; layout = T['speed'].get(str(cls)); q = T['quads'].get(str(cls))
            if slot >= n or layout is None or q is None or cls in MURGG_TYPES and m in MURGG_SCENE_MAPS: continue
            ptr = struct.unpack_from('<i', s, th[3] + slot * 4)[0]; size = q[0]
            if ptr < 48 or ptr + size > len(s): continue
            words, delays = layout
            if any(r + 2 > size or struct.unpack_from('<H', s, ptr + r)[0] != v for r, v in words): continue
            if any(r + 1 > size or s[ptr + r] != v for r, v in delays): continue
            for spd in speeds:
                if not free: break
                k = free.pop(0); start = len(out); pay = bytearray(s[ptr:ptr + size])
                for w in range(4): struct.pack_into('<I', pay, w * 4, struct.unpack_from('<I', pay, w * 4)[0] - ptr + start)
                for r, v in words: struct.pack_into('<H', pay, r, max(1, min(0xFFFF, (v * spd + 50) // 100)))
                for r, v in delays: pay[r] = (v & 0x80) | speed_ticks(v & 0x7F, spd)
                out += pay
                while len(out) % 4: out.append(0)
                slots.append((k, start)); made[f'{cls}:{spd}'] = 256 + k
                if k >= n: n = k + 1; slots.append((n, 0)) if n < cap else None
        if not made: continue
        files.raw[name] = rebuild_block(s, th, out, palettes, slots)
        d = files.data(m); d['stat_clones'] = made
        for key, cat in made.items():                     # (the copy's header words, as the type's)
            h = d.get('sprite_headers', {}).get(str(256 + (int(key.split(':')[0]) & 255)))
            if h is not None: d['sprite_headers'][str(cat)] = h
        room_for_block(files, m)


def instance_folders(files, stock, out, T, seed, rolled, colours, folders, speeds, sat=1.0):
    """The picture folders a rolled enemy can take, maps/<map>/sprites/<type>_<t|n><speed> for every stat type a map
    has (its placed enemies and the ones spawned in play): buffed ones tinted (Enemies > Stat colors), a changed
    speed its animations.json delays and move speeds.  The other files are links to the type's folder.  Returns the
    step that writes them (after the seed's files and links)."""
    import os, shutil
    hue = (lambda c: random_hue(c, seed, T)) if colours == 'random' else (lambda c: T['hues'].get(str(c)))
    tint_on = colours in ('changed', 'random'); chosen = stat_chosen(T)
    packs = {}; jobs = set()
    for m in range(483):
        if not _has(stock / f'maps/{m:03d}'): continue
        here = {c for c in chosen if _has(stock / f'maps/{folders.get(m, {}).get(c, m):03d}/sprites/{c}')}
        for cls in here:
            for spd in speeds:
                for t in ((False, True) if tint_on and hue(cls) is not None else (False,)):
                    if spd == 100 and not t: continue
                    if t and spd < 100: continue                 # (tinted: buffed, so never slower)
                    if cls in MURGG_TYPES and m in MURGG_SCENE_MAPS and spd != 100: continue
                    jobs.add((m, cls, f"{cls}_{'t' if t else 'n'}{spd}", t, spd))
    cache = stock.parent / 'cache' / 'tint'                # (user 2026-12-21: a tinted picture is kept for the next seed - the same
    def cached(real, st, how, build):                     #  stock file, hue and saturation give the same bytes)
        return disk_cached(cache, (real, st.st_size, st.st_mtime_ns, how, TINT_VERSION), build)
    # (user 2026-12-21: each folder listed once, with its entries' sizes and dates - the disk was asked file by file before)
    listing, reals, outs = {}, {}, {}
    def entries(src):
        k = str(src); e = listing.get(k)
        if e is None: e = listing[k] = [(x.name, x.path, x.is_dir(), x.stat()) for x in os.scandir(k)]
        return e
    def real(src):
        k = str(src); r_ = reals.get(k)
        if r_ is None: r_ = reals[k] = os.path.realpath(k)
        return r_
    def in_out(m, cls):
        n = outs.get(m)
        if n is None:
            try: n = outs[m] = set(os.listdir(out / f'maps/{m:03d}/sprites'))
            except OSError: n = outs[m] = set()
        return cls in n
    def make():
      built = {}; shared = {}                             # (one copy per source folder and kind; other maps use it through seed.json 'variants':
                                                          #  user 2026-12-21, a copy per map was 250,000 files and most of the seed's time)
      for m, cls, name, tinted, spd in sorted(jobs):
        if in_out(m, name): continue
        src = out / f'maps/{m:03d}/sprites/{cls}'
        if not in_out(m, cls): src = stock / f'maps/{folders.get(m, {}).get(cls, m):03d}/sprites/{cls}'
        rs = real(src); key = (rs, name)
        if key in built:
            shared[f'{m}/{name}'] = built[key].relative_to(out).as_posix(); continue
        dst = out / f'maps/{m:03d}/sprites/{name}'
        built[key] = dst
        dst.mkdir(parents=True, exist_ok=True)
        ents = entries(src); packed = any(n_ == '_pack.bin' for n_, _, _, _ in ents)
        for fname, fpath, isdir, st in ents:
            if packed and fname.endswith('.png') and fname[0].isdigit(): continue   # (read from the pack: the loose pictures are never used, user 2026-12-21)
            f = type(out)(fpath)
            if isdir:
                if not (dst / fname).exists(): shutil.copytree(f, dst / fname)
                continue
            if tinted and fname == '_pack.bin':
                k2 = (rs + '/' + fname, hue(cls))
                if k2 not in packs: packs[k2] = cached(k2[0], st, ('pack', hue(cls), sat), lambda: tint_pack(f.read_bytes(), hue(cls), sat))
                (dst / fname).write_bytes(packs[k2]); continue
            if tinted and fname.endswith('.png') and (fname[0].isdigit() or fname == 'portrait.png'):
                k2 = (rs + '/' + fname, hue(cls))
                if k2 not in packs: packs[k2] = cached(k2[0], st, ('pic', hue(cls), sat), lambda: tint_picture(f.read_bytes(), hue(cls), {}, sat))
                (dst / fname).write_bytes(packs[k2]); continue
            if spd != 100 and fname == 'animations.json':
                d = json.loads(f.read_text(encoding='utf-8'))
                for k, a in enumerate(d.get('animations', ())):
                    if a.get('speed'): a['speed'] = max(1, min(0xFFFF, (a['speed'] * spd + 50) // 100))
                    if k in TIMED.get(cls, ()): continue
                    for way in a.get('directions', ()):
                        for fr in (way or {}).get('frames', ()):
                            if fr.get('ticks'): fr['ticks'] = speed_ticks(fr['ticks'], spd)
                (dst / fname).write_text(json.dumps(d, separators=(',', ':')), encoding='utf-8'); continue
            try: os.link(fpath, dst / fname)
            except OSError: shutil.copyfile(fpath, dst / fname)
      return shared
    return make


def rolls(T, mode, seed, buffs_only, chance=100):
    """{entry: (percent, what a buffed 1-damage attack becomes)}; the exe's uniform_int_distribution (libc++) takes
    the low bits of each number: one bit for down / up, one for 2 or 3.
    chance (Enemies > Stat chance): the odds, in percent, of a type's stat change, from numbers of its own; Mixed
    then halves or raises by half, a half each (Buffs raises)."""
    rng = MT((seed ^ 0x5A17B055) & 0xFFFFFFFF)
    chosen = (T['stat_enemies'] if mode in ('enemies', 'both') else []) + (T['stat_bosses'] if mode in ('bosses', 'both') else [])
    owner = {int(k): v for k, v in T['boss_owner'].items()}; out = {}
    keep = MT((seed ^ 0x3C6EF372) & 0xFFFFFFFF)
    for e in chosen:
        if e not in owner:
            p = 2 if buffs_only or rng() & 1 else 0                  # (Buffs: every one goes up, user 2026-11-03)
            out[e] = (50 + 50 * p if keep() % 100 < chance else 100, 2 + (rng() & 1))   # (Stat chance: the odds of a change, user 2026-11-03)
    for e in chosen:
        if e in owner: out[e] = out[owner[e]]
    return out


def apply_balance(files, T, roll, types):
    """HP and attack powers of every level tier; a record shared by entries changes once, for all of them."""
    if not types & 3: return
    doc = files.doc('balance.json'); chains = T['chains']; where = {}
    for e, offs in chains.items():
        for tier, off in zip(doc[int(e)], offs): where.setdefault(off, []).append(tier)
    def scale(v, pct):
        return max(1, min(255, (v * pct + 50) // 100)) if v else 0
    done = set()
    for e in sorted(roll):
        pct, one = roll[e]; hp, atk = (pct if types & 1 else 100), (pct if types & 2 else 100)
        for off in chains[str(e)]:
            if off in done: continue
            done.add(off)
            first = where[off][0]; new_hp = scale(first['hp'], hp)
            new_attacks = [[a[0], {1: 3, 2: 4}[a[1]] if a[1] in (1, 2) and atk > 100 else scale(a[1], atk)]   # (buffed 1 -> 3, 2 -> 4: user 2026-11-03)
                           for a in first['attacks']]
            for tier in where[off]: tier['hp'] = new_hp; tier['attacks'] = [list(a) for a in new_attacks]


# Maps whose cutscenes have Murggs (scripted entities of types 347 / 350 / 356): those types keep their stock speed
# there, user 2026-11-05.  (154, 382, 383, 386: the fought Murggs share the sprite record, so they keep it too.)
MURGG_SCENE_MAPS, MURGG_TYPES = (1, 2, 15, 61, 64, 154, 293, 329, 368, 369, 382, 383, 386), (347, 350, 356)
# (user 2026-12-22: "Murggs attacking Lyman, that cutscene with randomized enemies breaks") the Coal Mine scenes' Murggs -
# Lyman (61), Jaylen (64), the Murggs and their leader (329) - stay Murggs: their scripts are the scene.
SCENE_ACTORS = {(61, 21), (61, 22), (61, 23), (61, 24), (64, 11), (64, 12), (64, 13), (64, 21), (64, 22), (64, 23),
                (329, 6), (329, 7), (329, 8), (329, 9)}


# Anims a fixed AI timer needs whole (their frame delays stay stock): C29 Sand Worm fires 59 frames into anim 3,
# 79 frames long stock, 52 at x1.5 - the shot was lost (user 2026-11-11)
TIMED = {410: (3,)}


def speed_ticks(v, pct):
    return max(1, min(127, (v * 100 + pct // 2) // pct))


def apply_speed(files, stock, T, roll, maps, folders):
    """Movement speed and frame delays of each changed type, in each map's sprite record and its animations.json."""
    for m in maps:
        name = f'maps/{m:03d}/sprite_info.bin'; info = files.raw.get(name)
        if info is None:
            if not _has(stock / name): continue
            info = bytearray((stock / name).read_bytes())
        if len(info) < 48: continue
        table = struct.unpack_from('<I', info, 0xC)[0]; end = struct.unpack_from('<I', info, 0x10)[0]
        for cls, (pct, _) in roll.items():
            layout = T['speed'].get(str(cls))
            if pct == 100 or layout is None or (m in MURGG_SCENE_MAPS and cls in MURGG_TYPES): continue
            slot = cls & 255
            if table + slot * 4 + 4 > end: continue
            ptr = struct.unpack_from('<i', info, table + slot * 4)[0]
            if ptr < 48: continue
            words, delays = layout
            if any(ptr + r + 2 > len(info) or struct.unpack_from('<H', info, ptr + r)[0] != v for r, v in words): continue
            if any(ptr + r + 1 > len(info) or info[ptr + r] != v for r, v in delays): continue
            files.raw[name] = info
            for r, v in words: struct.pack_into('<H', info, ptr + r, max(1, min(0xFFFF, (v * pct + 50) // 100)))
            for r, v in delays: info[ptr + r] = (v & 0x80) | speed_ticks(v & 0x7F, pct)
            rel = f'maps/{m:03d}/sprites/{cls}/animations.json'
            donor = folders.get(m, {}).get(cls)
            src = stock / f'maps/{donor:03d}/sprites/{cls}/animations.json' if donor is not None else stock / rel
            if rel not in files.docs and src.exists(): files.docs[rel] = __import__('json').loads(src.read_text(encoding='utf-8'))
            d = files.docs.get(rel)
            if d is None: continue
            for i, a in enumerate(d.get('animations', ())):
                if a.get('speed'): a['speed'] = max(1, min(0xFFFF, (a['speed'] * pct + 50) // 100))
                if i in TIMED.get(cls, ()): continue
                for way in a.get('directions', ()):
                    for fr in (way or {}).get('frames', ()):
                        if fr.get('ticks'): fr['ticks'] = speed_ticks(fr['ticks'], pct)


# ---------------------------------------------------------------- colours --
def random_hue(cls, seed, T):
    cls = T['boss_owner'].get(str(cls), cls)
    h = (seed ^ 0x7A1C0B5D ^ (cls * 2654435761)) & 0xFFFFFFFF
    h ^= h >> 16; h = h * 0x85EBCA6B & 0xFFFFFFFF; h ^= h >> 13; h = h * 0xC2B2AE35 & 0xFFFFFFFF; h ^= h >> 16
    return (h % 1000) / 1000.0


def tint(word, target, sat=1.0):
    """PatchStatColors::tint: a 15-bit colour pulled toward a hue, keeping its brightness; sat scales the result's
    saturation (Enemies > Palette Saturation, 1.0 = 100%)."""
    if not word & 0x7FFF: return word
    r, g, b = (word & 31) / 31.0, ((word >> 5) & 31) / 31.0, ((word >> 10) & 31) / 31.0
    mx, mn = max(r, g, b), min(r, g, b); d = mx - mn; s = d / mx if mx > 0 else 0; h = 0.0
    if d > 0:
        h = math.fmod((g - b) / d, 6.0) if mx == r else (b - r) / d + 2 if mx == g else (r - g) / d + 4
        h /= 6
        if h < 0: h += 1
    amount = 0.6
    h = math.fmod(h + (math.fmod(target - h + 1.5, 1.0) - 0.5) * amount + 1.0, 1.0)
    s = min(1.0, s + (max(0.75, s) - s) * amount)
    if sat != 1.0: s = min(1.0, s * sat)
    c = mx * s; x = c * (1 - abs(math.fmod(h * 6, 2.0) - 1)); m = mx - c
    rr, gg, bb = ((c, x, 0), (x, c, 0), (0, c, x), (0, x, c), (x, 0, c), (c, 0, x))[int(h * 6) % 6]
    q = lambda f: max(0, min(31, math.floor(f * 31 + 0.5)))
    out = (word & 0x8000) | q(rr + m) | q(gg + m) << 5 | q(bb + m) << 10
    return out | 1 if not out & 0x7FFF else out


def tint_block(s, roll, T, hue, sat=1.0):
    """New palettes in a map's block for its buffed types; (new block, [types]) or None when the map stays as it is."""
    th = header(s); slots = (th[4] - th[3]) // 4; tcount = (th[6] - th[5]) // 32
    if th[5] + tcount * 32 + 4 != th[6]: return None
    palettes = [bytes(s[th[5] + i * 32:th[5] + i * 32 + 32]) for i in range(tcount)]
    out = bytearray(s)
    while len(out) % 4: out.append(0)
    done = []
    for cls in sorted(roll):
        if roll[cls][0] <= 100: continue
        target = hue(cls)
        layout = T['quads'].get(str(cls))
        if target is None or layout is None or (cls & 255) >= slots: continue
        ptr = struct.unpack_from('<i', s, th[3] + (cls & 255) * 4)[0]
        size, quads = layout
        if ptr < 48 or ptr + size > len(s): continue
        if any(q + 2 > size or s[ptr + q + 1] >= tcount for q in quads): continue
        remap = {}
        for q in quads:
            pal = s[ptr + q + 1]
            if pal not in remap:
                words = struct.unpack('<16H', palettes[pal])
                colours = struct.pack('<16H', *(tint(w, target, sat) for w in words))
                if colours not in palettes: palettes.append(colours)
                remap[pal] = palettes.index(colours)
            out[ptr + q + 1] = remap[pal]
        done.append(cls)
    if not done or len(palettes) > 41: return None
    return rebuild_block(s, th, out, palettes, []), done


def expand(v): return v * 255 // 31


def tint_picture(raw, target, cache, sat=1.0):
    """cache: {RGBA as a little-endian u32: its tinted u32}, each colour worked out once (transparent: unchanged)."""
    from PIL import Image
    from array import array
    im = Image.open(io.BytesIO(raw)).convert('RGBA'); px = array('I'); px.frombytes(im.tobytes())
    for v in set(px).difference(cache):
        if not v >> 24: cache[v] = v; continue
        w = round((v & 255) * 31 / 255) | round((v >> 8 & 255) * 31 / 255) << 5 | round((v >> 16 & 255) * 31 / 255) << 10
        t = tint(w, target, sat)
        cache[v] = expand(t & 31) | expand(t >> 5 & 31) << 8 | expand(t >> 10 & 31) << 16 | (v & 0xFF000000)
    im.frombytes(array('I', map(cache.__getitem__, px)).tobytes()); b = io.BytesIO(); im.save(b, 'PNG', compress_level=1)
    return b.getvalue()


TINT_VERSION = 1                                         # (raise when tint_pack / tint_picture change: the cache's old pictures are not used)


def tint_pack(raw, target, sat=1.0):
    """A sprite folder's _pack.bin with each picture tinted (the pack's format: game/packs.py)."""
    n = struct.unpack_from('<I', raw, 0)[0]; index = json.loads(raw[4:4 + n]); cache = {}
    new, blobs, at = {}, [], 0
    for name, (o, l) in index.items():
        b = tint_picture(raw[4 + n + o:4 + n + o + l], target, cache, sat)
        new[name] = [at, len(b)]; blobs.append(b); at += len(b)
    head = json.dumps(new, separators=(',', ':')).encode()
    return struct.pack('<I', len(head)) + head + b''.join(blobs)


def apply_colours(files, stock, T, roll, seed, random, folders, out, sat=1.0):
    """Each map's block and the buffed types' pictures.  Pictures that start the same are tinted once."""
    hue = (lambda c: random_hue(c, seed, T)) if random else (lambda c: T['hues'].get(str(c)))
    jobs, faces = {}, {}
    for m in range(483):
        name = f'maps/{m:03d}/sprite_info.bin'; s = files.raw.get(name)
        if s is None:
            if not _has(stock / name): continue
            s = (stock / name).read_bytes()
        if len(s) < 48: continue
        r = tint_block(s, roll, T, hue, sat)
        if r is None: continue
        files.raw[name] = r[0]
        for cls in r[1]:
            donor = folders.get(m, {}).get(cls, m)
            src = stock / f'maps/{donor:03d}/sprites/{cls}/_pack.bin'
            if _has(src): jobs.setdefault((src.read_bytes(), hue(cls)), []).append((m, cls))
            face = src.with_name('portrait.png')    # (the game reads a portrait outside the pack)
            if _has(face): faces.setdefault((face.read_bytes(), hue(cls)), []).append((m, cls))
    tc = stock.parent / 'cache' / 'tint'
    def run(key):
        import hashlib
        b = disk_cached(tc, hashlib.sha1(key[0]).hexdigest().encode() + repr(('pack', key[1], sat, TINT_VERSION)).encode(), lambda: tint_pack(*key, sat))
        for m, cls in jobs[key]:
            f = out / f'maps/{m:03d}/sprites/{cls}/_pack.bin'; f.parent.mkdir(parents=True, exist_ok=True); f.write_bytes(b)
    def run_face(key):
        import hashlib
        b = disk_cached(tc, hashlib.sha1(key[0]).hexdigest().encode() + repr(('pic', key[1], sat, TINT_VERSION)).encode(), lambda: tint_picture(key[0], key[1], {}, sat))
        for m, cls in faces[key]:
            f = out / f'maps/{m:03d}/sprites/{cls}/portrait.png'; f.parent.mkdir(parents=True, exist_ok=True); f.write_bytes(b)
    with ThreadPoolExecutor(8) as pool: list(pool.map(run, jobs)); list(pool.map(run_face, faces))
    return len(jobs)

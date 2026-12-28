"""Randomizer > Seeds > Auto save (user 2026-12-22): on arriving in a dungeon (its first room: just before it is
explored) and on leaving one (after its boss, the way out), the game's retry point is set there, as a save point's
would be.  A game over's Retry then goes to whichever is latest, this or the last real save (both write the one retry
block, 0x80010000 via gamestart.block_store).  The memory card keeps the player's own saves; in a seed the auto save is
also kept beside it (saves/auto.sav, user 2026-12-24), and the seed's start offers it (frontend.SeedStart).  A real save
made after it takes its place.
Also on entering a room with a save book (user 2026-12-26): once a map load, as soon as the book is there and he can
walk to it.  That save's place is right in front of the book, facing it (book_place, engine/gamestart.py).
Boss rooms, save rooms and cutscene maps change nothing (they belong to the dungeon around them)."""
import re
from pathlib import Path
from lua_tables import MAP_NAMES

DUNGEONS = ('Lars Crypt', 'Ancient Shrine', "Nirude's Lair", 'Coal Mine', 'Coastal Cave', 'Underground Waterway', 'Reptile Lair',
            'Magyscar', "Tarn's Manor", 'Fire Manor', 'Ice Manor', 'Great Tree', 'Fairy Pond', "Nava's Keep", 'Torla Mountain',
            'Lake Shrine', "Bonaire's Dream", "Wendell's Dream", "Elene's Dream", "Giles's Dream", "Nestus's Dream",
            "Kline's Dream", "Meia's Dream", "Olen's Dream")
KEEP = re.compile(r'Boss Room|Save Room|Cutscene|Melzas|Unused|Death Screen|Yustel Map|Casino ')
OUT = ('Great Tree House',)                      # (the house is the woods' village, not the dungeon)


def area(m):
    """The dungeon map m (1-based) belongs to, None outside every dungeon, 'keep' for a map that changes nothing."""
    name = MAP_NAMES[m - 1] if 1 <= m <= len(MAP_NAMES) else ''
    if KEEP.search(name): return 'keep'
    if name in OUT: return None
    return next((d for d in DUNGEONS if name.startswith(d)), None)


def on(g):
    try:
        import seedgen
        return seedgen.load_options().get('autosave', 0) % 2 == 1
    except Exception:
        return False


LEN = 0x76C                                      # a record, as the History Book hands it over


def path():
    import seedgen
    return Path(seedgen.root) / 'saves' / 'auto.sav' if seedgen.active is not None and seedgen.root else None


def record():
    """The running seed's auto save (None: none, or a damaged file)."""
    p = path()
    try: b = p.read_bytes() if p else b''
    except OSError: return None
    return b if len(b) == LEN and b[:4] == b'\x01\0\0\0' else None


def keep(g):
    """The retry block to the disk (written beside, then put in place: never half a file)."""
    p = path()
    if p is None: return
    try:
        t = p.with_suffix('.tmp'); t.write_bytes(bytes(g.mem.bytes(0x80010000, LEN))); t.replace(p)
    except OSError: pass


def real_saved():
    """A real save was written: it is the latest."""
    p = path()
    try:
        if p: p.unlink()
    except OSError: pass


def fresh(g):
    """A game started: the area he arrives in is not a change of area."""
    for k in ('_as_map', '_as_area', '_as_load'): g.__dict__.pop(k, None)
    g._as_fresh = True


# ---------------------------------------------------------------------- save books
BOOK = 237                                       # the save book's catalogue number
FRONT = 16                                       # pixels from the book to him, in front of it: as near as Square needs
TW, TH = 24, 16
MARK = 0x80010758                                # the record's 5 words after the block (the game leaves them 0):
MAGIC = 0x4B4F4F42                               # 'BOOK', map, tile x | y << 16, his exact x, y


def book_actor(g):
    """The live save book, None without one (some come by a script)."""
    return next((a for a in g.slots[1:64] if a is not None and a.sprite_index == BOOK and a.alive and a.estatus in (2, 3)), None)


def book_here(g):
    """Its (x, y) in pixels."""
    a = book_actor(g)
    return None if a is None else (a.px >> 16, a.py >> 16)


def book_room(g, x, y):
    """The squares he can walk between and the front of a book at x, y, there and back: a step of one level at most, no
    wall, nothing solid in the way (a closed door, a statue, a pot)."""
    mp = g.map; cells = mp.cells; w, h = mp.w, mp.h; shut = set()
    for a in g.slots[1:64]:
        if a is None or not a.alive or a.sprite_index == BOOK or not a.flags & 0x80: continue
        l, t = (a.px + a.mod[0]) >> 16, (a.py + a.mod[1]) >> 16; r, u = l + (a.size[0] >> 16), t + (a.size[1] >> 16)
        shut.update((i, j) for i in range(l // TW, r // TW + 1) for j in range(t // TH, u // TH + 1)
                    if l <= i * TW + 12 <= r and t <= j * TH + 8 <= u)
    def floor(i, j):
        if not (0 <= i < w and 0 <= j < h) or (i, j) in shut: return None
        c = cells[j * w + i]
        return None if c[0] & 1 else c[3]           # (a square without a picture can be floor too)
    todo = [(i, (y + FRONT) // TH) for i in {(x - 8) // TW, (x + 8) // TW}]
    if any(floor(*q) is None for q in todo): return set()
    seen = set(todo)
    while todo:
        i, j = todo.pop(); f = floor(i, j)
        for q in ((i + 1, j), (i - 1, j), (i, j + 1), (i, j - 1)):
            if q in seen: continue
            n = floor(*q)
            if n is not None and abs(n - f) <= 1: seen.add(q); todo.append(q)
    return seen


def book_tick(g):
    """Once a map load: the auto save in front of the book, when he is in its room."""
    if getattr(g, '_as_load', None) is not g.effects:      # (a new table at every map load, the same map's too)
        g._as_load = g.effects; g._as_book = False; g._as_wait = 0; g._as_touch = None; g._as_skip = g.__dict__.pop('_as_fresh', False)
    g._as_wait += 1
    front = getattr(g, '_as_front', None)
    if front is not None:                                  # (a load to the front of a book: a save room's own arrival
        p = g.player                                       #  script puts him in its middle - back before he can move)
        if g.cur_map != front[0]: g._as_front = None
        else:
            if (p.px, p.py) != front[1:]: p.px, p.py = front[1:]; g.place(p, 0); g.mem.w32(0x801D7B3C, 1)   # (the camera at once)
            p.target_dir = 0x10
            if g._as_wait > 10 and not g.player_locked and not g.mode_flags:
                g._as_front = None; g._as_touch = (p.px, p.py, p.target_dir)
    if getattr(g, '_as_touch', None) is not None:          # (until he moves or turns, Square opens the book, as if he had
        p = g.player; t = book_actor(g)                    #  walked up to it: find_talk's last one bumped)
        if t is None or (p.px, p.py, p.target_dir) != g._as_touch: g._as_touch = None
        else:
            g.talk_lock = t; g.talk_serial = t.serial; g.talk_dir = p.target_dir
            g.talk_ex, g.talk_ey, g.talk_ez = t.px, t.py, t.pz
            g.talk_px, g.talk_py, g.talk_pz = p.px, p.py, p.pz
    if g._as_book: return
    if g._as_wait % 15: return
    p = g.player
    if g.warp_request or g.trans is not None or g.player_locked or g.dialogue is not None or g.talk is not None \
            or g.mode_flags or p.hp <= 0 or not p.on_ground: return
    at = book_here(g)
    if at is None: return
    if ((p.px >> 16) // TW, (p.py >> 16) // TH) not in book_room(g, *at):
        g._as_skip = False; return
    g._as_book = True
    if g._as_skip or not on(g): return                     # (the game began here: that save is this place already)
    m = g.mem; x, y = at[0], at[1] + FRONT; i, j = (x - 1) // TW, y // TH
    m.w32(0x801DD320, m.u32(0x801D7CB4))
    m.w32(0x801DD324, g.cur_map); m.w32(0x801DD328, i); m.w32(0x801DD32C, j); m.w32(0x801DD330, g.map.cells[j * g.map.w + i][3])
    from engine import gamestart as egs
    egs.block_store(g)
    for k, v in enumerate((MAGIC, g.cur_map, i | j << 16, x, y)): m.w32(MARK + 4 * k, v)
    keep(g)


def book_place(g):
    """A continue or a retry of a save made by book_tick: his exact place (16.16 x, y) in front of the book, else None."""
    m = g.mem
    if m.u32(MARK) != MAGIC or m.u32(MARK + 4) != m.u32(0x801DD324) \
            or m.u32(MARK + 8) != m.u32(0x801DD328) | m.u32(0x801DD32C) << 16: return None
    return m.s32(MARK + 12) << 16, m.s32(MARK + 16) << 16


def tick(g):
    area_tick(g); book_tick(g)


def area_tick(g):
    """Each frame: after a map change into or out of a dungeon, once Alundra has arrived, the retry point is here."""
    m = g.cur_map
    if getattr(g, '_as_map', None) == m: return
    if g.warp_request: return                     # (still on the way)
    g._as_map = m
    a = area(m)
    if a == 'keep': return
    last = getattr(g, '_as_area', a)
    g._as_area = a
    if a == last or not on(g): return
    g.mem.w32(0x801DD320, g.mem.u32(0x801D7CB4))   # (the play time, as a save point keeps it)
    for k in range(5): g.mem.w32(MARK + 4 * k, 0)
    g.dev_respawn()                               # (respawn := this map and tile, the block stored: the retry point)
    keep(g)

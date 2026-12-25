"""Randomizer > Seeds > Auto save (user 2026-12-22): on arriving in a dungeon (its first room: just before it is
explored) and on leaving one (after its boss, the way out), the game's retry point is set there, as a save point's
would be.  A game over's Retry then goes to whichever is latest, this or the last real save (both write the one retry
block, 0x80010000 via gamestart.block_store).  The memory card keeps the player's own saves; in a seed the auto save is
also kept beside it (saves/auto.sav, user 2026-12-24), and the seed's start offers it (frontend.SeedStart).  A real save
made after it takes its place.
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
    for k in ('_as_map', '_as_area'): g.__dict__.pop(k, None)


def tick(g):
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
    g.dev_respawn()                               # (respawn := this map and tile, the block stored: the retry point)
    keep(g)

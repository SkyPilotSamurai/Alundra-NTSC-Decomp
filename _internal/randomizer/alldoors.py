"""Random Door & Warps: All Doors.  Going through a
door lands where another door's far side would have landed him, and that door leads back.  A layout is kept only
when the door-level logic below proves the randomizer's placement can still be played through (every item of
its playthrough reached); otherwise another layout is made (same seed: same layouts, in the same order).

Logic: tables/alldoors.json.gz, packed from the static room research (extras/game edits/tools/reachability,
rooms_out.json + door-table remaps; never from running the game).  Nodes are (map, warp id): having arrived at
that warp.  Inside a map, 'links' give W -> W' with needs (OR of ANDs of item names, 'flag:0xNNNN', key counts).
A warp lands at the entry its far side names; scripted warps ('S:...') land at 'script ...' entries; portals go
through the door table (op 0x38 remaps).  User rules (2026-11-08): switches / platforms / puzzles count as doable
unless they need an item; shops sell from the counter (Merrick: Gilded Falcons); single locations: SOURCE_EXTRA.

Every screen is randomly connected (user 2026-11-09): every two-way door / warp / screen edge, Inoa (the
randomizer's copy, 241) and the casino included, pairs with a random other one, two-way.  One-way warps (holes,
drops, teleport pads) and scripted warps to another map (op 53: boss exits, puzzle teleports, the desert maze's way
out) each take a random one-way / scripted landing.  Left alone: dreams, unused / debug / cutscene / ending maps,
Inoa's story copies, a scripted warp inside its own map.  A one-way must lead on and loop back (loops_back)."""
import collections, ctypes, gzip, heapq, json, os, pickle, queue as _queue, random, re, subprocess, sys, threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import numpy as np

HERE = Path(__file__).resolve().parent
UPGRADES = {'Sword upgrade': ('Sword', 'Fiend Blade', 'Holy Sword', 'Legend Sword'), 'Flail upgrade': ('Iron Flail', 'Steel Flail'),
            'Bow upgrade': ("Hunter's Bow", 'Willow Bow'), 'Armor upgrade': ('Leather Armor', 'Ancient Armor', 'Silver Armor'),
            'Earth Magic upgrade': ('Earth Scroll', 'Earth Book'), 'Water Magic upgrade': ('Water Scroll', 'Water Book'),
            'Fire Magic upgrade': ('Fire Scroll', 'Fire Book'), 'Wind Magic upgrade': ('Wind Scroll', 'Wind Book')}
TIERED_BOOTS = ('Long Boots', 'Merman Boots', 'Charm Boots')   # (Progressive Boots: set_boots)
DEBUG = False
START_MAP = 242                     # Jess's house: a new game starts there
LEFT_OUT = ('dream', 'unused', 'debug', 'cutscene', 'inoa village', 'sybill', 'yustel', 'melzas', 'final')
# Scripted map changes that end a cutscene (user: "Cutscenes should not be considered warps") - never shuffled, never
# a landing for another warp.  From each script's rows before its op 53 (map.json): text boxes, music changes, NPC
# walks, story fades / save-map remaps, the camera on another actor (2026-11-10).  Lifts, warp pads, puzzle
# teleports, the desert maze and plain boss-room exits stay shuffled.
CUTSCENES = {
    (1, 'S:B 3:41'),                                    # Great Tree opens (first visit)
    (5, 'S:B 9:27'), (479, 'S:B 9:27'), (378, 'S:B 2:41'),   # seven crests raise the Lake Shrine bridge
    (10, 'S:B 15:28'), (10, 'S:B 18:35'), (10, 'S:B 20:18'), (10, 'S:C 60:37'), (10, 'S:C 7:26'),  # Sanctuary sector
    (95, 'S:B 2:65'),                                   # Magyscar 10 -> Jess's house
    (135, 'S:C 6:225'), (135, 'S:C 7:72'), (135, 'S:C 8:67'),  # Sanctuary 1
    (260, 'S:B 1:39'),                                  # Jess's house (blue chest)
    (321, 'S:B 1:19'), (432, 'S:B 2:59'), (432, 'S:C 1:39'), (432, 'S:C 4:40'),  # Zorgia / Nava's Keep
    (323, 'S:B 1:25'), (326, 'S:B 1:15'),               # Dark Dragon -> Holy Sword, Ronan -> Sanctuary
    (84, 'S:B 3:55'), (411, 'S:B 3:55'),                # Reptile Lair narration -> Great Tree
    # A switch's scene shown in another room, then back where he was (user 2026-11-11: "cutscene from activating
    # switches etc should show the expected scene while returning you to where you were before"): both ways kept.
    (337, 'S:B 2:18'), (337, 'S:B 2:32'), (337, 'S:B 2:46'), (337, 'S:B 2:60'), (337, 'S:B 2:74'), (337, 'S:B 2:88'),
    (344, 'S:C 11:8'), (345, 'S:C 1:8'), (346, 'S:C 27:8'), (346, 'S:C 28:8'), (355, 'S:C 3:8'), (356, 'S:C 3:8'),
    (352, 'S:C 18:30'), (352, 'S:C 19:30'), (433, 'S:B 1:30'), (433, 'S:B 1:49'),   # Lake Shrine water switches, chain
}
# (2026-12-06, door test in the port) scripted landings whose room starts a scene that locks Alundra unless he came
# by that warp's own script: no other drop takes them.  Lurvy's Shop (398) at (6,12): locked, never released.
SCENE_LANDINGS = {(20, 'S:B 3:5')}
# The randomizer's Inoa: Jess's house (242) remaps the village (162 -> 241) as a new game starts, and the village's
# south part (166) is only ever reached as 245 from 241.  Only that copy is used (user 2026-11-09); the story copies
# of Inoa stay out.
INOA_ALIAS = {162: 241, 166: 245}
# (2026-12-23) The map table a seed starts with (tables' base layer, 'writes'): C4 is always its later copy 407, Overworld E1
# is 439 until Nirude is beaten (324 B 1), Jess's house is 260 until its blue chest is opened (260 C 8), and two more of
# Inoa's slots are 241.  The research has the disc's own table (C4 = 12, E1 = 17, the house = 242).
SEED_SLOTS = {12: 407, 17: 439, 169: 241, 259: 241}
SEED_REMAPS = {439: [[17, 324, 'B 1']], 242: [[260, 242, 'seed']]}
SEED_COPIES = {407, 439, 260, 17}
WRITE_ALIAS = {**INOA_ALIAS, 439: 17, 260: 242}         # (a landing is written with the slot, so it follows the story)
# Nightmare mode (user 2026-11-17: "those rooms are based on if progression through them can be made like any other
# room"): the dreams' rooms are woven into the shuffle as every other room - their doors / warps pair with the rest of
# the world, the logic walks them through the room research.  Still left out: the unused dream maps, Meia's memory
# maps, Elene's end maps (cutscenes), Olen's dream; a dream's own way out (its completion, a scripted warp out of the
# dreams) is kept as the game has it.  The Inoa dream doors are plain doors (build_seed plain_dream_doors).
DREAM_LEFT_OUT = ('unused', 'memory')      # (Meia's memories: scenes, he is never let go in them)
_DREAMS = False                     # (the world in use: dreams woven in - set_dreams)
_OLEN = True                        # (and Olen's nightmare in the seed)


def set_dreams(on, olen=True):
    """(HARD RULE, user 2026-12-23: "ALL DOOR MEANS ALL DOOR") on: the nightmares and every dream room are shuffled as every
    other door (All Doors in Nightmare mode).  Off: each stays behind its Inoa door (DREAM_DOORS; Dungeon Rando)."""
    global _DREAMS, _OLEN; _DREAMS = bool(on); _OLEN = bool(olen) or not on


def set_boots(spoiler):
    """Item > Progressive Boots (user 2026-12-28): the logic counts Boots upgrades, each pair with the ones before it.  Else
    each boots item is its own and Merman Boots are no Long Boots."""
    on = spoiler.get('gameSettings', {}).get('splitBootsEffects', True) is False
    if on == ('Boots upgrade' in UPGRADES): return
    if on: UPGRADES['Boots upgrade'] = TIERED_BOOTS
    else: del UPGRADES['Boots upgrade']
    _TOK.clear()                                   # (both read UPGRADES: made again)
    for k, v in _ONE.items():
        if k[0] == 'w': v[0].__dict__.pop('bits', None)


def is_dream(name): return 'dream' in name.lower()
RANDO_INOA = {241, 243, 244, 245, 246, 247, 258, 332, 475, 134}     # (332: the cellar behind 245; 475: Yustel's house; 134: Merrick's shop)


def plain(loc): return re.sub(r' \([^()]*\)$', '', loc)


# Nightmare mode: the dreamers' front doors in Inoa (map 241; build_seed apply_dream_gates / apply_dream_doors) ask
# for the dream; (door square, dream map, landing square, gate).  Read from the randomizer's dream edits (B 8-B 13).
CRESTS = ['Garnet Crest', 'Agate Crest', 'Diamond Crest', 'Ruby Crest', 'Sapphire Crest', 'Topaz Crest', 'Emerald Crest']
FLAIL = [['Iron Flail'], ['Steel Flail']]
def _and(*dnfs):
    out = [[]]
    for d in dnfs: out = [a + b for a in out for b in d]
    return out
# No door is gated (user 2026-11-11: "can Alundra get from A to B that's ALL THAT MATTERS IN ALL DOORS"): he walks in
# and each dream chest is got only where the rooms research lets him walk to it (source 'dreamchest:map:entity').
# (user 2026-12-01) the doors are gated again as Nightmare mode's are (build_seed apply_dream_gates / apply_dream_doors:
# the same items and the Tarn's Manor basement flag), so the logic opens each dream only when the game does.
CREST_1 = [[c] for c in CRESTS]
DREAM_DOORS = [((5, 33), 44, (6, 58), [['flag:0x0293']]),                                   # Wendell
               ((5, 33), 109, (12, 20), [['Fire Wand']]),                                   # twins (user 2026-12-24; was two crests)
               ((15, 52), 41, (6, 58), [[s, 'Bomb'] for s in ('Dagger',) + UPGRADES['Sword upgrade']]),   # Bonaire (its switches: build_seed.BONAIRE_GATE)
               ((12, 33), 100, (5, 54), _and(FLAIL, [['Bomb']])),                           # Giles
               ((46, 52), 123, (10, 54), CREST_1),                                          # Kline
               ((47, 35), 53, (12, 19), _and(FLAIL, [['Bomb', 'Merman Boots', 'Sand Cape']])),   # Elene
               ((26, 54), 440, (36, 59), _and(FLAIL, [['Merman Boots']]))]                  # Meia
def set_twins(crests):
    """The twins' gate: the Fire Wand; crests: any two crests, as before 2026-12-24 (build_seed.set_twins)."""
    i = next(i for i, d in enumerate(DREAM_DOORS) if d[1] == 109)
    DREAM_DOORS[i] = DREAM_DOORS[i][:3] + ([[a, b] for k, a in enumerate(CRESTS) for b in CRESTS[k + 1:]] if crests else [['Fire Wand']],)


# (2026-12-23) Doors that are no way out in the game, whatever their record says: no way through may be trusted there, and
# each keeps its own partner (coming in through that one's far side still lands here).  Read from the maps: no square of
# theirs takes him (no warp / door bit, no program or map copy that sets it), or another record covers them whole.
SHUT = {(67, 'W9'), (67, 'W10'), (76, 'W1'), (93, 'W1'), (144, 'W4'), (242, 'W1'), (260, 'W1'), (395, 'W2'), (25, 'W1'),
        (24, 'W0'), (24, 'W1'),             # (their bit goes off as the room loads)
        (241, 'W9'),                        # (Kline's house: "It's locked.", for good)
        (18, 'W6'), (79, 'W1'), (396, 'W5')}   # (behind another record)
# Nightmare mode shuts more of Inoa's houses (the dream layer turns their door bits off): the dreamers' doors only ask for
# the nightmare.  All Doors gave them other destinations he could never take.  The last two only with Olen's nightmare.
HOUSE_DOORS = {(5, 33): 'W3', (12, 33): 'W4', (15, 52): 'W6', (46, 52): 'W9', (47, 35): 'W1', (26, 54): 'W2'}
SHUT_DREAMS = {(241, w) for w in list(HOUSE_DOORS.values()) + ['W5', 'W8', 'W11']}
SHUT_OLEN = {(241, 'W7'), (241, 'W10')}
KEPT = {(154, 'W1')}                        # (a falling pillar shuts it for good: it alone keeps where it leads)
# Doors into a map the game never finished: the door is shuffled as a one-way, that map is no landing.
LOOSE = {(328, 'W0'), (328, 'W3')}


# The nightmares as door ends (All Doors in Nightmare mode, user 2026-12-23: "lock nightmares the same way, but where the
# new entrance is").  Each is an end of its own, (-1 - index, 'IN'): the door it is paired with asks its question and its items
# (build_seed.apply_dream_weave), and its own ways out set him down outside that door.  (who, seedgen's index, the
# town door it is behind in the game or first proved at, first map, landing, needs, ways out)
def dream_units(olen=True):
    gate = {dm: g for _, dm, _, g in DREAM_DOORS}
    U = [('Wendell', 0, 'W3', 44, (6, 58), [(44, 'S:B 5:99')]), ('Bonaire', 1, 'W6', 41, (6, 58), [(47, 'S:B 1:42')]),
         ('Giles', 2, 'W4', 100, (5, 54), [(449, 'S:B 1:40'), (107, 'S:B 2:7')]), ('Kline', 3, 'W9', 123, (10, 54), [(123, 'S:B 1:50')]),
         ('The twins', 4, 'W5', 109, (12, 20), [(109, 'S:B 1:27')]),
         ('Elene', 5, 'W1', 53, (12, 19), [(435, 'S:B 2:32'), (436, 'S:B 2:32'), (437, 'S:B 2:32'), (438, 'S:B 2:33')]),
         ('Meia', 6, 'W2', 440, (36, 59), [(442, 'S:B 6:12'), (440, 'W8'), (440, 'W9')])]
    if olen: U.append(('Olen', 7, 'W7', 362, (10, 16), [(362, 'S:B 2:23')]))
    return {(-1 - i, 'IN'): dict(who=who, index=i, door=(241, w), map=dm, land=sq, gate=gate.get(dm, [[]]), exits=ex)
            for who, i, w, dm, sq, ex in U}


DREAM_MAPS = ((44,), (41, 42, 43, 47, 465), (100, 101, 102, 103, 104, 105, 106, 107, 108, 449, 467), (123, 124, 125, 126, 127, 128, 466),
              (109, 110, 111, 112, 113, 114, 470), (48, 49, 50, 51, 52, 53, 54, 435, 436, 437, 438, 469), (440, 441, 442, 468), (362, 363))
# Steps inside the nightmares the room research has no way for - its lifts, bridges, moving floors and fights.  The game's own
# way through needs nothing but the nightmare's items (its question's), so each is trusted only with those items and only
# once every part of that room named here has been stood in: (map, the room's parts reached before it, warps / chests opened).
DREAM_STEPS = (
    (44, ('E1',), ('S:B 5:99', 13, 14)),
    (101, ('W0', 'W1', 'W2'), ('W3',)),
    (100, ('W3',), ('W20', 'W21', 'W22')),
    (102, ('W13', 'W14', 'W8', 'W9'), ('W11', 'W12')),
    (102, ('W13', 'W14', 'W8', 'W9', 'W11'), ('W2', 'W3', 'W4', 'W5', 'W6', 'W7', 'W10')),
    (106, ('W0', 'W2', 'W3', 'W4'), ('W6',)),
    (123, ('W0', 'W1'), ('S:B 1:50',)),
    (124, ('W3', 'W5', 'W6', 'W7', 'W8', 'W9'), ('W4',)),
    (48, ('W0', 'W4', 'W8', 'W12', 'W16', 'W20', 'W24', 'W28'), (15,)),
    (51, ('W0', 'W2', 'W6', 'W10', 'W12', 'W18', 'W21'), ('W14', 'W15', 'W23', 4, 5)),
    (54, ('W4', 'W6', 'W8', 'W11', 'W15'), ('W0', 'W1', 'W13', 'W14')),
    (53, ('W0', 'W2', 'W10', 'W14'), ('W4', 'W5')),
    (440, ('W0', 'W1', 'W3'), ('W2',)),
    (442, ('W0', 'W1'), ('W2', 'S:B 6:12')),
)


def can_ask(world, e):
    """Whether door e can carry a nightmare's question: a doorway he pushes up into (its squares' door bit set for good, no
    program changing it, no other copy of its map) in a map with room for the program and its two lines."""
    c = world.__dict__.setdefault('_ask', {})
    if e not in c: c[e] = _can_ask(world, e)
    return c[e]


def _can_ask(world, e):
    m, w = e
    if m < 0 or not w.startswith('W') or m in world.left_out or is_dream(world.maps[str(m)]['name']): return False
    if m == 241 and w in {u['door'][1] for u in world.units.values()} | {'W5'}: return True      # (the dreamers' own doors)
    if m in world.remaps or any(v == m for vs in world.remaps.values() for v, _, _ in vs) or e in world.closed: return False
    r = _raw(m, 'warps.json')[int(w[1:])]; d = _raw(m, 'map.json'); x1, y1, x2, y2 = r['rect']
    if r['facing'] != 1 or y1 != y2 or x2 - x1 > 1: return False
    sq = [(x, y1) for x in range(x1, x2 + 1)]
    if any(not d['cells'][y * d['width'] + x][1] & 0x80 or d['cells'][y * d['width'] + x][0] & 5 for x, y in sq): return False
    hexes = {'%02x%02x' % p for p in sq}; rows = [q['bytes'] for v in d['scripts'].values() for q in v]
    if any('de83' in b or (b[:2] in ('54', '55', '52') and b[2:6] in hexes) for b in rows): return False
    top = max([int(k[2:]) for k in d['scripts'] if k.startswith('B ')] + [v['program'] - 128 for v in d['events']] + [0])
    if top >= 120: return False
    st = _raw(m, 'data.json').get('strings', {}); used = {int(b[2:4], 16) & 0x7F for b in rows if b[:2] == '0d'}
    return sum(int(n) not in used and int(n) < 0x80 and t in ('', '#Disuse') for n, t in st.items()) >= 4


def closed_doors(spoiler=None, dreams=None):
    gs = (spoiler or {}).get('gameSettings', {})
    if dreams is None: dreams = bool(gs.get('dreamDungeonMode'))
    if dreams and _DREAMS: return SHUT - {(241, 'W9')}     # (All Doors opens the houses the dream layer shuts: apply_dream_weave)
    return SHUT | (SHUT_DREAMS | (SHUT_OLEN if gs.get('olenDream', True) else set()) if dreams else set())


DREAM_CHEST = re.compile(r'^Dream (\w+) - map (\d+) chest \d+$')
DREAM_CHEST_AT = re.compile(r'^Dream \w+ - map (\d+) chest (\d+)$')
# Dream chests the rooms research reaches no way to with the doors as the game has them and every item (2026-11-11:
# the dreams' rooms are not all researched - their map changes and scripted parts): got once the dream is entered,
# until the research covers them.  Every other dream chest only where he can walk to it.
DREAM_GAPS = {(44, 13), (44, 14), (42, 20), (102, 31), (102, 32), (103, 8), (103, 12), (103, 13), (104, 2), (104, 20),
              (106, 28), (107, 3), (127, 3), (127, 4), (53, 9), (53, 10), (53, 11), (53, 12)}
# A dream's chests: got once its first map is entered (dreams are not shuffled; inside them the randomizer's own
# dream rules hold).  Olen's: from his house (303).
DREAM_ENTRY = {'wendell': 44, 'twins': 109, 'bonaire': 41, 'giles': 100, 'kline': 123, 'elene': 53, 'meia': 440, 'olen': 303}


FREE = {421, 422, 423, 424, 425, 426, 385}      # (World.FREE_MAPS, MAP_LINKS: links of their own)


# (2026-12-25) a script exit the room research lists though nothing in the game ever starts its program: Bonaire's Dream 1's
# F 31 -> the end of her dream (no entity has it; it stood for a way past the lever and the wall switches)
GHOST_EXITS = {41: ('S:F 31:0',)}


def load():
    data = json.loads(gzip.decompress((HERE / 'tables' / 'alldoors.json.gz').read_bytes()))
    for m, ids in GHOST_EXITS.items():
        mm = data['maps'][str(m)]
        mm['script_warps'] = [x for x in mm['script_warps'] if x['id'] not in ids]
        mm['links'] = [x for x in mm['links'] if x['to'] not in ids]
    for m, mm in data['maps'].items():
        for w, need in mm.get('shut', {}).items():
            m_, i = int(m), int(w[1:])
            if m_ in FREE or (m_, i) in SHUT_NEED or i in SHUT_BEHIND.get(m_, ()): continue
            SHUT_BEHIND[m_] = tuple(sorted(SHUT_BEHIND.get(m_, ()) + (i,))); SHUT_NEED[(m_, i)] = need
    return data


def _murgg_woods_4():
    """Map 385's links (see World.MAP_LINKS): the three corridors, the bridge ends, and what lowered blocks open."""
    H = {'L': ('W20', 'W21', 'W22', 'W23'), 'M': ('W28', 'W29', 'W16', 'W17'), 'R': ('W18', 'W19', 'W14', 'W15'),
         'BW': ('W24', 'W25'), 'BE': ('W12', 'W13')}
    L, M = 'node:385:W20', 'node:385:W28'
    down = {'L': [L], 'R': [M], 'LM': [L], 'MR': [M, L], 'LMR': [M, L]}
    out = {}
    for ws in H.values():                                           # one corridor / bridge end: one place
        for a in ws: out[a] = [(b, [[]]) for b in ws if b != a]
    for end, steps in (('BW', (('L', 'L'), ('LM', 'M'), ('LMR', 'R'), ('LMR', 'BE'))),
                       ('BE', (('R', 'R'), ('MR', 'M'), ('LMR', 'L'), ('LMR', 'BW')))):
        for a in H[end]:
            for d, h in steps: out[a] += [(b, [list(down[d])]) for b in H[h]]
    return out


def _one_door(o):
    """A key door's one name: the research names it by its entity ('124.14') or by that one's program ('124.C 14')."""
    m, r = o.split('.', 1)
    if ' ' not in r or r[0] not in 'ACF': return o
    k, n = r.split(); hit = [e['index'] for e in _raw(int(m), 'map.json')['entities'] if e['programs'].get(k) == int(n) + 128]
    return '%s.%d' % (m, hit[0]) if hit else o


def _real_doors(x):
    """Every key need below x: its doors under their one names, each once (a key opens one door for good)."""
    if isinstance(x, dict):
        if 'quantity' in x and 'doors' in x: x['doors'] = sorted({_one_door(o) for o in x['doors']}); x['quantity'] = len(x['doors']); return
        x = x.values()
    elif not isinstance(x, list): return
    for v in x: _real_doors(v)


class World:
    SHOPS = {"Merrick's Shop: ": "Merrick's Shop: Item traded for 20 Gilded Falcons",
             "Lurvy's Shop: ": "Lurvy's Shop: Item #1", "Naomi's Shop: ": "Naomi's Shop: Item #1"}
    SOURCE_EXTRA = {   # (user 2026-11-08) Magyscar 2 (map 87): needs a wand or bombs
        "Magyscar: Chest behind vines in switchable platforms room": [['Fire Wand'], ['Ice Wand'], ['Bomb']]}

    # User rules for single links (2026-11-08): (map, from, to, needs) added to the research's links.
    # Nirude's Lair 1 (map 421): the elevated arena (many faces fight -> both falling chests -> elevator) is doable
    # from the lower area.
    EXTRA_LINKS = [(421, w, 'W1', [[]]) for w in ('W0', 'W2', 'W5', 'W7')]
    # Murgg Woods 1 (map 382, 2026-11-09): the wall switch at (3,36) (C 20) sets temp flag 0x80C8 for ~13 s
    # (3x240+60 frames), which lowers the stairway cover at (21-22,41-42) (C 9) flush with the h3 shelves: the
    # low floor (W5, W6 - behind the bomb rock) reaches the west shelf (W3, W8).  Switch puzzle = free (user rule);
    # the randomizer's own logic has the bridge cave, the west A2 chests and A1 all in one node behind the bomb.
    EXTRA_LINKS += [(382, a, b, [[]]) for a in ('W5', 'W6') for b in ('W3', 'W8')]
    # Lars Crypt 2 (map 22, 2026-12-25): the switch by the way in (W11) is broken (C 23's text) and the working one is past
    # the gate; in from there the stone statue (7, F 1 -> C 6) calls two platforms and a rock for a while.
    EXTRA_LINKS += [(22, 'W11', w, [['puzzle']]) for w in ('W1', 'W6', 'W7', 'W8', 'W9', 'W10')]
    # Maps whose insides are all puzzles / fights / platforms with no item needs (user rule; the randomizer's own
    # logic has Nirude's Lair as one node with nothing needed inside): every way in reaches every warp, chest and
    # flag of the map.
    FREE_MAPS = {421, 422, 423, 424, 425, 426}
    # Murgg Woods 4 (map 385) block puzzle, from its scripts (2026-11-09; user: "all the blocks need to be lowered
    # to get through", a wrong switch sends him back).  Three 2x2 stairway covers (entities 6/7/8, C 7/8/9) stand where
    # the h4 bridge (y46-47) crosses the three h2 corridors; each is down while its flag is set (L 0x0268, M 0x0269,
    # R 0x026A).  Up (as found) its top is 2 units above the bridge and its underside 32 px above the corridor floor,
    # so the corridor runs under it (as the research has it); down, its top is flush with the bridge and it parts the
    # corridor.  A lowered block lets him off the bridge into its corridor.  Six floor switches (C 1-6): top-left
    # clears L, toggles M; top-middle clears M, sets R; top-right clears L, toggles M, clears R; bottom-left toggles L;
    # bottom-middle clears all; bottom-right toggles L, clears M.  From all up: L = bottom-left; L+M = top-left,
    # bottom-left; M+R = top-middle, top-left; all = top-middle, top-left, bottom-left (L and M only meet in the
    # bottom-left toggle, so the left corridor's south half is needed - it is entered by its own panels or, block up,
    # from its north half).  Bottom-middle resets.  So the bridge needs the corridors whose switches it uses.
    MAP_LINKS = {385: _murgg_woods_4()}
    # Overworld E1 after Nirude (map 439): its lair doors W4-W9 open once the faces / Mini-Nirudes are beaten - the
    # Spring Bean is needed for those, and the top-left head only from E1's top-left entrance (W1, from D1) (user;
    # randomizer logic: e1_left <-> nirude_lair needs e1_top_left and e1_behind_spring).
    LINK_EXTRA = {(439, 'W%d' % i): ['Spring Bean', 'node:439:W1'] for i in range(4, 10)}
    # (2026-12-25) what the room research had as free: Nava's Keep's gate (144 W3) stands
    # shut until the twelve lamps of the two halls (430, 429) are lit; the way between Nava's cabin and the keep (144 W6)
    # is locked, Nava in it, until he has both the Bombs and the Merman Boots; the lid in Coal Mine 3 (63 W3) takes a bomb.
    LAMPS = ['flag:0x%04X' % f for f in range(0x03C0, 0x03CC)]
    LINK_EXTRA[(144, 'W3')] = LAMPS
    LINK_EXTRA[(144, 'W6')] = ['Bomb', 'Merman Boots']
    LINK_EXTRA[(63, 'W3')] = ['Bomb']
    LINK_EXTRA[(124, 'W0')] = ['flag:0x0327']                  # (shut until it was opened once from map 128's side)
    LINK_EXTRA[(124, 'W2')] = ['flag:0x0328']
    # (2026-12-25, user) Bonaire's Dream 1: the lever that opens this warp for 0.7 s can only be set off in time with a Bomb
    LINK_EXTRA[(41, 'W2')] = ['Bomb']
    LINK_EXTRA[(342, 'W23')] = ['flag:0x0402', 'flag:0x0403']  # (plain floor until both are set)

    def __init__(self, data, dreams=False):
        self.maps = data['maps']; self.dreams = dreams; _real_doors(self.maps)
        for m in self.maps.values():
            for w in m['warps'] + m['script_warps']:
                w['to_map0'] = w['to_map']; w['to_map'] = INOA_ALIAS.get(w['to_map'], w['to_map'])
            for w in m['warps']: w['to_map'] = SEED_SLOTS.get(w['to_map'], w['to_map'])     # (op 53 loads its map as is)
        table = {k: v for k, v in data.get('remaps', {}).items() if int(k) not in SEED_SLOTS}
        table.update({str(k): v for k, v in SEED_REMAPS.items()})
        def left(mi):
            nm = self.maps[str(mi)]['name'].lower()
            if mi == 12: return True
            if mi in RANDO_INOA: return False
            if dreams and is_dream(nm): return any(x in nm for x in DREAM_LEFT_OUT) or ('olen' in nm and not _OLEN)
            return any(x in nm for x in LEFT_OUT)
        self.left_out = {int(k) for k in self.maps if left(int(k))}
        self.remaps = {int(k): [r for r in v if r[1] not in self.left_out and r[0] not in self.left_out]
                       for k, v in table.items() if int(k) not in INOA_ALIAS and int(k) not in self.left_out}
        self.remaps = {k: v for k, v in self.remaps.items() if v}
        self._land = {}
        self.links = collections.defaultdict(list); self.dest = {}; self.entry = {}
        # (2026-11-09) what standing at a landing needs (its squares' needs: deep water - boots, an object's box): by
        # warp (to map, from map, how) and by node (none when any landing on it needs nothing)
        self.entry_need = {}; nn = collections.defaultdict(list); free = set()
        self.sources = []; self.flag_setters = collections.defaultdict(list); self.keys = []
        for k, m in self.maps.items():
            mi = int(k)
            for l in m['links']:
                if mi == 332: continue            # (the cellar's inner door wants a key and no key is meant for it: never trusted)
                self.links[(mi, l['from'])].append((l['to'], l['needs']))
            for w in m['warps']: self.dest[(mi, w['id'])] = (w['to_map'], tuple(w['to'][:2]), w['kind'], 'warp ' + w['id'][1:])
            for sw in m['script_warps']: self.dest[(mi, sw['id'])] = (sw['to_map'], tuple(sw['to'][:2]), 'script', 'script ' + sw['id'][2:])
            for e in m['entries']:
                at = landed((mi, e['at'] or e['id']))[1]; self.entry[(mi, e['from_map'], e['from'])] = at
                if e.get('need'):
                    self.entry_need[(mi, e['from_map'], e['from'])] = e['need']
                    nn[(mi, at)] += [x for x in e['need'] if x not in nn[(mi, at)]]
                else: free.add((mi, at))
            for s in m['item_sources']:
                needs = s['needs']
                if not needs and s['name'].startswith('dreamchest:'):     # (a dream chest the research finds no way to:
                    nodes = {l['from'] for l in m['links']} | {w['id'] for w in m['warps']} | {e['at'] or e['id'] for e in m['entries']}
                    needs = {n: [[]] for n in sorted(nodes)}          #  its room reached)
                self.sources.append((s['name'], mi, needs))
            for f in m['flags_set']: self.flag_setters[f['flag']].append((mi, f['needs']))
            for ks in m['key_sources']: self.keys.append((mi, ks.get('needs', {})))
        self.node_need = {n: v for n, v in nn.items() if n not in free}
        for n in WATER_NODES: self.node_need[n] = [['Merman Boots']]
        for n, to in FLAIL_LINKS: self.links[n] = [(w, [['Iron Flail'], ['Steel Flail']] if w == to else nd) for w, nd in self.links.get(n, ())]
        self.units = dream_units(_OLEN) if dreams else {}
        for (k, _), u in self.units.items():       # (standing at the door that asks: its items open the way in)
            self.links[(k, 'IN')] = [('OUT', u['gate'])]
            at = self.land(u['map'], u['land']); u['nodes'] = [(u['map'], at)] if at else [(u['map'], w['id']) for w in self.maps[str(u['map'])]['warps']]
        if dreams:
            for m, e in ((435, 'S:B 2:32'), (436, 'S:B 2:32'), (437, 'S:B 2:32'), (438, 'S:B 2:33')): self.links[(m, 'W0')].append((e, [[]]))
            gate = {}                              # (DREAM_STEPS: what the room research has no way for)
            for u in self.units.values():
                for m in DREAM_MAPS[u['index']]: gate[m] = u['gate']
            for m, seen_, to_ in DREAM_STEPS:
                n = [a_ + ['node:%d:%s' % (m, x) for x in seen_] for a_ in gate[m]]
                for x in seen_:
                    self.links[(m, x)] += [(y, n) for y in to_ if isinstance(y, str)]
                for y in to_:
                    if isinstance(y, int):
                        self.sources = [(s, mi, {**pw, **{x: n for x in seen_}}) if s == 'dreamchest:%d:%d' % (m, y) else (s, mi, pw) for s, mi, pw in self.sources]
            # (Bonaire's wall switches take the Dagger or a sword, nothing else: build_seed.BONAIRE_GATE)
            blade = [[s] for s in ('Dagger',) + UPGRADES['Sword upgrade']]
            for f in ('0x02AD', '0x02AE'):
                self.flag_setters[f] = [(m, {w: _and(n, blade) for w, n in pw.items()} if m in (41, 42) else pw) for m, pw in self.flag_setters[f]]
        # (2026-12-25) the two Lake Shrine chains (map 352, D 20 / D 21) break to a sword or the Dagger, a flail or a bomb only
        chain = [[s] for s in ('Dagger',) + UPGRADES['Sword upgrade']] + FLAIL + [['Bomb']]
        for f in ('0x03F3', '0x03F4'):
            self.flag_setters[f] = [(m, {w: _and(n, chain) for w, n in pw.items()} if m == 352 else pw) for m, pw in self.flag_setters[f]]
        self.flag_setters['0x038A'] = [(m, {w: _and(n, LEVERS) for w, n in pw.items()} if m == 136 else pw) for m, pw in self.flag_setters.get('0x038A', [])]
        for m, frm, to, needs in self.EXTRA_LINKS: self.links[(m, frm)].append((to, needs))
        for (m, frm), lst in list(self.links.items()):
            self.links[(m, frm)] = [(to, [list(alt) + [x for x in self.LINK_EXTRA[(m, to)] if x not in alt] for alt in needs]) if (m, to) in self.LINK_EXTRA
                                    else (to, needs) for to, needs in lst]
        self.links[(78, 'W1')].append(('W3', [[]]))                  # (self_landing: set down in the room, not in the pit)
        self.links[(144, 'W6')] = [(to, [alt + ['Bomb', 'Merman Boots'] for alt in n]) for to, n in self.links[(144, 'W6')]]
        self.node_need[(144, 'W6')] = [['Bomb', 'Merman Boots']]     # (set down there without them he is locked in)
        self.flag_setters['0x03CC'] = [(m, {w: _and(n, [self.LAMPS]) for w, n in pw.items()} if m == 144 else pw) for m, pw in self.flag_setters.get('0x03CC', [])]
        for m, table in self.MAP_LINKS.items():
            for frm, lst in table.items(): self.links[(m, frm)] = list(lst)
        # (2026-12-24) Lars' Crypt's grave on Overworld C2 (map 10 W12, its copy 331 W3) is under rocks until 0x2C6 or 0x15C
        # (build_seed.apply_crypt_door): the Bouquet opens it (F 2 asks 0xE8 too), coming up out of it does, and Lars Crypt
        # 1's inner door does.  The research has the square free, and the bouquet scene as a way of its own: it is that door.
        opens = [['Bouquet', 'flag:0x00E8']]
        for m, w in GRAVES:
            for (mm, frm), lst in list(self.links.items()):
                if mm == m: self.links[(mm, frm)] = [(to, opens + [['flag:0x02C6'], ['flag:0x015C']] if to == w else n) for to, n in lst if to != 'S:C 7:26']
        graves = dict(GRAVES)
        self.flag_setters['0x02C6'] = [(m, {a: [[]] if a == graves[m] else opens for a in pw}) if m in graves else (m, pw)
                                       for m, pw in self.flag_setters.get('0x02C6', [])] + [(21, {'W0': [[]]})]
        for m in self.FREE_MAPS:
            mm = self.maps.get(str(m))
            if mm is None: continue
            ins = [w['id'] for w in mm['warps']] + [e['id'] for e in mm['entries'] if not e['at']]
            outs = [w['id'] for w in mm['warps']] + [w['id'] for w in mm['script_warps']]
            for a_ in ins: self.links[(m, a_)] = [(b_, [[]]) for b_ in outs if b_ != a_]
            every = {a_: [[]] for a_ in ins}
            self.sources = [(n, mi, every if mi == m else pw) for n, mi, pw in self.sources]
            for f, setters in self.flag_setters.items():
                self.flag_setters[f] = [(mi, every if mi == m else pw) for mi, pw in setters]
            self.keys = [(mi, every if mi == m else pw) for mi, pw in self.keys]
        # (SHUT_BEHIND: from where he comes out, all the door itself has, and the door for what the room's other doors ask of it)
        for m, ws in SHUT_BEHIND.items():
            for w, a in (('W%d' % i, 'A%d' % i) for i in ws):
                ask = list(SHUT_NEED.get((m, int(w[1:])), []))
                for (mm, frm), lst in self.links.items():
                    if (m, int(w[1:])) not in SHUT_NEED and mm == m and frm not in (w, a): ask += [x for to, n in lst if to == w for x in n if x not in ask]
                self.links[(m, a)] += [(to, n) for to, n in self.links.get((m, w), ()) if to != w] + ([(w, ask)] if ask else [])
                if (m, w) in self.node_need: self.node_need.setdefault((m, a), self.node_need[(m, w)])
                put = lambda pw: {**pw, a: pw[w]} if w in pw and a not in pw else pw
                self.sources = [(n, mi, put(pw) if mi == m else pw) for n, mi, pw in self.sources]
                for f, setters in self.flag_setters.items(): self.flag_setters[f] = [(mi, put(pw) if mi == m else pw) for mi, pw in setters]
                self.keys = [(mi, put(pw) if mi == m else pw) for mi, pw in self.keys]
        if dreams:                                 # (Kline's Dream 2: two doors that only map 128's side opened stand open:
            opened = ('flag:0x0327', 'flag:0x0328')                        #  build_seed.open_story_walls)
            for (mm, frm), lst in list(self.links.items()):
                if mm == 124: self.links[(mm, frm)] = [(to, [[x for x in alt if x not in opened] for alt in n]) for to, n in lst]
        for f, a in (('0x0591', 'A0'), ('0x0592', 'A1'), ('0x0593', 'A2'), ('0x0594', 'A6'), ('0x0595', 'A7'), ('0x05AC', 'A3'), ('0x05AD', 'A4'), ('0x05AE', 'A5')):
            self.flag_setters[f].append((381, {a: [[]]}))         # (the portal he comes out of lights up: build_seed.light_portals)
        out = []
        for name, m, pw in self.sources:
            for pre, anchor in self.SHOPS.items():
                if name.startswith(pre) and name != anchor:
                    a = next((x for x in self.sources if x[0] == anchor), None)
                    if a is not None:
                        f = re.search(r'traded for (\d+) Gilded Falcons', name)
                        extra = ['falcons:' + f.group(1)] if f else []
                        pw = {w: [list(alt) + extra for alt in n] for w, n in a[2].items()}; m = a[1]
                    break
            extra = self.SOURCE_EXTRA.get(name)
            if extra: pw = {w: [list(alt) + list(e) for alt in n for e in extra] for w, n in pw.items()}
            out.append((name, m, pw))
        self.sources = out

    def land(self, m, sq):
        k = (m, sq); c = self._land.get(k, 0)
        if c == 0:
            c = self._land_(m, sq); c = self._land[k] = c and landed((m, c))[1]
        return c

    def _land_(self, m, sq):
        mm = self.maps.get(str(m))
        if mm is None: return None
        x, y = sq; best = None
        for w in mm['warps']:
            x1, y1, x2, y2 = w['rect']
            d = max(x1 - x, x - x2, 0) + max(y1 - y, y - y2, 0)
            if d <= 2 and (best is None or d < best[0]): best = (d, w['id'])
        if best: return best[1]
        for e in mm['entries']:
            if any(abs(a - x) + abs(b - y) <= 1 for a, b in e['squares']): return e['at'] or e['id']
        return None

    def warps(self, m): return [w['id'] for w in self.maps[str(m)]['warps']]


PUZZLE = 'puzzle'                      # (2026-12-25, user: a way that rests on barrels, rocks or pillars holding a switch down can be
                                       #  spoilt - broken on an enemy, pushed wrong - and is undone once he leaves: good for
                                       #  getting there; for getting out only where he can leave by a two-way door and come
                                       #  back in to find it as it was: softlocks())
_TOK = {}                              # (a need token, parsed once: (kind, ...) - solve / traps read it, same answers)


def _tok(t):
    k = _TOK.get(t)
    if k is None:
        if t.startswith('falcons:'): k = (1, int(t[8:]))
        elif t == PUZZLE: k = (5,)
        elif t.startswith('node:'): _, nm, nw = t.split(':'); k = (2, (int(nm), nw))
        elif t.startswith('flag:'): k = (3 if int(t[5:], 16) & 0x8000 else 4, t[5:])
        else: k = (0,) + next(((up, tiers.index(t)) for up, tiers in UPGRADES.items() if t in tiers), (None, 0))
        _TOK[t] = k
    return k


class _Index:
    """solve()'s questions in the order each round asks them - item sources, then flags, then keys - as numbers, and the
    numbers of each map (none of them can be answered before its map is entered)."""
    def __init__(self, world):
        self.of = (world.sources, world.flag_setters, world.keys)
        self.sources = world.sources; self.flags = list(world.flag_setters.items()); self.keys = world.keys
        self.known = set(world.flag_setters); self.temp = [int(f, 16) & 0x8000 != 0 for f, _ in self.flags]
        self.by_map = collections.defaultdict(list); n = 0
        for _, m, _ in self.sources: self.by_map[m].append(n); n += 1
        for _, setters in self.flags:
            for m in {m for m, _ in setters}: self.by_map[m].append(n)
            n += 1
        for m, _ in self.keys: self.by_map[m].append(n); n += 1
    def same(self, world):
        return (self.of[0] is world.sources and self.of[1] is world.flag_setters and self.of[2] is world.keys
                and len(self.flags) == len(world.flag_setters))


_NAMES = [None, None, None]                        # (the placement last asked about: its items by plain name, the dream chests' other names)


def _names(placement):
    if _NAMES[0] is not placement:
        byname = {plain(k): v for k, v in placement.items()}; alias = {}   # (a dream chest: the research's source
        for k, v in placement.items():                                     #  'dreamchest:map:entity', got under the spoiler's name too)
            mo = DREAM_CHEST_AT.match(plain(k))
            if mo: byname['dreamchest:%s:%s' % mo.groups()] = v; alias['dreamchest:%s:%s' % mo.groups()] = plain(k)
        _NAMES[:] = placement, byname, alias
    return _NAMES[1], _NAMES[2]


def solve(world, placement, start, inventory=(), redirect=None, dreams=False, init=None, stop=None, puzzles=True):
    """Fixed point: nodes reached, items had, flags set (temporary ones per map), locations got.  dreams: Nightmare
    mode - the dream doors of Inoa 241 lead into the dreams (DREAM_DOORS); a dream chest is got once its map is.
    stop: a set of nodes - return as soon as one is reached (softlocks only asks whether he gets home).
    (2026-12-25, user: "Making an all door randomizer seed should be a 2 minute effort or less")  Round after round everything
    still shut is asked again, in one order; what has been refused is now left asleep until one of the tokens it stopped
    at is met (watch), as asking sooner gets the same no - the answers, and their order, are what asking all gave."""
    have = collections.Counter(inventory); flags = set(); got = set(); reached = set(start); keys_got = 0
    if init is not None:                           # (a spot's own state: _Bits.state)
        have = collections.Counter(init[0]); flags = set(init[1]); keys_got = init[2]; got = set(init[3])
    door_w = {}
    woven = getattr(world, 'dreams', False)         # (dreams woven in: no door of Inoa leads into a dream)
    if dreams and not woven:
        for sq, dm, land, gate in DREAM_DOORS:
            door_w.setdefault(sq, [w['id'] for w in world.maps['241']['warps'] if w['rect'][0] <= sq[0] <= w['rect'][2] and w['rect'][1] <= sq[1] <= w['rect'][3]])
    X = world.__dict__.get('index')
    if X is None or not X.same(world): X = world.__dict__['index'] = _Index(world)
    known_flags = X.known; slots = getattr(world, 'dream_slots', None)
    key_doors = set(init[4]) if init is not None and len(init) > 4 else set()
                           # (keys are one counter in the game and each door uses one: a key door counts as open only
                           #  while the keys got cover every key door met so far - no key is trusted twice)
    TOK = _TOK; hget = have.get; watch = {}        # watch: token (item, falcon count, node, flag, 'KEYS', map) -> who waits for it
    def ok(needs, m, who, pz=True):                # (any alternative with every token met; who waits for the tokens that stopped it)
        shut = []
        for alt in needs:
            for t in alt:
                if t.__class__ is dict:
                    key_doors.update(t['doors'])
                    if keys_got >= len(key_doors): continue
                    shut.append('KEYS'); break
                k = TOK.get(t) or _tok(t); c = k[0]
                if c == 0:
                    if hget(t) or (k[1] is not None and hget(k[1], 0) > k[2]): continue
                    shut.append(t)
                    if k[1] is not None: shut.append(k[1])
                elif c == 1:
                    if hget('Gilded Falcon', 0) >= k[1]: continue
                    shut.append('Gilded Falcon')
                elif c == 2:
                    if k[1] in reached: continue
                    shut.append(k[1])
                elif c == 5:                       # (PUZZLE: puzzles: True, or the nodes it can be tried again from)
                    if pz: continue
                elif c == 3:
                    if (m, k[1]) in flags: continue
                    shut.append((m, k[1]))
                elif k[1] in flags or k[1] not in known_flags: continue
                else: shut.append(k[1])
                break
            else: return True
        for t in shut:
            if t in watch: watch[t].append(who)
            else: watch[t] = [who]
        return False
    def wait(t, who): watch.setdefault(t, []).append(who)
    def from_here(m, per_w, who):
        if m not in maps_in: return False          # (no node of the map reached: asked when one is - _Index.by_map)
        for w, n in per_w.items():
            if (m, w) in reached:
                if ok(n, m, who, puzzles is True or (m, w) in puzzles): return True
            else: wait((m, w), who)
        return False
    # Who is asked when: a node (its ways out) in a round's walk, lowest first; a question (its number) after it, in order.
    # One woken before its turn in the round is asked in it, else in the next one.
    walk_now = []; walk_next = set(); walked = {}; at = None; round_ = 0     # (at: the node the walk has come to; None: not walking)
    ask_now = []; ask_next = set(); asked = -1                              # (asked: the question now asked)
    def fire(t):
        for who in watch.pop(t, ()):
            if who.__class__ is tuple:
                if at is not None and who > at and walked.get(who) != round_: heapq.heappush(walk_now, who)
                else: walk_next.add(who)
            elif who > asked: heapq.heappush(ask_now, who)
            else: ask_next.add(who)
    def enter(m):
        maps_in.add(m)
        for i in X.by_map.get(m, ()):
            if i > asked: heapq.heappush(ask_now, i)
            else: ask_next.add(i)
        fire(m)
    byname, alias = _names(placement)
    changed = True
    gaps = []                                      # (DREAM_GAPS chests: (name, item, the dream's first map))
    if dreams and not woven:                       # (woven: DREAM_STEPS says how each is reached)
        for name, item in byname.items():
            mo = DREAM_CHEST.match(name); at_ = DREAM_CHEST_AT.match(name)
            if mo and at_ and (int(at_.group(1)), int(at_.group(2))) in DREAM_GAPS:
                gaps.append((name, item, DREAM_ENTRY.get(mo.group(1).lower(), int(mo.group(2)))))
    maps_in = set()
    for m in {mm for mm, _ in reached}: enter(m)
    order = {n: 0 for n in reached}                # (the order nodes are first reached in)
    def arrive_ok(src, n, need):
        # (a damage floor - lava, spikes: Charm Boots alone - hurts but does not hold him: not stranded)
        return (not need or ok(need, n[0], src) or (['Charm Boots'] in need and not any('Merman Boots' in a_ for a_ in need)))
    walk_next.update(reached); NS = len(X.sources); NF = NS + len(X.flags); links = world.links; dest = world.dest
    while changed:
        changed = False; round_ += 1
        walk_now = sorted(walk_next); walk_next.clear(); at = (-1 << 30, ''); todo = []
        while todo or walk_now:
            if todo: node = todo.pop()
            else:
                node = heapq.heappop(walk_now); at = node
                if walked.get(node) == round_: continue          # (woken twice)
            walked[node] = round_; m = node[0]; nxt = []; pz = puzzles is True or node in puzzles
            for w2, needs in links.get(node, ()):
                if ok(needs, m, node, pz): nxt.append((m, w2))
            d = redirect.get(node) if redirect else None
            if d is not None:
                for n, cm in d:
                    if cm is None or cm in maps_in:
                        if arrive_ok(node, n, world.node_need.get(n)): nxt.append(n)
                    else: wait(cm, node)
            elif node in dest:
                tm, sq, kind, how = dest[node]
                maps_ = [tm]
                if kind != 'script':
                    for v, cm, key in world.remaps.get(tm, ()):
                        if cm in maps_in: maps_.append(v)
                        else: wait(cm, node)
                for tm2 in maps_:
                    en = world.entry.get((tm2, m, how))
                    nd = world.entry_need.get((tm2, m, how))
                    if en is None and (tm2 != tm or tm in RANDO_INOA or tm in SEED_COPIES or m in SEED_COPIES): en = world.land(tm2, sq); nd = world.node_need.get((tm2, en))
                    if en is not None and arrive_ok(node, (tm2, en), nd): nxt.append((tm2, en))
            for n in nxt:
                if n not in reached:
                    reached.add(n); todo.append(n); changed = True; order[n] = len(order)
                    if n[0] not in maps_in: enter(n[0])
                    fire(n)
                    if stop is not None and n in stop: return reached, have, flags, got
        at = None
        for name, item, dm_ in gaps:               # (DREAM_GAPS: got once the dream is entered)
            if name not in got and dm_ in maps_in:
                got.add(name); have[item] += 1; changed = True; fire(item)
        while ask_now and ask_now[0] < NS:
            i = heapq.heappop(ask_now)
            if i == asked: continue
            asked = i; name, m, per_w = X.sources[i]
            if name not in got and from_here(m, per_w, i):
                got.add(name); item = byname.get(name); changed = True
                if name in alias: got.add(alias[name])
                if item: have[item] += 1; fire(item)
        asked = NS - 1
        if dreams and not woven:
            in_241 = sorted(w for (mm, w) in reached if mm == 241)
            for sq, dm, land, gate in DREAM_DOORS:
                if not ok(gate, None, -1): continue
                ws = door_w[sq]; at_m, at_ws = 241, in_241   # (he can stand at the door: a link to its square's portal, or on it)
                if slots and dm in slots:          # (dungeon doors shuffled: another entrance leads to this nightmare)
                    at_m, w0 = slots[dm]; ws = [w0]; at_ws = sorted(w for (mm, w) in reached if mm == at_m)
                if not any(w in ws or any(w2 in ws and ok(n, at_m, -1) for w2, n in links.get((at_m, w), ())) for w in at_ws):
                    continue
                en = world.land(dm, land)
                nodes = [(dm, en)] if en else [(dm, w['id']) for w in world.maps[str(dm)]['warps']]
                for n in nodes:
                    if n not in reached:
                        reached.add(n); walk_next.add(n); changed = True; order[n] = len(order)
                        if n[0] not in maps_in: enter(n[0])
                        fire(n)
        while ask_now:
            i = heapq.heappop(ask_now)
            if i == asked: continue
            asked = i
            if i < NF:
                f, setters = X.flags[i - NS]
                if X.temp[i - NS]:
                    for m, pw in setters:
                        if (m, f) not in flags and from_here(m, pw, i): flags.add((m, f)); changed = True; fire((m, f))
                elif f not in flags and any(from_here(m, pw, i) for m, pw in setters): flags.add(f); changed = True; fire(f)
            elif i not in got:                     # (a key: its number is kept with the locations until the end)
                m, pw = X.keys[i - NF]
                if not pw or from_here(m, pw, i):
                    if any((m, w) in reached for w in world.warps(m)): got.add(i); keys_got += 1; changed = True; fire('KEYS')
                    else:
                        for w in world.warps(m): wait((m, w), i)
        asked = -1; ask_next.discard(-1); ask_now = sorted(ask_next); ask_next.clear()
    got = {x for x in got if x.__class__ is not int}
    solve.reached = reached; solve.order = order
    return reached, have, flags, got


class _Bits:
    """The need tokens as bits of a number, for softlocks(): a set of what he holds is one number.  An upgrade's later
    tier and a higher falcon count hold the earlier ones; a flag nothing sets counts as met, as solve() has it."""
    def __init__(self, world):
        self.world = world; self.bit = {}; self.temp = 0; self.known = set(world.flag_setters)
        toks = {t for tiers in UPGRADES.values() for t in tiers}
        needs = [n for ls in world.links.values() for _, n in ls] + [n for n in world.node_need.values()] + [n for n in world.entry_need.values()]
        for n in needs:
            for a in n: toks |= {self.key(t) for t in a}
        for i, t in enumerate(sorted(toks, key=str)):
            self.bit[t] = 1 << i
            if isinstance(t, str) and t.startswith('flag:') and int(t[5:], 16) & 0x8000: self.temp |= 1 << i
        self.falcons = sorted(int(t[8:]) for t in toks if isinstance(t, str) and t.startswith('falcons:'))
        self.links = {u: [((u[0], w2), self.alts(n)) for w2, n in ls] for u, ls in world.links.items()}
        self.dream_maps = set() if world.dreams else {d for _, d, _, _ in DREAM_DOORS} | {int(k) for k, m in world.maps.items() if is_dream(m['name'])}
        self._need = {}
    @staticmethod
    def key(t): return ('key', tuple(t.get('doors') or ())) if isinstance(t, dict) else t
    def hold(self, t):
        """What holding / having met t is."""
        t = self.key(t)
        if isinstance(t, str):
            for up, tiers in UPGRADES.items():
                if t == up: return self.bit[tiers[0]]
                if t in tiers: return sum(self.bit[x] for x in tiers[:tiers.index(t) + 1])
            if t.startswith('falcons:'): return sum(self.bit['falcons:%d' % n] for n in self.falcons if n <= int(t[8:]))
            if t.startswith('flag:') and t[5:] not in self.known and not int(t[5:], 16) & 0x8000: return 0
        return self.bit.get(t, 0)
    def alts(self, needs):
        out = []
        for a in needs:
            x = 0
            for t in a: x |= self.hold(t)        # (PUZZLE's bit: never held - reach())
            out.append(x)
        return out
    def need(self, nd):                            # (a landing's own needs; a damage floor hurts, no more)
        if not nd: return None
        k = id(nd)
        if k not in self._need:
            self._need[k] = (nd, None if ['Charm Boots'] in nd and not any('Merman Boots' in a for a in nd) else self.alts(nd))
        return self._need[k][1]
    def state(self, g, m):
        """solve()'s init for a set: (items, flags, keys, got, key doors)."""
        have = collections.Counter(); flags = set(); keys = set()
        for t, b in self.bit.items():
            if not g & b: continue
            if isinstance(t, tuple): keys.update(t[1]); continue
            k = _tok(t) if not t.startswith('node:') else (2,)
            if k[0] == 0 and k[1] is not None: have[k[1]] = max(have[k[1]], k[2] + 1)
            elif k[0] == 0: have[t] = 1
            elif k[0] == 1: have['Gilded Falcon'] = max(have['Gilded Falcon'], k[1])
            elif k[0] == 3: flags.add((m, k[1]))
            elif k[0] == 4: flags.add(k[1])
        return have, flags, len(keys), set(), keys


def softlocks(world, placement, start, inv, redirect, dreams, allow=None):
    """After solve() of the layout: where he could be stuck for good, as a set of ('spot', node) - he can stand there and
    not get back to where the rest of the world is reached from - and ('stand', from, node) - a warp he can take that
    sets him down where he may not be able to stand (deep water, an object's box).
    (user 2026-12-23: "warps could lead to all locations as long as the player never softlocks")  He need not have
    collected what the logic could: each spot is judged with only what EVERY way to it needs (the greatest fixed point
    over all walks and warps: starting items, item needs, flags, opened key doors), plus what he finds from there on.
    allow: spots not asked about (stuck before the change too); then the first new one ends the check with None."""
    reached, order = solve.reached, solve.order
    B = world.__dict__.get('bits') or world.__dict__.setdefault('bits', _Bits(world))
    maps = {m for m, _ in reached}; allow_ = allow or frozenset(); dream_maps = B.dream_maps
    walks = B.links; warps = {}                    # (where each walk / warp goes, and what it takes)
    for u in reached:
        d = redirect.get(u) if redirect else None
        if d is not None: T = [(n, world.node_need.get(n)) for n, cm in d if cm is None or cm in maps]
        elif u in world.dest:
            T = []; tm, sq, kind, how = world.dest[u]
            for t2 in [tm] + ([v for v, cm, _ in world.remaps.get(tm, ()) if cm in maps] if kind != 'script' else []):
                at = world.entry.get((t2, u[0], how)); nd = world.entry_need.get((t2, u[0], how))
                if at is None and (t2 != tm or tm in RANDO_INOA or tm in SEED_COPIES or u[0] in SEED_COPIES): at = world.land(t2, sq); nd = world.node_need.get((t2, at))
                if at is not None: T.append(((t2, at), nd))
        else: continue
        T = [(n, B.need(nd)) for n, nd in T if n in reached]
        if T: warps[u] = T
    again = {u for u, T in warps.items() if any(v != u and any(n == u for n, _ in warps.get(v, ())) for v, _ in T)}   # (out and in again)
    spoil = B.bit.get(PUZZLE, 0)
    first = set(start); own = 0; bit = B.bit
    for t in inv: own |= B.hold(t)
    G = {s_: own for s_ in start}; todo = collections.deque(start); queued = set(start); lasting = ~B.temp
    puzzle = ~bit.get(PUZZLE, 0)
    def reach(v, g):
        if v in first: return
        old = G.get(v); g &= puzzle; n2 = g if old is None else old & g
        if n2 != old:
            G[v] = n2
            if v not in queued: queued.add(v); todo.append(v)
    def least(g, al):                              # (what he holds after any of the ways: what they have in common)
        x = g | al[0]
        for a in al[1:]: x &= g | a
        return x
    while todo:
        u = todo.popleft(); queued.discard(u); g = G[u]
        b = bit.get('node:%d:%s' % u)
        if b: g |= b
        for v, al in walks.get(u, ()):
            if al and v in reached: reach(v, least(g, al))
        for v, nd in warps.get(u, ()): reach(v, least(g & lasting, nd) if nd else g & lasting)   # (a room's own flags end with it)
    def meets(al, g): return any(a & ~g == 0 for a in al)
    bad = set()
    for u, T in warps.items():
        if u[0] in dream_maps or u not in G: continue
        for v, nd in T:
            if nd and not meets(nd, G[u]):
                bad.add(('stand', u, v))
                if allow is not None and ('stand', u, v) not in allow_: return None
    home = set(start); by = collections.defaultdict(list); count = {}
    for u, g in G.items():
        for v, al in walks.get(u, ()):
            if v in reached and meets(al, g | spoil if u in again else g): by[v].append((u, None))
        T = warps.get(u)                           # (a warp that can go two ways - a map's story copy - must be fine both ways)
        if T and all(nd is None or meets(nd, g) for _, nd in T):
            ts = {v for v, _ in T}; count[u] = len(ts)
            for v in ts: by[v].append((u, u))
    def close(todo):
        while todo:
            for u, w in by[todo.pop()]:
                if w is not None:
                    count[w] -= 1
                    if count[w]: continue
                if u not in home: home.add(u); todo.append(u)
    close(list(start))
    def exits(n): return bool(world.dreams and is_dream(world.maps[str(n[0])]['name']) if n[0] > 0 else False) or bool(world.links.get(n)) or n in world.dest or (redirect and n in redirect)
    left = [n for n in sorted(reached, key=lambda n: (-order.get(n, 0), n)) if n not in home and n in G and n[0] not in dream_maps
            and n[0] not in world.left_out and exits(n)]   # (no way out in the research at all: a gap in it, not a trap)
    keep = (solve.order, solve.reached)
    for n in left:
        if n in home: continue
        if ('spot', n) in allow_: bad.add(('spot', n)); continue
        if solve(world, placement, [n], (), redirect, dreams, init=B.state(G[n], n[0]), stop=home, puzzles=again)[0] & home:
            home.add(n); close([n])
        else:
            bad.add(('spot', n))
            if allow is not None: break
    solve.order, solve.reached = keep
    if allow is not None and not bad <= allow_: return None
    return frozenset(b for b in bad if b[0] != 'spot' or b[1] not in home)


class _World(ctypes.Structure):
    """doorcheck.c's World, field for field."""
    _fields_ = [(n, ctypes.c_int32) for n in 'nodes maps names items flags temps doors words sources flagsets keys bits falcon puzzlebit pad0 pad1'.split()] + \
               [(n, ctypes.c_void_p) for n in ('node_map need_alt alt_tok tok_kind tok_a tok_b tok_c door_list alt_bits link_at link_to link_need '
                'list_at arr_to arr_map arr_need arr_easy dest_list src_name src_alias src_item src_map src_per per_at per_node per_need '
                'fs_flag fs_temp fs_at set_map set_per set_temp key_map key_per warp_at warp_node bit_kind bit_a bit_b bit_door_at bit_door '
                'temp_of node_bit lasting own leave start_have starts').split()] + \
               [('nstart', ctypes.c_int32), ('pad2', ctypes.c_int32), ('need_name', ctypes.c_void_p), ('nneed', ctypes.c_int32), ('pad3', ctypes.c_int32)]


_DLL = []


def _dll():
    """doorcheck.dll (tools/doorcheck), or None where it cannot be loaded: the checks then run here, in Python."""
    if not _DLL:
        try:
            L = ctypes.CDLL(str(HERE / 'doorcheck.dll')); V, I = ctypes.c_void_p, ctypes.c_int
            L.dc_valid.argtypes = [V, V, V, V, I, V, V, V, I]; L.dc_solve.argtypes = [V, V, V, V, V]; L.dc_from.argtypes = [V, V, I, V, V]
        except (OSError, AttributeError): L = None
        _DLL.append(L)
    return _DLL[0]


class _Fast:
    """(2026-12-25, user: "Making an all door randomizer seed should be a 2 minute effort or less")  solve() and softlocks() for one
    placement on one world, as tables for doorcheck.dll: the same questions in the same order, so the same answers.
    Made and used inside _no_story_warps, All Doors only (without dreams, or with the dreams woven in)."""
    def __init__(self, world, placement, start, inv, need, dreams):
        assert world.dreams or not dreams; self.world = world; self.dll = _dll()
        self.B = B = world.__dict__.get('bits') or world.__dict__.setdefault('bits', _Bits(world))
        keep = self.keep = []; W = self.W = max(1, -(-len(B.bit) // 64)); T = self.T = _World()
        partner, ends, _, _, arr, drop = _tables(); per = [pw for _, _, pw in world.sources] + [pw for s in world.flag_setters.values() for _, pw in s] + [pw for _, pw in world.keys if pw]
        # -- the arrival lists: where a door given another landing sets him down, and each warp's own (world.dest) --
        dest = {}
        for u, (tm, sq, kind, how) in world.dest.items():
            out = []
            for t2, cm in [(tm, None)] + ([(v, cm) for v, cm, _ in world.remaps.get(tm, ())] if kind != 'script' else []):
                at = world.entry.get((t2, u[0], how)); nd = world.entry_need.get((t2, u[0], how))
                if at is None and (t2 != tm or tm in RANDO_INOA or tm in SEED_COPIES or u[0] in SEED_COPIES): at = world.land(t2, sq); nd = world.node_need.get((t2, at))
                out.append(((t2, at) if at is not None else None, cm, nd))
            dest[u] = out
        shared = list(arr.values()) + list(drop.values()) + [[(e, None)] for e in ends] + [[(x, None) for x in u['nodes']] for u in world.units.values()] + [[]]
        nodes = set(start) | set(dest) | set(world.links) | set(world.node_need) | set(partner) | set(drop) | {(int(m), w['id']) for m, x in world.maps.items() for w in x['warps']}
        nodes |= {(u[0], w) for u, ls in world.links.items() for w, _ in ls} | {n for ls in shared for n, _ in ls} | {n for ls in dest.values() for n, _, _ in ls if n}
        for n, u in world.units.items(): nodes |= {(n[0], 'OUT')} | set(u['exits'])
        self.nodes = nodes = sorted(nodes); self.at = at = {n: i for i, n in enumerate(nodes)}
        maps = sorted({n[0] for n in nodes} | {int(m) for m in world.maps} | {m for _, m, _ in world.sources} | {m for s in world.flag_setters.values() for m, _ in s} |
                      {m for m, _ in world.keys} | {cm for ls in shared for _, cm in ls if cm is not None} | {cm for ls in dest.values() for _, cm, _ in ls if cm is not None})
        mi = {m: i for i, m in enumerate(maps)}; flags = {f: i for i, f in enumerate(world.flag_setters)}
        items = {}; item = lambda t: items.setdefault(t, len(items)); T.falcon = item('Gilded Falcon'); temps = {}; doors = {}
        # -- what a way asks: alternatives of tokens (as solve()'s ok) and of bits (as softlocks()) --
        ids = {}; need_alt = [0]; alt_tok = [0]; tok = []; door_list = []; bits = []
        def ask(needs, m):
            k = (id(needs), m)
            if k in ids: return ids[k]
            keep.append(needs)
            for alt, x in zip(needs, B.alts(needs)):
                bits.append(x)
                for t in alt:
                    if isinstance(t, dict):
                        a = len(door_list); door_list.extend(doors.setdefault(d, len(doors)) for d in t['doors']); tok.append((6, a, len(door_list), 0)); continue
                    k_ = _tok(t); c = k_[0]
                    if c == 0: tok.append((0, item(t), item(k_[1]) if k_[1] is not None else -1, k_[2]))
                    elif c == 1: tok.append((1, k_[1], 0, 0))
                    elif c == 2: tok.append((2, at.get(k_[1], -1), 0, 0))
                    elif c == 5: tok.append((5, 0, 0, 0))
                    elif c == 3: tok.append((3, temps.setdefault((m, k_[1]), len(temps)), 0, 0))
                    elif k_[1] in flags: tok.append((4, flags[k_[1]], 0, 0))      # (a flag nothing sets counts as met)
                alt_tok.append(len(tok))
            ids[k] = len(need_alt) - 1; need_alt.append(len(alt_tok) - 1)
            return ids[k]
        easy = lambda nd: bool(nd) and ['Charm Boots'] in nd and not any('Merman Boots' in a for a in nd)     # (a damage floor)
        link_at = [0]; link_to = []; link_need = []
        for n in nodes:
            for w2, nd in world.links.get(n, ()): link_to.append(at[(n[0], w2)]); link_need.append(ask(nd, n[0]))
            link_at.append(len(link_to))
        list_at = [0]; arrs = []; self.lists = {}; self.by_id = {}
        def arrivals(ls):
            for n, cm, nd in ls: arrs.append((at[n] if n else -1, -1 if cm is None else mi[cm], ask(nd, n[0]) if nd and n else -1, easy(nd)))
            list_at.append(len(arrs)); return len(list_at) - 2
        for ls in shared:
            k = tuple(ls)
            if k not in self.lists: self.lists[k] = arrivals([(n, cm, world.node_need.get(n)) for n, cm in ls])
        for ls in list(arr.values()) + list(drop.values()): self.by_id[id(ls)] = self.lists[tuple(ls)]
        dest_list = [arrivals(dest[n]) if n in dest else -1 for n in nodes]
        per_at = [0]; per_node = []; per_need = []
        def places(m, pw):
            for w, nd in pw.items(): per_node.append(at.get((m, w), -1)); per_need.append(ask(nd, m))
            per_at.append(len(per_node)); return len(per_at) - 2
        byname, alias = _names(placement); names = {}; name = lambda x: names.setdefault(x, len(names))
        src = [(name(x), name(alias[x]) if x in alias else -1, item(byname[x]) if byname.get(x) else -1, mi[m], places(m, pw)) for x, m, pw in world.sources]
        fs = []; fs_at = [0]; sets = []
        for f, setters in world.flag_setters.items():
            tmp = int(f, 16) & 0x8000 != 0; fs.append((flags[f], tmp))
            for m, pw in setters: sets.append((mi[m], places(m, pw), temps.setdefault((m, f), len(temps)) if tmp else -1))
            fs_at.append(len(sets))
        keys = [(mi[m], places(m, pw) if pw else -1) for m, pw in world.keys]; warp_at = [0]; warp_node = []
        for m in maps:
            if str(m) in world.maps: warp_node += [at[(m, w)] for w in world.warps(m)]
            warp_at.append(len(warp_node))
        # -- the bits: what each gives the start of a walk from a node (_Bits.state) --
        bk = []; bd_at = [0]; bd = []
        for t in B.bit:
            if isinstance(t, tuple): bk.append((6, 0, 0)); bd += [doors.setdefault(d, len(doors)) for d in t[1]]
            elif t.startswith('node:') or t == PUZZLE: bk.append((2, 0, 0))
            else:
                k_ = _tok(t); c = k_[0]
                if c == 0: bk.append((0, item(k_[1]), k_[2] + 1) if k_[1] is not None else (0, item(t), 1))
                elif c == 1: bk.append((0, T.falcon, k_[1]))
                elif k_[1] in flags: bk.append((c, flags[k_[1]], 0))
                else: bk.append((2, 0, 0))
            bd_at.append(len(bd))
        own = 0
        for t in inv: own |= B.hold(t); item(t)
        self.own = own; have = collections.Counter(inv); full = (1 << 64 * W) - 1
        ex = lambda n: bool(n[0] > 0 and world.dreams and is_dream(world.maps[str(n[0])]['name'])) or bool(world.links.get(n)) or n in world.dest
        leave = [(n[0] not in B.dream_maps and n[0] not in world.left_out) + 2 * ex(n) + 4 * (n[0] in B.dream_maps) for n in nodes]
        temp_of = np.full(len(maps) * max(1, len(flags)), -1, np.int32)
        for (m, f), i in temps.items():
            if m in mi and f in flags: temp_of[mi[m] * len(flags) + flags[f]] = i
        T.nodes, T.maps, T.names, T.items, T.flags, T.temps, T.doors, T.words = len(nodes), len(maps), len(names), len(items), len(flags), len(temps), len(doors), W
        T.sources, T.flagsets, T.keys, T.bits, T.puzzlebit = len(src), len(fs), len(keys), len(B.bit), B.bit[PUZZLE].bit_length() - 1 if PUZZLE in B.bit else -1
        T.nstart, T.nneed = len(start), len(need)
        def put(names_, rows):                     # (rows of numbers: a table a column)
            for n, col in zip(names_.split(), zip(*rows) if rows else [()] * len(names_.split())): a = np.array(col + (0,), np.int32); keep.append(a); setattr(T, n, a.ctypes.data)
        def one(n, xs): put(n, [(x,) for x in xs])
        def wide(n, xs):
            a = np.frombuffer(b''.join((x & full).to_bytes(8 * W, 'little') for x in list(xs) + [0]), np.uint64).copy(); keep.append(a); setattr(T, n, a.ctypes.data)
        one('node_map', [mi[n[0]] for n in nodes]); one('need_alt', need_alt); one('alt_tok', alt_tok); put('tok_kind tok_a tok_b tok_c', tok); one('door_list', door_list)
        wide('alt_bits', bits); one('link_at', link_at); one('link_to', link_to); one('link_need', link_need); one('list_at', list_at); put('arr_to arr_map arr_need arr_easy', arrs)
        one('dest_list', dest_list); put('src_name src_alias src_item src_map src_per', src); one('per_at', per_at); one('per_node', per_node); one('per_need', per_need)
        put('fs_flag fs_temp', fs); one('fs_at', fs_at); put('set_map set_per set_temp', sets); put('key_map key_per', keys); one('warp_at', warp_at); one('warp_node', warp_node)
        put('bit_kind bit_a bit_b', bk); one('bit_door_at', bd_at); one('bit_door', bd); keep.append(temp_of); T.temp_of = temp_of.ctypes.data
        wide('node_bit', [B.bit.get('node:%d:%s' % n, 0) for n in nodes]); wide('lasting', [~B.temp]); wide('own', [own]); one('leave', leave)
        one('start_have', [have.get(t, 0) for t in items]); one('starts', [at[n] for n in start]); one('need_name', [names.get(x, -1) for x in need])
        self.names = names; self.ref = ctypes.byref(T)
    def redir(self, redirect):
        """A layout (redirect_for) as each node's arrival list, -2: its own (world.dest)."""
        r = np.full(len(self.nodes) + 1, -2, np.int32); at = self.at; by_id = self.by_id
        for n, ls in redirect.items():
            i = by_id.get(id(ls))
            r[at[n]] = self.lists[tuple(ls)] if i is None else i
        return r
    def valid(self, redirect, allow=None):
        """None: a location is lost, or a softlock not in allow; else the softlocks()."""
        r = self.redir(redirect); N = len(self.nodes); at = self.at; nodes = self.nodes
        spot = np.zeros(N, np.uint8); stand = np.zeros(8192, np.int32); n = ctypes.c_int(0); sa = np.zeros(N, np.uint8); st = []
        for b in allow or ():
            if b[0] == 'spot': sa[at[b[1]]] = 1
            else: st += [at[b[1]], at[b[2]]]
        sp = np.array(st + [0], np.int32)
        k = self.dll.dc_valid(self.ref, r.ctypes.data, sa.ctypes.data if allow is not None else None, sp.ctypes.data, len(st) // 2, spot.ctypes.data, stand.ctypes.data, ctypes.addressof(n), 4096)
        if k < 0: raise MemoryError('doorcheck')
        if not k: return None
        return frozenset([('spot', nodes[i]) for i in np.flatnonzero(spot).tolist()] + [('stand', nodes[stand[2 * i]], nodes[stand[2 * i + 1]]) for i in range(n.value)])
    def reach(self, redirect, node):
        """The nodes he can get to from node with the starting items alone (solve() from _Bits.state)."""
        out = np.zeros(len(self.nodes), np.uint8); g = np.frombuffer((self.own & ((1 << 64 * self.W) - 1)).to_bytes(8 * self.W, 'little'), np.uint64).copy()
        r = self.redir(redirect)                      # (kept until the call is over)
        if self.dll.dc_from(self.ref, r.ctypes.data, self.at[node], g.ctypes.data, out.ctypes.data) < 0: raise MemoryError('doorcheck')
        return {self.nodes[i] for i in np.flatnonzero(out).tolist()}


_RAW = {}


def _raw(m, name):
    k = (m, name)
    if k not in _RAW: _RAW[k] = json.loads((HERE.parent.parent / 'assets' / 'maps' / ('%03d' % m) / name).read_text(encoding='utf-8'))
    return _RAW[k]


_OBJS = {}
# (2026-12-06, door test in the port: of the research's 102 nudged landings only D2's (18,11), boxed in by the cave
# rock of door W8, left him unable to move; (17,12) below-left of it does not)
NUDGE_FIX = {(14, 19, 11): (17, 12),
    # (2026-12-23, every landing walked in the port) doorways a room script shuts with a gate as the map loads - the game
    # only lets him come through once he opened it from inside - and doorways behind a post, block or key door: he could
    # not move at all.  He is set down on the first square inside it; the way back out keeps its own needs.
    (26, 25, 35): (24, 36), (34, 3, 16): (3, 15), (340, 12, 20): (12, 19), (343, 1, 10): (2, 10), (343, 13, 39): (12, 39),
    (343, 24, 20): (24, 19), (345, 46, 55): (46, 54), (347, 4, 20): (4, 19), (349, 34, 31): (34, 30), (353, 24, 16): (24, 15),
    (86, 30, 27): (29, 27), (94, 31, 12): (30, 12), (104, 33, 51): (33, 53), (151, 10, 57): (10, 55), (154, 42, 54): (42, 52),
    (21, 15, 38): (14, 36), (424, 12, 43): (13, 45), (424, 37, 27): (39, 29), (353, 41, 10): (41, 9), (353, 8, 36): (8, 35), (426, 6, 22): (5, 21), (80, 45, 12): (45, 11),
    (82, 25, 28): (22, 28), (445, 45, 31): (45, 32), (448, 7, 11): (7, 12), (159, 45, 35): (44, 36),
    # (2026-12-25, by the map data: set down inside a chest, a shut gate or a vase)
    (395, 8, 11): (9, 13), (39, 4, 9): (4, 10), (304, 5, 40): (5, 41), (304, 9, 40): (9, 41), (304, 13, 40): (13, 41),
    (445, 46, 31): (45, 32), (448, 8, 11): (7, 12)}
# (the same walk) landings in deep water the room research names no need for: without Merman Boots he cannot move there,
# with them he can.
WATER_NODES = {(3, 'W3'), (14, 'E4'), (146, 'E1'), (146, 'E2'), (146, 'E3'), (146, 'E4'), (158, 'E1'), (158, 'E2'), (158, 'E5'), (158, 'E6'),
               (158, 'E11'), (158, 'E12'), (158, 'E15'), (158, 'E16'), (17, 'W4'), (19, 'E2'), (20, 'E0'), (3, 'E4'), (439, 'W3'),
               (6, 'E2'), (7, 'E1'), (7, 'E5'), (70, 'E25'), (70, 'E28'), (77, 'E4'), (77, 'E5'), (77, 'E6'), (77, 'W3')} | {
               (90, 'E%d' % i) for i in range(5, 16)}


GRAVES = ((10, 'W12'), (331, 'W3'))    # (Lars' Crypt's grave on Overworld C2 and its story copy)
# (the same walk) flail blocks all around the landing, a way on the research called free
FLAIL_LINKS = (((75, 'W8'), 'W0'),)


# (2026-12-25) {map: doors} he comes out of but cannot go straight back into: the way in is
# a wall, or plain floor, until a key, a switch, a won fight or a scene opens it - which the logic asked of him from the
# room's other doors, yet not where he comes out.  Each lands on a node of its own (A<n> for door W<n>): from there the
# door asks what it asks of anyone (nothing known: no way back).
SHUT_BEHIND = {
    1: (1,), 16: (0,), 21: (4,), 26: (4,), 32: (2,), 41: (2,), 47: (0,), 49: (12,), 50: (21,), 51: (23,), 52: (18,), 63: (3,),
    64: (5,), 69: (4,), 70: (1,), 72: (2,), 75: (9,), 81: (5,), 82: (2,), 84: (3,), 86: (4,), 88: (4, 7), 89: (2,),
    94: (6,), 104: (4,), 115: (7,), 124: (0, 2, 4), 144: (3,), 154: (2,), 241: (16,), 338: (2,), 339: (2, 5), 341: (5, 6),
    342: (6, 14, 19, 23), 348: (3, 4, 5, 6, 7, 10), 352: (0, 2), 381: (0, 1, 2, 3, 4, 5, 6, 7), 409: (0,), 411: (2,), 439:
    (8,), 440: (2,)}


def landed(n):
    """The node he stands at coming out of door node n."""
    return (n[0], 'A' + n[1][1:]) if n[1][0] == 'W' and int(n[1][1:]) in SHUT_BEHIND.get(n[0], ()) else n


# (2026-12-25) what a door itself asks of someone who has just come out of it: from the map data, for every map
# (extras/game edits/tools/reachability: room_rules.py, pack_rules.py).  {(map, door): needs}, filled by load().
# (Sanctuary 2, map 136: two levers, the second hit within 120 ticks of the first, shut W2 for good - B 12, flag 0x038A - and
# its block is too high to climb from W0's side: he can come out of W2 and leave by W0, never count on W2 again.  The levers
# take a sword or the Dagger, a flail or a bow: D 2 / D 3)
LEVERS = [[s] for s in ('Dagger', 'Sword', 'Fiend Blade', 'Holy Sword', 'Legend Sword', 'Iron Flail', 'Steel Flail', "Hunter's Bow", 'Willow Bow')]
SHUT_NEED = {(136, 2): []}
SHUT_BEHIND[136] = (2,)


def landing_ok(m, x, y):
    """(2026-12-06, door test: landings inside Nirude's Lair's posts, on Nava's Keep's block in a pit, on the goblin
    scene's ledge in the Underground Waterway, against D2's cave rock - he could not move) a square he can be set down
    on: no wall, free of the map's objects (entities sit on half squares: x // 2, y // 2) with none beside it, and
    opening onto at least 8 squares he can walk to (no wall, no object, no door, never more than one level up)."""
    d = _raw(m, 'map.json'); W, H = d['width'], d['height']
    if m not in _OBJS:
        _OBJS[m] = ({(o['x'] // 2, o['y'] // 2) for o in d['entities'] if o['enabled']},
                    {(a, b) for w in _raw(m, 'warps.json') for a in range(w['rect'][0], w['rect'][2] + 1)
                     for b in range(w['rect'][1], w['rect'][3] + 1)})
    objs, doors = _OBJS[m]
    def cell(x, y): return d['cells'][y * W + x] if 0 <= x < W and 0 <= y < H else None
    def ok(c): return c is not None and not c[0] & 0x45 and ((c[1] << 8) & 0xE00) != 0x800
    if not ok(cell(x, y)) or any((x + i, y + j) in objs for i in (-1, 0, 1) for j in (-1, 0, 1)): return False
    seen = {(x, y)}; todo = [(x, y)]
    while todo and len(seen) < 8:
        a, b = todo.pop(); h = cell(a, b)[3]
        for p in ((a + 1, b), (a - 1, b), (a, b + 1), (a, b - 1)):
            c = cell(*p)
            if p in seen or not ok(c) or p in objs or p in doors or c[3] > h + 1: continue
            seen.add(p); todo.append(p)
    return len(seen) >= 8


def self_landing(e):
    """(map, x, y, z, arrive facing, (w, h)) in front of door end e itself (an extra two-way door: door_pairs): a door
    (push to use it) or a touch warp: 1, else 2 squares off its exit side (the side opposite its facing; facing 0 down,
    1 up, 2 left, 3 right), on squares he can stand on (2026-11-11, user: a landing on a door's own squares put him on a
    locked door - a key door's squares are shut by its sprite, not its cells: never on them)."""
    m, wid = e; R = _raw(m, 'warps.json')[int(wid[1:])]; d = _raw(m, 'map.json'); W, H = d['width'], d['height']
    x1, y1, x2, y2 = R['rect']; f = R['facing']; size = (x2 - x1 + 1, y2 - y1 + 1)
    if e == (78, 'W1'): return (m, 27, 19, 0, 1, (1, 1))      # (the pit is under the boss: beside it he stood inside it)
    if m == 79: size = (1, 1)      # (B 1 moves him half a square right as he comes in: from a second square, into the wall)
    opp = {0: 1, 1: 0, 2: 3, 3: 2}.get(f, 0)
    def cell(x, y): return d['cells'][y * W + x] if 0 <= x < W and 0 <= y < H else None
    def ok(c): return c is not None and not c[0] & 0x45 and ((c[1] << 8) & 0xE00) != 0x800
    # (2026-12-25, walked in the port: doors of maps 68, 78, 89, 90, 154 and 159 set him down behind the room's wall,
    # outside the map, and half of 79's wide landings were in a wall) only squares he can walk from to the door: back
    # from the door's own squares, a step up of 1 at most, any drop, no walls
    near = {(x, y): cell(x, y)[3] for x in range(x1, x2 + 1) for y in range(y1, y2 + 1) if cell(x, y) is not None}
    todo = list(near)
    for x, y in todo:
        for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1)):
            q = (x + dx, y + dy); c = cell(*q)
            if q in near or c is None or c[0] & 0x41 or near[(x, y)] - c[3] > 1: continue
            if max(x1 - q[0], q[0] - x2, y1 - q[1], q[1] - y2) <= 6: near[q] = c[3]; todo.append(q)
    def good(x, y): return (x, y) in near and landing_ok(m, x, y)
    away = {0: (0, -1), 1: (0, 1), 2: (1, 0), 3: (-1, 0)}.get(f, (0, -1))
    for dx, dy in (away, (-away[0], -away[1])):            # (its exit side first, the whole door's width, then one
        for k in (1, 2):                                   #  square off its edge, middle first, further out when the
            sx, sy = x1 + dx * k, y1 + dy * k              #  near ones are taken; only then the other side)
            if all(good(sx + i, sy + j) for i in range(size[0]) for j in range(size[1])):
                face = {(0, -1): 1, (0, 1): 0, (1, 0): 3, (-1, 0): 2}[(dx, dy)]
                return (m, sx, sy, 0, face, size)
        for kk in ((1, 2), (3, 4)):
            face = {(0, -1): 1, (0, 1): 0, (1, 0): 3, (-1, 0): 2}[(dx, dy)]
            if dx: line = sorted(range(y1 - 2, y2 + 3), key=lambda v: abs(2 * v - y1 - y2)); ex = x2 if dx > 0 else x1
            else: line = sorted(range(x1 - 2, x2 + 3), key=lambda v: abs(2 * v - x1 - x2)); ey = y2 if dy > 0 else y1
            for k in kk:
                for v in line:
                    sx, sy = (ex + dx * k, v) if dx else (v, ey + dy * k)
                    if good(sx, sy): return (m, sx, sy, 0, face, (1, 1))
    def far(q): return max(x1 - q[0], q[0] - x2, 0) + max(y1 - q[1], q[1] - y2, 0)
    for q in sorted(near, key=lambda q: (far(q), q)):      # (else the nearest one he can walk from, whatever its side)
        if far(q) and good(*q):
            dx, dy = max(x1 - q[0], q[0] - x2, 0), max(y1 - q[1], q[1] - y2, 0)
            return (m, q[0], q[1], 0, (3 if q[0] > x2 else 2) if dx >= dy else (0 if q[1] > y2 else 1), (1, 1))
    return (m, x1, y1, 0, opp, size)


def door_pairs(world):
    """([(a, b)], twins): two-way pairs (map, warp id) among the shuffled maps - a door, and the door near its landing
    that leads back to it - and {end: [the same door in the map's story copies]} (Overworld E1 before / after Nirude,
    C4, B1, E2: one door, one destination, in both copies; a copy's own extra doors pair as usual)."""
    ok = {int(k) for k in world.maps if int(k) not in world.left_out}
    base_of = {}
    for b_, vs in world.remaps.items():
        for v, _, _ in vs:
            if v != b_ and v in ok and b_ in ok and (b_ < v or v not in world.remaps): base_of[v] = b_
    def fam(m): return base_of.get(m, m)
    twins, skip = collections.defaultdict(list), set()
    for v, b_ in base_of.items():
        bw = {tuple(x['rect']): x['id'] for x in world.maps[str(b_)]['warps']}
        for x in world.maps[str(v)]['warps']:
            t = bw.get(tuple(x['rect']))
            if t: twins[(b_, t)].append((v, x['id'])); skip.add((v, x['id']))
    def near(rect, x, y, r=2):
        x1, y1, x2, y2 = rect
        return max(x1 - x, x - x2, 0) + max(y1 - y, y - y2, 0) <= r
    pairs, seen = [], set(skip)
    for m in sorted(ok):
        for w in world.maps[str(m)]['warps']:
            a = (m, w['id'])
            if a in seen or w['to_map'] not in ok: continue
            x, y = w['to'][:2]
            back = [v for v in world.maps[str(w['to_map'])]['warps']
                    if fam(v['to_map']) == fam(m) and (w['to_map'], v['id']) not in seen and (w['to_map'], v['id']) != a
                    and near(v['rect'], x, y) and near(w['rect'], *v['to'][:2])]
            if back:
                b = (w['to_map'], back[0]['id']); pairs.append((a, b)); seen |= {a, b}
    rec = {(m, w['id']): w for m in ok for w in world.maps[str(m)]['warps']}
    ends = {e for p in pairs for e in p}
    def rd(p, q): return max(p[0] - q[2], q[0] - p[2], 0) + max(p[1] - q[3], q[1] - p[3], 0)
    for e, w in sorted(rec.items()):               # (a door made of several records: the others go with the first)
        if e in seen or w['to_map'] not in ok: continue
        a = next((a for a in sorted(ends) if a[0] == e[0] and fam(rec[a]['to_map']) == fam(w['to_map'])
                  and rd(rec[a]['rect'], w['rect']) <= 2
                  and abs(rec[a]['to'][0] - w['to'][0]) + abs(rec[a]['to'][1] - w['to'][1]) <= 4), None)
        if a: twins[a].append(e); seen.add(e)
    # (2026-11-11, user: "2 ways per each door VERY VERY important"; one-ways only where they cannot softlock) a door
    # whose way back the game puts elsewhere (Nava's Keep, its cabin, Jess's front door, the Great Tree) is still a
    # two-way door: it pairs with its door back (the warp of the map it leads to that leads back, each the other's
    # nearest), else with another such door; each end lands in front of itself (self_landing).  Only warps with no
    # door back - pits, drops - stay one-way.
    left = [e for e, w in sorted(rec.items()) if e not in seen and w['to_map'] in ok]
    heads, extra_twins = [], collections.defaultdict(list)
    for e in left:                                 # (a door made of several records: the others go with the first)
        h = next((h for h in heads if h[0] == e[0] and rec[h]['to_map'] == rec[e]['to_map']
                  and rd(rec[h]['rect'], rec[e]['rect']) <= 1
                  and abs(rec[h]['to'][0] - rec[e]['to'][0]) + abs(rec[h]['to'][1] - rec[e]['to'][1]) <= 4), None)
        if h: extra_twins[h].append(e)
        else: heads.append(e)
    def dist(rect, x, y): return max(rect[0] - x, x - rect[2], 0) + max(rect[1] - y, y - rect[3], 0)
    def back(e):
        r_ = rec[e]; T = r_['to_map']; tx, ty = r_['to'][:2]
        c = [(dist(rec[h]['rect'], tx, ty) + dist(r_['rect'], *rec[h]['to'][:2]), h) for h in heads
             if h[0] == T and h != e and fam(rec[h]['to_map']) == fam(e[0])]
        if c and is_dream(world.maps[str(e[0])]['name']) and min(c)[0] > 6: return None   # (the dreams' pits: no door back)
        return min(c)[1] if c else None
    best = {h: back(h) for h in heads}
    extra = []; used = set()
    for h in heads:
        b = best[h]
        if h in used or b is None or b in used or best.get(b) != h: continue
        extra.append((h, b)); used |= {h, b}
    rest = [h for h in heads if h not in used and rec[h]['kind'] in ('door', 'scripted') and not is_dream(world.maps[str(h[0])]['name'])]
    for i in range(0, len(rest) - 1, 2): extra.append((rest[i], rest[i + 1])); used |= {rest[i], rest[i + 1]}
    for h in used:
        seen.add(h)
        for e in extra_twins.get(h, ()): twins[h].append(e); seen.add(e)
    pairs += extra
    door_pairs.self_ends = used
    oneways = sorted(e for e, w in rec.items() if (e not in seen and w['to_map'] in ok) or e in LOOSE)
    # (HARD RULE, user 2026-12-23: every door) a door that never opens used to hold its partner back with it: the partner is
    # a door that leads one way, shuffled as every other one-way; where it led - outside the dead door - is a landing.
    dead = closed_doors(dreams=world.dreams) if world.dreams else SHUT
    for p in [p for p in pairs if set(p) & (dead | KEPT)]:
        pairs.remove(p); oneways += [e for e in p if e not in dead]
    oneways = [o for o in oneways if o not in dead]
    oneways += sorted((m, sw['id']) for m in ok for sw in world.maps[str(m)]['script_warps']     # (op 53: scripted)
                      if sw['to_map'] in ok and sw['to_map'] != m and (m, sw['id']) not in CUTSCENES
                      and not (is_dream(world.maps[str(m)]['name']) and not is_dream(world.maps[str(sw['to_map'])]['name'])))
    return pairs, dict(twins), base_of, oneways


_ONE = {}


def the_world():
    """The research's world and its door table, read once per process (nothing below changes them)."""
    k = ('w', _DREAMS, _OLEN)
    if k not in _ONE: w = World(load(), _DREAMS); _ONE[k] = (w, door_pairs(w))
    return _ONE[k]


def _tables():
    """(partner, ends, rec, self_land, arr, drop): each door end's far end, the warp records, where an extra two-way
    door lands (in front of itself), and [(node, map reached first)] for coming in through an end's far side / for
    where a one-way drops him.  Read once per process."""
    if ('t', _DREAMS, _OLEN) in _ONE: return _ONE[('t', _DREAMS, _OLEN)]
    world, (pairs, twins, base_of, oneways) = the_world()
    partner = {a: b for a, b in pairs}; partner.update({b: a for a, b in pairs})
    ends = sorted(partner)
    rec = {(int(k), w['id']): w for k, m in world.maps.items() for w in m['warps'] + m['script_warps']}
    cond = collections.defaultdict(list)           # story copy -> the maps whose reaching turns its base into it
    for b_, vs in world.remaps.items():
        for v, cm, _ in vs:
            if base_of.get(v) == b_: cond[v].append(cm)
    selfs = getattr(door_pairs, 'self_ends', set())
    self_land = {e: self_landing(e) for e in sorted(selfs)}   # (an extra two-way door: lands in front of itself)
    def arrival(e):                                # [(node, map reached first)] coming in through e's far side
        if e in self_land:
            return [(landed(e), None)]             # (in front of door e, with a way to it: self_landing.  2026-12-25: nine such
                                                   #  landings, over 2 squares off, had no node - their doors counted as unshuffled)
        pm, pw = partner[e]; r_ = rec[partner[e]]; tm = r_['to_map']; sq = tuple(r_['to'][:2])
        at = world.entry.get((tm, pm, 'warp ' + pw[1:])) or world.land(tm, sq)
        out = [((tm, at), None)] if at is not None else []
        for v, t in twins.get(e, ()):
            out += [(landed((v, t)), cm) for cm in cond[v]]
        return out
    arr = {e: arrival(e) for e in ends}
    for w in HOUSE_DOORS.values(): arr.setdefault((241, w), [((241, w), None)])   # (dungeon_plan: a dreamer's door Classic never opens)
    def landing(o):                                # [(node, map reached first)] where one-way o drops him
        r_ = rec[o]; tm = r_['to_map']; sq = tuple(r_['to'][:2]); script = o[1].startswith('S:')
        if script and not any(r_['to']): return []           # (op 53 to 0,0,0: a boss room's 'back to the save', no landing)
        how = 'script ' + o[1][2:] if script else 'warp ' + o[1][1:]
        at = world.entry.get((tm, o[0], how)) or world.land(tm, sq)
        out = [((tm, at), None)] if at is not None else []
        for v, cm, _ in ([] if script else world.remaps.get(tm, ())):
            at2 = world.land(v, sq)
            if at2 is not None: out.append(((v, at2), cm))
        return out
    drop = {o: landing(o) for o in oneways}
    for n, u in world.units.items():               # (the nightmares: ends of their own, no partner)
        partner[n] = n; ends.append(n); arr[n] = [(n, None)]
        rec[n] = {'id': 'IN', 'rect': [0, 0, 0, 0], 'to_map': n[0], 'to': [0, 0, 0], 'kind': 'dream'}
    if world.units:                                # (an odd house door left over by them: one way - base_layout)
        inner = [partner[u['door']] for u in world.units.values() if u['door'] in partner]
        if len(inner) % 2:
            e = inner[-1]; ends.remove(e); oneways.append(e); drop[e] = arr[partner[e]]; world.__dict__['odd'] = e
    ends.sort()
    _ONE[('t', _DREAMS, _OLEN)] = (partner, ends, rec, self_land, arr, drop)
    return _ONE[('t', _DREAMS, _OLEN)]


# Dreams woven in: the layout every placement is first proved on (and grow() starts from) has each nightmare behind its
# dreamer's town door, as Nightmare mode has it (the twins, who share Wendell's, behind the house beside it), and the
# houses' own front doors, which those doors led to, paired among themselves.  The shuffle then pairs them as any other door.
def base_layout(world, partner, ends):
    to = {e: partner[e] for e in ends}; inner = []
    for n, u in world.units.items():
        d = u['door']; h = partner[d]; to[n] = d; to[d] = n
        if h in to: inner.append(h)
    assert len(inner) % 2 == 0, 'houses'
    for a, b in zip(inner[::2], inner[1::2]): to[a], to[b] = b, a
    return to


def redirect_for(to, fall):
    """The logic's view of a layout, as apply() writes it: a door given another far end, or whose far end is an extra
    two-way door (it lands in front of that door even in its original pair), goes there; a drop given another landing
    goes there; every other door / drop is left as the game has it and goes its own way, as unshuffled.  The one
    model every check uses (2026-11-12: the shuffle and its checks read a kept door two ways)."""
    world = the_world()[0]; twins = the_world()[1][1]; partner, ends, rec, self_land, arr, drop = _tables()
    red = {}; shut = getattr(world, 'closed', ())
    for n, u in world.units.items():               # (a nightmare: its question's way in, its ways out outside its door)
        red[(n[0], 'OUT')] = [(x, None) for x in u['nodes']]
        red[n] = [(to[n], None)]                   # (not let in: he stands at the door)
        for x in u['exits']: red[x] = arr[to[n]]
    for a, b in to.items():
        if a in world.units: continue
        if (b != partner.get(a) or b in self_land) and arr[b]:
            for k in [a] + twins.get(a, []):
                if k not in shut: red[k] = arr[b]
    for o, l in fall.items():
        if l != o:
            for k in [o] + twins.get(o, []):
                if k not in shut: red[k] = drop[l] if l in drop else arr[l]   # (a pit given a door's landing: where that door lands, user 2026-12-21)
    return red


def never_reached(dreams):
    """(2026-11-12, user: seeds must always generate) Item sources the door-level logic never reaches, even with every
    item from the start (gaps of the room research: Jess's blue chest, the Lake Shrine's forcefield rooms ...), as the
    randomizer's preset names them ('Source (vanilla item)'): All Doors keeps progression out of them
    (itemSourcesWithoutProgression), since no door layout could be proved to reach them."""
    if ('never', dreams) in _ONE: return _ONE[('never', dreams)]
    set_dreams(dreams); world = the_world()[0]; start = [(START_MAP, w) for w in world.warps(START_MAP)]
    items = [x['name'] for x in json.loads((HERE / 'item.json').read_text(encoding='utf-8'))] * 60
    with _no_story_warps(world, closed_doors(dreams=dreams), dreams):
        red = redirect_for(base_layout(world, _tables()[0], _tables()[1]), {}) if dreams else None   # (each nightmare at its base door)
        got = solve(world, {}, start, items, red, dreams)[3]
    _ONE[('never', dreams)] = sorted(['%s (%s)' % (x['name'], x['vanillaItem']) for x in json.loads((HERE / 'item_source.json').read_text(encoding='utf-8'))
                                      if x['name'] not in got])
    return _ONE[('never', dreams)]


class _no_story_warps:
    """The game as a seed has it, while the logic runs: closed doors (closed_doors) lead nowhere, and in Nightmare mode the
    story's own warps into the dreams (its Inoa houses: Bonaire's 196 -> 41 ...) are left out - a seed enters a dream only
    by its own entrance, which asks for its items."""
    def __init__(self, world, closed=(), dreams=True): self.world = world; self.closed = frozenset(closed); self.dreams = dreams
    def __enter__(self):
        w = self.world; name = lambda m: w.maps.get(str(m), {}).get('name', '').lower()
        self.out = {k: v for k, v in w.dest.items() if k in self.closed or (self.dreams and is_dream(name(v[0])) and not is_dream(name(k[0])))}
        for k in self.out: del w.dest[k]
        self.was = getattr(w, 'closed', frozenset()); w.closed = self.closed
    def __exit__(self, *a): self.world.dest.update(self.out); self.world.closed = self.was


def sword_first(spoiler):
    """(user 2026-12-23) A start without the Dagger: a sword can be got before Bonaire's dream, whose door asks for one
    (its switches take nothing else: build_seed.BONAIRE_GATE)."""
    set_boots(spoiler); set_dreams(False); world = the_world()[0]; start = [(START_MAP, w) for w in world.warps(START_MAP)]
    placement = {k: v for g in spoiler['itemSources'].values() for k, v in g.items()}
    with _no_story_warps(world, closed_doors(spoiler, True)):
        have = solve(world, placement, start, spoiler.get('randomizerSettings', {}).get('startingInventory', []), None, True)[1]
    return any(have[x] for x in ('Sword upgrade',) + UPGRADES['Sword upgrade'])


BLADES = [[x] for x in ('Dagger',) + UPGRADES['Sword upgrade']]


class nava_blade:
    """(user 2026-12-25) While this holds, the way between Nava's cabin and his keep (map 144 W6) asks for the Dagger or a
    sword too, as Nava does in the regular randomizer and Dungeon Rando (build_seed.nava_cabin): only a blade lights the
    keep's lamps.  All Doors is left as it is."""
    def __init__(self, on=True): self.on = on
    def __enter__(self):
        self.was = []
        if not self.on: return
        was = _DREAMS, _OLEN
        for dreams in (False, True):               # (both modes' worlds: what runs inside picks its own)
            set_dreams(dreams, was[1]); world = the_world()[0]
            links = {k: v for k, v in world.links.items() if k[0] == 144}; need = world.node_need.get((144, 'W6'))
            self.was.append((world, links, need, world.__dict__.pop('bits', None)))
            asks = lambda n: _and(n, BLADES) if n and all({'Bomb', 'Merman Boots'} <= {x for x in alt if isinstance(x, str)} for alt in n) else n
            for k, v in links.items(): world.links[k] = [(to, asks(n)) for to, n in v]
            world.node_need[(144, 'W6')] = asks(need)
        set_dreams(*was)
    def __exit__(self, *a):
        for world, links, need, bits in self.was:
            world.links.update(links); world.node_need[(144, 'W6')] = need; world.__dict__.pop('bits', None)
            if bits is not None: world.__dict__['bits'] = bits


def blade_before_keep(spoiler, doors=None):
    """Can he get the Dagger or a sword without going through Nava's Keep?  doors: build_seed.dungeon_nodes(), for a
    dungeon shuffle of the randomizer's own (spoiler['doors'])."""
    set_boots(spoiler); set_dreams(False); world = the_world()[0]; start = [(START_MAP, w) for w in world.warps(START_MAP)]
    placement = {k: v for g in spoiler['itemSources'].values() for k, v in g.items()}
    red = None; at = (spoiler.get('doors') or {}).get('doors')
    if at and doors:                               # (as dungeon_plan's view())
        to = dict(_tables()[0])
        for e, c in at.items(): to[doors[e][0]] = doors[c][1]; to[doors[c][1]] = doors[e][0]
        red = redirect_for(to, {})
        for e, c in at.items():
            if e != c:
                for n in doors[e][2]: red[n] = red[doors[e][0]]
    with nava_blade(), _no_story_warps(world, closed_doors(spoiler, True)):
        have = solve(world, placement, start, spoiler.get('randomizerSettings', {}).get('startingInventory', []), red, True)[1]
    return any(have[x[0]] for x in BLADES) or bool(have['Sword upgrade'])


def _set_for(spoiler):
    set_boots(spoiler); gs = spoiler.get('gameSettings', {}); set_dreams(gs.get('dreamDungeonMode'), gs.get('olenDream', True))


def beatable_unshuffled(spoiler, full=True):
    """The placement's playthrough, reached by the door-level logic with every door as in the original: plan() starts
    from that layout when its shuffle stops improving (grow), so a placement that passes always gets a layout."""
    _set_for(spoiler)
    if full: return plan(spoiler, '', check=True)  # (plan's own checks on the original layout: the same test grow() starts from)
    world = the_world()[0]; start = [(START_MAP, w) for w in world.warps(START_MAP)]
    placement = {k: v for g in spoiler['itemSources'].values() for k, v in g.items()}
    with _no_story_warps(world, closed_doors(spoiler), bool(spoiler.get('gameSettings', {}).get('dreamDungeonMode'))):
        got = solve(world, placement, start, spoiler.get('randomizerSettings', {}).get('startingInventory', []), None,
                    bool(spoiler.get('gameSettings', {}).get('dreamDungeonMode')))[3]
    return all(plain(k) in got for k in spoiler.get('playthrough', {}))


ALL_LOCATIONS = True                   # (a layout keeps every location the original layout reaches, not only the playthrough's)
PAR = 8                                # (grow(): layouts checked a round - fixed, so a seed's doors never depend on the PC)
GROW_ROUNDS = 320                      # (grow(): rounds of PAR checks)
GROW_ROUNDS_DREAMS = 520               # (with the nightmares' rooms in the shuffle: 700 doors and drops more)
REPAIR_ROUNDS = 80                     # (then: rounds of PAR checks that take the last softlocks out)


class _Helper:
    """(2026-12-22) A process of the same program that sets up the same world and placement and checks layouts sent to
    it (alldoors_check.py) - grow()'s checks run PAR at a time.  Its answers are exactly the parent's own: a helper that
    is not ready, fails or dies is simply not used (the parent checks that layout itself)."""
    def __init__(self, spoiler, seed_text):
        script = str(HERE / 'alldoors_check.py')
        cmd = [sys.executable, '--run-script', script] if getattr(sys, 'frozen', False) else [sys.executable, '-u', script]
        self.p = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                  creationflags=0x08000000 if os.name == 'nt' else 0)
        self.q = _queue.Queue(); self.ready = False; self.dead = False
        self.p.stdin.write(pickle.dumps((spoiler, seed_text), 4)); self.p.stdin.flush()
        threading.Thread(target=self._read, daemon=True).start()
    def _read(self):
        try:
            while True:
                kind, v = pickle.load(self.p.stdout)
                if kind == 'ready': self.ready = True
                else: self.q.put((kind, v))
        except Exception: pass
        self.dead = True; self.q.put(('err', 'gone'))
    def send(self, cand):
        try: self.p.stdin.write(pickle.dumps(cand, 4)); self.p.stdin.flush(); return True
        except Exception: self.dead = True; return False
    def close(self):
        try: self.p.stdin.close()
        except Exception: pass
        try: self.p.kill()
        except Exception: pass


def _helpers(spoiler, seed_text):
    n = min(PAR - 1, max(0, (os.cpu_count() or 1) - 1))
    out = []
    for _ in range(n):
        try: out.append(_Helper(spoiler, seed_text))
        except Exception: break
    return out


class _Checks:
    def __init__(self, valid, helpers, threads=False):
        self.valid = valid; self.helpers = helpers
        self.pool = ThreadPoolExecutor(max(1, min(PAR, (os.cpu_count() or 2) - 1))) if threads else None
    def run(self, cands):
        if self.pool: return list(self.pool.map(lambda c: self.valid(*c), cands))   # (doorcheck.dll works beside Python)
        res = [None] * len(cands); away = []; free = [h for h in self.helpers if h.ready and not h.dead]
        for i in range(1, len(cands)):
            if free:
                h = free.pop()
                if h.send(cands[i]): away.append((i, h)); continue
        done = {i for i, _ in away}
        for i in range(len(cands)):
            if i not in done: res[i] = self.valid(*cands[i])
        for i, h in away:
            try: kind, v = h.q.get(timeout=120)
            except _queue.Empty: kind, v = 'err', 'timeout'
            if kind == 'ok': res[i] = v
            else: h.dead = True; res[i] = self.valid(*cands[i])
        return res
    def close(self):
        if self.pool: self.pool.shutdown()


def plan(spoiler, seed_text, tries=400, say=lambda *a: None, last=True, check=False, serve=None):
    """{door end: far end whose landing it takes} for a layout the logic proves, or raises RuntimeError.  last: when the
    shuffle stops improving, grow() a layout from the original one (else RuntimeError: the build makes a new placement).
    check: no layout - True when the original layout passes these checks for this placement (beatable_unshuffled)."""
    helpers = _helpers(spoiler, seed_text) if (not check and serve is None and not _dll()) else []   # (doorcheck.dll: threads, no more programs)
    try:
        dreams = bool(spoiler.get('gameSettings', {}).get('dreamDungeonMode')); _set_for(spoiler)
        with _no_story_warps(the_world()[0], closed_doors(spoiler), dreams):
            return _plan(spoiler, seed_text, tries, say, last, check, serve, helpers)
    finally:
        for h in helpers: h.close()


def _plan(spoiler, seed_text, tries, say, last, check, serve, helpers):
    _set_for(spoiler)
    world, (pairs, twins, base_of, oneways) = the_world()
    partner, ends, rec, self_land, arr, drop = _tables()
    # (user 2026-12-23: "warps could lead to all locations as long as the player never softlocks") any door may pair with any
    # other, any drop may take any landing - deep water, behind a rock or a locked door too: valid() (every location
    # still reached, softlocks()) says whether he can be stuck there.  Only what the game itself cannot do is kept: rails,
    # a hop over a small bridge, a landing a scene locks him on, a wide drop onto a small landing.
    def mate(e, pool=None):                        # a random other end (from pool when given)
        if e in home: return None
        xs = [f for f in (pool if pool is not None else ends) if f not in home and f[0] != e[0]
              and (e not in world.units or can_ask(world, f)) and (f not in world.units or can_ask(world, e))]   # (never its own map:
        return rng.choice(xs) if xs else None                                 #  every warp leads to a new map, user 2026-12-22)
    def landings():
        """(user 2026-12-21: pits go through the door warping too) every landing a drop may take: every drop's, every door's."""
        return ([o for o in oneways if drop[o] and o not in fixed and o not in LOOSE and drop[o][0][0][0] not in world.left_out] +
                [e for e in sorted(ends) if arr[e] and e not in home and e not in world.units])   # (a nightmare is entered by its question alone)
    def aim_at(o, ls):                             # a landing for drop o, wide enough
        xs = [l for l in ls if can(o, l)] if o not in fixed else []
        return rng.choice(xs) if xs else o
    def dims(o):
        if o[1].startswith('S:'): return (1, 1)
        x1, y1, x2, y2 = rec[o]['rect']; return (x2 - x1 + 1, y2 - y1 + 1)
    def can(o, l):                                 # (a wide drop onto a small landing is split per square: 4 at most)
        if l in SCENE_LANDINGS and l != o: return False
        a_, b_ = dims(o), dims(l); return (a_[0] <= b_[0] and a_[1] <= b_[1]) or a_[0] * a_[1] <= 4
    placement = {k: v for g in spoiler['itemSources'].values() for k, v in g.items()}
    need = [plain(k) for k in spoiler.get('playthrough', {})]
    start = [(START_MAP, w) for w in world.warps(START_MAP)]
    inv = spoiler.get('randomizerSettings', {}).get('startingInventory', [])
    dreams = bool(spoiler.get('gameSettings', {}).get('dreamDungeonMode'))
    # (2026-11-12, user: fix the logic's inconsistencies) every location the original layout reaches with this placement
    # must be reached in the shuffled one too - not only the playthrough's: no item is shut away by the shuffle
    # (2026-12-09, user: "if the warp is tied to a pit, all pit warps lead to the same place") the pits / drops of one
    # room that fall to the same room all take the first one's landing, in every layout (the original one too)
    pit_lead = {}
    for o in oneways:
        if not o[1].startswith('S:'): pit_lead.setdefault((o[0], rec[o]['to_map']), o)
    pit_tie = {o: pit_lead[(o[0], rec[o]['to_map'])] for o in oneways if not o[1].startswith('S:')}
    pit_tie = {o: l for o, l in pit_tie.items() if o != l and (not is_dream(world.maps[str(o[0])]['name']) or drop[o] == drop[l])}
    def tie(fall):
        for o, l in pit_tie.items():
            if l in fall: fall[o] = fall[l]
        return fall
    def tied_redirect(to, fall): return redirect_for(to, tie(fall))
    base_to = base_layout(world, partner, ends)
    base_got = solve(world, placement, start, inv, tied_redirect(base_to, {o: o for o in oneways}), dreams)[3]
    play = need
    if ALL_LOCATIONS: need = sorted(set(need) | base_got)
    rng = random.Random('alldoors:' + str(seed_text))
    endset = set(ends)
    def swap(to, e, f):                            # e <-> f; their old far ends pair up (every door stays two-way)
        pe, pf = to[e], to[f]
        if f in (e, pe): return
        to[e], to[f] = f, e
        if pe == f: return
        to[pe], to[pf] = pf, pe
    home = set()                                   # (doors kept as in the original)
    # (2026-11-10, user: 'putting Alundra on rails he can't walk, also bridge warps ... should remain as they are') a warp
    # landing on mine-cart rails (table 'rails') and a bridge warp - one that hops at most 3 squares within its own map
    # (A4 W16 (11,41) -> (11,38), under a 2-square bridge) - keep their own partner / landing, and no other takes theirs
    def bridge(n):
        r_ = rec[n]
        if n[1].startswith('S:') or r_.get('to_map0', r_['to_map']) != n[0]: return False
        x1, y1, x2, y2 = r_['rect']; tx, ty = r_['to'][:2]
        return max(x1 - tx, tx - x2, 0) + max(y1 - ty, ty - y2, 0) <= 3
    fixed = {n for n in list(partner) + list(oneways) if rec[n].get('rails') or bridge(n)}
    fixed |= KEPT                                  # (dead doors are in no pair: door_pairs)
    for e in ends:
        if e in fixed: home.update((e, partner[e]))
    plan.fixed = (sum(1 for n in fixed if rec[n].get('rails')), sum(1 for n in fixed if bridge(n)))
    stuck = [frozenset()]                          # (softlocks() of the layout in use: the original's own, then only ever fewer)
    owset = set(oneways)
    def layout(to, fall, n):
        tie(fall)
        scripts = {o: (rec[o]['to_map0'],) + tuple(rec[o]['to'][:3]) for o in oneways if o[1].startswith('S:')}
        return {'to': to, 'partner': partner, 'twins': twins, 'fall': fall, 'scripts': scripts, 'tries': n + 1, 'self_land': self_land,
                'kept': sorted(e for e in ends if to[e] == base_to[e]), 'units': {n: dict(u, at=to[n]) for n, u in world.units.items()}, 'stranding_kept': sorted(b[1:] for b in stuck[0] if b[0] == 'stand')}
    fast = _Fast(world, placement, start, inv, need, dreams) if _dll() and serve is None and (world.dreams or not dreams) else None
    def valid(to, fall, allow=None):               # (every location reached and no new softlock: its softlocks(), else None)
        redirect = tied_redirect(to, fall)
        if fast: return fast.valid(redirect, allow)
        got_ = solve(world, placement, start, inv, redirect, dreams)[3]
        if any(l not in got_ for l in need): return None
        return softlocks(world, placement, start, inv, redirect, dreams, allow)
    def refused(t2):
        """A door into its own map where it led elsewhere, or a nightmare at a door that cannot ask."""
        return (any(t2[e][0] == e[0] != base_to[e][0] for e in ends) or any(not can_ask(world, t2[n_]) for n_ in world.units))
    def grow(n):
        """(2026-11-12, user: seeds must always generate) When the shuffle stops improving: from the original layout -
        each door to its own partner, each drop to its own landing, which the logic proves whenever the placement is
        beatable with the original doors (build_seed re-rolls a placement that is not) - one full shuffle's worth of the
        same swaps the shuffle makes (within a class, a kind's pairs among themselves, drops re-aimed), bisected: a batch
        is kept only when the same checks still pass, else its halves are tried.  Never fails on such a placement."""
        to = dict(base_to); fall = {o: o for o in oneways}
        ok = valid(to, fall)
        if ok is None: raise RuntimeError('All Doors: this placement is not beatable with the original doors either.')
        stuck[0] = ok
        free = [e for e in ends if e not in home and mate(e) is not None]; rng.shuffle(free)
        ops = [('d', x, mate(x)) for x in free[:len(free) // 2]]               # (about one full shuffle's worth)
        ops += [('f', o, aim_at(o, ls_)) for o in oneways if o not in fixed]
        rng.shuffle(ops)
        def apply_ops(t2, f2, part):
            for op in part:
                if op[0] == 'd':
                    if op[2] is not None: swap(t2, op[1], op[2])
                else: f2[op[1]] = op[2]
        # (2026-12-22, user: "the ALL DOORS isn't all doors ... every warp to a random new map should be just that")
        # One batch of every swap, halved on failure, spent the checks finding the few swaps that fail and left most
        # doors original (41% of the ends changed).  Now: batches as big as the swaps' failure rate so far allows
        # (about one failing swap each), a failed batch halved down to its failing swap, then rounds of new pairings
        # among the ends still original - the same checks, so it never fails where the original layout passes.
        def lands_in(l):                           # (the map a drop given landing l sets him down in)
            r_ = rec.get(l) if l in owset else rec.get(partner.get(l))
            return r_.get('to_map') if r_ else None
        most = GROW_ROUNDS_DREAMS if world.units else GROW_ROUNDS
        seen = [0, 0]; rounds = [most]; queue = collections.deque(); pend = []   # (swaps tried / failed alone)
        version = [0]; pend_at = [0]                 # (the layout version the pending batches were checked on)
        def size():
            return max(1, min(8, int(0.7 * (seen[0] + 8) / (seen[1] + 1))))   # (about one failing swap a batch)
        def add(ops):
            i = 0
            while i < len(ops): k = size(); queue.append(ops[i:i + k]); seen[0] += len(ops[i:i + k]); i += k
        def made(part):
            t2, f2 = dict(to), dict(fall); apply_ops(t2, f2, part); tie(f2); return t2, f2, stuck[0]
        def step():
            """One round: the pending batches together (on the layout now) and new batches (each on the layout now),
            all checked at once - by the helper processes (PAR at a time, whatever the PC: the same layout anywhere)."""
            nonlocal to, fall
            slots = []
            if pend: slots.append(('c', [op for p_ in pend for op in p_]))
            while queue and len(slots) < PAR: slots.append(('p', queue.popleft()))
            cands = [made(part) for _, part in slots]
            good = [i for i, (t2, f2, _) in enumerate(cands) if not refused(t2)
                    and not any(f2[o] != o and lands_in(f2[o]) == o[0] != lands_in(o) for o in oneways)]
            got_ = checks.run([cands[i] for i in good])   # (a door / pit into its own map, where it led elsewhere: refused unchecked)
            res = [None] * len(cands)
            for i, g_ in zip(good, got_): res[i] = g_
            k_ = (n + most - rounds[0] + 1) * 100 // most; say('All Doors: mixing the doors %d%%' % k_, 5 + 20 * k_ // 100)   # (user 2026-12-25: "what are the layouts??")
            passed = []
            for (kind, part), (t2, f2, _), got in zip(slots, cands, res):
                if kind == 'c': continue
                if got is not None: passed.append((part, t2, f2, got))
                elif len(part) > 1: h = len(part) // 2; queue.appendleft(part[h:]); queue.appendleft(part[:h])
                else: seen[1] += 1
            old = version[0]
            if pend:
                if res[0] is not None:                       # (the pending ones together: kept)
                    to, fall = cands[0][:2]; stuck[0] = res[0]; version[0] += 1
                elif pend_at[0] == old:                      # (each passed alone on this layout: the first is kept,
                    to, fall = made(pend[0])[:2]; stuck[0] = pend_ok[0]; version[0] += 1   # the rest tried again)
                    for p_ in reversed(pend[1:]): queue.appendleft(p_)
                else:
                    for p_ in reversed(pend): queue.appendleft(p_)
                pend.clear(); pend_ok.clear()
            if len(passed) == 1 and version[0] == old:      # (one new batch passed on the layout still in use: kept)
                part, t2, f2, got = passed[0]; to, fall = t2, f2; stuck[0] = got; version[0] += 1
            else:
                pend.extend(p_[0] for p_ in passed); pend_ok.extend(p_[3] for p_ in passed); pend_at[0] = old
        def pockets():
            """[the doors and drops he can walk to] of each spot he could still be stuck at.  A spot with none that is shuffled,
            nor a shuffled way in, is the game's own (a story scene's warp, the boss room's script, the cart ride): left out."""
            red = tied_redirect(to, fall); B = world.bits; out = []
            for b in sorted(stuck[0], key=str):
                if b[0] == 'stand': out.append([b[1]]); continue
                r = fast.reach(red, b[1]) if fast else solve(world, placement, [b[1]], (), red, dreams, init=B.state(sum(B.hold(t) for t in set(inv)), b[1][0]))[0]
                p_ = sorted(n for n in r if (n in endset and n not in home) or (n in owset and n not in fixed))
                if not p_:                         # (2026-12-25: shut in where he lands, no door in reach - Kline's Dream 2 -
                    p_ = sorted([e for e in ends if e not in home and any(n == b[1] for n, _ in arr[e])] +   # is no less a trap:
                                [o for o in oneways if o not in fixed and any(n == b[1] for n, _ in (drop[fall[o]] if fall[o] in drop else arr[fall[o]]))])
                if p_ and p_ not in out: out.append(p_)
            return out
        def repair(checks):
            """The traps the original layout has too (a pit into a cave whose way out needs boots ...): their doors take
            other partners until nowhere he can be stuck is left."""
            nonlocal to, fall
            for r_ in range(REPAIR_ROUNDS):
                stuck[0] = valid(to, fall); ps = pockets()     # (asked in full)
                plan.left = ps
                if not ps: break
                say('All Doors: clearing dead ends %d' % len(ps), 27)
                cands = []
                while len(cands) < PAR:
                    t2, f2 = dict(to), dict(fall)
                    for p_ in rng.sample(ps, rng.randint(1, min(2, len(ps)))):
                        x = rng.choice(p_)
                        if x in endset:
                            y = mate(x)
                            if y is not None: swap(t2, x, y)
                        else: f2[x] = aim_at(x, ls_)
                    into = [o for o in oneways if o not in fixed and any(nd in {n for p_ in ps for n in p_} for nd, _ in
                            (drop[f2[o]] if f2[o] in drop else arr[f2[o]]))]
                    if into and rng.random() < 0.5: o = rng.choice(into); f2[o] = aim_at(o, ls_)   # (or the pit into it leads elsewhere)
                    tie(f2)
                    if refused(t2): continue
                    cands.append((t2, f2, None))
                res = checks.run(cands)
                good = [(len(g_), i) for i, g_ in enumerate(res) if g_ is not None and g_ < stuck[0]]
                if good: i = min(good)[1]; to, fall = cands[i][:2]; stuck[0] = res[i]
        pend_ok = []
        checks = _Checks(valid, helpers, fast is not None)
        try:
            add(ops)
            extra = 60
            while rounds[0] > 0:
                if not queue and not pend:
                    if extra <= 0: break
                    extra -= 1                           # (rounds among the ends and drops still original)
                    still = [e for e in ends if to[e] == base_to[e] and e not in home and mate(e) is not None]
                    rng.shuffle(still); pool = set(still); more = []
                    for x in still:
                        if x not in pool: continue
                        y = mate(x, sorted(pool - {x})) if extra >= 57 else mate(x)   # (then with any door: a few left among
                        if y is None or y == x: continue                         #  themselves had nowhere to go, user 2026-12-23)
                        pool.discard(x); pool.discard(y); more.append(('d', x, y))
                    more += [('f', o, aim_at(o, ls_)) for o in oneways if o not in fixed and fall[o] == o]
                    if not more: break
                    rng.shuffle(more); add(more); continue
                rounds[0] -= 1; step()
            repair(checks)
        finally:
            checks.close()
        plan.rounds_left = rounds[0]
        plan.grown = sum(1 for e in ends if to[e] != base_to[e])
        plan.stuck = stuck[0]
        return layout(to, fall, n + GROW_ROUNDS)
    if serve is not None:                          # (a helper process: checks layouts for its parent's grow())
        inp, out = serve
        out.write(pickle.dumps(('ready', None), 4)); out.flush()
        while True:
            try: cand = pickle.load(inp)
            except EOFError: return None
            try: res = ('ok', valid(*cand))
            except Exception as e: res = ('err', repr(e))
            out.write(pickle.dumps(res, 4)); out.flush()
    if check:
        return all(l in base_got for l in play) and valid(dict(base_to), {o: o for o in oneways}) is not None
    ls_ = landings(); rng.shuffle(ls_)             # (the landings drops are re-aimed at)
    return grow(0)                                 # (user 2026-12-21: grown from the original layout at once)


DUNGEON_STEPS = 48                     # (dungeon_plan: exchanges tried - fixed, so a code's doors never depend on the PC)


def dungeon_plan(spoiler, seed_text, doors, say=lambda *a: None):
    """(user 2026-12-23: "dungeon swap mode when nightmares are involved are to lock nightmares the same way, but where the
    new entrance is")  Dungeon Rando in Nightmare mode: the dungeons' doors and the dreamers' doors in Inoa trade what is
    behind them, nightmares included.  {entrance: what is behind it}; an entrance / a place is a dungeon's name (doors:
    {name: (way in, way out, other ways in)}, nodes) or the dreamer's door square.  From the original places, two at a
    time change over, and a change stays only when every location is still reached (each nightmare with its own items
    asked for at its new entrance) and he can be stuck nowhere new (softlocks)."""
    set_boots(spoiler); set_dreams(False); world = the_world()[0]; partner = _tables()[0]; arr = _tables()[4]
    way = {a: v[0] for a, v in doors.items()}; way.update({sq: (241, w) for sq, w in HOUSE_DOORS.items()})
    places = sorted(doors) + sorted(HOUSE_DOORS)
    placement = {k: v for g in spoiler['itemSources'].values() for k, v in g.items()}
    inv = spoiler.get('randomizerSettings', {}).get('startingInventory', [])
    start = [(START_MAP, w) for w in world.warps(START_MAP)]
    def view(at):
        to = dict(partner); shut = []; slots = {}
        for e, c in at.items():
            if c in doors: to[way[e]] = doors[c][1]; to[doors[c][1]] = way[e]
            else:
                shut.append(e)
                for sq, dm, _, _ in DREAM_DOORS:
                    if sq == c and e != c: slots[dm] = way[e]
        red = redirect_for(to, {})
        for e, c in at.items():
            if e not in doors and c in doors: red[way[e]] = arr[doors[c][1]]   # (a dreamer's door, open again)
        for e in shut:
            if e in doors: red[way[e]] = []
        for e, v in doors.items():                 # (the entrance's other ways in go where it goes)
            if at[e] != e:
                for n in v[2]: red[n] = red[way[e]]
        return red, slots
    def valid(at, allow=None):
        red, world.dream_slots = view(at)
        try:
            got = solve(world, placement, start, inv, red, True)[3]
            if any(l not in got for l in need): return None
            return softlocks(world, placement, start, inv, red, True, allow)
        finally: world.dream_slots = None
    with _no_story_warps(world, closed_doors(spoiler, True)):
        at = {e: e for e in places}
        need = solve(world, placement, start, inv, view(at)[0], True)[3]   # (the original places, through the same view)
        lost = [k for k in spoiler.get('playthrough', {}) if plain(k) not in need]
        if lost: raise RuntimeError('Dungeon Rando: the placement cannot be proved (%s).' % lost[0])
        ok = valid(at); rng = random.Random('dungeons:' + str(seed_text)); n = 0
        for k in range(DUNGEON_STEPS):
            if k % 10 == 0: say('Shuffling the dungeons', 7 + 20 * k // DUNGEON_STEPS)
            a, b = rng.sample(places, 2)
            t = dict(at); t[a], t[b] = at[b], at[a]
            # (Lars' Crypt is also entered by its bouquet scene, which cannot ask: no nightmare there)
            if t['lars_crypt'] not in doors: continue
            got = valid(t, ok)
            if got is not None: at = t; ok = got; n += 1
        dungeon_plan.kept = sum(at[e] == e for e in places); dungeon_plan.changes = n; dungeon_plan.stuck = ok
    return at


def apply(files, layout, warp_record, split_portal, size, retarget=None):
    """Door a takes b's landing: a's record gets the destination fields of b's partner's record (where coming
    through b's far side lands), and a wider door than that landing's own is split (build_seed.split_portal)."""
    # (2026-11-09) a landing on an object's squares (a bomb rock / glove rock / gate over the doorway) moves to the free
    # square beside it that the room research picked (entries' 'nudge'): he is never set down inside an object's box
    nudges = {}
    for k, m in load()['maps'].items():
        for e in m['entries']:
            if e.get('nudge'): (x0, y0), (x1, y1) = e['nudge']; nudges[(int(k), x0, y0)] = (x1 - x0, y1 - y0)
    for (mp, x0, y0), (x1, y1) in NUDGE_FIX.items(): nudges[(mp, x0, y0)] = (x1 - x0, y1 - y0)
    def moved(mp, x, y):
        dx, dy = nudges.get((mp, x, y), (0, 0)); return x + dx, y + dy
    def room(mp, x, y, fits):                          # (a wide door's other squares would land beside the free square,
        return (1, 1) if (mp, x, y) in nudges else fits   #  in the object again: every square of it lands on that one)
    # (2026-11-10, user: 'warping into a bombable blocked entrance blocks entry to that area'; a landing 'right inside
    # a locked gate') a landing inside an object - a Bombable Rock on the doorway (B2 6, D2 14, Coal Mine 61/64/67,
    # Reptile Lair 80, Murgg Woods 382), a glove rock, thorns, a key door, a gate or block - moves to the free square on
    # the side of its door even for a warp kept in its original pair: with the object still there he would be set down
    # inside it.  Other kept records (rails, bridges, water landings) stay as they are.
    bombs = set()
    for k, m in load()['maps'].items():
        for e in m['entries']:
            nd = e.get('nudge_need')
            if e.get('nudge') and isinstance(nd, list) and nd != [[]]: bombs.add((int(k),) + tuple(e['nudge'][0]))
    def unseal(w):
        if (w['map'], w['x'], w['y']) in bombs or (w['map'], w['x'], w['y']) in NUDGE_FIX: w['x'], w['y'] = moved(w['map'], w['x'], w['y'])
    old = {}
    units = layout.get('units', {}); twins = layout.get('twins', {})
    for e in layout['partner']:
        if e in units: continue
        w = warp_record(files, e[0], int(e[1][1:]))
        old[e] = (dict(w), size(w))
    later = []
    sl = layout.get('self_land', {})
    for a, b in layout['to'].items():
        if a in units or b in units: continue              # (a nightmare: build_seed.apply_dream_weave)
        if b in sl:                                        # (an extra two-way door: in front of b itself)
            mp, x, y, z, face, fits = sl[b]
            for m, wid in [a] + layout.get('twins', {}).get(a, []):
                w = warp_record(files, m, int(wid[1:]))
                w.update(map=mp, x=x, y=y, z=z, arrive_facing=face)
                later.append((m, w, tuple(fits)))
            continue
        if layout['partner'][a] == b:                      # (an original pair - kept: its records stay as they are,
            for m, wid in [a] + layout.get('twins', {}).get(a, []):   #  but never inside a bomb rock)
                unseal(warp_record(files, m, int(wid[1:])))
            continue
        src, src_size = old[layout['partner'][b]]          # (the record that leads onto b)
        for m, wid in [a] + layout.get('twins', {}).get(a, []):    # (and the same door in the map's story copy)
            w = warp_record(files, m, int(wid[1:]))
            nx, ny = moved(src['map'], src['x'], src['y'])
            w.update(map=src['map'], x=nx, y=ny, z=src['z'], arrive_facing=src['arrive_facing'])
            later.append((m, w, room(src['map'], src['x'], src['y'], src_size)))
    sc = layout.get('scripts', {})
    def spot(l):                                       # (map, x, y, z, facing or None), size of what lands there
        if l in sc: return sc[l] + (None,), (1, 1)
        if l in layout['partner']:                     # (a door's landing: where coming through to it lands, as a door taking it)
            if l in sl: mp, x, y, z, face, fits = sl[l]; return (mp, x, y, z, face), tuple(fits)
            src, src_size = old[layout['partner'][l]]
            return (src['map'], src['x'], src['y'], src['z'], src['arrive_facing']), src_size
        w0 = warp_record(files, l[0], int(l[1][1:]))
        return (w0['map'], w0['x'], w0['y'], w0['z'], w0['arrive_facing']), size(w0)
    outside = {n: spot(u['at']) for n, u in units.items()}
    spots = {l: spot(l) for l in set(layout.get('fall', {}).values())}   # (all read before any change)
    for o, l in sorted(layout.get('fall', {}).items()):  # (a one-way / scripted warp takes another one's landing)
        if o == l:                                         # (its own landing: unchanged - out of a bomb rock)
            if o not in sc:
                w = warp_record(files, o[0], int(o[1][1:]))
                if any(o2 != o and l2 == o for o2, l2 in layout['fall'].items()):   # (its room's other pits land with
                    w['x'], w['y'] = moved(*spots[l][0][:3])                      #  it: the same square as theirs)
                else: unseal(w)
            continue
        (mp, x, y, z, face), fits = spots[l]; fits = room(mp, x, y, fits)
        x, y = moved(mp, x, y)
        if o in sc:
            retarget(files, o[0], o[1][2:].rsplit(':', 1)[0], int(o[1].rsplit(':', 1)[1]), sc[o], (mp, x, y, z))
            continue
        for m, wid in [o] + twins.get(o, []):
            w = warp_record(files, m, int(wid[1:]))
            w.update(map=mp, x=x, y=y, z=z)
            if face is not None: w['arrive_facing'] = face
            later.append((m, w, fits))
    for n, u in units.items():                         # (where each nightmare's end sets him down; Meia's front door too)
        (mp, x, y, z, face), fits = outside[n]; fits = room(mp, x, y, fits); x, y = moved(mp, x, y); u['outside'] = (WRITE_ALIAS.get(mp, mp), x, y, z)
        for m, wid in u['exits']:
            if wid.startswith('S:'): continue
            w = warp_record(files, m, int(wid[1:])); w.update(map=mp, x=x, y=y, z=z)
            if face is not None: w['arrive_facing'] = face
            later.append((m, w, fits))
    # (2026-12-09, user: "Each door is supposed to be linked to the area you came from") a record copied from a door
    # into Inoa names slot 162 / 166, which the game sends through the door table (0x801DD434) to whichever Inoa copy
    # a story script set last (25 rooms change 162, map 332 changes 166) - those copies keep their own exits, so the
    # way back went elsewhere.  The randomizer's Inoa (241 / 245) is named directly: no script changes those slots.
    for m, w, fits in later:
        w['map'] = WRITE_ALIAS.get(w['map'], w['map'])
    for m, w, fits in later: split_portal(files, m, w, fits)

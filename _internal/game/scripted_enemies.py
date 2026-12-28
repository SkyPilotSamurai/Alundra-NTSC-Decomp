"""Random Enemies: the maps' scripts work with any enemy (user 2026-12-23: "scripted enemies in Lars could end up
floating mid air").

A map script that places, drops or walks an enemy in was written for the enemy the game has there: its animation
numbers (0 is standing and 1 walking for every enemy; from 2 on they are each type's own), their speeds and jumps, and
its gravity (Lars Crypt 1's Ghosts: gravity on, wait for the ground, gravity off - any other enemy was left without
gravity and hung in the air after its first hop).  So while a map's own C program runs, an enemy the seed changed
moves as the game's own enemy there did (animation speeds, jumps and lengths, gravity, hit box) in its own pictures
(Stand); once the script hands over to the enemy's own program, or it is hit, it is itself again.  A flying enemy in
the place of one that walks also starts, and lands after a script throws it up, with gravity until it is on the ground.
Only in a seed, and only for the enemies it changed: the game's own are untouched."""
import packs

ENEMIES = frozenset((329, 335, 338, 341, 344, 347, 350, 356, 362, 371, 377, 386, 401, 410, 425, 428, 431, 437, 440, 441,
                     443, 449, 454, 455, 461, 473))              # (the randomizer's types: tables.json.gz 'types')
GRAVITY = 0x100
_stock = {}                                                      # map: ([catalogue of each record], sprite headers)


def stock(m):
    if m not in _stock:
        import seedgen
        f = seedgen.STOCK / 'maps' / f'{m:03d}'
        _stock[m] = ([e['catalogue'] for e in packs.read_json(f / 'map.json', {}).get('entities', ())],
                     packs.read_json(f / 'data.json', {}).get('sprite_headers', {}))
    return _stock[m]


def made(g, a, rec):
    """An entity made from a map record: a.was = the enemy the game has there, when the seed changed it."""
    import seedgen
    if seedgen.active is None or rec['catalogue'] not in ENEMIES: return
    cats, heads = stock(g.map.id); i = rec['index']
    was = cats[i] if 0 <= i < len(cats) else None
    if was == rec['catalogue'] or was not in ENEMIES or str(was) not in heads: return
    a.was = was; a.was_map = g.map.id; a.own_gravity = a.flags & GRAVITY
    own = a.hitbox; h = stock_header(a); z = rec['z'] * 8 << 16     # (set down as the original is, on its feet, then where it fits)
    a.set_hitbox(h['hitbox_offset'], h['hitbox_size']); g.place(a, z); feet = a.mpz; floor = a.terrain >> 16
    if not a.programs.get('C', 0) & 0x7F:
        a.set_hitbox(*own); a.pz = feet - a.mod[2]; make_room(g, a, floor); g.place(a, a.pz + a.mod[2] - 1)
    else: a.set_hitbox(*own); a.pz = feet - a.mod[2]; g.world.modded(a)
    drop(a)


def drop(a):
    """A flying enemy in a walking one's place: gravity until it lands (at least 4 frames: it may start on the ground)."""
    if a.was is not None and not a.own_gravity and stock_header(a)['flags'] & GRAVITY: a.falling = 4


def stock_header(a): return stock(a.was_map)[1][str(a.was)]


class Stand:
    """The sprite of a changed enemy in a map script: the original enemy's animations (speed, jump, length, what follows)
    with this enemy's standing or walking pictures; no attack boxes and no sounds."""
    def __init__(self, base, orig):
        self.base = base; self.folder = base.folder; self.images = base.images
        anims = []
        for n, an in enumerate(orig.meta['animations']):
            pic = 1 if an.get('speed') else 0; dirs = []
            for q in range(4):
                own = base.stream(pic, q); src = orig.stream(n, q) if any(an.get('directions') or ()) else None
                dirs.append(self._stream(own, src))
            anims.append({**{k: v for k, v in an.items() if k != 'directions'}, 'sfx': 0, 'directions': dirs})
        self.meta = {'animations': anims, 'boxes': {}, 'blend': base.meta.get('blend', {})}

    @staticmethod
    def _stream(own, src):
        frames = [{**f, 'collision': -1, 'ticks': max(1, f['ticks'] & 0x7F)} for f in (own or {}).get('frames', ())]
        if not frames or src is None or src.get('end') == 'loop' or not src.get('frames'):
            return {**(own or {}), 'frames': frames, 'end': 'loop', 'next': None}
        left = sum(max(1, f['ticks'] & 0x7F) for f in src['frames']); out = []      # (as long as the original's)
        while left > 0:
            f = dict(frames[len(out) % len(frames)]); f['ticks'] = min(f['ticks'], left); left -= f['ticks']; out.append(f)
        return {**src, 'frames': out}

    def stream(self, anim, direction):
        anims = self.meta['animations']
        if not anims: return None
        dirs = anims[anim if 0 <= anim < len(anims) else 0]['directions']
        return dirs[direction] if direction < len(dirs) else dirs[0]

    def speed(self, anim):
        anims = self.meta['animations']
        return anims[anim].get('speed', 0) if 0 <= anim < len(anims) else 0

    def image(self, index): return self.base.image(index)
    def layers(self, index): return self.base.layers(index)
    def preload(self): return self.base.preload()


def _fresh(a, anim):
    """Entity +0x88 / +0x90: animation anim from its start, whatever the pictures were before."""
    a.target_anim = anim; a.cur_anim = ~anim
    an = a.anim; an.anim = 0; an.frame = 0; an.pos = 0; an.done = False


def _gravity(a, on): a.flags = a.flags | GRAVITY if on else a.flags & ~GRAVITY


def make_room(g, a, floor):
    """In the original's place an enemy can be too large: with its box in a wall the game lifts it on top (a Mummy man on
    the rock pillar of Coal Mine 1's Lyman scene, or on the walls of 20 other maps: out of reach, and the way out opens
    only once all are beaten), and two boxes in one another cannot move.  So it steps to the nearest spot it fits, on
    the floor the original stood on and with no wall between; only if there is none, any height.  floor: the ground under the original's box (it may still be falling to it)."""
    w = g.world; x, y = a.px, a.py; z = a.pz
    if a.platform is not None: return
    w.modded(a)
    if w.ground_height(a) >> 16 <= floor and w.find_entity(a) is None: a.terrain = w.ground_height(a); return
    level = lambda px, py: w.tile(max(0, min(51, (px >> 16) // 24)), max(0, min(59, (py >> 16) // 16))).height * 16
    def way(dx, dy):                               # (the squares between: none higher than he can stand on here)
        n = max(abs(dx), abs(dy)) // 8 + 1
        return all(level(x + (dx * k // n << 16), y + (dy * k // n << 16)) <= max(floor, level(x, y)) for k in range(1, n + 1))
    for same in (True, False):
        for far in (*range(2, 66, 2), *range(68, 132, 4)):
            s = 2 if far < 66 else 4
            ring = [(dx, dy) for dx in range(-far, far + 1, s) for dy in range(-far, far + 1, s) if max(abs(dx), abs(dy)) == far]
            for dx, dy in sorted(ring, key=lambda d: d[0] * d[0] + d[1] * d[1]):
                a.px, a.py = x + (dx << 16), y + (dy << 16)
                if same and level(a.px, a.py) != floor: continue
                w.modded(a); h = w.ground_height(a)
                if h > a.mpz or same and h >> 16 != floor or w.collision_flags(a, [0] * 4) or w.find_entity(a) is not None: continue
                if way(dx, dy): a.terrain = h; return
    a.px, a.py = x, y; w.modded(a); a.terrain = w.ground_height(a)


def before(g, a, slot):
    """Before an entity's program runs.  Returns the (animation, direction) an interrupted script goes on with, or None."""
    if a.was is None: return None
    script = a.programs.get(slot, 0) & 0x7F
    if slot == 'C' and script:
        if a.standing: return None
        a.standing = True; a.falling = 0; h = stock_header(a)
        a.own_sprite = a.anim.sprite; a.own_hitbox = a.hitbox
        if a.stand is None: a.stand = Stand(a.anim.sprite, _original(g, a))
        a.anim.sprite = a.stand; a.set_hitbox(h['hitbox_offset'], h['hitbox_size'])
        kept, a.kept = a.kept, None
        if kept is None:
            _gravity(a, h['flags'] & GRAVITY); _fresh(a, a.target_anim if a.target_anim < 2 else 0)
            return None
        _gravity(a, kept[2]); _fresh(a, kept[0]); return kept[:2]
    if script: return None                                       # (a map's A / D / E / F program: as things are)
    if a.standing:
        a.standing = False
        a.kept = None if slot == 'C' else (a.target_anim, a.target_dir, a.flags & GRAVITY)   # (C: the script handed over)
        g.world.modded(a); floor = g.world.ground_height(a) >> 16
        a.anim.sprite = a.own_sprite; a.set_hitbox(*a.own_hitbox); make_room(g, a, floor)
        _gravity(a, a.own_gravity); _fresh(a, 0)
        if slot == 'C': drop(a)
    if a.falling:
        if a.falling > 1: a.falling -= 1
        elif a.on_ground or a.collided_z: a.falling = 0
        _gravity(a, a.falling or a.own_gravity)
    return None


def _original(g, a):
    import seedgen, sys
    return sys.modules[type(g).__module__].Sprite.get(seedgen.STOCK / 'maps' / f'{a.was_map:03d}' / 'sprites' / f'{a.was:03d}')

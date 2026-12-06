"""MULTIWORLD: players join a room by username (no slots) through Firebase Realtime Database's REST API.

Layout (rooms/<room>/...):
  players/<user>  {t, ver, mode, map, x, y, z, anim, frame, dir}   presence + ghost; t = server time
  inbox/<user>/<push id>  {from, item, n}                            items sent to that user
Modes: 0 Shared copies (every item found is copied to everyone), 1 Exchange (an item found goes to the
next player in name order; the finder does not keep it), 2 Shared inventory (gains and losses copied).
Config: multiworld.json next to Alundra PC.exe: {"url": "https://<db>.firebaseio.com", "auth": "<ID token or ''>"}.
"""
import json, queue, sys, threading, time, urllib.request, urllib.parse
from pathlib import Path
from home import HOME

DEFAULT_URL = 'https://alundra-mw-default-rtdb.firebaseio.com'
ONLINE_SECS = 15                                  # a player not heard from for this long is offline
VERSION = 1                                       # protocol; players on another version are ignored

ITEMS = {   # name: (US v1.1 RAM byte, cap) - from Alundra Multiworld/Alundra_Multiworld.lua
    'Life Vessel': (0x1AC710, 50), 'Magic Seed': (0x1DD822, 4), 'Herbs': (0x1DD8C0, 9),
    "Hunter's Bow": (0x1DD844, 1), 'Willow Bow': (0x1DD848, 1), 'Spirit Wand': (0x1DD84C, 1), 'Legend Sword': (0x1DD850, 1),
    'Iron Flail': (0x1DD854, 1), 'Steel Flail': (0x1DD858, 1), 'Proto Flail': (0x1DD85C, 1), 'Ice Wand': (0x1DD868, 1),
    'Fire Wand': (0x1DD870, 1), 'Gilded Falcon': (0x1DD82A, 99), 'Mining Bomb': (0x1DD8BC, 99),
    'Strength Elixir': (0x1DD8C4, 9), 'Magic Elixir': (0x1DD8C8, 9), 'Wonder Essence': (0x1DD8CC, 9), 'Aqua Cape': (0x1DD8D0, 1),
    'Strength Tonic': (0x1DD8D4, 9), 'Earth Scroll': (0x1DD8DC, 1), 'Earth Book': (0x1DD8E0, 1), 'Water Scroll': (0x1DD8E4, 1),
    'Water Book': (0x1DD8E8, 1), 'Fire Scroll': (0x1DD8EC, 1), 'Fire Book': (0x1DD8F0, 1), 'Wind Scroll': (0x1DD8F4, 1),
    'Wind Book': (0x1DD8F8, 1), "Olga's Ring": (0x1DD8FC, 1), "Oak's Ring": (0x1DD900, 1), 'Silver Armlet': (0x1DD904, 1),
    "Nava's Charm": (0x1DD908, 1), 'Recovery Ring': (0x1DD90C, 1), 'Refresher': (0x1DD910, 1), 'Secret Pass': (0x1DD914, 1),
    'Power Glove': (0x1DD91C, 1), 'Elevator Key': (0x1DD920, 1), 'Key': (0x1DD924, 99), 'Ruby Crest': (0x1DD928, 1),
    'Sapphire Crest': (0x1DD92C, 1), 'Topaz Crest': (0x1DD930, 1), 'Agate Crest': (0x1DD934, 1), 'Garnet Crest': (0x1DD938, 1),
    'Emerald Crest': (0x1DD93C, 1), 'Diamond Crest': (0x1DD940, 1), 'Bouquet': (0x1DD958, 1), 'Small Key': (0x1DD95C, 99),
    "Jess' Letter": (0x1DD960, 1), 'Tree Gem': (0x1DD964, 1), 'Zolist Stone': (0x1DD968, 1), 'Book of Runes': (0x1DD98C, 1),
    'Book of Elna': (0x1DD990, 1), 'Curious Key': (0x1DD994, 1), 'Leather Armor': (0x1DD878, 1), 'Ancient Armor': (0x1DD87C, 1),
    'Silver Armor': (0x1DD880, 1), 'Long Boots': (0x1DD898, 1), 'Merman Boots': (0x1DD89C, 1), 'Charm Boots': (0x1DD8A0, 1),
    'Spring Bean': (0x1DD8AC, 1), 'Sand Cape': (0x1DD8B0, 1), 'Broken Armor': (0x1DD8B4, 1),
    'Sword': (0x1DD838, 1), 'Fiend Blade': (0x1DD83C, 1), 'Holy Sword': (0x1DD840, 1),
}
NO_EXCHANGE = {'Dagger'}
CRESTS = {'Ruby Crest', 'Sapphire Crest', 'Topaz Crest', 'Agate Crest', 'Garnet Crest', 'Emerald Crest', 'Diamond Crest'}
PROGRESSION_KEYS = {'Bouquet', 'Tree Gem', 'Broken Armor', 'Small Key'}                          # (the Lua's V2 skipped the dagger; it is not in ITEMS)


def config():
    p = HOME / 'multiworld.json'
    try: c = json.loads(p.read_text(encoding='utf-8'))
    except (OSError, ValueError): c = {}
    return str(c.get('url') or DEFAULT_URL).rstrip('/'), str(c.get('auth') or '')


def clean(name):
    """Firebase keys cannot hold . $ # [ ] /"""
    return ''.join(ch for ch in str(name).strip() if ch not in '.$#[]/')[:24]


def e_mode_free(f):
    """An effect tied to a body whose mode does not carry it along (3: shadows, trails): kept on it here."""
    return int(f.get('m', 0)) == 3 and not any(f.get(k) for k in ('vx', 'vy'))


class Multiworld:
    def __init__(self, user, room, mode, keep_crests=False, keep_keys=False):
        self.keep = (CRESTS if keep_crests else set()) | (PROGRESSION_KEYS if keep_keys else set())
        self.user, self.room, self.mode = clean(user), clean(room) or 'lobby', mode % 3
        self.url, self.auth = config()
        self.players = {}                         # name -> latest record
        self.base = None                          # item -> count last seen in RAM
        self.inbox = queue.Queue(); self.out = queue.Queue()
        self.msgs = []                            # (text, frames left)
        self.status = 'connecting'; self.stop_ev = threading.Event(); self.last_pos = None; self.sent_at = 0
        self.turn = 0; self.seq = 0; self._an = None; self._fr = 0; self.ghosts = {}
        threading.Thread(target=self._stream, daemon=True).start()
        threading.Thread(target=self._sender, daemon=True).start()

    # ------------------------------------------------------------ network (threads)
    def _u(self, path, **q):
        if self.auth: q['auth'] = self.auth
        return f'{self.url}/rooms/{urllib.parse.quote(self.room)}/{path}.json' + ('?' + urllib.parse.urlencode(q) if q else '')

    def _req(self, method, path, body=None):
        data = None if body is None else json.dumps(body).encode()
        r = urllib.request.Request(self._u(path), data=data, method=method, headers={'Content-Type': 'application/json'})
        with urllib.request.urlopen(r, timeout=10) as f: return json.loads(f.read() or b'null')

    def _sender(self):
        while not self.stop_ev.is_set():
            try: method, path, body = self.out.get(timeout=0.5)
            except queue.Empty: continue
            try: self._req(method, path, body)
            except Exception as e: self.status = f'send failed: {e.__class__.__name__}'

    def _stream(self):
        """Server-sent events on the room: players and this user's inbox, as they change."""
        while not self.stop_ev.is_set():
            try:
                r = urllib.request.Request(self._u(''), headers={'Accept': 'text/event-stream'})
                with urllib.request.urlopen(r, timeout=60) as f:
                    self.status = 'online'; ev = None
                    for raw in f:
                        if self.stop_ev.is_set(): return
                        line = raw.decode('utf-8', 'replace').strip()
                        if line.startswith('event:'): ev = line[6:].strip()
                        elif line.startswith('data:') and ev in ('put', 'patch'):
                            d = json.loads(line[5:])
                            if d: self._apply(d['path'], d['data'], ev == 'put')
                        elif ev in ('cancel', 'auth_revoked'): self.status = 'denied (check rules / auth)'; break
            except Exception as e:
                self.status = f'offline ({e.__class__.__name__})'
            self.stop_ev.wait(3)

    def _apply(self, path, data, put):
        parts = [p for p in path.split('/') if p]
        if not parts:                                             # the whole room
            data = data or {}
            if put: self.players = {}
            for k, v in (data.get('players') or {}).items(): self._apply(f'/players/{k}', v, True)
            for k, v in ((data.get('inbox') or {}).get(self.user) or {}).items(): self._apply(f'/inbox/{self.user}/{k}', v, True)
        elif parts[0] == 'players':
            if len(parts) == 1:
                for k, v in (data or {}).items(): self._apply(f'/players/{k}', v, True)
            elif len(parts) == 2:
                if data is None: self.players.pop(parts[1], None)
                elif put: self.players[parts[1]] = data
                else: self.players.setdefault(parts[1], {}).update(data)
            else: self.players.setdefault(parts[1], {})[parts[2]] = data
        elif parts[0] == 'inbox' and len(parts) >= 2 and parts[1] == self.user:
            if len(parts) == 2:
                for k, v in (data or {}).items(): self._apply(f'/inbox/{self.user}/{k}', v, True)
            elif len(parts) == 3 and isinstance(data, dict):
                self.inbox.put(data); self.out.put(('DELETE', f'inbox/{self.user}/{parts[2]}', None))

    # ------------------------------------------------------------ game thread
    def others(self):
        now = time.time() * 1000
        return {k: v for k, v in self.players.items() if k != self.user and isinstance(v, dict)
                and v.get('ver') == VERSION and v.get('mode') == self.mode and now - (v.get('t') or 0) < ONLINE_SECS * 1000}

    def _read(self, g, a):
        if a == 0x1AC710: return g.player.hp_max
        try: return g.mem.u8(0x80000000 | a)
        except Exception: return 0

    def _write(self, g, a, v):
        if a == 0x1AC710: g.player.hp_max = v; return
        try: g.mem.w8(0x80000000 | a, v)
        except Exception: pass

    def _say(self, text): self.msgs.append([text, 240]); del self.msgs[:-3]

    def tick(self, g):
        p = g.player
        if p is None: return
        counts = {k: self._read(g, a) for k, (a, _) in ITEMS.items()}
        while not self.inbox.empty():                             # items from others
            m = self.inbox.get(); k = m.get('item'); n = int(m.get('n') or 0)
            if k not in ITEMS or not n: continue
            a, cap = ITEMS[k]; v = max(0, min(cap, counts[k] + n)); self._write(g, a, v); counts[k] = v
            if self.base is not None: self.base[k] = v
            self._say(f"{'Got' if n > 0 else 'Lost'} {k} ({m.get('from', '?')})")
        if p is not getattr(self, '_pl', None) or sum(counts[k] != v for k, v in (self.base or {}).items()) >= 4:
            self.base = None; self._pl = p                        # new game / loaded save: resync, send nothing
        if self.base is None: self.base = counts
        others = sorted(self.others())
        for k, v in counts.items():                               # this player's own gains / losses
            d = v - self.base[k]
            if d < 0 and k in self.keep:                          # (Keep Crests / Progression Key Items: used, kept)
                self._write(g, ITEMS[k][0], self.base[k]); continue
            if not d or (d < 0 and self.mode != 2): self.base[k] = v; continue
            if self.mode == 1:                                    # Exchange: it goes to the next player
                if not others or k in NO_EXCHANGE: self.base[k] = v; continue
                to = others[self.turn % len(others)]; self.turn += 1
                self._write(g, ITEMS[k][0], self.base[k]); self._send(to, k, d); self._say(f'{k} sent to {to}')
                continue
            for to in others: self._send(to, k, d)
            if others and d > 0: self._say(f'{k} shared')
            self.base[k] = v
        self.send_state(g)
        self.ghost_step(g)
        for m in self.msgs: m[1] -= 1
        self.msgs = [m for m in self.msgs if m[1] > 0]

    def _send(self, to, item, n):
        self.out.put(('POST', f'inbox/{clean(to)}', {'from': self.user, 'item': item, 'n': n, 't': {'.sv': 'timestamp'}}))

    # ------------------------------------------------------------ ghosts
    # Only positions and starts cross the network; every game plays the animations itself:
    #   Alundra       position + facing (10 a second), his animation's start (at once, also a restart)
    #   'pr' children his projectiles (bow arrows, wand bolts, bombs, flail head...: global-sprite
    #                 entities whose parent is Alundra), the same way
    #   'fx' effects  each effect he starts (slashes, sparks, magic): bank, animation, offset from
    #                 him, velocity, tied to him or free; replayed from that start (effects.Effect)
    def _anim_start(self, store, key, a):
        an, fr = getattr(a.anim, 'anim', 0), int(getattr(a.anim, 'frame', 0))
        old = store.get(key)
        seq = 0 if old is None else old[2] + 1 if an != old[0] or fr < old[1] else old[2]
        store[key] = (an, fr, seq)
        return an, fr, seq

    @staticmethod
    def _quad(a, mod):
        q = getattr(a, 'anim_quadrant', None)
        return mod.dir32_to_sprite(getattr(a, 'target_dir', 0)) if q is None else q

    def send_state(self, g):
        p = g.player; mod = sys.modules[type(p).__module__]; now = time.time()
        if not hasattr(self, '_starts'):
            self._starts = {}; self._ids = {}; self._next_id = 0; self._fx_seen = set(); self._fx = []; self._fx_id = 0
        an, fr, seq = self._anim_start(self._starts, 'p', p)
        urgent = self.last_pos is None or seq != self.last_pos[5]
        pr = {}                                                   # his projectiles
        for a in g.actors:
            if getattr(a, 'parent', None) is not p or not getattr(a, 'alive', True) or getattr(a, 'estatus', 2) not in (2, 3): continue
            cat = getattr(a, 'sprite_index', None)
            if cat is None or cat >= 0x100: continue
            k = self._ids.get(id(a))
            if k is None: k = self._ids[id(a)] = str(self._next_id); self._next_id += 1; urgent = True
            pan, pfr, pseq = self._anim_start(self._starts, k, a)
            if self._starts.get(k + 's', pseq) != pseq: urgent = True
            self._starts[k + 's'] = pseq
            pr[k] = {'c': cat, 'x': int(a.px >> 16), 'y': int(a.py >> 16), 'z': int(a.pz >> 16), 'a': pan, 'f': pfr, 'd': self._quad(a, mod), 's': pseq}
            pr[k].update(self._vel(k, pr[k]))
        live_ids = {id(a) for a in g.actors}
        for i in [i for i in self._ids if i not in live_ids]: self._starts.pop(self._ids[i], None); del self._ids[i]
        if set(pr) != getattr(self, '_last_pr', set()): urgent = True
        self._last_pr = set(pr)
        seen = set()                                              # effects he started this frame
        for e in g.effects.list:
            if e.b6c: continue                                    # (the map's own effects)
            key = (e.slot, e.index, e.b70); seen.add(key)
            if key in self._fx_seen: continue
            kid = self._ids.get(id(e.entity)) if e.entity is not None and e.entity is not p else None
            if kid is not None and kid not in pr: kid = None
            near = e.entity is p or kid is not None or (e.entity is None and abs((e.x - p.px) >> 16) < 96 and abs((e.y - p.py) >> 16) < 96)
            if not near: continue
            self._fx_id += 1; urgent = True
            base = (e.entity.px, e.entity.py, e.entity.pz) if kid is not None else (p.px, p.py, p.pz)
            self._fx.append((now, {'id': self._fx_id, 'sl': e.slot, 'i': e.index, 'a': e.b70, 'm': e.mode, 'at': kid if kid is not None else int(e.entity is p),
                                   'x': int(e.x - base[0]), 'y': int(e.y - base[1]), 'z': int(e.z - base[2]), 'vx': e.vx, 'vy': e.vy, 'vz': e.vz,
                                   'ox': e.ox, 'oy': e.oy, 'oz': e.oz, 'g': e.arg60}))
        self._fx_seen = seen
        self._fx = [f for f in self._fx if now - f[0] < 1.5][-24:]
        bv = self._vel('p', {'x': int(p.wx), 'y': int(p.wy), 'z': int(p.z)})
        speeds = (tuple(bv.values()), tuple((k, v['vx'], v['vy'], v['vz']) for k, v in sorted(pr.items())))
        if speeds != getattr(self, '_speeds', None): urgent = True     # (started / stopped / turned: at once)
        self._speeds = speeds
        pos = (g.cur_map, int(p.wx), int(p.wy), int(p.z), self._quad(p, mod), seq, fr)
        if urgent or (pos != self.last_pos and now - self.sent_at > 0.1) or (pr and now - self.sent_at > 0.1) or now - self.sent_at > 5:
            self.last_pos = pos; self.sent_at = now
            m, x, y, z, dr, sq, _ = pos
            self.out.put(('PUT', f'players/{self.user}', {'t': {'.sv': 'timestamp'}, 'ver': VERSION, 'mode': self.mode, 'map': m,
                                                          'x': x, 'y': y, 'z': z, 'anim': an, 'frame': fr, 'dir': dr, 'seq': sq, **self._vel('p', {'x': x, 'y': y, 'z': z}, False),
                                                          'pr': pr, 'fx': [f[1] for f in self._fx]}))

    def _vel(self, key, at, step=True):
        """Pixels moved in the last game frame (the receiving game carries the body on by that each frame)."""
        old = self._starts.get(key + 'v')
        v = {'v' + k: (at[k] - old[k]) if old else 0 for k in ('x', 'y', 'z')}
        if step: self._starts[key + 'v'] = dict(at); self._starts[key + 'vv'] = v
        return self._starts.get(key + 'vv', v) if not step else v

    @staticmethod
    def _follow(obj, o, Animator, sp):
        """One frame of a ghost body: (re)start its animation when told, ease to its position, play it."""
        an = o.get('a', o.get('anim', 0)); an = int(an) if str(an).lstrip('-').isdigit() else an
        sq = o.get('s', o.get('seq'))
        if obj is None or obj['an'].sprite is not sp:
            obj = {'an': Animator(sp), 'seq': sq, 'x': o['x'], 'y': o['y'], 'z': o.get('z', 0)}
            obj['an'].play(an, True); obj['an'].frame = int(o.get('f', o.get('frame', 0)))
        elif sq != obj['seq']:
            obj['seq'] = sq; obj['an'].play(an, True)
        elif obj['an'].anim != an and obj.get('heard') != (sq, an):   # (his game moved to another animation)
            obj['an'].play(an, True); obj['an'].frame = int(o.get('f', o.get('frame', 0)))
        fr = int(o.get('f', o.get('frame', 0)))
        if obj.get('heard') == (sq, an) and obj.get('fr') != fr and obj['an'].anim == an:
            obj['an'].frame = fr; obj['an'].tick = 0; obj['an'].done = False   # (his frame: the game's own timing)
        obj['heard'] = (sq, an); obj['fr'] = fr
        obj['dir'] = o.get('d', o.get('dir', 0))
        if o is not obj.get('src'):                               # a new report: where it is now
            obj['src'] = o; obj['t'] = {k: float(o.get(k, 0)) for k in ('x', 'y', 'z')}
        else:                                                     # between reports: carried on at its speed
            for k in ('x', 'y', 'z'): obj['t'][k] += o.get('v' + k, 0)
        for k in ('x', 'y', 'z'):
            d = obj['t'][k] - obj[k]
            obj[k] = obj['t'][k] if abs(d) > 64 else obj[k] + d * 0.5
        a = obj['an']
        try:
            a.update(obj['dir'])
            if a.anim != an:                                      # chained on by itself: hold the last frame
                st = a.sprite.stream(an, obj['dir'])               # until his game says what comes next
                a.anim = an; a.frame = max(0, len(st['frames']) - 1) if st else 0; a.done = True
        except Exception: pass
        return obj

    def ghost_step(self, g):
        live = self.others(); mod = sys.modules[type(g.player).__module__]
        sp = getattr(g.player.anim, 'sprite', None)
        for name in [n for n in self.ghosts if n not in live or live[n].get('map') != g.cur_map]: del self.ghosts[name]
        if sp is None: return
        from effects import Effect
        for name, o in live.items():
            if 'x' not in o or o.get('map') != g.cur_map: continue
            gh = self.ghosts.get(name)
            first = gh is None
            if first: gh = self.ghosts[name] = {'body': None, 'pr': {}, 'fx': {}, 'fxid': max([f.get('id', 0) for f in o.get('fx') or []] or [0])}
            gh['body'] = self._follow(gh['body'], o, mod.Animator, sp)
            prs = o.get('pr') or {}                               # projectiles
            for k in [k for k in gh['pr'] if k not in prs]: del gh['pr'][k]
            for k, po in prs.items():
                psp = mod.Sprite.get(mod.ASSETS / 'sprites' / 'global' / f"{int(po.get('c', 0)):03d}")
                if psp is not None: gh['pr'][k] = self._follow(gh['pr'].get(k), po, mod.Animator, psp)
            b = gh['body']                                        # effects: started from his ghost
            proxy = gh.setdefault('proxy', type('GhostEntity', (), {'estatus': 2, 'sort_key': 0})())
            proxy.px, proxy.py, proxy.pz = int(b['x']) << 16, int(b['y']) << 16, int(b['z']) << 16
            prx = gh.setdefault('prx', {})
            for k in [k for k in prx if k not in gh['pr']]: prx.pop(k).estatus = 0   # (gone: its effects end)
            for k, po in gh['pr'].items():
                q = prx.get(k) or prx.setdefault(k, type('GhostEntity', (), {'estatus': 2, 'sort_key': 0})())
                q.px, q.py, q.pz = int(po['x']) << 16, int(po['y']) << 16, int(po['z']) << 16
            fxs = list(o.get('fx') or [])
            if first:                                             # his shadow (global effect 0, animation 2)
                fxs = [{'id': 0, 'sl': 'shadow', 'i': 0, 'a': 2, 'm': 3, 'at': 1}] + [f for f in fxs if f.get('id', 0) > gh['fxid']]
                gh['fxid'] = -1
            for f in fxs:
                if f.get('id', 0) <= gh['fxid']: continue
                gh['fxid'] = f['id']
                e = Effect(-1)
                for k in ('vx', 'vy', 'vz', 'ox', 'oy', 'oz'): setattr(e, k, int(f.get(k, 0)))
                at = f.get('at'); host = prx.get(at) if isinstance(at, str) else proxy if at else None
                if isinstance(at, str) and host is None: continue
                ref = host or proxy
                e.x, e.y, e.z = ref.px + int(f.get('x', 0)), ref.py + int(f.get('y', 0)), ref.pz + int(f.get('z', 0))
                e.gx, e.gy = (int(f.get('x', 0)), int(f.get('y', 0))) if host is not None and e_mode_free(f) else (None, None)
                i, a = int(f.get('i', 0)), int(f.get('a', 0))
                e.state = 2; e.is_map = 0; e.b6c = e.b6d = 0; e.index = i; e.nindex = (~i) & 0xFF
                e.b70 = a; e.b71 = (~a) & 0xFF; e.mode = int(f.get('m', 0)); e.arg60 = int(f.get('g', 0))
                e.entity = host
                gh['fx'][f.get('sl', f['id'])] = e
            for k, e in list(gh['fx'].items()):
                if e.b7d or e.state == 0: del gh['fx'][k]; continue
                try:
                    e.update_anim(g.effects); e.move()
                    if getattr(e, 'gx', None) is not None and e.entity is not None and e.entity.estatus:   # (moved by
                        e.x = e.entity.px + e.gx; e.y = e.entity.py + e.gy                                #  his game: kept on its body)
                except Exception: del gh['fx'][k]

    def draw_ghosts(self, g, surf, cam, margin):
        """Other players on this map, their projectiles and effects, see-through (Mods > Player Ghosts)."""
        s = g.settings
        if not s.get('mw_ghost', True) or not self.ghosts: return
        alpha = max(0, min(255, int(s.get('mw_ghost_alpha', 60)) * 255 // 100))
        if not alpha: return
        import pygame
        layer = surf.copy()        # (the scene: blend layers mix as in the game; the copy then goes over it at the opacity)

        def body(obj):
            try: cur = obj['an'].current(obj['dir'])
            except Exception: cur = None
            if not cur: return None
            img, left, top, layers = cur
            sx = round(obj['x']) - cam[0] + left; sy = round(obj['y']) + margin - round(obj['z']) - cam[1] + top
            layer.blit(img, (sx, sy))
            for lay, mode in layers: layer.blit(lay, (sx, sy), special_flags=mode)
            return sx - left, sy
        tags = []
        for name, gh in self.ghosts.items():
            for po in gh['pr'].values(): body(po)
            for e in gh['fx'].values():
                try: e.draw(layer, cam, margin)
                except Exception: pass
            at = body(gh['body']) if gh['body'] else None
            if at: tags.append((name, at))
        layer.set_alpha(alpha); surf.blit(layer, (0, 0))
        gf = g.game_font
        if not (gf.ok and s.get('mw_names', True)): return
        for name, (cx, top) in tags:
            w = gf.width(name); ink = pygame.Surface((w, 16), pygame.SRCALPHA); gf.draw(ink, name, 0, 0)
            white = ink.copy(); white.fill((255, 255, 255, 0), special_flags=pygame.BLEND_RGBA_MAX)
            black = pygame.mask.from_surface(ink).to_surface(setcolor=(48, 40, 32, 255), unsetcolor=(0, 0, 0, 0))
            tag = pygame.Surface((w + 2, 18), pygame.SRCALPHA)   # white letters, dark outline (as Archipelago's)
            for dx, dy in ((0, 0), (1, 0), (2, 0), (0, 1), (2, 1), (0, 2), (1, 2), (2, 2)): tag.blit(black, (dx, dy))
            tag.blit(white, (1, 1)); tag.set_alpha(alpha); surf.blit(tag, (cx - w // 2 - 1, top - 17))

    def draw(self, g, surf):
        gf = g.game_font
        if not gf.ok: return
        lines = [f'MW {self.status} - {len(self.others()) + 1} in {self.room}'] if self.status != 'online' else []
        lines += [m[0] for m in self.msgs]
        for i, t in enumerate(lines[-3:]): gf.draw(surf, t[:40], 8, 8 + 16 * i)

    def stop(self):
        self.stop_ev.set()
        try: self._req('DELETE', f'players/{self.user}')
        except Exception: pass

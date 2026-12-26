"""MULTIWORLD: players join a room by username (no slots) through Firebase Realtime Database's REST API.

Layout (rooms/<room>/...):
  players/<user>  {t, ver, mode, map, x, y, z, anim, frame, dir}   presence + ghost; t = server time
                  gv = his game's version (version.GAME), look = 'meia' when he plays as Meia (Mods)
  inbox/<user>/<push id>  {from, item, n}                            items sent to that user
  chests/<flag>           true                                       a chest (any collection flag) opened by someone: opened for all
Modes: 0 Shared copies (every item found is copied to everyone), 1 Exchange (an item found goes to the
next player in name order; the finder does not keep it), 2 Shared inventory (gains and losses copied).
Config: multiworld.json next to Alundra PC.exe: {"url": "https://<db>.firebaseio.com", "auth": "<ID token or ''>"}.
"""
import http.client, io, json, queue, sys, threading, time, urllib.error, urllib.request, urllib.parse
from pathlib import Path
from home import HOME, ASSETS
import version

DEFAULT_URL = 'https://alundra-mw-default-rtdb.firebaseio.com'
FLAGS = 0x801DD334                                # the story / collection flags (area_checks.FLAGS)
CARRY_FRAMES = 6                                  # frames a ghost moves on at its last speed past a report (reports: ~10 a second)
ONLINE_SECS = 15                                  # a player not heard from for this long is offline
VERSION = 2                                       # protocol; players on another version are ignored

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
NO_EXCHANGE = {'Dagger', 'Gilders'}
GILDERS = 'gilder'                                # (ITEMS address stand-in: the stats' gilder word, menu.set_gilder)
ITEMS['Gilders'] = (GILDERS, 9999)
KEY_ITEMS = [k for k, (a, cap) in ITEMS.items() if cap == 1]   # (one of a kind: weapons, armor, boots, books, crests, quest items)
DELAY = 0.2                                       # ghosts drawn this many seconds behind the newest report, between two reports (smooth)
CRESTS = {'Ruby Crest', 'Sapphire Crest', 'Topaz Crest', 'Agate Crest', 'Garnet Crest', 'Emerald Crest', 'Diamond Crest'}
PROGRESSION_KEYS = {'Bouquet', 'Tree Gem', 'Broken Armor', 'Small Key'}                          # (the Lua's V2 skipped the dagger; it is not in ITEMS)


NO_SHARE = {'Key'}                                  # (a dungeon's common keys: never shared - one player's could soft lock the other's door, user 2026-12-22)
NO_USE_SHARE = {'Magic Seed', 'Gilded Falcon', 'Mining Bomb'}   # (shared when found; using / spending one stays his own, no message)
PLURAL = {'Herbs', 'Gilders'}                       # (names already plural: no article)
THE = set(KEY_ITEMS) | {'Small Key'}         # (one-of-a-kind / quest items: "The")


def used_text(who, k, n=1):
    """(user 2026-12-22) What another player used: "P1 Used Herbs", "P1 Used A Strength Tonic", "P1 Used The Bouquet",
    "P1 Used 3 Mining Bombs"."""
    if n > 1 and k not in PLURAL and k not in THE: return f'{who} Used {n} {k}s'
    if k in PLURAL: return f'{who} Used {k}'
    if k in THE: return f'{who} Used The {k}'
    return f"{who} Used {'An' if k[0] in 'AEIOU' else 'A'} {k}"


def why(e):
    """A failed request's reason as the status line shows it: the server's own words when it gave any (a deactivated
    Firebase database answers 423 'has been deactivated'), else the error's kind."""
    try:
        msg = json.loads(e.read() or b'{}').get('error', '')
        if 'deactivated' in msg: return 'server deactivated (Firebase console)'
        if msg: return f'{getattr(e, "code", "")} {msg}'[:60]
    except Exception: pass
    return e.__class__.__name__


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
    def __init__(self, user, room, mode, keep_crests=False, keep_keys=False, seed='', border=True, share_keys=False):
        self.no_share = set() if share_keys else NO_SHARE   # (Multiworld > Share common keys: Off at first - can soft lock, user 2026-12-22)
        self.border = bool(border)                # Multiworld > Use border: the item messages in a text box (else outlined)
        self.seed = str(seed or '')                # the seed played (seedgen.seed_id): the room is for one seed; a new one resets it
        self.other_seed = False                  # (the room was reset for another seed after this player joined)
        self.keep = (CRESTS if keep_crests else set()) | (PROGRESSION_KEYS if keep_keys else set())
        self.user, self.room, self.mode = clean(user), clean(room) or 'lobby', mode % 3
        self.url, self.auth = config()
        self.players = {}                         # name -> latest record
        self.base = None                          # item -> count last seen in RAM
        self.inbox = queue.Queue(); self.out = queue.Queue()
        self.msgs = []                            # (text, frames left)
        self.status = 'connecting'; self.stop_ev = threading.Event(); self.last_pos = None; self.sent_at = 0
        self.turn = 0; self.seq = 0; self._an = None; self._fr = 0; self.ghosts = {}
        self.held = None                          # key items held before a death / load (also kept in the room: keys/<user>)
        self.chest_flags = None; self.room_chests = set(); self.chest_seen = None   # (chests: opened once, for everyone)
        threading.Thread(target=self._load_chests, daemon=True).start()
        threading.Thread(target=self._stream, daemon=True).start()
        threading.Thread(target=self._sender, daemon=True).start()

    def _load_chests(self):
        """Every chest / pickup's collection flag (map entities with one: 396), the flags shared in the room."""
        out = set()
        for f in (ASSETS / 'maps').glob('*/map.json'):
            try:
                for e in json.loads(f.read_text(encoding='utf-8')).get('entities', []):
                    if e.get('collection_flag'): out.add(e['collection_flag'] & 0x7FFF)
            except (OSError, ValueError): pass
        self.chest_flags = sorted(out)

    # ------------------------------------------------------------ network (threads)
    def _u(self, path, **q):
        if self.auth: q['auth'] = self.auth
        return f'{self.url}/rooms/{urllib.parse.quote(self.room)}/{path}.json' + ('?' + urllib.parse.urlencode(q) if q else '')

    def _req(self, method, path, body=None):
        """One request on a kept-open HTTPS connection (a new TLS connection per request took a few hundred ms: the
        sends fell behind the game and the other players saw him later and later, user 2026-12-22)."""
        u = urllib.parse.urlsplit(self._u(path))
        data = None if body is None else json.dumps(body).encode()
        for attempt in (0, 1):
            if getattr(self, '_conn', None) is None:
                self._conn = http.client.HTTPSConnection(u.netloc, timeout=10)
            try:
                self._conn.request(method, u.path + ('?' + u.query if u.query else ''), body=data,
                                   headers={'Content-Type': 'application/json', 'Connection': 'keep-alive'})
                r = self._conn.getresponse(); raw = r.read()
            except (http.client.HTTPException, OSError):
                self._conn.close(); self._conn = None
                if attempt: raise
                continue
            if r.status >= 400:
                raise urllib.error.HTTPError(self._u(path), r.status, r.reason, r.headers, io.BytesIO(raw))
            return json.loads(raw or b'null')

    def _sender(self):
        """Sends in order, except a player's state: only the newest one waiting goes (an older one is already out of date)."""
        while not self.stop_ev.is_set():
            try: jobs = [self.out.get(timeout=0.5)]
            except queue.Empty: continue
            while True:
                try: jobs.append(self.out.get_nowait())
                except queue.Empty: break
            last = {}
            for i, (method, path, _) in enumerate(jobs):
                if method == 'PUT' and path.startswith('players/'): last[path] = i
            for i, (method, path, body) in enumerate(jobs):
                if method == 'PUT' and path.startswith('players/') and last[path] != i: continue
                try: self._req(method, path, body)
                except Exception as e: self.status = f'send failed: {why(e)}'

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
                self.status = f'offline ({why(e)})'
            self.stop_ev.wait(3)

    def _apply(self, path, data, put):
        parts = [p for p in path.split('/') if p]
        if not parts:                                             # the whole room
            data = data or {}
            now = time.time() * 1000                              # (joining an empty room - everyone left: it starts over too, its
            alone = not any(isinstance(v, dict) and now - (v.get('t') or 0) < ONLINE_SECS * 1000   #  key items kept, user 2026-12-22)
                            for k, v in (data.get('players') or {}).items() if k != self.user)
            if alone and not getattr(self, 'keys_loaded', False) and any(data.get(k) for k in ('players', 'chests', 'inbox')):
                keep = {'seed': self.seed or data.get('seed'), 'keys': data.get('keys') if data.get('seed', self.seed) == self.seed else None}
                self.out.put(('PUT', '', {k: v for k, v in keep.items() if v}))
                data = {k: v for k, v in keep.items() if v}
            if self.seed and data.get('seed') != self.seed and not getattr(self, 'keys_loaded', False):   # (joining with
                self.out.put(('PUT', '', {'seed': self.seed}))   #  another seed: the room starts over - players, chests, keys, items)
                self.players = {}; self.room_chests = set(); self.chest_seen = None; self.keys_loaded = True
                return
            if put: self.players = {}
            self.other_seed = bool(self.seed) and data.get('seed', self.seed) != self.seed
            for k, v in (data.get('players') or {}).items(): self._apply(f'/players/{k}', v, True)
            for k, v in ((data.get('inbox') or {}).get(self.user) or {}).items(): self._apply(f'/inbox/{self.user}/{k}', v, True)
            self._apply('/chests', data.get('chests'), True)
            mine = (data.get('keys') or {}).get(self.user)
            if isinstance(mine, list):                            # (after a restart of the game: what he held, given back at once)
                self.held = dict(self.held or {}, **{k: 1 for k in mine if k in ITEMS}); self._pl = None
            self.keys_loaded = True
        elif parts[0] == 'seed':
            self.other_seed = bool(self.seed) and data is not None and data != self.seed
        elif self.other_seed and parts[0] != 'players': return    # (a room now on another seed: nothing from it but who is in it)
        elif parts[0] == 'chests':
            if len(parts) == 1:
                for k, v in (data or {}).items():
                    if v and str(k).isdigit(): self.room_chests.add(int(k))
            elif parts[1].isdigit() and data: self.room_chests.add(int(parts[1]))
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
                and v.get('ver') == VERSION and v.get('mode') == self.mode and v.get('seed', '') == self.seed and not self.other_seed and now - (v.get('t') or 0) < ONLINE_SECS * 1000}

    def _read(self, g, a):
        if a == 0x1AC710: return g.player.hp_max
        if a == GILDERS:
            from engine import menu
            try: return g.mem.s16(menu._stats(g) + 8)
            except Exception: return 0
        try: return g.mem.u8(0x80000000 | a)
        except Exception: return 0

    def _write(self, g, a, v):
        if a == 0x1AC710: g.player.hp_max = v; return
        if a == GILDERS:
            from engine import menu
            try: menu.set_gilder(g, v)
            except Exception: pass
            return
        try: g.mem.w8(0x80000000 | a, v)
        except Exception: pass

    def _say(self, text, frames=300): self.msgs.append([text, frames]); del self.msgs[:-4]

    def check_versions(self):
        """Everyone in the room should be on the same game version: who is not is told of once, on both sides
        (again when he comes back or changes it).  They still play together."""
        now = time.time() * 1000; told = self.__dict__.setdefault('_told', {}); here = set()
        for name, v in list(self.players.items()):
            if name == self.user or not isinstance(v, dict) or now - (v.get('t') or 0) >= ONLINE_SECS * 1000: continue
            here.add(name); gv = str(v.get('gv') or '')[:8]
            if told.get(name) == gv: continue
            told[name] = gv; d = version.compare(gv)
            if not d: continue
            who = name if len(name) <= 12 else name[:11] + '.'
            self._say(f'{who} has game {gv}, you have {version.GAME}' if gv else f'{who} has an older game than {version.GAME}', 600)
            self._say(f'{who} needs Options, Update Game' if d < 0 else 'You need Options, Update Game', 600)
        for name in [n for n in told if n not in here]: del told[name]

    def tick(self, g):
        p = g.player
        if p is None: return
        counts = {k: self._read(g, a) for k, (a, _) in ITEMS.items()}
        busy = g.player_locked or g.dialogue is not None or g.talk is not None   # (a cutscene / talk here: nothing from the
        many = len(self.others()) > 1                                             #  others lands until it ends, user 2026-12-22)
        while not busy and not self.inbox.empty():                             # items from others
            m = self.inbox.get(); k = m.get('item'); n = int(m.get('n') or 0)
            if k in ITEMS and m.get('used') and not n: self._say(used_text(m.get('from', '?'), k)); continue   # (a kept one used: told only)
            if k not in ITEMS or not n or k in self.no_share or (n < 0 and k in NO_USE_SHARE): continue   # (also from an older game)
            a, cap = ITEMS[k]; v = max(0, min(cap, counts[k] + n)); self._write(g, a, v); counts[k] = v
            if self.base is not None: self.base[k] = v
            what = f'{abs(n)} Gilders' if k == 'Gilders' else k
            self._say(f"Obtained {what} from {m.get('from', '?')}" if n > 0 else used_text(m.get('from', '?'), k, -n))
        if p is not getattr(self, '_pl', None) or getattr(g, 'retries', 0) != getattr(self, '_retries', 0) or sum(counts[k] != v for k, v in (self.base or {}).items()) >= 4:
            self.base = None; self._pl = p; self._retries = getattr(g, 'retries', 0)                        # new game / loaded save: resync, send nothing
            for k, v in (self.held or {}).items():                # (key items held before: given back - a death's retry or a
                if v > counts.get(k, 0): self._write(g, ITEMS[k][0], v); counts[k] = v   #  loaded auto / manual save, user 2026-12-22)
        if self.base is None: self.base = counts
        others = sorted(self.others())
        for k, v in counts.items():                               # this player's own gains / losses
            d = v - self.base[k]
            if d < 0 and k in self.keep:                          # (Keep Crests / Progression Key Items: used, kept)
                self._write(g, ITEMS[k][0], self.base[k])
                for to in others: self.out.put(('POST', f'inbox/{clean(to)}', {'from': self.user, 'item': k, 'n': 0, 'used': 1, 't': {'.sv': 'timestamp'}}))
                continue
            if not d or (d < 0 and self.mode != 2) or k in self.no_share or (d < 0 and k in NO_USE_SHARE): self.base[k] = v; continue
            if k == 'Gilders' and not (d > 0 and getattr(g, 'mw_chest_gilders', False)):   # (money: only a chest's or Tarn's table's -
                self.base[k] = v; continue                                              #  not drops, sales, spending: user 2026-12-22)
            if k == 'Gilders': g.mw_chest_gilders = False
            if self.mode == 1:                                    # Exchange: it goes to the next player
                if not others or k in NO_EXCHANGE: self.base[k] = v; continue
                to = others[self.turn % len(others)]; self.turn += 1
                self._write(g, ITEMS[k][0], self.base[k]); self._send(to, k, d); self._say(f'{k} sent to {to}')
                continue
            for to in others: self._send(to, k, d)
            if len(others) > 1 and d > 0 and k != 'Gilders': self._say(f"{k} shared with {', '.join(others)}")   # (2 players: no note)
            self.base[k] = v
        if self.other_seed:                                       # (the room went to another seed: once no one on it is online,
            now = time.time() * 1000                              #  it is this seed's again - no message, user 2026-12-22)
            if not any(isinstance(v, dict) and v.get('seed', '') != self.seed and now - (v.get('t') or 0) < ONLINE_SECS * 1000
                       for k, v in self.players.items() if k != self.user):
                self.other_seed = False; self.out.put(('PUT', 'seed', self.seed)); self.out.put(('DELETE', 'chests', None))
                self.out.put(('DELETE', 'keys', None)); self.room_chests = set(); self.chest_seen = None
                if self.held: self.out.put(('PUT', f'keys/{self.user}', sorted(self.held)))
        if not self.other_seed: self.chests(g, busy)          # (his own opens told at once, even in a message: user 2026-12-22)
        held = {k: counts[k] for k in KEY_ITEMS if counts[k]}
        if getattr(self, 'keys_loaded', False) and not self.other_seed and held != self.held:   # (not before the room's record came: it would be lost)
            self.held = held; self.out.put(('PUT', f'keys/{self.user}', sorted(held)) if held else ('DELETE', f'keys/{self.user}', None))   # (an empty PUT: '400 No data supplied')
        self.send_state(g)
        self.check_versions()
        self.ghost_step(g)
        for m in self.msgs: m[1] -= 1
        self.msgs = [m for m in self.msgs if m[1] > 0]

    @staticmethod
    def _bit(g, f):
        a = FLAGS + (f >> 3); return bool(g.mem.u8(a) & (1 << (f & 7)))

    def claim(self, f):
        """A chest he opens (engine ai_c255, as its item comes out): the room's chests/<flag> taken for him at once, by a
        conditional write (Firebase ETag), so two players opening it at the same moment cannot both have it (user
        2026-12-22: the flag went late and both got the item).  'won' / 'lost' / 'wait' (the answer still coming)."""
        f &= 0x7FFF
        if not hasattr(self, 'claims'): self.claims = {}
        if f in self.claims: return self.claims[f]
        if f in self.room_chests and (self.chest_seen is None or f not in self.chest_seen): self.claims[f] = 'lost'; return 'lost'
        self.claims[f] = 'wait'; self.room_chests.add(f)
        if self.chest_seen is not None: self.chest_seen.add(f)
        def go():
            try:
                url = self._u(f'chests/{f}')
                r = urllib.request.Request(url, headers={'X-Firebase-ETag': 'true'})
                with urllib.request.urlopen(r, timeout=8) as resp: tag = resp.headers.get('ETag'); v = json.loads(resp.read() or b'null')
                if v and v != self.user: self.claims[f] = 'lost'; self.claim_by = {**getattr(self, 'claim_by', {}), f: v}; return
                try:
                    r = urllib.request.Request(url, data=json.dumps(self.user).encode(), method='PUT',
                                               headers={'if-match': tag, 'Content-Type': 'application/json'})
                    urllib.request.urlopen(r, timeout=8).read(); self.claims[f] = 'won'
                except urllib.error.HTTPError as e:
                    self.claims[f] = 'lost' if e.code == 412 else 'won'      # (412: someone wrote it first)
                    if e.code == 412: self.claim_by = {**getattr(self, 'claim_by', {}), f: 'another player'}
            except Exception:
                self.claims[f] = 'won'                                      # (no answer: his, as before)
        threading.Thread(target=go, daemon=True).start()
        return 'wait'

    def chests(self, g, busy=False):
        """Chests opened by anyone in the room are opened here (the chest's own flag set: it shows opened and gives
        nothing again); chests opened here are told to the room.  (Before, only the items crossed: a chest stayed
        closed for the others, and in Shared copies opening it again copied its item to everyone again.)"""
        if self.chest_flags is None: return
        if self.chest_seen is None or getattr(self, '_chest_pl', None) is not g.player:   # (new game / loaded save)
            self._chest_pl = g.player; self.chest_seen = {f for f in self.chest_flags if self._bit(g, f)}
            for f in self.chest_seen - self.room_chests: self.out.put(('PUT', f'chests/{f}', True))
        for f in (() if busy else self.room_chests - self.chest_seen):   # opened by someone else (not in his talks)
            if f in self.chest_flags:
                a = FLAGS + (f >> 3); g.mem.w8(a, g.mem.u8(a) | 1 << (f & 7))
                for c in g.actors:                                 # (a chest in this room: opened now, not at the next visit)
                    if getattr(c, 'sprite_index', None) == 0x1E and (getattr(c, 'contents_flag', 0) & 0x7FFF) == f and getattr(c, 'alive', True):
                        c.contents_item = 0; c.target_anim = 1
            self.chest_seen.add(f)
        self._chest_i = (getattr(self, '_chest_i', 0) + 1) % 8    # (an eighth of them each frame)
        for f in self.chest_flags[self._chest_i::8]:
            if f not in self.chest_seen and self._bit(g, f):      # opened here
                self.chest_seen.add(f); self.room_chests.add(f)
                if f not in getattr(self, 'claims', {}): self.out.put(('PUT', f'chests/{f}', True))   # (a claimed one: written already)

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
        look = 'meia' if mod.Sprite.is_meia else 'alundra'
        urgent = self.last_pos is None or seq != self.last_pos[5] or look != getattr(self, '_look', look); self._look = look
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
            if e.index == 0 and e.b70 == 2: continue              # (his shadow: the ghost has its own - a new one after a
                                                                  #  jump / load showed a second shadow, user 2026-12-22)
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
        bv = self._vel('p', {'x': p.px >> 16, 'y': p.py >> 16, 'z': p.pz >> 16})
        speeds = (tuple(bv.values()), tuple((k, v['vx'], v['vy'], v['vz']) for k, v in sorted(pr.items())))
        if speeds != getattr(self, '_speeds', None): urgent = True     # (started / stopped / turned: at once)
        self._speeds = speeds
        pos = (g.cur_map, p.px >> 16, p.py >> 16, p.pz >> 16, self._quad(p, mod), seq, fr)   # (where the game draws him: Entity.draw)
        if urgent or (pos != self.last_pos and now - self.sent_at > 0.1) or (pr and now - self.sent_at > 0.1) or now - self.sent_at > 5:
            self.last_pos = pos; self.sent_at = now
            m, x, y, z, dr, sq, _ = pos
            self.out.put(('PUT', f'players/{self.user}', {'t': {'.sv': 'timestamp'}, 'ver': VERSION, 'gv': version.GAME, 'look': look, 'mode': self.mode, 'seed': self.seed, 'map': m,
                                                          'x': x, 'y': y, 'z': z, 'anim': an, 'frame': fr, 'dir': dr, 'seq': sq, 'fl': int(getattr(p, 'floor', p.pz)) >> 16, 'sh': int(getattr(getattr(p, 'shadow', None), 'state', 2) == 2), **self._vel('p', {'x': x, 'y': y, 'z': z}, False),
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
        src = o                                                   # (the newest report: the position line below)
        if obj is not None and obj['an'].sprite is sp:            # his animation as of DELAY ago too, with the position
            q = obj.setdefault('q', [])                           # (it started at once while the body came DELAY later:
            if not q or q[-1][1] is not o: q.append((time.time(), o)); del q[:-12]   #  a jump rose before he left the floor)
            while len(q) > 1 and q[1][0] <= time.time() - DELAY: q.pop(0)
            o = q[0][1]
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
        # (no resync to his frame on later reports: a report is a network trip old, so its frame put the ghost back
        #  in its animation over and over - it played the start again and again, user 2026-12-22.  Started, it plays on.)
        obj['heard'] = (sq, an); obj['fr'] = fr
        obj['dir'] = o.get('d', o.get('dir', 0)); obj['fl'] = o.get('fl'); obj['od'] = o; o = src
        now = time.time()                                         # where: DELAY behind the newest report, on the line between
        buf = obj.setdefault('buf', [])                           # the two reports around then (reports come ~10 a second; easing
        if o is not obj.get('src'):                               # to each one jerked him along, user 2026-12-22)
            obj['src'] = o; P = tuple(float(o.get(k, 0)) for k in ('x', 'y', 'z'))
            if buf and max(abs(P[i] - buf[-1][1][i]) for i in range(3)) > 64: buf.clear()   # (a warp: there at once)
            buf.append((now, P)); del buf[:-8]
        t = now - DELAY
        while len(buf) > 2 and buf[1][0] <= t: buf.pop(0)
        if len(buf) >= 2 and buf[0][0] <= t <= buf[1][0]:
            (t0, a0), (t1, a1) = buf[0], buf[1]; u = (t - t0) / max(1e-6, t1 - t0)
            pos = [a0[i] + (a1[i] - a0[i]) * u for i in range(3)]
        else:                                                     # past the newest: on at his speed, briefly (60 a second)
            tl, al = buf[-1]; f = min(CARRY_FRAMES, max(0.0, (t - tl) * 60)) if len(buf) >= 2 or t > tl else 0
            pos = [al[0] + o.get('vx', 0) * f, al[1] + o.get('vy', 0) * f, al[2] + o.get('vz', 0) * f]
            if obj.get('fl') is not None: pos[2] = max(pos[2], float(obj['fl']))   # (never under his floor)
        obj['x'], obj['y'], obj['z'] = pos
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
            gh['o'] = o; gh['body'] = self._follow(gh['body'], o, mod.Animator, mod.Sprite.look(o.get('look') == 'meia') or sp)   # (as he plays: Alundra or Meia)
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
            fxs = list((b.get('od') or o).get('fx') or [])          # (his effects as of DELAY ago: with the body)
            if first:                                             # his shadow (global effect 0, animation 2)
                fxs = [{'id': 0, 'sl': 'shadow', 'i': 0, 'a': 2, 'm': 3, 'at': 1}] + [f for f in fxs if f.get('id', 0) > gh['fxid']]
                gh['fxid'] = -1
            for f in fxs:
                if f.get('id', 0) <= gh['fxid']: continue
                if f.get('sl') != 'shadow' and int(f.get('i', -1)) == 0 and int(f.get('a', -1)) == 2: gh['fxid'] = f['id']; continue   # (an older game's shadow copy)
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
                    if k == 'shadow' and ('fl' in o or b.get('fl') is not None):                   # (his shadow: on the floor under him, as the game puts it)
                        e.x, e.y, e.z = proxy.px, proxy.py, int(b.get('fl') if b.get('fl') is not None else o['fl']) << 16
                    if getattr(e, 'gx', None) is not None and e.entity is not None and e.entity.estatus:   # (moved by
                        e.x = e.entity.px + e.gx; e.y = e.entity.py + e.gy                                #  his game: kept on its body)
                except Exception: del gh['fx'][k]

    def _alpha(self, g):
        s = g.settings
        if not s.get('mw_ghost', True): return 0
        return max(0, min(255, int(s.get('mw_ghost_alpha', 60)) * 255 // 100))

    def drawables(self, g):
        """[(key, obj)]: each ghost for the game's ordering table (Game.render puts it in its map row with the sprites,
        key as an entity's: y, then height), so walls, grass and water in front of him cover him as they cover
        Alundra.  (Before, ghosts were drawn over the finished map, on top of everything, user 2026-12-22.)"""
        if not self.ghosts or not self._alpha(g): return []
        out = []
        for name, gh in self.ghosts.items():
            b = gh.get('body')
            if not b: continue
            try:                                                  # (his frame's sort bias, as Alundra's: Game._anim_read)
                st = b['an'].sprite.stream(b['an'].anim, b['dir']); bias = st['frames'][b['an'].frame % len(st['frames'])].get('sort', 0)
            except Exception: bias = 0
            out.append((((int(b['y']) + bias) << 16) + (int(b['z']) & 0xFFFF), _GhostDraw(self, g, gh)))   # (Alundra's key: Game.sort_keys)
        return out

    def draw_one(self, g, surf, cam, margin, gh, body_only=False):
        """One ghost: his projectiles, effects (his shadow only where the game shows it) and body, see-through."""
        alpha = self._alpha(g)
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
        o = gh.get('o') or {}
        for po in () if body_only else gh['pr'].values(): body(po)
        for k, e in () if body_only else gh['fx'].items():
            if k == 'shadow' and not o.get('sh', 1): continue
            try: e.draw(layer, cam, margin)
            except Exception: pass
        at = body(gh['body']) if gh['body'] else None
        if not body_only: gh['tag'] = at
        layer.set_alpha(alpha); surf.blit(layer, (0, 0))

    def draw_names(self, g, surf):
        """The names over the ghosts, after the map (white letters, dark outline, as Archipelago's)."""
        import pygame
        alpha = self._alpha(g); s = g.settings; gf = g.game_font
        if not (alpha and gf.ok and s.get('mw_names', True)): return
        for name, gh in self.ghosts.items():
            at = gh.pop('tag', None)
            if not at: continue
            cx, top = at
            w = gf.width(name); ink = pygame.Surface((w, 16), pygame.SRCALPHA); gf.draw(ink, name, 0, 0)
            white = ink.copy(); white.fill((255, 255, 255, 0), special_flags=pygame.BLEND_RGBA_MAX)
            black = pygame.mask.from_surface(ink).to_surface(setcolor=(48, 40, 32, 255), unsetcolor=(0, 0, 0, 0))
            tag = pygame.Surface((w + 2, 18), pygame.SRCALPHA)   # white letters, dark outline (as Archipelago's)
            for dx, dy in ((0, 0), (1, 0), (2, 0), (0, 1), (2, 1), (0, 2), (1, 2), (2, 2)): tag.blit(black, (dx, dy))
            tag.blit(white, (1, 1)); tag.set_alpha(alpha); surf.blit(tag, (cx - w // 2 - 1, top - 17))

    def draw(self, g, surf):
        """As Crowd Control's text (ccbridge.draw): the status in white outlined letters on the top row, the item
        messages in the menus' parchment at the bottom left (white outlined letters without it).  (Before: the
        game font's dark letters at the top left, unreadable on most maps, user 2026-12-22.)"""
        gf = g.game_font
        if not gf.ok: return
        from ccbridge import CrowdControl as CC, TOP_Y
        if self.status != 'online':
            CC.outlined(gf, surf, f'MW {self.status} - {len(self.others()) + 1} in {self.room}'[:44], 8, 52)   # (under the HUD's icons and HP)
        lines = [m[0] for m in self.msgs]
        if not lines: return
        ss = getattr(g, 'settings_screen', None)
        if not getattr(self, 'border', True): ss = None           # (Multiworld > Use border: No - outlined, as Crowd Control's)
        U = g.ws_ui() if hasattr(g, 'ws_ui') else 0               # (True Widescreen Adjust UI: to the left edge, as the HUD)
        if U and surf.get_parent() is not None: dx = surf.get_offset()[0] - U; surf = surf.get_parent()
        else: dx = 0
        w = max(64, max(gf.width(t) for t in lines) + 32); h = 16 + 16 * len(lines); x0, y0 = 8 + dx, 236 - h
        cc = __import__('seedgen').cc                              # (above Crowd Control's own box when it shows one)
        if cc is not None and cc.boxed(): y0 -= 16 + 16 * len(cc.boxed()) + 4
        if ss is not None: surf.blit(ss.parchment(w, h), (x0, y0))
        for i, t in enumerate(lines):
            if ss is not None: gf.draw(surf, t, x0 + 16, y0 + 8 + 16 * i)
            else: CC.outlined(gf, surf, t, x0 + 16, y0 + 8 + 16 * i)

    def stop(self):
        self.stop_ev.set()
        try: self._req('DELETE', f'players/{self.user}')
        except Exception: pass


class _GhostDraw:
    """A ghost in the ordering table: drawn when Game.render reaches his row."""
    def __init__(self, mw, g, gh, body_only=False): self.mw, self.g, self.gh, self.body_only = mw, g, gh, body_only
    def draw(self, surf, cam, margin): self.mw.draw_one(self.g, surf, cam, margin, self.gh, self.body_only)

"""Controls > Button Icons (user 2026-12-24): the controller's own buttons drawn beside the actions.
Three sets (user 2026-12-25): PlayStation, Xbox, Nintendo.  It starts on the one worked out from the controller's maker
number and name (style_of); the player's own choice is kept for that controller (settings pad_icons).  The buttons are the common layout controls.Pad gives every pad SDL knows:
button 0-3 the lower / right / left / upper one, 4 5 the shoulders, 6 7 Back / Start, 8 9 the sticks pressed, 10 Home;
axes 0-3 the sticks, 4 5 the triggers.  A controller SDL does not know has numbers of its own: its names stay text.
Small (13 high), in the menu's 320 x 240 picture, in the look of the game's own buttons."""
import pygame

STYLES = {'ps': 'PlayStation', 'xbox': 'Xbox', 'switch': 'Nintendo'}
CHOICES = [*STYLES]
OLD = {'ps1': 'ps', 'ps4': 'ps', 'ps5': 'ps', 'x360': 'xbox', 'deck': 'xbox'}     # (settings kept before 2026-12-25)
H = 13

# the names (the messages, and what is written on a wide button)
_XB = {0: 'A', 1: 'B', 2: 'X', 3: 'Y', 4: 'LB', 5: 'RB', 6: 'Back', 7: 'Start', 8: 'LS', 9: 'RS', 10: 'Home'}
NAMES = {'ps': {0: 'Cross', 1: 'Circle', 2: 'Square', 3: 'Triangle', 4: 'L1', 5: 'R1', 6: 'Select', 7: 'Start', 8: 'L3', 9: 'R3', 10: 'Home'},
         'xbox': _XB, 'switch': {**_XB, 4: 'L', 5: 'R', 6: 'Minus', 7: 'Plus'}}
TRIGGERS = {'ps': ('L2', 'R2'), 'xbox': ('LT', 'RT'), 'switch': ('ZL', 'ZR')}
SWAPPED = {0: 'B', 1: 'A', 2: 'Y', 3: 'X'}                  # Nintendo's letters by place


# ---- which controller
def ids(j):
    """(maker, model) out of SDL's id text (0, 0: it has none)."""
    try: g = bytes.fromhex(j.get_guid())
    except (AttributeError, ValueError, pygame.error): return 0, 0
    if len(g) < 10 or g[6] or g[7]: return 0, 0             # (no numbers in it: the name's letters are there)
    return g[4] | g[5] << 8, g[8] | g[9] << 8


def key_of(j):
    """What the player's choice is kept under: the model, by cable or Bluetooth the same."""
    v, p = ids(j)
    return f'{v:04x}:{p:04x}' if v else (j.get_name() or 'controller')


def style_of(j):
    v, _ = ids(j); n = (j.get_name() or '').lower(); has = lambda *w: any(x in n for x in w)
    if v == 0x054C or has('playstation', 'dualshock', 'dualsense', 'ps1', 'ps2', 'ps3', 'ps4', 'ps5', 'psx'): return 'ps'
    if v == 0x057E or has('nintendo', 'switch', 'joy-con', 'joycon') or n == 'pro controller': return 'switch'
    return 'xbox'                                          # (the layout itself is Xbox's; the Steam Deck's letters too)


def by_place(j):
    """Nintendo's letters: SDL gives a Nintendo pad's buttons by letter, one that acts as an Xbox pad's by place."""
    return j is not None and (ids(j)[0] in (0x045E, 0x28DE) or any(x in (j.get_name() or '').lower() for x in ('xbox', 'xinput')))


def name(tok, style, place=False):
    """The button's name, None if this set has none (a button past the known ones)."""
    kind, *r = tok.split(':')
    if kind == 'button':
        b = int(r[0])
        return SWAPPED[b] if style == 'switch' and place and b in SWAPPED else NAMES[style].get(b)
    if kind == 'axis':
        a = int(r[0])
        if a in (4, 5): return TRIGGERS[style][a - 4]
        if a < 4: return ('L' if a < 2 else 'R') + ' Stick ' + (('Left', 'Right') if a % 2 == 0 else ('Up', 'Down'))[r[1] == '+']
    if kind == 'hat': return 'D-pad ' + r[1].title() if r else 'D-pad'      # ('hat' alone: the whole cross)
    return None


# ---- the pictures
FONT = {'A': '.#. #.# ### #.# #.#', 'B': '##. #.# ##. #.# ##.', 'C': '.## #.. #.. #.. .##', 'E': '### #.. ##. #.. ###', 'H': '#.# #.# ### #.# #.#',
        'I': '# # # # #', 'K': '#.# #.# ##. #.# #.#', 'L': '#.. #.. #.. #.. ###', 'M': '#...# ##.## #.#.# #...# #...#', 'N': '#..# ##.# #.## #..# #..#',
        'O': '.#. #.# #.# #.# .#.', 'P': '##. #.# ##. #.. #..', 'R': '##. #.# ##. #.# #.#', 'S': '.## #.. .#. ..# ##.', 'T': '### .#. .#. .#. .#.',
        'Z': '### ..# .#. #.. ###', '1': '.# ## .# .# .#', '2': '##. ..# .#. #.. ###', '3': '##. ..# .#. ..# ##.'}
BIG = {'A': '..#.. .#.#. #...# #...# ##### #...# #...#', 'B': '####. #...# #...# ####. #...# #...# ####.',
       'X': '#...# #...# .#.#. ..#.. .#.#. #...# #...#', 'Y': '#...# #...# .#.#. ..#.. ..#.. ..#.. ..#..',
       'Cross': '#.....# .#...#. ..#.#.. ...#... ..#.#.. .#...#. #.....#', 'Circle': '..###.. .#...#. #.....# #.....# #.....# .#...#. ..###..',
       'Square': '####### #.....# #.....# #.....# #.....# #.....# #######', 'Triangle': '...#... ..#.#.. ..#.#.. .#...#. .#...#. #.....# #######',
       'Plus': '...#... ...#... ...#... ####### ...#... ...#... ...#...', 'Minus': '#######',
       'Home': '...#... ..###.. .#####. ####### .#...#. .#.#.#. .###.#.'}
# The game's own look (user 2026-12-25): its font has the four PlayStation buttons, small domes 14 x 13 - dark on top, a glint on
# the front, an olive foot.  Those four are drawn as they are; every other button is its sign on the same dome (_dome).
LIGHT, GLINT, TOP, FACE, FOOT, DEEP = (192, 192, 192), (128, 136, 104), (80, 80, 80), (64, 64, 64), (40, 48, 16), (24, 40, 8)
SHEET_X = {'Square': 160, 'Triangle': 176, 'Circle': 192, 'Cross': 208}                   # (their places in the font's first row)
SIGN = {'Square': (200, 136, 168), 'Triangle': (88, 168, 104), 'Circle': (208, 112, 64), 'Cross': (144, 152, 208)}
INK_X = {'xbox': {'A': (112, 184, 104), 'B': (216, 104, 80), 'X': (128, 152, 216), 'Y': (208, 184, 88)},
         'switch': {'A': (216, 104, 80), 'B': (208, 184, 88), 'X': (128, 152, 216), 'Y': (112, 184, 104)}}     # (the Super Famicom's colours)
W = 14
_made = {}; _art = {}


def _own():
    """The font's four buttons and the bare dome under their signs, or None (no game data)."""
    if 'own' not in _art:
        try:
            import home
            f = pygame.image.load(str(home.ASSETS / 'ui' / 'font.png')); own = {}
            for n, x in SHEET_X.items():
                s = own[n] = pygame.Surface((W, H), pygame.SRCALPHA)
                for i in range(W):
                    for j in range(H): s.set_at((i, j), f.get_at((x + i, j)))
            dome = pygame.Surface((W, H), pygame.SRCALPHA)
            for i in range(W):
                for j in range(H):                         # (what most of them have there, their signs left out)
                    c = [tuple(s.get_at((i, j))) for n, s in own.items() if tuple(s.get_at((i, j)))[:3] != SIGN[n]]
                    dome.set_at((i, j), max(sorted(set(c)), key=c.count) if c else (*FACE, 255))
            _art['own'] = (own, dome) if dome.get_at((W // 2, H // 2)).a else None
        except (OSError, pygame.error, AttributeError, IndexError): _art['own'] = None
    return _art['own']


def _dots(s, art, x, y, col):
    for j, line in enumerate(art.split()):
        for i, c in enumerate(line):
            if c == '#': s.set_at((x + i, y + j), col)


def _size(art): a = art.split(); return len(a[0]), len(a)


def _dome(w=W):
    """The bare button, w wide: its two ends, the middle drawn out."""
    own = _own()
    if own: src = own[1]
    else:                                                  # (no game data yet: a plain one)
        src = pygame.Surface((W, H), pygame.SRCALPHA)
        pygame.draw.ellipse(src, FOOT, (0, 1, W, H - 1)); pygame.draw.ellipse(src, TOP, (0, 0, W, H - 3)); pygame.draw.ellipse(src, FACE, (1, 1, W - 2, H - 5))
    if w == W: return src.copy()
    s = pygame.Surface((w, H), pygame.SRCALPHA); e = 5
    for i in range(w):
        x = i if i < e else W - (w - i) if i >= w - e else e + (i - e) * (W - 2 * e) // (w - 2 * e)
        s.blit(src, (i, 0), (x, 0, 1, H))
    return s


def _round(what, col=LIGHT):
    own = _own()
    if own and what in own[0]: return own[0][what].copy()
    s = _dome(); art = BIG[what]; w, h = _size(art); _dots(s, art, (W - w) // 2, 1 + (7 - h) // 2, col)
    return s


def _word(text):
    arts = [FONT[c] for c in text.upper()]; w = sum(_size(a)[0] + 1 for a in arts) - 1
    s = _dome(max(W, w + 8)); x = (s.get_width() - w) // 2
    for a in arts: _dots(s, a, x, 2, LIGHT); x += _size(a)[0] + 1
    return s


ARROW = {'up': '..#.. .###. #####', 'down': '##### .###. ..#..', 'left': '..# .## ### .## ..#', 'right': '#.. ##. ### ##. #..'}


def _dpad(d=''):
    """The cross, raised as the buttons are; d: that arm lit (the Controls page's rows; the strip below has it plain, user 2026-12-25)."""
    arm = {'up': lambda x, y: y < 3, 'down': lambda x, y: y > 7, 'left': lambda x, y: x < 4, 'right': lambda x, y: x > 8}.get(d, lambda x, y: False)
    on = lambda x, y: 0 <= x < 13 and 0 <= y < 11 and (4 <= x <= 8 or 3 <= y <= 7)
    s = pygame.Surface((13, H), pygame.SRCALPHA)
    for x in range(13):
        for y in range(H):
            if on(x, y):
                edge = not on(x, y - 1) or not on(x - 1, y); low = not on(x, y + 1) or not on(x + 1, y)
                s.set_at((x, y), (GLINT if low and not edge else LIGHT) if arm(x, y) else GLINT if edge and not low else FOOT if low and not edge else TOP if edge else FACE if 4 < x < 8 and 3 < y < 7 else TOP)
            elif on(x, y - 1): s.set_at((x, y), FOOT)
            elif on(x, y - 2): s.set_at((x, y), DEEP)
    return s


def _way(s, d):
    """A picture with a small arrow beside it: the way it is pushed."""
    w, h = _size(ARROW[d]); W_ = s.get_width(); o = pygame.Surface((W_ + 7, H), pygame.SRCALPHA); o.blit(s, (0, 0))
    _dots(o, ARROW[d], W_ + 1 + (5 - w) // 2, (H - 2 - h) // 2, FOOT)
    return o


def _stick(side, d):
    s = _dome(); _dots(s, FONT[side], 6, 2, LIGHT); return _way(s, d)


def icon(tok, style, place=False):
    """The button's picture (None: this set has none)."""
    k = (tok, style, place)
    if k not in _made:
        n = name(tok, style, place); s = None
        if n is None: pass
        elif tok == 'hat': s = _dpad()
        elif tok.startswith('hat:'): s = _dpad(tok.split(':')[2])
        elif ' Stick ' in n: s = _stick(n[0], n.split()[-1].lower())
        elif n in BIG: s = _round(n, SIGN.get(n) or INK_X.get(style, {}).get(n) or LIGHT)
        else: s = _word(n)
        _made[k] = s
    return _made[k]

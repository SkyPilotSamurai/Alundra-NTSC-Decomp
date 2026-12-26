"""Archipelago > Online > Visual item tracker (user 2026-12-22, 12-24): an Archipelago seed's own item tracker, apart from the
Alundra Rando Tracker (tracker_link.py) - only the items, in a small window of its own next to the game.

Its 36 slots, upgrade tiers and layouts follow the Alundra Rando Tracker's tracked items (Alundra_Rando_Tracker.py:
DEFAULT_TRACKED_LAYOUT, TIERS, process_general_items, the Item Tracker pop-out): an upgrade shows on top of the one
before (Dagger > Sword > Fiend Blade > Holy Sword > Legend Sword; scrolls > books; ...), the Gilded Falcons with their
count.  Pictures: the tracker's own item_sprites (assets/tracker), <Name>.png held, <Name>-.png not yet.

The game (tick) writes what Alundra has to HOME/visual_tracker.json; the window (Alundra Item Tracker.exe, or this file
run by itself: the exe's --run-script) draws it.  How it looks is picked in the window (user 2026-12-24: not in the
game): right click (or M) opens its menu - Layout (Pop-out 7 across, no falcons / Tracker 12x3 / Tall 3x12), Consumables (its row on top),
Scale (1x / 2x / 3x), Background (the tracker's #000d1a, black, grey, green, blue or magenta
screen, Custom), Always on top; kept with the arrangements.  In the window: drag an item onto a square (E: edit -
the squares shown, a spare row and column), R: the layout as it was, C: background colour.  Each layout keeps its own
arrangement (HOME/visual_tracker_layout.json)."""
import json, os, subprocess, sys
from pathlib import Path

try: from home import HOME, CODE, ASSETS
except ImportError:
    CODE = Path(__file__).resolve().parent; HOME = CODE.parent; ASSETS = HOME / 'assets'
if '--home' in sys.argv:                          # (Visual Item Tracker.exe, its own program: the game's folder given)
    HOME = Path(sys.argv[sys.argv.index('--home') + 1]); ASSETS = HOME / 'assets'
EXE = CODE.parent / 'visual_tracker' / 'Alundra Item Tracker.exe'     # (built by build_visual_tracker.py)
STATE = HOME / 'visual_tracker.json'
ORDER = HOME / 'visual_tracker_layout.json'
ICONS = ASSETS / 'tracker' / 'item_sprites'
DIGITS = ASSETS / 'tracker' / 'font' / 'menu_digits.png'
COLOURS = ('#000d1a', '#000000', '#303030', '#00ff00', '#0000ff', '#ff00ff')    # (Background; one more: Custom)

# the tracker's slots (its process_general_items order): (picture, [(tier picture, US v1.1 RAM byte), ...] lowest first)
# None as an address: always held (the dagger)
SLOTS = [
    ('Dagger', [('Dagger', None), ('Sword', 0x1DD838), ('Fiend_Blade', 0x1DD83C), ('Holy_Sword', 0x1DD840), ('Legend_Sword', 0x1DD850)]),
    ('Iron_Flail', [('Iron_Flail', 0x1DD854), ('Steel_Flail', 0x1DD858)]),
    ('Bow', [('Bow', 0x1DD844), ('Willow_Bow', 0x1DD848)]),
    ('Fire_Wand', [('Fire_Wand', 0x1DD870)]), ('Ice_Wand', [('Ice_Wand', 0x1DD868)]), ('Spirit_Wand', [('Spirit_Wand', 0x1DD84C)]),
    ('Leather_Armor', [('Leather_Armor', 0x1DD878), ('Ancient_Armor', 0x1DD87C), ('Silver_Armor', 0x1DD880)]),
    ('Earth_Scroll', [('Earth_Scroll', 0x1DD8DC), ('Earth_Book', 0x1DD8E0)]),
    ('Water_Scroll', [('Water_Scroll', 0x1DD8E4), ('Water_Book', 0x1DD8E8)]),
    ('Fire_Scroll', [('Fire_Scroll', 0x1DD8EC), ('Fire_Book', 0x1DD8F0)]),
    ('Wind_Scroll', [('Wind_Scroll', 0x1DD8F4), ('Wind_Book', 0x1DD8F8)]),
    ('Bomb', [('Bomb', 0x1DD8BC)]), ('Sand_Cape', [('Sand_Cape', 0x1DD8B0)]), ('Aqua_Cape', [('Aqua_Cape', 0x1DD8D0)]),
    ('Charm', [('Charm', 0x1DD908)]), ('Power_Glove', [('Power_Glove', 0x1DD91C)]), ('Spring_Bean', [('Spring_Bean', 0x1DD8AC)]),
    ('Olgas_Ring', [('Olgas_Ring', 0x1DD8FC)]), ('Silver_Armlet', [('Silver_Armlet', 0x1DD904)]),
    ('Recovery_Ring', [('Recovery_Ring', 0x1DD90C)]), ('Secret_Pass', [('Secret_Pass', 0x1DD914)]),
    ('Long_Boots', [('Long_Boots', 0x1DD898)]), ('Merman_Boots', [('Merman_Boots', 0x1DD89C)]), ('Charm_Boots', [('Charm_Boots', 0x1DD8A0)]),
    ('Bouquet', [('Bouquet', 0x1DD958)]), ('Tree_Gem', [('Tree_Gem', 0x1DD964)]), ('Small_Key', [('Small_Key', 0x1DD95C)]),
    ('Broken_Armor', [('Broken_Armor', 0x1DD8B4)]),
    ('Ruby_Crest', [('Ruby_Crest', 0x1DD928)]), ('Sapphire_Crest', [('Sapphire_Crest', 0x1DD92C)]), ('Topaz_Crest', [('Topaz_Crest', 0x1DD930)]),
    ('Agate_Crest', [('Agate_Crest', 0x1DD934)]), ('Garnet_Crest', [('Garnet_Crest', 0x1DD938)]),
    ('Emerald_Crest', [('Emerald_Crest', 0x1DD93C)]), ('Diamond_Crest', [('Diamond_Crest', 0x1DD940)]),
    ('Gilded_Falcon', [('Gilded_Falcon', 0x1DD82A)])]
CONSUMABLES = [('Herbs', [('Herbs', 0x1DD8C0)]), ('Strength_Tonic', [('Strength_Tonic', 0x1DD8D4)]),
               ('Strength_Elixir', [('Strength_Elixir', 0x1DD8C4)]), ('Magic_Elixir', [('Magic_Elixir', 0x1DD8C8)]),
               ('Wonder_Essence', [('Wonder_Essence', 0x1DD8CC)]), ('Key', [('Key', 0x1DD924)]), SLOTS[-1]]   # (its TOP_ROW)
COUNTED = {'Gilded_Falcon', 'Herbs', 'Strength_Tonic', 'Strength_Elixir', 'Magic_Elixir', 'Wonder_Essence', 'Key'}
# the tracker's DEFAULT_TRACKED_LAYOUT (col, row) per slot; Pop-out: its Item Tracker window, 7 across; Tall: turned
TRACKER = [(0, 0), (1, 0), (2, 0), (4, 0), (3, 0), (5, 0), (6, 0), (0, 1), (1, 1), (2, 1), (3, 1), (4, 1), (5, 1), (6, 1),
           (0, 2), (1, 2), (2, 2), (3, 2), (4, 2), (5, 2), (6, 2), (7, 0), (8, 0), (9, 0), (7, 1), (7, 2), (10, 0), (11, 0),
           (9, 1), (10, 1), (11, 1), (11, 2), (8, 2), (9, 2), (10, 2), (8, 1)]
LAYOUTS = ([(i % 7, i // 7) for i in range(len(SLOTS) - 1)], TRACKER, [(r, c) for c, r in TRACKER])   # (Pop-out: no falcons)


NAMES = ('Default', 'Default & Consumables', 'Horizontal', 'Crests & F.Wand Only')   # (user 2026-12-22)
CRESTS_WAND = ['Fire_Wand', 'Ruby_Crest', 'Sapphire_Crest', 'Topaz_Crest', 'Agate_Crest', 'Garnet_Crest', 'Emerald_Crest', 'Diamond_Crest']


def arrange(li, cons=0):
    """The slots and their default squares, per layout: Default (7 across, no falcons); Default & Consumables (the
    tracker's consumables row - herbs ... key, the falcons - on top); Horizontal (the tracker's 12 x 3, with falcons);
    Crests & F.Wand Only (one row)."""
    li %= len(NAMES)
    if li == 2: return SLOTS, list(TRACKER)
    if li == 3:
        slots = [next(x for x in SLOTS if x[0] == n) for n in CRESTS_WAND]
        return slots, [(i, 0) for i in range(len(slots))]
    main = SLOTS[:-1]; lay = [(i % 7, i // 7) for i in range(len(main))]
    if li == 0: return main, lay
    return CONSUMABLES + main, [(i, 0) for i in range(len(CONSUMABLES))] + [(c, r + 1) for c, r in lay]


def held(counts, slots=SLOTS):
    """Each slot: (picture shown, held, count) - the best tier held; none: the lowest, greyed."""
    out = []
    for name, tiers in slots:
        best = None
        for pic, a in tiers:
            if a is None or counts.get(hex(a), 0) > 0: best = pic
        n = counts.get(hex(tiers[-1][1]), 0) if name in COUNTED else 0
        out.append((best or tiers[0][0], best is not None, n))
    return out


# ------------------------------------------------------------------ the game's side
_proc = None
_last = None
LOOK = {'layout': 0, 'size': 1, 'colour': 0, 'top': 0}
COLOUR_NAMES = ('Navy', 'Black', 'Grey', 'Green', 'Blue', 'Magenta', 'Custom...')


def options():
    import seedgen
    a = seedgen.active; o = seedgen.load_options()
    return (bool(a and a.get('archipelago')) and o.get('visual-tracker', 0) == 0,
            {k: o.get(f'visual-{k}', LOOK[k]) for k in LOOK})             # (the game's old rows: the window's first choices)


def tick(g):
    """Every 15 frames: what he has (and the menu's choices, read every 600) to the window's file when it changes; the
    window started once (again if closed, three times at most)."""
    global _proc, _last
    if g.frame_no % 15: return
    if not hasattr(tick, 'opts') or g.frame_no % 600 == 0:
        try: tick.on, tick.opts = options()
        except Exception: tick.on, tick.opts = False, {}
    if not tick.on:
        stop(); return
    try: counts = {hex(a): g.mem.u8(0x80000000 | a) for _, tiers in SLOTS + CONSUMABLES for _, a in tiers if a is not None}
    except Exception: return
    state = {'counts': counts, 'first': tick.opts, 'pid': os.getpid()}
    if state != _last:
        _last = state
        try: STATE.write_text(json.dumps(state), encoding='utf-8')
        except OSError: pass
    if _proc is None or _proc.poll() is not None:
        if getattr(tick, 'tries', 0) >= 3: return
        tick.tries = getattr(tick, 'tries', 0) + 1
        if EXE.is_file(): cmd = [str(EXE), '--home', str(HOME)]                  # (its own program)
        else: cmd = ([sys.executable, '--run-script'] if getattr(sys, 'frozen', False) else [sys.executable]) + [str(Path(__file__).resolve())]
        try: _proc = subprocess.Popen(cmd, cwd=str(HOME), creationflags=0x08000000,
                                      stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        except OSError: _proc = None
        try: __import__('refocus').after(_proc)
        except Exception: pass


def stop():
    global _proc
    if _proc is not None and _proc.poll() is None: _proc.kill()
    _proc = None


# ------------------------------------------------------------------ the window
def _load_saved():
    try: return json.loads(ORDER.read_text(encoding='utf-8'))
    except (OSError, ValueError): return {}


def _save(saved):
    try: ORDER.write_text(json.dumps(saved), encoding='utf-8')
    except OSError: pass


def window():
    import pygame
    pygame.init()
    try: pygame.display.set_icon(pygame.image.load(str(Path(getattr(sys, '_MEIPASS', CODE)) / 'visual_tracker.png')))
    except Exception: pass
    test = os.environ.get('VT_TEST')
    saved = _load_saved()
    raw = {}
    for name, tiers in SLOTS + CONSUMABLES:
        for pic, _ in tiers:
            for key in (pic, pic + '-'):
                try: raw[key] = pygame.image.load(str(ICONS / f'{key}.png'))
                except (OSError, pygame.error): raw[key] = None
    try:
        dimg = pygame.image.load(str(DIGITS)); dw = dimg.get_width() // 10
        digits0 = [dimg.subsurface((i * dw, 0, dw, dimg.get_height())) for i in range(10)]
    except (OSError, pygame.error): digits0 = None
    digits = None
    def look(k):                                                   # (picked here; before that, the game's old rows)
        v = saved.get('look', {}).get(k, state.get('first', {}).get(k, LOOK[k]))
        return v if isinstance(v, int) else LOOK[k]
    def pick(k, v): saved['look'] = {**{n: look(n) for n in LOOK}, k: v}; _save(saved)
    def colour():
        c = _pick_colour(saved.get('custom', '#000d1a'))
        if c: saved['custom'] = c; pick('colour', len(COLOURS))
    def choose(n):                                                 # (the menu's numbers: _menu)
        nonlocal edit
        if n is None: return
        k, v = n
        if k == 'edit': edit = not edit
        elif k == 'reset': saved.pop(f'v2-{look("layout") % len(NAMES)}', None); _save(saved)
        elif k == 'colour' and v == len(COLOURS): colour()
        else: pick(k, v)
    state = {}; mtime = 0; drag = None; edit = False; shown = None; screen = None; pics = {}; topmost = None
    clock = pygame.time.Clock()
    while True:
        try:
            m = STATE.stat().st_mtime
            if m != mtime: mtime = m; state = json.loads(STATE.read_text(encoding='utf-8'))
        except (OSError, ValueError): pass
        pid = state.get('pid')
        if pid and not test and not _alive(pid): break                 # (the game closed: so does this)
        li = look('layout') % len(NAMES)
        slots, base = arrange(li); key = f'v2-{li}'
        layout = [tuple(p) for p in saved.get(key, base)]
        if len(layout) != len(slots): layout = base
        k = look('size') % 3 + 1; cell = 26 * k               # (whole-number scale of the 24 px pictures: 1x-3x)
        ci = look('colour')
        bg = pygame.Color(saved.get('custom', '#000d1a') if ci >= len(COLOURS) else COLOURS[ci])
        cols = max(c for c, r in layout) + 1 + edit; rows = max(r for c, r in layout) + 1 + edit
        pad = 4 * k
        size = (cols * cell + 2 * pad, rows * cell + 2 * pad)
        if (size, cell) != shown:
            shown = (size, cell)
            screen = pygame.display.set_mode(size); pygame.display.set_caption('Alundra Item Tracker')
            pics = {n: (pygame.transform.scale(v, (v.get_width() * k, v.get_height() * k)) if v else None) for n, v in raw.items()}
            topmost = None
        want_top = look('top') % 2 == 0
        if topmost is not want_top: topmost = _on_top(want_top)

        def at(pos):
            c, r = (pos[0] - pad) // cell, (pos[1] - pad) // cell
            return (c, r) if 0 <= c < cols and 0 <= r < rows else None
        for ev in pygame.event.get():
            if ev.type == pygame.QUIT: pygame.quit(); return
            if ev.type == pygame.MOUSEBUTTONDOWN and ev.button == 1:
                p = at(ev.pos); drag = layout.index(p) if p in layout else None
            if ev.type == pygame.MOUSEBUTTONUP and ev.button == 1 and drag is not None:
                p = at(ev.pos)
                if p is not None and p != layout[drag]:
                    if p in layout: layout[layout.index(p)] = layout[drag]  # (the tracker's swap)
                    layout[drag] = p
                    c0 = min(c for c, r in layout); r0 = min(r for c, r in layout)
                    layout = [(c - c0, r - r0) for c, r in layout]
                    saved[key] = layout; _save(saved)
                drag = None
            if (ev.type == pygame.MOUSEBUTTONUP and ev.button == 3) or (ev.type == pygame.KEYDOWN and ev.key == pygame.K_m):
                choose(_menu({n: look(n) for n in LOOK}, edit)); drag = None; continue
            if ev.type == pygame.KEYDOWN:
                if ev.key == pygame.K_e: edit = not edit
                if ev.key == pygame.K_r: saved.pop(key, None); _save(saved)
                if ev.key == pygame.K_c: colour()
        screen.fill(bg)
        if edit:
            for r in range(rows):
                for c in range(cols): pygame.draw.rect(screen, (58, 74, 90), (pad + c * cell + 1, pad + r * cell + 1, cell - 3, cell - 3), 1)
        for i, (pic, have, n) in enumerate(held(state.get('counts', {}), slots)):
            c, r = layout[i]
            img = pics.get(pic if have else pic + '-') or pics.get(pic)
            x, y = pad + c * cell, pad + r * cell
            if img is not None: screen.blit(img, (x + (cell - img.get_width()) // 2, y + (cell - img.get_height()) // 2))
            if n and digits0:                                          # (the tracker's menu_number: the digits side by side,
                num = pygame.Surface((8 * len(str(n)), digits0[0].get_height()), pygame.SRCALPHA)   #  cut to what is drawn,
                for q, ch in enumerate(str(n)): num.blit(digits0[int(ch)], (q * 8, 0))                #  at the pictures' scale,
                b = num.get_bounding_rect(); num = num.subsurface(b) if b.w else num                 #  in the corner)
                num = pygame.transform.scale(num, (num.get_width() * k, num.get_height() * k))
                screen.blit(num, (x + cell - 2 * k - num.get_width(), y + cell - k - num.get_height()))
            if drag == i: pygame.draw.rect(screen, (255, 220, 120), (x, y, cell, cell), 2)
        pygame.display.flip()
        clock.tick(20)
        if test: pygame.image.save(screen, test); pygame.quit(); return


def menu_rows(now, edit):
    """The right-click menu: (text, ticked, what it does) rows, None a line between."""
    rows = [('Layout: ' + n, now['layout'] % len(NAMES) == i, ('layout', i)) for i, n in enumerate(NAMES)] + [None]
    rows += [(f'Scale: {i + 1}x', now['size'] % 3 == i, ('size', i)) for i in range(3)] + [None]
    rows += [('Background: ' + n, now['colour'] == i, ('colour', i)) for i, n in enumerate(COLOUR_NAMES)] + [None]
    return rows + [('Always on top', now['top'] % 2 == 0, ('top', 1 - now['top'] % 2)), None,
                   ('Move items (drag them; E)', edit, ('edit', 0)), ('Put items back (R)', False, ('reset', 0))]


def _menu(now, edit):
    """Windows' own pop-up menu at the mouse (the window can be smaller than it); returns what was picked, or None."""
    try:
        import ctypes, pygame
        from ctypes import wintypes
        u = ctypes.WinDLL('user32'); H = ctypes.c_void_p
        u.CreatePopupMenu.restype = H; u.AppendMenuW.argtypes = (H, wintypes.UINT, ctypes.c_size_t, wintypes.LPCWSTR)
        u.TrackPopupMenu.argtypes = (H, wintypes.UINT, ctypes.c_int, ctypes.c_int, ctypes.c_int, H, ctypes.c_void_p); u.DestroyMenu.argtypes = (H,)
        u.SetForegroundWindow.argtypes = (H,)
        rows = menu_rows(now, edit); m = u.CreatePopupMenu()
        for i, r in enumerate(rows):
            if r is None: u.AppendMenuW(m, 0x800, 0, None)                             # (MF_SEPARATOR)
            else: u.AppendMenuW(m, 0x8 if r[1] else 0, i + 1, r[0].replace('&', '&&'))   # (MF_CHECKED)
        p = wintypes.POINT(); u.GetCursorPos(ctypes.byref(p)); h = pygame.display.get_wm_info()['window']
        u.SetForegroundWindow(h)
        n = u.TrackPopupMenu(m, 0x100 | 0x80, p.x, p.y, 0, h, None); u.DestroyMenu(m)   # (TPM_RETURNCMD | TPM_NONOTIFY)
        return rows[n - 1][2] if n else None
    except Exception: return None


def _pick_colour(now):
    try:
        import tkinter as tk
        from tkinter import colorchooser
        root = tk.Tk(); root.withdraw(); root.attributes('-topmost', True)
        c = colorchooser.askcolor(color=now, title='Alundra Item Tracker background')[1]; root.destroy()
        return c
    except Exception:
        return None


def _on_top(on):
    try:
        import ctypes, pygame
        h = pygame.display.get_wm_info()['window']
        ctypes.windll.user32.SetWindowPos(h, -1 if on else -2, 0, 0, 0, 0, 0x0001 | 0x0002 | 0x0010)
    except Exception: pass
    return on


def _alive(pid):
    try:
        import ctypes
        h = ctypes.windll.kernel32.OpenProcess(0x1000, False, int(pid))
        if not h: return False
        code = ctypes.c_ulong(); ctypes.windll.kernel32.GetExitCodeProcess(h, ctypes.byref(code)); ctypes.windll.kernel32.CloseHandle(h)
        return code.value == 259
    except Exception:
        return True


if __name__ == '__main__':
    window()

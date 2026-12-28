"""The remake's settings page (F5, or Select), drawn like the game's own
windows: the message parchment (layout 0x8009EE28, stretched), name-plate tabs (0x800A7728),
the game font, the menu's pointing glove (WIND u 176.., v 160, its 40-frame bob from
0x800AA130 / 0x800AA140) and the menu sounds (1 move, 2 confirm, 3 refuse, 4 open, 5 close).
Three tabs:
  Controls  every pad action with its keyboard keys and controller inputs: pick a cell and
            press Enter / A to bind (Esc cancels the capture), Insert adds a second input,
            Delete / Backspace clears; an input used by two actions is marked with '!'.  Confirm
            button: US & EU (menus confirm with Cross) or JP (Square, as dialogue already does).
  Options   music / sound volume, window size, fullscreen, vsync, filter, CRT Mode (its amounts), balance,
            dialogue & font.
  Speedrun  (only in a game started from the title's SPEEDRUN page) save / load states: route (US or JP: also sets
            Balance and Dialogue & font), slot, the Save / Load state inputs (keys and pad, used
            in game) and the route's speedrun starts as presets (speedrun.py).
  Mods      changes to how the game plays: text speed (Normal, 1.5x, 2x), instant text,
            Rare Item Jingle (Original, PS2 FDS, Regular Item), Loading pauses (Original, PS2 FDS,
            Instant, Custom with its own Load delay in frames), L / R swapping (L1 / R1 weapons,
            L2 / R2 items: lr_swap.py), Magic & weapon swapping (Circle in the menu: scroll <-> book,
            the weapons of a group; L1 / R1 every weapon), Fixed casino RNG
            (the roulette lands Red, Blue, Green, ... from entering the room; off by default).
Opened with F5 or Select (whatever it is bound to, keys or controller).
Navigation: arrows, or the pad's directions as bound (held keys and stick repeat), Tab (unless it is the menu shortcut), Q/E or L1/R1 switch tabs,
Enter or Cross (as bound) to change, Esc, Triangle or Circle (as bound) or Start to save and close; the mouse works too (hover,
click, wheel).  Options are saved to settings.json, bindings to controls.json."""
import json
import re
from pathlib import Path
import pygame
from controls import ACTIONS, BIT, Controls, Pad as PadKnown, key_code
import button_icons as BI
import video_filter as VF
import speedrun as SR

from home import HOME
FILE = HOME / 'settings.json'
DEFAULTS = {'ap_textbox': True, 'sound_engine': 'rendered', 'music_volume': 100, 'sfx_volume': 100, 'scale': 3, 'fullscreen': False, 'true_widescreen': False, 'ws_adjust_ui': False, 'ws_room_centre': True, 'hud_wx': 0, 'hud_wy': 0, 'hud_lx': 0, 'hud_ly': 0, 'hud_mx': 0, 'hud_my': 0, 'hud_gx': 0, 'hud_gy': 0, 'integer_scale': False,
            'text_speed': 1, 'swap_lr': False, 'magic_swap': False, 'load_pauses': 1, 'load_delay': 30, 'vsync': True, 'instant_text': False, 'advance_text': 'press',
            'rare_jingle': 1, 'floor_clip': 0, 'shadow_clip': 0, 'feet_clip': 0, 'balance': 'us', 'text_lang': 'us', 'intro': 'us', 'skip_intro': False, 'input': '',
            'filter': 'sharp', 'crt_mode': False, **VF.CRT_DEFAULTS, 'casino_fixed_rng': False, 'boss_hp_display': False, 'no_death_lsword': False, 'confirm': 'us', 'pad_icons': {}, 'sprite_set': 'new',
            'display_lag': 'pc', 'level_top_fix': False, 'sr_route': 'us', 'sr_slot': 1, 'sr_binds': SR.DEFAULT_BINDS, 'sr_preset': '',
            'ra_enabled': False, 'ra_user': '', 'ra_token': '', 'mw_ghost': True, 'mw_ghost_alpha': 60, 'mw_names': True, 'play_as_meia': False}   # Options > RetroAchievements (retroachievements.py)
DIRS = {'up': (0, -1), 'down': (0, 1), 'left': (-1, 0), 'right': (1, 0)}   # (the pad's bound directions)
RA_KEYS = ('ra_enabled', 'ra_user', 'ra_token', 'input', 'pad_icons')   # (kept by Reset Options; Set Controls changes only by its own row)
TABS = ('Controls', 'Options', 'Mods', 'Speedrun')        # Speedrun: only in a SPEEDRUN start's game
MOD_KEYS = ('true_widescreen', 'ws_adjust_ui', 'ws_room_centre', 'hud_wx', 'hud_wy', 'hud_lx', 'hud_ly', 'hud_mx', 'hud_my', 'hud_gx', 'hud_gy', 'ap_textbox', 'text_speed', 'instant_text', 'advance_text', 'rare_jingle', 'swap_lr', 'magic_swap', 'load_pauses', 'load_delay', 'display_lag',
            'shadow_clip', 'feet_clip', 'casino_fixed_rng', 'boss_hp_display', 'no_death_lsword', 'mw_ghost', 'mw_ghost_alpha', 'mw_names', 'play_as_meia')
# Options > Dialogue & font: US, JP (assets/text_jp) and the European discs (assets/text_<lang> and
# assets/ui/<lang>, tools/remake_export_eu.py); only the exported ones are offered.
TEXT_LANGS = {'us': 'English', 'jp': 'Japanese', 'fr': 'French', 'de': 'German', 'it': 'Italian', 'es': 'Spanish'}


def text_lang_ready(lang):
    if lang == 'us': return True
    a = HOME / 'assets'
    if lang == 'jp': return (a / 'text_jp' / 'maps.json').exists()
    return (a / f'text_{lang}' / 'ETC.R').exists() and (a / 'ui' / lang / 'chars.bin').exists()


SR_KEYS = ('sr_route', 'sr_slot', 'sr_binds', 'sr_preset')
CONTROL_KEYS = ('confirm',)                # (reset with the controls, not the options)
# Mods > Shadow clipping / Character clipping (hidden rows, shown by Ctrl+0):
# CLIP_NEVER (the default) = the remake's own pass that lays shadows / sprites' feet again over
# the floor tiles of later rows; CLIP_ORIGINAL = the game's ordering table (that floor covers them)
CLIP_NEVER, CLIP_ORIGINAL = 0, 1
LOAD_ORIGINAL, LOAD_INSTANT, LOAD_CUSTOM, LOAD_FDS = 1, 0, 2, 3   # Mods > Loading pauses
FDS_READ = 0.43         # PS2 FDS: share of the original's CD read time left (docs/2026-10-22-ps2-fds-loads-and-jingle.txt)
FDS_MUSIC = 0.0         # PS2 FDS: new music's read; its fade wait is skipped too (docs/2026-10-22-ps2-fds-music-and-magic.txt)
AUDIO_REV = 2           # 2: music and sound rendered at the game's levels (100% = the console)
TEXT_SPEEDS = [1, 2, 3]             # 1 = the game's (a letter every 4 frames), 2 = 1.5x, 3 = 2x
EXTRA_PRINTS = {1: 0.0, 2: 0.5, 3: 1.0}     # extra printing steps per frame for each speed


def load_settings():
    s = dict(DEFAULTS)
    try:
        d = json.loads(FILE.read_text())
        if isinstance(d.get('load_pauses'), bool):    # older settings: on (Original) / off (Instant)
            d['load_pauses'] = LOAD_ORIGINAL if d['load_pauses'] else LOAD_INSTANT
        VF.update_old(d)
        for k, v in d.items():
            if k in s and type(v) is type(s[k]): s[k] = v
        if s['balance'] not in ('us', 'jp'): s['balance'] = 'us'
        if s['text_lang'] not in TEXT_LANGS: s['text_lang'] = 'us'
        if s['intro'] not in ('us', 'jp'): s['intro'] = 'us'
        if s['input'] not in ('keyboard', 'controller'): s['input'] = ''   # ('' : not chosen yet - Game picks on the first start)
        if s['confirm'] not in ('us', 'jp'): s['confirm'] = 'us'
        if s['sprite_set'] not in ('new', 'old'): s['sprite_set'] = 'new'
        if s['display_lag'] == 'ps1': s['display_lag'] = 'bizhawk'   # (its first name)
        if s['display_lag'] not in ('pc', 'ossc', 'bizhawk'): s['display_lag'] = 'pc'
        if d.get('audio_rev', 0) < AUDIO_REV:          # older settings: the game's own levels again
            s['music_volume'] = s['sfx_volume'] = 100
    except (OSError, ValueError):
        pass
    s['scale'] = max(1, min(6, s['scale']))
    s['music_volume'] = max(0, min(100, s['music_volume'])); s['sfx_volume'] = max(0, min(100, s['sfx_volume']))
    if s['text_speed'] == 0:                           # older settings: Instant was a text speed
        s['text_speed'] = 1; s['instant_text'] = True
    if s['text_speed'] not in TEXT_SPEEDS: s['text_speed'] = 1
    if s['rare_jingle'] == 2: s['rare_jingle'] = 4                # (2x was removed: PS2 FDS, the nearest)
    if s['rare_jingle'] not in (1, 3, 4): s['rare_jingle'] = 1
    s['floor_clip'] = 0                                    # floor clipping: always Less (no longer an option)
    for k in ('sprite_set', 'level_top_fix', 'shadow_clip', 'feet_clip'):   # no longer in the menu: the defaults
        s[k] = DEFAULTS[k]
    s['filter'] = VF.norm_filter(s['filter'])               # (Crisp was removed: None)
    for k in ('scanlines', 'crt_mask', 'crt_curve', 'brightness'): s[k] = max(0, min(100, s[k]))
    if s['load_pauses'] not in (LOAD_ORIGINAL, LOAD_INSTANT, LOAD_CUSTOM, LOAD_FDS): s['load_pauses'] = LOAD_ORIGINAL
    s['load_delay'] = max(0, min(600, s['load_delay']))
    s['sr_preset'] = ''                                # (not kept between runs: speedrun.LAST remembers the last load)
    if s['sr_route'] not in SR.ROUTES: s['sr_route'] = 'us'
    s['sr_slot'] = max(1, min(10, s['sr_slot'])); s['sr_binds'] = SR.norm_binds(s['sr_binds'])
    return s


def load_pause(settings, original, read=0, fds=None):
    """Frames of black while the disc is read: the original's estimate, none (Instant), the
    player's own number (Custom) or a PS2 with Fast Disc Speed (PS2 FDS: of the original, the
    `read` frames that are the CD's seek and transfer shrink to FDS_READ, or `fds`, of themselves)."""
    mode = settings.get('load_pauses', LOAD_ORIGINAL)
    if mode is True: mode = LOAD_ORIGINAL
    elif mode is False: mode = LOAD_INSTANT
    if mode == LOAD_INSTANT: return 0
    if mode == LOAD_CUSTOM: return max(0, int(settings.get('load_delay', 30)))
    if mode == LOAD_FDS: return max(0, original - read + round(read * (FDS_READ if fds is None else fds)))
    return original


def save_settings(s):
    s = {k: v for k, v in s.items() if k != 'sr_preset'}   # the preset picked is remembered only while the remake runs
    try: FILE.write_text(json.dumps(dict(s, audio_rev=AUDIO_REV), indent=1))
    except OSError: pass


def key_label(name):
    """pygame key names as people write them."""
    n = {'return': 'Enter', 'escape': 'Esc', 'backspace': 'Backspace', 'tab': 'Tab', 'space': 'Space',
         'left shift': 'Left Shift', 'right shift': 'Right Shift', 'left ctrl': 'Left Ctrl', 'right ctrl': 'Right Ctrl',
         'up': 'Up', 'down': 'Down', 'left': 'Left', 'right': 'Right'}.get(name)
    return n or (name.upper() if len(name) == 1 else name.title())


VW, VH = 320, 240
PANEL = pygame.Rect(8, 40, 304, 160)          # the parchment the rows sit on
ABOUT = {'swap_lr': '{l1} / {r1}: Change weapon\n{l2} / {r2}: Change item',
         'magic_swap': '{item} in the menu switches weapon\nor magic: Sword to Dagger and back',
         'boss_hp_display': "In boss fights, the boss's HP is shown\nin place of your Gilder"}   # (rows that say what they do; {action}: the button bound to it)
FOOT = pygame.Rect(8, 204, 304, 32)           # the strip with help / messages
FOOT2 = pygame.Rect(8, 201, 304, 38)          # (the same for a row of ABOUT: two lines, user 2026-12-28)
ROW_H, ROW_Y = 16, 54
SPEED_NAME = {1: 'Normal', 2: '1.5x', 3: '2x'}
SR_BIND = {'sr:save': 'Save state button', 'sr:load': 'Load state button'}
SHORT = {'jump': 'Jump', 'attack': 'Attack / Talk', 'item': 'Item', 'dash': 'Dash', 'menu': 'Menu Shortcut'}


class SettingsScreen:
    # the bindings column shown: Controls > Set Controls (0 keyboard, 1 controller), changed only by that row
    col = property(lambda self: 1 if self.g.settings.get('input') == 'controller' else 0, lambda self, v: None)

    def __init__(self, game):
        self.g = game; self.c = game.controls
        self.open = False; self.tab = 0; self.row = 0; self.col = 0
        self.capture = None             # (action, 'key' | 'pad', add) while waiting for an input
        self.msg = ''; self.msg_t = 0; self.scroll = 0
        self.hover = None; self._rects = []; self.display_at = None
        self.stick_dir = (0, 0); self.stick_t = 0
        self.canvas = pygame.Surface((VW, VH)); self.glove_t = 0; self._parch = {}; self.ignore = set()
        self.clip_rows = False          # hidden row shown (Ctrl+0): Mods > No Death L.Sword
        self.quit_ask = False; self.quit_yes = False   # Esc: 'Quit the game?' (Yes / No, No first)
        self.ra_win = None              # Options > RetroAchievements: its own window (retroachievements.Window)

    def show_clip_mods(self):
        """Ctrl+0: the page opens on Mods with the No Death L.Sword row."""
        self.clip_rows = True
        if not self.open: self.show()
        self.tab = 2; self.col = 0; self.scroll = 0; self.hover = None
        self._rects = [r for r in self._rects if r[1][0] == 'tab']
        rows = self.rows()
        self.row = next((i for i, r in enumerate(rows) if r[1] == 'shadow_clip'), 0)

    def tabs(self): return TABS if SR.active() else TABS[:3]

    def bind_list(self, action, key_col):
        """The inputs of an action: a pad action's (controls.json) or a speedrun one's (settings)."""
        if action.startswith('sr:'):
            return self.g.settings['sr_binds'][action[3:]].setdefault('k' if key_col else 'p', [])
        return (self.c.keys if key_col else self.c.pad).setdefault(action, [])

    def set_binds(self, action, key_col, lst):
        if action.startswith('sr:'): self.g.settings['sr_binds'][action[3:]]['k' if key_col else 'p'] = lst
        else: (self.c.keys if key_col else self.c.pad)[action] = lst

    def sound(self, n):
        snd = getattr(self.g, 'sound', None)
        if snd is not None: snd(n)

    # ---------------------------------------------------------------- open / close
    pulled = frozenset()                                # triggers that have turned a tab and are not let go yet

    def show(self):
        self.pulled = set(); self.open = True; self.capture = None; self.msg = ''; self.hud_page = False
        self.look_steam()
        keys = pygame.key.get_pressed()                 # keys held while opening (Select + Start on
        codes = (key_code(n) for a in self.c.keys for n in self.c.keys[a])   # the keyboard) act once released
        self.ignore = {c for c in codes if c is not None and keys[c]}
        pygame.key.set_repeat(260, 55); self.sound(4)

    steam = None                                        # Add to Steam Library: None no row, False to add, True in the library

    def look_steam(self):
        import steam_library as SL
        self.steam = None if SL.under_wine() else SL.listed()

    def steam_do(self):
        import steam_library as SL
        if self.steam: self.say('Already in the Steam library.'); self.sound(3); return
        try: p = SL.ask(self.tr)
        except Exception: p = SL.find()                 # (no window could be opened: the folder found)
        pygame.event.clear(); pygame.key.set_repeat(260, 55)
        if p is None: self.say('Cancelled'); self.sound(5); return
        t = SL.add(p); was = self.steam; self.look_steam(); self.say(t); self.sound(2 if self.steam != was else 3)

    def play_movie(self, due):
        """The opening's movies play on under the page (user 2026-12-25: "menu should not pause opening"); True: a new picture."""
        ran = False
        for _ in range(due):
            if not self._movie(): break
            f = self.g.front; ran = True; f.scene.update(self.g, 0)
            if f.scene.done: f._next()
        return ran

    def _movie(self):
        import frontend
        return isinstance(getattr(getattr(self.g, 'front', None), 'scene', None), frontend.Movie)

    def show_quit(self):
        """Esc: asks before the game closes."""
        self.show(); self.quit_ask = True; self.quit_yes = False; self.quit_back = False

    def quit_answer(self, yes):
        if yes: pygame.event.post(pygame.event.Event(pygame.QUIT))
        elif self.quit_back: self.quit_ask = False; self.sound(5); return   # (Options > Exit Game: No is back to the page)
        self.close()

    quit_back = False
    menu_wait = 0                                       # until then the menu shortcut's key was meant for something else

    def writing(self):
        """Is a key being bound or a text typed in here?"""
        return self.capture is not None or (self.ra_win is not None and self.ra_win.edit is not None)

    def menu_key(self):
        """The menu shortcut again puts the page away (from any of its pages; user 2026-12-24), unless its key just did
        something here: a letter or Backspace in a text, a key being bound, one of the page's own keys."""
        if self.writing() or pygame.time.get_ticks() < self.menu_wait: return
        if self.ra_win is not None: self.ra_win.close()
        self.hud_page = False; self.close()

    PAGE_KEYS = {pygame.K_UP, pygame.K_DOWN, pygame.K_LEFT, pygame.K_RIGHT, pygame.K_w, pygame.K_a, pygame.K_s, pygame.K_d, pygame.K_TAB, pygame.K_q, pygame.K_e,
                 pygame.K_PAGEUP, pygame.K_PAGEDOWN, pygame.K_RETURN, pygame.K_KP_ENTER, pygame.K_SPACE, pygame.K_z, pygame.K_INSERT, pygame.K_DELETE}
    PAGE_ACTS = {'up', 'down', 'left', 'right', 'jump', 'attack', 'l1', 'r1', 'l2', 'r2'}

    WASD = {pygame.K_w: pygame.K_UP, pygame.K_a: pygame.K_LEFT, pygame.K_s: pygame.K_DOWN, pygame.K_d: pygame.K_RIGHT}

    def page_key(self, k):
        """W A S D as the arrows, while none of them is a button the pages use (Circle, Triangle, L1, R1, L2, R2)."""
        used = {n for a in ('dash', 'item', 'l1', 'r1', 'l2', 'r2') for n in self.c.keys.get(a, ())}
        return self.WASD.get(k, k) if not used & {'w', 'a', 's', 'd'} else k

    def key_is(self, k, *acts):
        """Is this key bound to one of these buttons?"""
        return any(pygame.key.name(k) in self.c.keys.get(a, ()) for a in acts)

    def quit_handle(self, e):
        if e.type == pygame.KEYDOWN:
            k = self.page_key(e.key)
            if k in (pygame.K_LEFT, pygame.K_RIGHT, pygame.K_UP, pygame.K_DOWN, pygame.K_TAB):
                self.quit_yes = not self.quit_yes; self.sound(1)
            elif k in (pygame.K_RETURN, pygame.K_KP_ENTER, pygame.K_SPACE, pygame.K_z) or self.key_is(k, 'jump'): self.quit_answer(self.quit_yes)
            elif k == pygame.K_ESCAPE or pygame.key.name(k) in self.c.keys.get('dash', []) + self.c.keys.get('item', []): self.quit_answer(False)
        elif e.type in (pygame.JOYBUTTONDOWN, pygame.JOYHATMOTION, pygame.JOYAXISMOTION):
            if e.type == pygame.JOYAXISMOTION:                  # (a stick: once per push, not once per motion event)
                src = e.axis; pushed = getattr(self, 'quit_pushed', set())   # (any pad's: one pad seen twice toggles once)
                self.quit_pushed = pushed
                if abs(e.value) < 0.5: pushed.discard(src); return True
                if src in pushed or self.c.at_rest_end(e): return True
                if Controls.token_from_event(e): pushed.add(src)
            acts = self.pad_acts(e); ok, back = self.pad_confirm()
            if acts & set(DIRS): self.quit_yes = not self.quit_yes; self.sound(1)
            elif acts & back or 'start' in acts: self.quit_answer(False)
            elif ok in acts: self.quit_answer(self.quit_yes)
        elif e.type == pygame.MOUSEBUTTONDOWN and e.button == 1:
            pos = self.to_canvas(e.pos)
            h = self.hit(pos) if pos else None
            if h and h[0] == 'quit': self.quit_answer(h[1])
        return True

    def close(self):
        if getattr(self, 'hud_page', False):            # HUD Layout: back to Mods
            self.hud_page = False; self.row = getattr(self, 'hud_from', 0); self.scroll = 0
            self._rects = [r for r in self._rects if r[1][0] == 'tab']; self.sound(5); return
        self.quit_ask = False
        if self.display_at is not None: self.display_at = None
        if self.c.used_pad() is not None: k, found, _ = self.pad_now(); self.g.settings['pad_icons'] = dict(self.g.settings['pad_icons'], last=[k, found])
        self.c.save(); save_settings(self.g.settings); self.g.apply_settings()
        self.open = False; self.capture = None
        pygame.key.set_repeat(); self.sound(5)
        self.g.pad_held |= self.c.held(pygame.key.get_pressed()) & 0xFFFF   # buttons still down are no fresh press
        if self._movie():                               # (a movie, which played on under the page: Start / Cross still down
            __import__('speedrun').hold_pad(self.g)     #  from closing it do not skip it - counted once let go)

    # ---------------------------------------------------------------- rows
    HUD_ROWS = [('int', 'hud_wx', 'Weapon & Item X'), ('int', 'hud_wy', 'Weapon & Item Y'), ('int', 'hud_lx', 'HP X'), ('int', 'hud_ly', 'HP Y'),
                ('int', 'hud_mx', 'MP X'), ('int', 'hud_my', 'MP Y'), ('int', 'hud_gx', 'Gilder X'), ('int', 'hud_gy', 'Gilder Y'),
                ('hud_reset', None, 'Reset Layout'), ('hud_back', None, 'Back')]

    def rows(self):
        if getattr(self, 'hud_page', False) and self.tab == 2: return self.HUD_ROWS   # Mods > HUD Layout (Adjust UI: Custom)
        if self.tab == 3:
            rows = [('choice', 'input', 'Set Controls'), ('choice', 'sr_route', 'Route'), ('int', 'sr_slot', 'Slot'),
                    ('do', 'load', 'Load State'), ('do', 'save', 'Save State'),
                    ('bind', 'sr:load', 'Load Button'), ('bind', 'sr:save', 'Save Button')]
            if SR.presets(self.g.settings['sr_route']):
                rows += [('do', 'preset', 'Load Preset'), ('choice', 'sr_preset', 'Preset')]
            return rows
        s = self.g.settings; act = {a: ('bind', a, SHORT.get(a, label)) for a, label, _ in ACTIONS}
        if self.tab == 0:
            return self.titled(
                ('Input', [('choice', 'input', 'Set Controls'),
                           s.get('input') == 'controller' and ('choice', 'pad_icons', 'Button Icons'),   # (kept for each controller)
                           ('choice', 'confirm', 'Confirm Button')]),
                ('Controls', list(act.values()) + [('reset_keys', None, 'Reset Controls')]))
        if self.tab == 1:
            crt = s['crt_mode']
            return self.titled(
                ('Display', [
                    ('int', 'scale', 'Window Size'),
                    ('toggle', 'fullscreen', 'Fullscreen'),
                    ('toggle', 'integer_scale', 'Integer Scaling'),
                    ('toggle', 'vsync', 'VSync'),
                    ('choice', 'filter', 'Filter'),
                    ('toggle', 'crt_mode', 'CRT Mode'),        # (over any Filter: user 2026-12-25)
                    crt and ('int', 'scanlines', 'Scanlines'),
                    crt and ('int', 'crt_mask', 'Triads'),
                    crt and ('int', 'brightness', 'Brightness Comp.'),
                    crt and ('toggle', 'crt_curved', 'Curved Screen'),
                    crt and s['crt_curved'] and ('int', 'crt_curve', 'Curve Amount'),
                    crt and ('reset_crt', None, 'Reset CRT')]),
                ('Sound', [
                    ('int', 'music_volume', 'Music Volume'),
                    ('int', 'sfx_volume', 'Sound Volume'),
                    ('choice', 'sound_engine', 'Sound Engine')]),
                ('Game', [
                    ('choice', 'balance', 'Balance'),
                    ('choice', 'text_lang', 'Language'),
                    ('choice', 'intro', 'Intro Movie'),
                    ('toggle', 'skip_intro', 'Skip Intro'),
                    ('reset_opts', None, 'Reset Options')]),
                ('Extras', [
                    ('update', None, 'Update Game'),            # (GitHub's copy: only the files that differ)
                    ('ra', None, 'RetroAchievements'),
                    self.steam is not None and ('steam', None, 'Add to Steam Library'),
                    ('title', None, 'Title Screen'),            # (from the menus before the game too)
                    ('exit', None, 'Exit Game')]))              # (asks first)
        SG = __import__('seedgen'); wide = s.get('true_widescreen'); ghosts = SG.mw is not None
        return self.titled(
            ('Display', [
                ('toggle', 'true_widescreen', 'True Widescreen'),   # 16:9: more of the world each side
                wide and ('choice', 'ws_adjust_ui', 'Adjust UI'),   # (the HUD at the wide edges, the menu from them; user 2026-12-20)
                wide and s.get('ws_adjust_ui') == 'custom' and ('hud', None, 'HUD Layout'),
                wide and ('toggle', 'ws_room_centre', 'Room Centering'),   # (alundra_remake wide_centre; user 2026-12-25)
                ('toggle', 'boss_hp_display', 'Boss HP Display')]),
            ('Text', [
                ('choice', 'text_speed', 'Text Speed'),
                ('toggle', 'instant_text', 'Instant Text'),
                s.get('instant_text') and ('choice', 'advance_text', 'Advance Text')]),
            ('Gameplay', [                                       # (user 2026-12-26: only Display, Gameplay and Text)
                ('choice', 'load_pauses', 'Loading Pauses'),     # map changes
                s.get('load_pauses') == LOAD_CUSTOM and ('int', 'load_delay', 'Load Delay'),
                ('toggle', 'swap_lr', 'L / R Swapping'),
                ('toggle', 'magic_swap', 'Magic & Weapon Swap'),
                ('choice', 'display_lag', 'Delay'),              # PC & HW: the picture at once; Hardware +1: 1 frame later; BizHawk: 3 frames later
                ('toggle', 'casino_fixed_rng', 'Fixed Casino RNG'),   # roulette: Red, Blue, Green...
                self.clip_rows and ('toggle', 'no_death_lsword', 'No Death L.Sword'),   # hidden: Ctrl+0
                SG.bridge is not None and ('toggle', 'ap_textbox', 'Text Box'),   # Archipelago's messages  (only in an Archipelago / Multiworld game)
                ghosts and ('toggle', 'mw_ghost', 'Player Ghosts'),
                ghosts and s.get('mw_ghost') and ('int', 'mw_ghost_alpha', 'Ghost Opacity'),
                ghosts and s.get('mw_ghost') and ('toggle', 'mw_names', 'Ghost Names'),
                ('choice', 'rare_jingle', 'Rare Item Jingle'),
                ('toggle', 'play_as_meia', 'Play As Meia (Beta)'),   # (Alundra's sprite with Meia's pictures; Multiworld shows it to the others)
                ('reset_opts', None, 'Reset Mods')]))

    @staticmethod
    def titled(*sections):
        """(title, rows) sections as one list: each under its title, a gap between (as the Randomizer menu's; the
        cursor passes over both: settle).  A row that is not there now is False / None; a section without rows is left out."""
        out = []
        for title, rows in sections:
            rows = [r for r in rows if r]
            if rows: out += ([('head', None, '')] if out else []) + [('head', None, title)] + rows
        return out

    LIMITS = {'scanlines': (0, 100, 5), 'crt_mask': (0, 100, 5), 'crt_curve': (0, 100, 5), 'brightness': (0, 100, 5), 'music_volume': (0, 100, 5), 'sfx_volume': (0, 100, 5), 'scale': (1, 6, 1), 'load_delay': (0, 600, 1), 'mw_ghost_alpha': (0, 100, 5),
              'hud_wx': (-214, 214, 1), 'hud_lx': (-214, 214, 1), 'hud_mx': (-214, 214, 1), 'hud_gx': (-214, 214, 1),
              'hud_wy': (-16, 208, 1), 'hud_ly': (-16, 208, 1), 'hud_my': (-16, 208, 1), 'hud_gy': (-16, 208, 1),
              'sr_slot': (1, 10, 1)}
    CHOICES = {'sound_engine': ['rendered', 'emulated'], 'text_speed': TEXT_SPEEDS, 'rare_jingle': [1, 4, 3],     # Original, PS2 FDS, Regular Item
               'load_pauses': [LOAD_ORIGINAL, LOAD_FDS, LOAD_INSTANT, LOAD_CUSTOM], 'filter': VF.FILTERS,
               'shadow_clip': [CLIP_NEVER, CLIP_ORIGINAL], 'feet_clip': [CLIP_NEVER, CLIP_ORIGINAL],
               'balance': ['us', 'jp'], 'text_lang': list(TEXT_LANGS), 'intro': ['us', 'jp'], 'sr_route': list(SR.ROUTES), 'confirm': ['us', 'jp'], 'sprite_set': ['new', 'old'], 'display_lag': ['pc', 'ossc', 'bizhawk'], 'ws_adjust_ui': [False, True, 'custom'], 'advance_text': ['press', 'hold'], 'input': ['keyboard', 'controller']}

    # ---- Button Icons (button_icons.py): settings pad_icons {the controller: the set chosen, 'last': [controller, set found]}
    def pad_now(self):
        """(the controller's key, the set found for it, the set to draw: the player's choice, else that one); none connected: the last one."""
        d = self.g.settings['pad_icons']; j = self.c.used_pad()
        if j is not None: k, found = BI.key_of(j), BI.style_of(j)
        else:
            last = d.get('last'); k, found = last if isinstance(last, list) and len(last) == 2 else ('', 'xbox')
            found = BI.OLD.get(found, found); found = found if found in BI.STYLES else 'xbox'
        c = d.get(k); c = BI.OLD.get(c, c)
        return k, found, c if c in BI.CHOICES else found

    def pad_style(self):
        """The set to draw (None: names as text - a controller whose buttons SDL does not know)."""
        j = self.c.used_pad()
        return None if j is not None and not isinstance(j, PadKnown) else self.pad_now()[2]

    def pad_label(self, tok):
        st = self.pad_style()
        return (st and BI.name(tok, st, BI.by_place(self.c.used_pad()))) or ('D-pad' if tok == 'hat' else Controls.describe(tok))

    def pad_icon(self, tok):
        st = self.pad_style()
        return st and BI.icon(tok, st, BI.by_place(self.c.used_pad()))

    def icons_row(self, v, toks, x, y, right):
        """The inputs as icons (one without: its name), as many as there is room for, then a +."""
        gf = self.g.game_font
        for i, t in enumerate(toks):
            s = self.pad_icon(t); w = s.get_width() if s else gf.width(self.pad_label(t)) if gf.ok else 40
            if i and x + w + (10 if i < len(toks) - 1 else 0) > right: self.text(v, '+', x, y); return
            if s: v.blit(s, (x, y + 1 + (BI.H - s.get_height()) // 2))
            else: self.text(v, self.pad_label(t), x, y, right - x)
            x += w + 5

    def pad_help(self, v, x, y):
        """The strip below with the controller in use: its buttons and what they do here."""
        gf = self.g.game_font; kind = self.rows()[self.row][0]
        act = lambda a: (self.c.pad.get(a) or [None])[0]
        items = [(act('jump'), 'Bind'), (act('attack'), 'Clear')] if kind == 'bind' else [('hat', ''), (act('jump'), 'Change')] if kind in ('int', 'choice', 'toggle') else [(act('jump'), 'Choose')]
        for t, word in items + [(act('item'), ''), (act('dash'), 'Back')]:   # (Circle and Triangle)
            if t is None: continue
            s = self.pad_icon(t)
            if s: v.blit(s, (x, y + 1 + (BI.H - s.get_height()) // 2)); x += s.get_width() + 4
            else: n = self.pad_label(t); self.text(v, n, x, y); x += gf.width(n) + 4
            if word: self.text(v, word, x, y); x += gf.width(self.tr(word)) + 12

    def bound(self, v, act, x, y):
        """The button bound to action act as it is pressed now: the controller's icon with Set Controls on Controller, else
        the keyboard's key (user 2026-12-28).  Returns where the text goes on."""
        pad = (self.c.pad.get(act) or [None])[0]; key = (self.c.keys.get(act) or [None])[0]
        if pad is not None and (self.g.settings.get('input') == 'controller' or key is None):
            s = self.pad_icon(pad)
            if s: v.blit(s, (x, y + 1 + (BI.H - s.get_height()) // 2)); return x + s.get_width() + 1
            n = self.pad_label(pad)
        else: n = key_label(key) if key is not None else self.tr(SHORT.get(act, act.upper()))
        self.text(v, n, x, y); return x + self.g.game_font.width(n)

    def choices(self, key):
        if key == 'pad_icons': return BI.CHOICES
        if key == 'sr_preset': return SR.presets(self.g.settings['sr_route']) or ['']
        if key == 'text_lang': return [l for l in TEXT_LANGS if text_lang_ready(l)]
        return self.CHOICES[key]

    def preset_sel(self):
        """The Preset row's file: the one picked here, else the route's last loaded (speedrun.LAST),
        else the first."""
        s = self.g.settings; ch = self.choices('sr_preset')
        v = s.get('sr_preset') or SR.LAST.get(s['sr_route'], '')
        return v if v in ch else ch[0]

    def value_text(self, key):
        s = self.g.settings; v = s[key]
        if key == 'pad_icons':
            return BI.STYLES[self.pad_now()[2]]
        if key == 'ap_textbox': return 'On' if v else 'Off'
        if key == 'ws_adjust_ui': return {False: 'Off', True: 'On', 'custom': 'Custom'}.get(v, 'Off')
        if key.startswith('hud_'): return f'{v:+d}' if v else '0'
        if key in ('true_widescreen', 'fullscreen', 'integer_scale', 'swap_lr', 'magic_swap', 'vsync', 'instant_text', 'casino_fixed_rng', 'boss_hp_display', 'level_top_fix', 'no_death_lsword', 'skip_intro', 'crt_curved', 'crt_mode'): return 'On' if v else 'Off'
        if key == 'sprite_set': return {'new': 'New', 'old': 'Old'}.get(v, str(v))
        if key == 'confirm': return {'us': 'US & EU (Cross)', 'jp': 'JP (Square)'}.get(v, str(v))
        if key == 'sr_route': return v.upper()
        if key == 'sr_slot': return str(v)
        if key == 'sr_preset': return SR.pretty(self.preset_sel())
        if key == 'load_pauses': return {LOAD_ORIGINAL: 'Original', LOAD_INSTANT: 'Instant', LOAD_CUSTOM: 'Custom', LOAD_FDS: 'PS2 FDS'}.get(v, str(v))
        if key == 'load_delay': return f'{v} frames'
        if key == 'mw_ghost_alpha': return f'{v}%'
        if key in ('mw_ghost', 'mw_names', 'play_as_meia', 'ws_room_centre'): return 'On' if v else 'Off'
        if key == 'text_speed': return SPEED_NAME.get(v, str(v))
        if key == 'filter': return VF.FILTER_NAME.get(v, str(v))
        if key == 'balance':                            # (in a seed: the seed's Enemies > Balance, locked)
            seed = __import__('seedgen').active
            return {'us': 'US & EU', 'jp': 'JP'}.get(v if seed is None else seed.get('balance', 'jp'), str(v))
        if key == 'intro': return {'us': 'US', 'jp': 'JP'}.get(v, str(v))
        if key == 'input': return {'keyboard': 'Keyboard', 'controller': 'Controller'}.get(v, str(v))
        if key == 'sound_engine': return {'rendered': 'Rendered', 'emulated': 'Emulated'}.get(v, str(v))
        if key == 'text_lang': return TEXT_LANGS.get(v, str(v))
        if key == 'rare_jingle': return {1: 'Original', 3: 'Regular Item', 4: 'PS2 FDS'}.get(v, str(v))
        if key == 'advance_text': return {'press': 'Press Square', 'hold': 'Hold Square'}.get(v, str(v))
        if key == 'display_lag': return {'pc': 'PC & HW', 'ossc': 'Hardware +1', 'bizhawk': 'BizHawk +3'}.get(v, str(v))
        if key in ('shadow_clip', 'feet_clip'): return {CLIP_ORIGINAL: 'Original', CLIP_NEVER: 'Never'}.get(v, str(v))
        if key in ('music_volume', 'sfx_volume', 'scanlines', 'crt_mask', 'crt_curve', 'brightness'): return f'{v}%'
        if key == 'scale': return f'x{v}'
        return str(v)

    def conflicts(self):
        """Keys / inputs bound to more than one action."""
        seen = {}; bad = set()
        for kind, table in (('k', self.c.keys), ('p', self.c.pad)):
            for a, toks in table.items():
                for t in toks:
                    o = seen.get((kind, t))
                    if o is not None and o != a and {o, a} != {'menu', 'select'}:   # (the menu shortcut may share
                        bad.add((a, kind)); bad.add((o, kind))                      # the game's Select button)
                    seen[(kind, t)] = a
        return bad

    # ---------------------------------------------------------------- input
    def say(self, text): self.msg = text; self.msg_t = pygame.time.get_ticks()

    def settle(self, d=1):
        """The row kept in the list and off the titles (d: the way it was going)."""
        rows = self.rows(); self.row = max(0, min(self.row, len(rows) - 1))
        while rows[self.row][0] == 'head': self.row = (self.row + d) % len(rows)
        return rows

    def move(self, dy=0, dx=0):
        rows = self.settle()
        if dy:
            self.row = (self.row + dy) % len(rows); self.settle(-1 if dy < 0 else 1); self.sound(1)
        if dx:
            kind, key, _ = rows[self.row]
            s = self.g.settings
            if kind == 'bind': self.sound(3)              # (keys or pad: Set Controls only)
            elif kind == 'int':
                lo, hi, st = self.LIMITS[key]; old = s[key]
                if key == 'load_delay':                 # frame by frame near 0, faster further up
                    v = s[key] + (dx if dx < 0 else 0)
                    st = 1 if v < 60 else 5 if v < 300 else 10
                s[key] = max(lo, min(hi, s[key] + dx * st)); self.live(key)
                self.sound(1 if s[key] != old else 3)
            elif kind == 'choice' and key == 'balance' and __import__('seedgen').active is not None: self.sound(3)
            elif key == 'pad_icons':                       # (this controller's: the others keep theirs)
                k, found, c = self.pad_now(); d = {a: b for a, b in s[key].items() if a != k}; c = BI.CHOICES[(BI.CHOICES.index(c) + dx) % len(BI.CHOICES)]
                if c != found: d[k] = c
                s[key] = d; self.sound(1)
            elif kind == 'choice':
                if key == 'sr_preset': s[key] = self.preset_sel()
                ch = self.choices(key); i = ch.index(s[key]) if s[key] in ch else 0
                s[key] = ch[(i + dx) % len(ch)]; self.sound(1)
                if key == 'input': self.c.mode = s[key]
                if key == 'sr_route':                    # a route plays by its own version's rules
                    s['balance'] = s['text_lang'] = s[key]; s['sr_preset'] = SR.LAST.get(s[key], ''); self.say(f'Balance & text: {s[key].upper()}')
                if key in ('load_pauses', 'sr_route'): self._rects = [r for r in self._rects if r[1][0] == 'tab']
            elif kind == 'toggle':
                s[key] = not s[key]; self.live(key); self.sound(1)

    def live(self, key):
        """Options that show their effect at once."""
        if key in ('music_volume', 'sfx_volume'): self.g.apply_volume()
        if key == 'sound_engine': self.g.snd.set_engine()
        if key == 'play_as_meia': __import__('sys').modules[type(self.g).__module__].Sprite.set_look(self.g.settings[key])
        if key in ('scale', 'fullscreen', 'vsync', 'true_widescreen'):     # the window changes at once (after a short pause,
            self.display_at = pygame.time.get_ticks() + 200   # so holding a direction does not remake it each step)

    def apply_display(self):
        self.display_at = None
        try: self.g.set_display()
        except pygame.error as e: self.say(f'Window: {e}'[:40]); return
        pygame.key.set_repeat(260, 55)                  # (a new window loses the menu's key repeat)
        self.hover = None

    def switch_tab(self, d):
        self.hud_page = False
        self.tab = (self.tab + d) % len(self.tabs()); self.row = 0; self.col = 0; self.capture = None; self.scroll = 0
        self._rects = [r for r in self._rects if r[1][0] == 'tab']; self.hover = None   # the old tab's rows are gone
        self.sound(1)

    def activate(self):
        rows = self.settle()
        kind, key, _ = rows[self.row]
        if kind == 'bind': self.start_capture(key, add=False); self.sound(2)
        elif kind == 'toggle':
            self.g.settings[key] = not self.g.settings[key]; self.live(key); self.sound(2)
        elif kind == 'do': self.speedrun_do(key)
        elif kind == 'title': self.close(); self.g.to_title()
        elif kind == 'exit': self.quit_ask = True; self.quit_yes = False; self.quit_back = True; self.sound(2)
        elif kind == 'hud':
            self.hud_page = True; self.hud_from = self.row; self.row = 0; self.scroll = 0; self._rects = [r for r in self._rects if r[1][0] == 'tab']; self.sound(2)
        elif kind == 'hud_back': self.close()
        elif kind == 'hud_reset':
            for k in ('hud_wx', 'hud_wy', 'hud_lx', 'hud_ly', 'hud_mx', 'hud_my', 'hud_gx', 'hud_gy'): self.g.settings[k] = 0
            self.say('Layout reset'); self.sound(2)
        elif kind == 'update':
            import updater
            if updater.start(): self.sound(2)
            else: self.sound(3)
        elif kind == 'steam': self.steam_do()
        elif kind == 'ra':
            import retroachievements
            self.ra_win = retroachievements.Window(self); self.sound(2)
        elif kind in ('int', 'choice'): self.move(dx=1)
        elif kind == 'reset_keys':
            self.c.reset(); self.g.settings['confirm'] = DEFAULTS['confirm']; self.say('Controls reset'); self.sound(2)
        elif kind == 'reset_crt':                              # (the filter stays CRT)
            self.g.settings.update(VF.CRT_DEFAULTS); self.settle(-1); self.say('CRT reset'); self.sound(2)
        elif kind == 'reset_opts':
            s = self.g.settings; sc = s['scale']
            keys = MOD_KEYS if self.tab == 2 else [k for k in DEFAULTS if k not in MOD_KEYS + SR_KEYS + CONTROL_KEYS + RA_KEYS]
            for k in keys: s[k] = DEFAULTS[k]
            self.g.apply_volume(); self.sound(2)
            if self.tab == 2: self.live('play_as_meia'); self.say('Mods reset')
            else:
                self.say('Options reset')
                self.live('scale')

    def speedrun_do(self, what):
        s = self.g.settings; route, slot = s['sr_route'], s['sr_slot']
        if what == 'save':
            err = SR.save_state(self.g, SR.slot_path(route, slot))
            self.say(err or SR.message('save', route, slot)); self.sound(3 if err else 2); return
        if what == 'load': path, name = SR.slot_path(route, slot), f'Slot {slot}'
        else:
            p = self.preset_sel(); path, name = SR.preset_path(route, p), SR.pretty(p)
            SR.LAST[route] = p                                 # the Preset row opens on it next time (this run only)
        if not (SR.has_state(path) if what == 'load' else path.is_file()): self.say('No state there'); self.sound(3); return
        self.close()
        err = SR.load_state(self.g, path)
        self.g.toast(err or (SR.message('load', route, slot) if what == 'load' else f'Loaded {name}'), game=True)

    def start_capture(self, action, add):
        self.capture = (action, 'key' if self.col == 0 else 'pad', add)
        self.say('Press a key (Esc cancels)' if self.col == 0 else 'Press a button or stick (Esc cancels)')

    def clear(self):
        kind, key, _ = self.rows()[self.row]
        if kind != 'bind': self.sound(3); return
        if key == 'menu' and self.col == 0 and len(self.c.keys.get('menu', [])) <= 1:
            self.say('Menu shortcut keeps one key'); self.sound(3); return
        self.set_binds(key, self.col == 0, []); self.say('Cleared'); self.sound(5)

    def to_canvas(self, pos):
        r = self.g.ui_rect(); w = getattr(self, '_wide', None)
        whole = w is not None and w.get_width() > VW and self.g.settings.get('true_widescreen') and self.ra_win is None
        pos = VF.unbend(pos, self.g.view_rect() if whole else r, self.g.settings)   # (CRT, Curved Screen: as present draws it)
        if not r.collidepoint(pos): return None
        return (int((pos[0] - r.x) * VW // r.w), int((pos[1] - r.y) * VH // r.h))

    def pad_acts(self, e):
        """The actions a controller event is bound to (Controls)."""
        tok = Controls.token_from_event(e)
        acts = {a for a, lst in self.c.pad.items() if tok in lst} if tok else set()
        return acts or ({'item'} if tok == 'button:1' else acts)   # (Circle / B goes back even when no action has it: user 2026-12-26)

    def pad_confirm(self):
        """Cross (as bound) confirms, Triangle / Circle (as bound) go back."""
        return 'jump', {'dash', 'item'}

    def handle(self, e):
        """Takes every event while the page is open."""
        if not self.open: return False
        if self.writing() or (e.type == pygame.KEYDOWN and e.key in self.PAGE_KEYS and not (e.key == pygame.K_TAB and self.key_is(e.key, 'menu'))) or self.pad_acts(e) & self.PAGE_ACTS:
            self.menu_wait = pygame.time.get_ticks() + 50
        self.settle()                                     # rows come and go (Load delay)
        if e.type == pygame.KEYUP: self.ignore.discard(e.key)
        if e.type == pygame.KEYDOWN and e.key in self.ignore: return True
        if self.quit_ask: return self.quit_handle(e)
        if self.ra_win is not None: return self.ra_win.handle(e)
        if self.capture is not None:
            action, kind, add = self.capture
            if e.type == pygame.KEYDOWN:
                if e.key == pygame.K_ESCAPE: self.capture = None; self.say('Cancelled'); self.sound(3); return True
                if kind == 'key':
                    name = pygame.key.name(e.key)
                    lst = self.bind_list(action, True)
                    self.set_binds(action, True, lst + [name] if add and name not in lst else [name])
                    self.capture = None; self.say(', '.join(key_label(t) for t in self.bind_list(action, True))); self.sound(2)
                return True
            if kind == 'pad':
                tok = Controls.token_from_event(e)
                if tok:
                    lst = self.bind_list(action, False)
                    self.set_binds(action, False, lst + [tok] if add and tok not in lst else [tok])
                    self.capture = None; self.say(', '.join(self.pad_label(t) for t in self.bind_list(action, False))); self.sound(2)
            return True
        if e.type == pygame.KEYDOWN:
            k = self.page_key(e.key)
            if k in (pygame.K_0, pygame.K_KP0) and e.mod & pygame.KMOD_CTRL:
                self.show_clip_mods(); self.sound(1)
            elif k == pygame.K_ESCAPE or k == pygame.K_F5 or pygame.key.name(k) in self.c.keys.get('dash', []): self.close()   # (Triangle's keys)
            elif k == pygame.K_UP: self.move(dy=-1)
            elif k == pygame.K_DOWN: self.move(dy=1)
            elif k == pygame.K_LEFT: self.move(dx=-1)
            elif k == pygame.K_RIGHT: self.move(dx=1)
            elif k == pygame.K_TAB and self.key_is(k, 'menu'): pass            # (the menu shortcut: menu_key puts the page away)
            elif k == pygame.K_TAB: self.switch_tab(-1 if e.mod & pygame.KMOD_SHIFT else 1)
            elif k in (pygame.K_q, pygame.K_PAGEUP) or self.key_is(k, 'l1', 'l2'): self.switch_tab(-1)     # (L1 / R1 and L2 / R2 as bound, keys and pad: user 2026-12-25)
            elif k in (pygame.K_e, pygame.K_PAGEDOWN) or self.key_is(k, 'r1', 'r2'): self.switch_tab(1)
            elif k in (pygame.K_RETURN, pygame.K_KP_ENTER, pygame.K_SPACE, pygame.K_z) or self.key_is(k, 'jump'): self.activate()   # (Cross as bound)
            elif k == pygame.K_INSERT and self.rows()[self.row][0] == 'bind':
                self.start_capture(self.rows()[self.row][1], add=True); self.sound(2)
            elif k == pygame.K_BACKSPACE and pygame.key.name(k) in self.c.keys.get('menu', []): pass   # (menu_key)
            elif k in (pygame.K_DELETE, pygame.K_BACKSPACE): self.clear()
            elif pygame.key.name(k) in self.c.keys.get('item', []): self.close()   # Item's keys back out (after the page's own keys)
        elif e.type == pygame.JOYAXISMOTION:                   # a stick bound to a direction: held repeats (tick)
            d = 1 if e.value > 0.6 else -1 if e.value < -0.6 else 0
            if d and self.c.at_rest_end(e): d = 0              # (a pedal / throttle back at its rest)
            src = (getattr(e, 'instance_id', None), e.axis)    # (that pad's own stick: another pad's centred stick does not stop it)
            act = next((a for a in DIRS if f'axis:{e.axis}:{"+" if d > 0 else "-"}' in self.c.pad.get(a, ())), None) if d else None
            tab = next((n for a, n in (('l1', -1), ('l2', -1), ('r1', 1), ('r2', 1)) if f'axis:{e.axis}:{"+" if d > 0 else "-"}' in self.c.pad.get(a, ())), 0) if d else 0
            if tab and not act:                                # (a trigger: one tab a pull)
                if src not in self.pulled: self.pulled.add(src); self.switch_tab(tab)
            elif not tab and abs(e.value - 0.6) > 0.1: self.pulled.discard(src)   # (let go: well below the pull)
            if act:
                v = DIRS[act]
                if v != self.stick_dir:
                    self.stick_dir = v; self.stick_axis = src; self.stick_t = pygame.time.get_ticks() + 260
                    self.move(dy=v[1]) if v[1] else self.move(dx=v[0])
            elif not d and self.stick_dir != (0, 0) and getattr(self, 'stick_axis', None) == src:
                self.stick_dir = (0, 0)
        elif e.type in (pygame.JOYBUTTONDOWN, pygame.JOYHATMOTION):   # the pad as bound in Controls
            acts = self.pad_acts(e); ok, back = self.pad_confirm()
            d = next((DIRS[a] for a in DIRS if a in acts), None)
            if d: self.move(dy=d[1]) if d[1] else self.move(dx=d[0])
            elif acts & back or 'start' in acts: self.close()
            elif ok in acts: self.activate()
            elif acts & {'l1', 'l2'}: self.switch_tab(-1)
            elif acts & {'r1', 'r2'}: self.switch_tab(1)
            elif 'attack' in acts: self.clear()
        elif e.type == pygame.MOUSEMOTION:
            pos = self.to_canvas(e.pos); self.hover = self.hit(pos) if pos else None
        elif e.type == pygame.MOUSEBUTTONDOWN:
            if e.button in (4, 5): self.move(dy=-1 if e.button == 4 else 1); return True
            pos = self.to_canvas(e.pos)
            h = self.hit(pos) if pos else None
            if h is None: return True
            if h[0] == 'tab':
                if h[1] != self.tab: self.switch_tab(h[1] - self.tab)
            elif h[0] == 'row':
                if h[1] >= len(self.rows()) or self.rows()[h[1]][0] == 'head': return True          # a row that has just gone (Load delay)
                if h[1] != self.row: self.row = h[1]; self.sound(1)
                if len(h) > 2 and h[2] != self.col: self.col = h[2]
                if e.button == 3: self.clear()
                else:
                    kind = self.rows()[self.row][0]
                    if kind in ('int', 'choice'): self.move(dx=-1 if (len(h) > 3 and h[3] < 0) else 1)
                    else: self.activate()
        elif e.type == pygame.MOUSEWHEEL:
            self.move(dy=-e.y)
        return True

    def tick(self):
        """Held stick repeats like held keys; a changed window size is applied."""
        if self.display_at is not None and pygame.time.get_ticks() >= self.display_at: self.apply_display()
        if self.stick_dir != (0, 0) and pygame.time.get_ticks() >= self.stick_t:
            self.stick_t = pygame.time.get_ticks() + 55
            self.move(dy=self.stick_dir[1]) if self.stick_dir[1] else self.move(dx=self.stick_dir[0])

    def hit(self, pos):
        for r, what in self._rects:
            if r.collidepoint(pos): return what
        return None

    # ---------------------------------------------------------------- the game's art
    def parchment(self, w, h):
        """The message scroll (288 x 56) stretched to w x h: its rolled ends and edges kept, the
        middle repeated."""
        k = (w, h)
        if k in self._parch: return self._parch[k]
        src = self.g.inventory_ui.window(0x8009EE24)
        out = pygame.Surface((w, h), pygame.SRCALPHA)
        if src is None:
            out.fill((150, 150, 120)); self._parch[k] = out; return out
        SW, SH = src.get_size(); E = 16; MW, MH = SW - 2 * E, SH - 2 * E
        def cols():
            x = 0
            yield (0, 0, E)
            x = E
            while x < w - E:
                n = min(MW, w - E - x); yield (x, E, n); x += n
            yield (w - E, SW - E, E)
        rows = [(0, 0, E)]
        y = E
        while y < h - E:
            n = min(MH, h - E - y); rows.append((y, E, n)); y += n
        rows.append((h - E, SH - E, E))
        for dy, sy, hh in rows:
            for dx, sx, ww in cols():
                out.blit(src, (dx, dy), (sx, sy, ww, hh))
        self._parch[k] = out
        return out

    PLATE_END = 13          # the name plate's rolled ends (columns 0-12 and 99-111 of the 112 px art)

    def plate(self, dim, w=112, ends=False):
        """The tab name plate at width w. ends=True (four tabs) keeps the rolled ends at native size
        and scales only the light middle; otherwise the whole image is scaled."""
        k = ('plate', dim, w, ends)
        if k not in self._parch:
            src = self.g.inventory_ui.window(0x800A7724)
            s = src.copy() if src is not None else pygame.Surface((112, 32), pygame.SRCALPHA)
            if dim: s.fill((150, 150, 150), special_flags=pygame.BLEND_RGB_MULT)
            SW, SH = s.get_size(); E = self.PLATE_END
            if ends and w != SW and w > 2 * E:
                out = pygame.Surface((w, SH), pygame.SRCALPHA)
                out.blit(s, (0, 0), (0, 0, E, SH))
                out.blit(pygame.transform.scale(s.subsurface((E, 0, SW - 2 * E, SH)), (w - 2 * E, SH)), (E, 0))
                out.blit(s, (w - E, 0), (SW - E, 0, E, SH))
                s = out
            elif w != SW: s = pygame.transform.scale(s, (w, SH))
            self._parch[k] = s
        return self._parch[k]

    def tab_layout(self, tabs):
        """[(x, width)] of each tab plate. Three tabs: 112 px plates every 96 px. Four tabs: each plate
        sized to its name (native rolled ends + name + 4 px each side), overlapping only at the rolled
        ends so the whole row fits the 8..320 px span."""
        if len(tabs) <= 3: return [(8 + 96 * i, 112) for i in range(len(tabs))]
        gf = self.g.game_font; E = self.PLATE_END
        ws = [(gf.width(self.tr(n)) if gf.ok else 60) + 8 + 2 * E for n in tabs]
        ov = max(0, -(-(sum(ws) - (VW - 8)) // (len(ws) - 1)))   # ceil: the overlap between plates
        out = []; x = 8
        for w in ws: out.append((x, w)); x += w - ov
        return out

    def glove(self, v, x, y):
        """The menu's pointing glove at (x, y), bobbing like 0x80052070 / 0x800521D0."""
        from engine import rodata as R
        sh = self.g.inventory_ui.sheet_us(0)
        if sh is None: return
        f = (self.glove_t // 10) % 4; y -= 6              # its point level with the top half of the text
        v.blit(sh, (x + R.s32(0x800AA130 + 4 * f), y + R.s32(0x800AA140 + 4 * f)), (176 + 16 * f, 160, 16, 16))

    def draw_quit(self, screen, v):
        """Esc's question on a parchment: Quit the game?  Yes / No, the glove on the choice."""
        gf = self.g.game_font
        w, h = 160, 56; x, y = (VW - w) // 2, (VH - h) // 2
        v.blit(self.parchment(w, h), (x, y))
        q = self.tr('Quit the game?')
        if gf.ok: self.text(v, q, x + (w - gf.width(q)) // 2, y + 12)
        for i, (word, yes) in enumerate((('Yes', True), ('No', False))):
            wx = x + 40 + i * 64; wy = y + 32
            self.text(v, word, wx, wy)
            ww = gf.width(self.tr(word)) if gf.ok else 24
            self._rects.append((pygame.Rect(wx - 4, wy - 2, 48, 14), ('quit', yes)))
            if yes == self.quit_yes: self.glove(v, wx + ww + 4, wy)   # the cursor right of its word
        self.present(screen, v)

    def tr(self, s):
        """Options > Language: French / German / Italian / Spanish words (options_text.py); else English."""
        from options_text import tr
        return tr(getattr(self.g, 'lang', 'us'), s)

    def text(self, v, s, x, y, width=None):
        gf = self.g.game_font
        if not gf.ok: return
        s = self.tr(s)
        if width is not None:
            while s and gf.width(s) > width: s = s[:-1]
        gf.draw(v, s, x, y)

    # ---------------------------------------------------------------- drawing
    def present(self, screen, v):
        """The page to the window; in True Widescreen the paused wide frame stays at the sides (user 2026-12-20)."""
        w = getattr(self, '_wide', None); E = (w.get_width() - VW) // 2 if w is not None else 0
        screen.fill((0, 0, 0))
        if E > 0 and self.g.settings.get('true_widescreen'):
            out = w.copy(); sh = pygame.Surface(out.get_size(), pygame.SRCALPHA); sh.fill((0, 0, 0, 200)); out.blit(sh, (0, 0)); out.blit(v, (E, 0))
            dst = self.g.view_rect(); screen.blit(VF.upscale(out, dst.size, self.g.settings), dst.topleft); return
        dst = self.g.ui_rect(screen)
        screen.blit(VF.upscale(v, dst.size, self.g.settings), dst.topleft)

    def draw(self, screen, backdrop):
        """screen: the window; backdrop: the paused game frame (320 x 240)."""
        if backdrop.get_width() > VW: self._wide = backdrop; backdrop = backdrop.subsurface(((backdrop.get_width() - VW) // 2, 0, VW, VH))
        else: self._wide = None
        self.tick(); self.glove_t += 1
        screen = self.g.screen                          # (tick may have made a new window)
        v = self.canvas; gf = self.g.game_font
        v.blit(backdrop, (0, 0))
        shade = pygame.Surface((VW, VH), pygame.SRCALPHA); shade.fill((0, 0, 0, 200)); v.blit(shade, (0, 0))
        self._rects = []
        if self.quit_ask: return self.draw_quit(screen, v)
        if self.ra_win is not None: return self.ra_win.draw(screen, v)
        tabs = self.tabs(); self.tab = min(self.tab, len(tabs) - 1)
        lay = self.tab_layout(tabs); four = len(tabs) > 3
        order = [i for i in range(len(tabs)) if i != self.tab] + [self.tab]   # tabs: the chosen one on top
        for i in order:
            x, pw = lay[i]; pl = self.plate(i != self.tab, pw, four); name = tabs[i]
            v.blit(pl, (x, 4))
            if gf.ok: self.text(v, name, x + (pw - gf.width(self.tr(name))) // 2, 4 + 8)
        for i in range(len(tabs)):
            x, pw = lay[i]
            self._rects.append((pygame.Rect(x, 4, lay[i + 1][0] - x if i < len(tabs) - 1 else pw, 32), ('tab', i)))
        v.blit(self.parchment(PANEL.w, PANEL.h), PANEL.topleft)
        rows = self.settle(); bad = self.conflicts()             # (Load delay comes and goes with Custom)
        LX, CX = 40, 172                  # labels / the binding column; the glove sits 20 px before either
        if self.tab not in (0, 3) and gf.ok:   # Options / Mods: labels further left, the glove just after the
            LX = 22                       # longest name, the values right after it (room for long values)
            GX = LX + max(gf.width(self.tr(r[2])) for r in rows if r[0] in ('int', 'choice', 'toggle')) + 2
        else:
            GX = CX - 28
        y0 = ROW_Y
        if self.tab == 3: LX = 22
        visible = (PANEL.bottom - 12 - y0) // ROW_H
        if self.row < self.scroll: self.scroll = self.row
        if self.row >= self.scroll + visible: self.scroll = self.row - visible + 1
        top = self.row                                    # (the title above the row in view with it)
        while top and rows[top - 1][0] == 'head': top -= 1
        if top < self.row and not rows[top][2]: top += 1  # (not the gap over it)
        self.scroll = max(0, min(self.scroll, top, max(0, len(rows) - visible)))
        for i in range(self.scroll, min(len(rows), self.scroll + visible)):
            kind, key, label = rows[i]; y = y0 + (i - self.scroll) * ROW_H
            rr = pygame.Rect(PANEL.x + 16, y, PANEL.w - 32, ROW_H)
            sel = i == self.row
            if kind == 'head':
                if gf.ok: __import__('frontend').heading(gf, v, self.tr(label), 22, PANEL.right - 24, y)
                continue
            if kind == 'bind':
                self.text(v, label, LX, y, CX - 22 - LX)
                ci = self.col; kk = 'k' if ci == 0 else 'p'
                toks = self.bind_list(key, ci == 0)
                names = [key_label(t) if ci == 0 else self.pad_label(t) for t in toks]
                txt = ', '.join(names)
                if gf.ok and gf.width(txt) > PANEL.right - 16 - CX and names: txt = names[0] + ' +'
                if self.capture is not None and sel: txt = '...'
                elif not txt: txt = '-'
                if (key, kk) in bad: txt = '!' + txt
                if ci == 1 and toks and txt != '...' and self.pad_style():
                    if txt[0] == '!': self.text(v, '!', CX, y)
                    self.icons_row(v, toks, CX + (8 if txt[0] == '!' else 0), y, PANEL.right - 16)
                else: self.text(v, txt, CX, y, PANEL.right - 16 - CX)
                if sel: self.glove(v, CX - 20, y)
            else:
                self.text(v, label, LX, y)
                gx = GX if (key != 'sr_preset' and kind != 'steam') or not gf.ok else LX + gf.width(self.tr(label)) + 4   # (the preset's name: all the room)
                if sel: self.glove(v, gx, y)                   # after the names, before the value
                if kind in ('int', 'choice', 'toggle'):
                    vx = gx + 20; val = self.value_text(key)
                    if kind in ('int', 'choice'):
                        self.text(v, '<', vx, y); self.text(v, val, vx + 10, y, PANEL.right - 24 - vx)
                        rx = vx + 10 + (gf.width(self.tr(val)) if gf.ok else 40) + 3
                        self.text(v, '>', rx, y)
                        self._rects.append((pygame.Rect(vx - 4, y, 14, ROW_H), ('row', i, self.col, -1)))
                        self._rects.append((pygame.Rect(rx - 2, y, 14, ROW_H), ('row', i, self.col, 1)))
                    else:
                        self.text(v, val, vx + 10, y)
                if kind == 'update': self.text(v, __import__('version').GAME, gx + 30, y)   # (the version played)
            self._rects.append((rr, ('row', i)))
        sh8 = self.g.inventory_ui.sheet_us(8)
        if sh8 is not None and self.scroll + visible < len(rows):              # more below: the "more" marker
            v.blit(sh8, (PANEL.centerx - 8, PANEL.bottom - 18), (176 + 16 * ((self.glove_t // 10) % 4), 56, 16, 16))
        if sh8 is not None and self.scroll > 0:
            up = pygame.Surface((16, 16), pygame.SRCALPHA); up.blit(sh8, (0, 0), (176, 56, 16, 16))
            v.blit(pygame.transform.flip(up, False, True), (PANEL.right - 40, PANEL.y + 2))
        recent = self.msg and pygame.time.get_ticks() - self.msg_t < 4000
        up = __import__('updater').text() if self.tab == 1 else ''
        strip = FOOT2 if rows[self.row][1] in ABOUT and not up and not recent else FOOT
        v.blit(self.parchment(strip.w, strip.h), strip.topleft)
        if up.startswith('Downloading '): up = self.tr('Downloading') + up[11:]     # (the word in the language, then i / n)
        if up: help_ = up                                 # (Update Game: its progress, then its result)
        elif recent: help_ = self.msg
        elif rows[self.row][1] == 'ws_room_centre':
            help_ = 'Turn this off if the camera jumps' if self.g.settings['ws_room_centre'] else 'Centers certain areas when not centered'
        elif rows[self.row][1] in ABOUT: help_ = ABOUT[rows[self.row][1]]
        elif rows[self.row][1] == 'pad_icons':            # (which controller the row is about)
            j = self.c.used_pad(); help_ = j.get_name() if j is not None else 'No controller connected'
        elif self.col == 1 and self.pad_style() and rows[self.row][1] != 'sr_preset' and gf.ok: help_ = ''; self.pad_help(v, FOOT.x + 16, FOOT.y + 8)
        elif self.tab == 0: help_ = 'Enter bind  Del clear'
        elif self.tab == 3 and rows[self.row][1] == 'sr_preset': help_ = self.value_text('sr_preset')   # the whole name
        elif self.tab == 3: help_ = 'Enter do / bind  Del clear'
        else: help_ = 'Left / Right change    Esc back'
        lines = self.tr(help_).split('\n')                # (one line, or two)
        for i, s in enumerate(lines):
            x, y = strip.x + 16, strip.y + (4 + 14 * i if strip is FOOT2 else 8 - 6 * (len(lines) - 1) + 14 * i)
            for k, part in enumerate(re.split(r'\{(\w+)\}', s) if strip is FOOT2 else [s]):   # (words, then a button, then words ...)
                if k % 2: x = self.bound(v, part, x, y)
                elif part: self.text(v, part, x, y, strip.right - 16 - x); x += gf.width(part) if gf.ok else 0
        self.present(screen, v)

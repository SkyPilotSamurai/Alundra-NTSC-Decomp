"""ARCHIPELAGO's yaml menu: the apworld's options (Options.py) as menu rows, and the player yaml they make.
A row: (label, yaml key, values shown, values written); a count row: (label, yaml key, default, most)."""
import json
from home import HOME

STATE = HOME / 'seeds' / 'ap_yaml.json'
import seedgen

# The Randomizer menu's seed options (seedgen.TABS), keyed 'rs:<flag>': every row but its buttons, Crowd Control (never
# in Archipelago), the Seeds tab's player settings, and the rows Archipelago's own logic and item pool decide.
AP_FIXED = ('lake-shrine', 'outer-shrine', 'doors', 'preset', 'progressive', 'remove-armor', 'money-drops', 'dream-priority', 'full-preset', 'armor-preset', 'enemy-preset', 'buff-preset', 'item-preset', 'shop-preset', 'drops-preset', 'life-preset')


def _rs(flag, shown_, passed): return tuple(str(v).lower() if v is not None else 'preset' for v in (passed or shown_))


def _rs_rows(rows):
    return tuple((label, 'rs:' + flag, shown_, _rs(flag, shown_, passed), seedgen.DEFAULTS.get(flag, 0)) for label, flag, shown_, passed in rows
                 if not flag.startswith('action:') and flag not in AP_FIXED)


_SG = dict(seedgen.TABS)
GAME_ROWS = (('Accessibility', 'accessibility', ('Full', 'Minimal'), ('full', 'minimal')),
             ('Death Link', 'death_link', ('Off', 'On'), ('false', 'true'))) + _rs_rows(_SG['Game'])


def _counts(*rows):
    return tuple((label, label.lower().replace("'", '').replace(' ', '_') + '_count', default, most) for label, default, most in rows)


ALL_TABS = (       # (every row, as the yaml writes them; the menu: TABS and PAGES)
    ('Game', GAME_ROWS + (('Armor strength', 'rs:armor-strength', ('Full', 'Half', 'Quarter'), ('full', 'half', 'quarter'), 0),)),   # (set by the Armor preset; no menu row)
    ('Enemies', _rs_rows(_SG['Enemies'])), ('Item', _rs_rows(_SG['Item'])), ('Dreams', _rs_rows(_SG['Dreams'])), ('Costs', _rs_rows(seedgen.COST_ROWS)),
    ('Items', _counts(('Life Vessel', 40, 100), ('Magic Seed', 4, 20), ('Herbs', 30, 100), ('Strength Tonic', 5, 100), ('Strength Elixir', 5, 100),
                      ('Magic Elixir', 5, 100), ('Wonder Essence', 2, 100), ('Gilded Falcon', 80, 200), ('Gilder', 30, 100), ('Gilder 10', 0, 100),
                      ('Gilder 5', 0, 100), ('Gilder 1', 0, 100))),
    ('Gear', _counts(('Sword', 4, 20), ('Flail', 2, 20), ('Bow', 2, 20), ('Armor', 3, 20), ('Fire Wand', 2, 20), ('Ice Wand', 2, 20), ('Mining Bomb', 2, 20),
                     ('Long Boots', 2, 20), ('Merman Boots', 2, 20), ('Charm Boots', 1, 20), ('Boots', 5, 20), ('Sand Cape', 2, 20), ('Aqua Cape', 2, 20), ('Power Glove', 2, 20),
                     ('Spring Bean', 2, 20), ("Nava's Charm", 1, 20), ("Olga's Ring", 1, 20), ('Silver Armlet', 1, 20), ('Recovery Ring', 1, 20),
                     ('Earth Magic', 2, 20), ('Water Magic', 2, 20), ('Fire Magic', 2, 20), ('Wind Magic', 2, 20))),
    ('Keys', _counts(('Bouquet', 2, 20), ('Tree Gem', 2, 20), ('Secret Pass', 2, 20), ('Small Key', 2, 20), ('Broken Armor', 2, 20), ('Ruby Crest', 2, 20),
                     ('Sapphire Crest', 2, 20), ('Topaz Crest', 2, 20), ('Agate Crest', 2, 20), ('Garnet Crest', 2, 20), ('Emerald Crest', 2, 20), ('Diamond Crest', 2, 20))),
)
_ALL = dict(ALL_TABS)
_RS_KEYS = {r[1] for _, rows in ALL_TABS for r in rows if r[1].startswith('rs:')}
# The menu: four tabs as the Randomizer page's; item costs and item counts on their own pages, opened from the Item
# tab's rows as there (user 2026-12-19)
PAGES = {'page:costs': ('Item costs', _ALL['Costs']), 'page:counts': ('Item counts', _ALL['Items'] + _ALL['Gear'] + _ALL['Keys'])}
# The Preset tab (user 2026-12-20): the Randomizer menu's presets, picked at once, setting the rows here (keys 'ap:<group>',
# kept in ap_yaml.json, never in the yaml).  Only the fixed choices: no saved presets here; Archipelago decides armor in
# the pool and money drops, so No armor is left out.
AP_GROUPS = ('full', 'life', 'armor', 'item', 'shop', 'drops', 'enemy', 'buff')
AP_COUNTS = {'Life Vessel': 'life_vessel_count', 'Herbs': 'herbs_count', 'Strength Tonic': 'strength_tonic_count',
             'Strength Elixyr': 'strength_elixir_count', 'Wonder Essence': 'wonder_essence_count'}


def preset_names(g):
    names = list(seedgen.FULL_LEVELS) if g == 'full' else seedgen.group_names(g)
    return [n for n in names if n != 'No armor']


PRESET_ROWS = tuple((f'{g.capitalize()} preset', f'ap:{g}', tuple(preset_names(g)), tuple(preset_names(g)), 0) for g in AP_GROUPS)
_COUNT_ROW = {r[1]: r for r in _ALL['Items']}


def _applied(g, v):
    """The values with group g's chosen preset applied (a copy)."""
    v = dict(v); o = {**seedgen.DEFAULTS, **rs_options(v), 'enemies-order': 1}
    names = preset_names(g); name = names[v.get(f'ap:{g}', 0) % len(names)]
    subs = seedgen.FULL_GROUPS if g == 'full' else (g,)
    level = seedgen.FULL_LEVELS[name] if g == 'full' else {g: name}
    for sub in subs:
        choice = level.get(sub, 'Default')
        if choice not in preset_names(sub): choice = 'Default'
        o[f'{sub}-preset'] = seedgen.group_names(sub).index(choice); seedgen.group_load(sub, o)
        if g == 'full': v[f'ap:{sub}'] = preset_names(sub).index(choice)
        for k in seedgen.group_keys(sub, o):
            if k.startswith('pool:'):
                item = k[5:]
                if item in AP_COUNTS:
                    key = AP_COUNTS[item]; i = o.get(k, 0)
                    v[key] = _COUNT_ROW[key][2] if not i else i - 1       # (Preset: the yaml's default count)
            elif ('rs:' + k) in _RS_KEYS: v['rs:' + k] = o.get(k, seedgen.DEFAULTS.get(k, 0))
    return v


# Item > Key items preset (user 2026-12-20): the gear and key item counts - Archipelago's own defaults (not a flat
# multiple: some are 1, most 2), or one, two or three of each (an upgrade: each of its tiers).
KEY_NAMES = ('Arch default', '1x', '3x')
KEY_MULT = (0, 1, 3)
KEY_TIERS = {'sword_count': 4, 'flail_count': 2, 'bow_count': 2, 'armor_count': 3, 'earth_magic_count': 2, 'water_magic_count': 2,
             'fire_magic_count': 2, 'wind_magic_count': 2, 'boots_count': 3}
BOOT_KEYS = ('long_boots_count', 'merman_boots_count', 'charm_boots_count')
KEYS_ROW = ('Key items preset', 'ap:keys', KEY_NAMES, KEY_NAMES, 0)


def _keys_applied(v):
    v = dict(v); n = KEY_MULT[v.get('ap:keys', 0) % len(KEY_NAMES)]
    for _, key, dflt, most in _ALL['Gear'] + _ALL['Keys']:
        t = KEY_TIERS.get(key, 1)                    # (Arch's own unmultiplied counts are never changed)
        v[key] = dflt if n == 0 or dflt <= t else min(most, t * n)
    return v


def apply_preset(g, v): v.update(_keys_applied(v) if g == 'keys' else _applied(g, v))


def preset_custom(g, v):
    """True when the rows were changed by hand since the preset was picked."""
    t = _keys_applied(v) if g == 'keys' else _applied(g, v); idle = ()
    if g in ('buff', 'full'):
        n = lambda d: d.get('rs:random-stats', seedgen.DEFAULTS.get('random-stats', 0))
        idle = {'rs:' + k for k in seedgen.buff_idle(n(t), n(v))}
    return any(t[k] != v.get(k, t[k]) for k in t if not k.startswith('ap:') and k not in idle)


def follow(key, v):
    """A row of the Enemies tab or Shop Restock changed: the Enemy / Buff / Shop preset these rows now make (seedgen.group_follow)."""
    for g in ('enemy', 'buff', 'shop'):
        if key[3:] not in seedgen.group_keys(g): continue
        for i in range(len(preset_names(g))):
            if not preset_custom(g, {**v, f'ap:{g}': i}): v[f'ap:{g}'] = i; break


HEAD = 'head:'                                           # (a section heading: not picked, no value)
INSTALL = 'do:apworld'                                   # (a button: copies alundra.apworld into the Archipelago folder picked)
PAGE_OF = {'action:costs': 'page:costs', 'action:counts': 'page:counts'}
_PAGE_ROWS = {'page:costs': ('Edit item costs', 'page:costs', ('',), ('',), 0), 'page:counts': ('Edit item counts', 'page:counts', ('',), ('',), 0)}


def _head(title): return (title, HEAD + title.lower(), ('',), ('',), 0)
_GAP = ('', HEAD + 'gap', ('',), ('',), 0)


def _sectioned(tab, keyed):
    """The Randomizer menu's tab in its sections (its headings), with this menu's rows; a section left empty is dropped."""
    out, pend = [], None
    for r in dict(seedgen.TABS)[tab]:
        f = r[1]
        if f.startswith('action:head:'):
            if not f.startswith('action:head:gap'): pend = r[0]
            continue
        row = keyed.get(PAGE_OF.get(f, 'ap:' + f[:-7] if f.endswith('-preset') else 'rs:' + f))
        if row is None: continue
        if pend is not None: out += ([_GAP] if out else []) + [_head(pend)]; pend = None
        out.append(row)
    return tuple(out)


def _keyed(*rows): return {r[1]: r for r in rows}


TABS = (('Game', (_head('Archipelago'), ('Install apworld', INSTALL, ('',), ('',), 0)) + GAME_ROWS[:2] + (_GAP,)
                 + _sectioned('Game', _keyed(*GAME_ROWS[2:], *PRESET_ROWS)) + (KEYS_ROW,)),
        ('Enemies', _sectioned('Enemies', _keyed(*_ALL['Enemies']))),
        ('Item', _sectioned('Item', _keyed(*_ALL['Item'], *_PAGE_ROWS.values()))),
        ('Dreams', _sectioned('Dreams', _keyed(*_ALL['Dreams']))),
        ('Online', (_head('Online'),)))   # (user 2026-12-22: its rows the Randomizer menu's Online tab - frontend's child)
ABOUT = {'action:cc-menu': seedgen.ABOUT['action:cc-menu'], 'action:mw-menu': seedgen.ABOUT['action:mw-menu'], 'ap:full': 'Every preset at once, harder each step.', 'ap:keys': 'Gear and key item counts.', 'ap:life': 'Starting HP, Life Vessels, healing.', 'ap:armor': 'Armor strength.', 'ap:item': 'Healing items in the pool.', 'ap:shop': 'Which shop items restock.', 'ap:drops': 'Healing and magic drops.', 'ap:enemy': 'How enemies are randomized.', INSTALL: 'Installs the apworld into Archipelago.', 'ap:buff': 'Random stats and their settings.', 'page:costs': 'Each item\'s shop price.', 'page:counts': 'How many of each item are in the pool.', 'accessibility': 'Full: every location can be reached.', 'death_link': 'On: deaths are shared with others.'}


def about(row, v):
    if row[1].startswith(HEAD): return ''
    g = row[1][3:] if row[1].startswith('ap:') else ''
    if g in seedgen.PRESET_ABOUT:
        t = seedgen.PRESET_ABOUT[g].get(row[2][v.get(row[1], 0) % len(row[2])])
        if t: return t
    if row[1].startswith('rs:'):
        f = row[1][3:]
        return 'Its shop price (Preset: the prices row).' if f.startswith('cost:') else seedgen.about(f, {**seedgen.DEFAULTS, **rs_options(v)})
    return ABOUT.get(row[1], f'How many in the item pool (0 to {row[3]}).')


def install_apworld():
    """Asks for the Archipelago folder and copies alundra.apworld into its custom_worlds (lib/worlds on older
    Archipelago).  Returns the line shown below the rows."""
    import shutil, sys
    from pathlib import Path
    import tkinter as tk
    from tkinter import filedialog
    src = next((p for p in (Path(sys.executable).parent / 'alundra.apworld', HOME / 'alundra.apworld') if p.exists()), None)
    if src is None: return 'alundra.apworld is missing.'
    r = tk.Tk(); r.withdraw()
    d = filedialog.askdirectory(title='Pick your Archipelago folder', parent=r); r.destroy()
    if not d: return 'Not installed.'
    d = Path(d); dest = d / 'custom_worlds'
    if d.name.lower() == 'custom_worlds': d, dest = d.parent, d          # (custom_worlds itself picked: copied there, user 2026-12-20)
    if not dest.is_dir() and (d / 'lib' / 'worlds').is_dir(): dest = d / 'lib' / 'worlds'
    if not (d / 'custom_worlds').is_dir() and not (d / 'lib').is_dir() and not any(d.glob('Archipelago*')): return 'That is not an Archipelago folder.'
    try: dest.mkdir(exist_ok=True); shutil.copy2(src, dest / 'alundra.apworld')
    except OSError as e: return f'Could not install: {e.strerror}.'
    return f'Installed to {dest.name}.'


def rs_options(v):
    """The menu's rs: values as the Randomizer menu's options (seedgen's flag: index)."""
    return {k[3:]: i for k, i in v.items() if k.startswith('rs:')}


def shown(key, v):
    if key.startswith('rs:'): return seedgen.shown(key[3:], {**seedgen.DEFAULTS, **rs_options(v)})
    if key == 'boots_count' or key in BOOT_KEYS:       # (Progressive Boots: one count of upgrades in the three boots' place)
        return (key == 'boots_count') == seedgen.tiered_boots({**rs_options(v), 'progressive': 0})
    return True


def visible(rows, v):
    """rows shown with v: a heading left with no rows below it (and its gap) is dropped."""
    rows = [r for r in rows if shown(r[1], v)]; out = []
    for i, r in enumerate(rows):
        if r[1].startswith(HEAD) and not r[1].startswith(HEAD + 'gap'):
            nxt = next((x for x in rows[i + 1:] if not x[1].startswith(HEAD + 'gap')), None)
            if nxt is None or nxt[1].startswith(HEAD):
                if out and out[-1][1].startswith(HEAD + 'gap'): out.pop()
                continue
        if r[1].startswith(HEAD + 'gap') and not out: continue
        out.append(r)
    return out


def default(row):
    return row[2] if isinstance(row[2], int) else row[4] if len(row) > 4 else 0


def load():
    """{'values': {key: index or count}, 'name', 'path'}"""
    s = {'values': {}, 'name': 'Alundra', 'path': None}
    try: s.update(json.loads(STATE.read_text(encoding='utf-8')))
    except (OSError, ValueError): pass
    if 'ap:shop' in s['values']: follow('rs:shop-items', s['values'])      # (the old Shop preset only set prices)
    return s


# (user 2026-12-20: "Archipelago should be the same" as a shared seed: a patch applied locks the options to the ones its
#  yaml was made with, until Undo patch)
LOCKED_ABOUT = 'Set by the patch: Undo patch unlocks it.'


def _pick(row, w):
    """A yaml / randomizer_settings value as the row's index or count (None: not one of its values)."""
    if isinstance(row[2], int):
        try: return max(0, min(row[3], int(w)))
        except (TypeError, ValueError): return None
    w = str(w).lower(); same = {'true': ('yes', 'on', 'true'), 'false': ('no', 'off', 'false')}.get(w, (w,))
    return next((i for i, x in enumerate(row[3]) if str(x).lower() in same), None)


def from_settings(st):
    """A patch's settings.json as the menu's values: its yaml options and its randomizer_settings."""
    rs = st.get('randomizer') if isinstance(st.get('randomizer'), dict) else st.get('randomizer_settings') or {}
    out = {}
    for _, rows in ALL_TABS:
        for row in rows:
            w = rs.get(row[1][3:]) if row[1].startswith('rs:') else st.get(row[1])
            if w is None: continue
            i = _pick(row, w)
            if i is not None: out[row[1]] = i
    return out


def lock_patch(s, patch):
    """A patch applied: the options its yaml was made with (the player's kept to put back), locked."""
    st = seedgen.read_patch(patch)[2]
    if not s.get('patch'): s['unlocked'] = dict(s['values'])
    s['values'] = {**s['values'], **from_settings(st)}; s['patch'] = str(patch)


def unlock_patch(s):
    """Undo patch: the player's own options back, unlocked."""
    back = s.pop('unlocked', None); s.pop('patch', None)
    if isinstance(back, dict): s['values'] = back


def save(s):
    STATE.parent.mkdir(exist_ok=True); STATE.write_text(json.dumps(s), encoding='utf-8')


def text(s):
    out = ['# Alundra player settings, made by the game\'s Archipelago menu', 'name: ' + json.dumps(s['name'], ensure_ascii=False), 'game: Alundra', '', 'Alundra:']
    rs = []
    for tab, rows in ALL_TABS:
        if not rows[-1][1].startswith('rs:'): out.append(f'  # {tab}')
        for row in rows:
            if row[1].startswith('rs:'):
                if shown(row[1], s['values']): rs.append(f'    "{row[1][3:]}": "{row[3][s["values"].get(row[1], default(row)) % len(row[3])]}"')
                continue
            if row[1] == 'boots_count' and not shown(row[1], s['values']): continue
            v = s['values'].get(row[1], default(row))
            w = row[3][v % len(row[3])] if not isinstance(row[2], int) else v
            out.append(f'  {row[1]}: "{w}"' if w in ('yes', 'no', 'on', 'off') else f'  {row[1]}: {w}')   # (YAML reads those bare as true / false)
    out += ["  # The Randomizer menu's options (the game applies them from the patch)", '  randomizer_settings:' + ('' if rs else ' {}')] + rs
    return '\n'.join(out) + '\n'

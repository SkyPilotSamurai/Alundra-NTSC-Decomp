"""ARCHIPELAGO's yaml menu: the apworld's options (Options.py) as menu rows, and the player yaml they make.
A row: (label, yaml key, values shown, values written); a count row: (label, yaml key, default, most)."""
import json
from home import HOME

STATE = HOME / 'seeds' / 'ap_yaml.json'
import seedgen

# The Randomizer menu's seed options (seedgen.TABS), keyed 'rs:<flag>': every row but its buttons, Crowd Control (never
# in Archipelago), the Seeds tab's player settings, and the rows Archipelago's own logic and item pool decide.
AP_FIXED = ('mode', 'lake-shrine', 'doors', 'preset', 'progressive', 'remove-armor', 'money-drops')


def _rs(flag, shown_, passed): return tuple(str(v).lower() if v is not None else 'preset' for v in (passed or shown_))


def _rs_rows(rows):
    return tuple((label, 'rs:' + flag, shown_, _rs(flag, shown_, passed), seedgen.DEFAULTS.get(flag, 0)) for label, flag, shown_, passed in rows
                 if not flag.startswith('action:') and flag not in AP_FIXED)


_SG = dict(seedgen.TABS)
GAME_ROWS = (('Accessibility', 'accessibility', ('Full', 'Minimal'), ('full', 'minimal')),) + _rs_rows(_SG['Preset'])


def _counts(*rows):
    return tuple((label, label.lower().replace("'", '').replace(' ', '_') + '_count', default, most) for label, default, most in rows)


TABS = (
    ('Game', GAME_ROWS), ('Enemies', _rs_rows(_SG['Enemies'])), ('Item', _rs_rows(_SG['Item'])), ('Costs', _rs_rows(seedgen.COST_ROWS)),
    ('Items', _counts(('Life Vessel', 40, 100), ('Magic Seed', 4, 20), ('Herbs', 30, 100), ('Strength Tonic', 5, 100), ('Strength Elixir', 5, 100),
                      ('Magic Elixir', 5, 100), ('Wonder Essence', 2, 100), ('Gilded Falcon', 80, 200), ('Gilder', 30, 100), ('Gilder 10', 0, 100),
                      ('Gilder 5', 0, 100), ('Gilder 1', 0, 100))),
    ('Gear', _counts(('Sword', 4, 20), ('Flail', 2, 20), ('Bow', 2, 20), ('Armor', 3, 20), ('Fire Wand', 2, 20), ('Ice Wand', 2, 20), ('Mining Bomb', 2, 20),
                     ('Long Boots', 2, 20), ('Merman Boots', 2, 20), ('Charm Boots', 1, 20), ('Sand Cape', 2, 20), ('Aqua Cape', 2, 20), ('Power Glove', 2, 20),
                     ('Spring Bean', 2, 20), ("Nava's Charm", 1, 20), ("Olga's Ring", 1, 20), ('Silver Armlet', 1, 20), ('Recovery Ring', 1, 20),
                     ('Earth Magic', 2, 20), ('Water Magic', 2, 20), ('Fire Magic', 2, 20), ('Wind Magic', 2, 20))),
    ('Keys', _counts(('Bouquet', 2, 20), ('Tree Gem', 2, 20), ('Secret Pass', 2, 20), ('Small Key', 2, 20), ('Broken Armor', 2, 20), ('Ruby Crest', 2, 20),
                     ('Sapphire Crest', 2, 20), ('Topaz Crest', 2, 20), ('Agate Crest', 2, 20), ('Garnet Crest', 2, 20), ('Emerald Crest', 2, 20), ('Diamond Crest', 2, 20))),
)
ABOUT = {'accessibility': 'Full: every location can be reached.'}


def about(row, v):
    if row[1].startswith('rs:'):
        f = row[1][3:]
        return 'Its shop price (Preset: the prices row).' if f.startswith('cost:') else seedgen.about(f, {**seedgen.DEFAULTS, **rs_options(v)})
    return ABOUT.get(row[1], f'How many in the item pool (0 to {row[3]}).')


def rs_options(v):
    """The menu's rs: values as the Randomizer menu's options (seedgen's flag: index)."""
    return {k[3:]: i for k, i in v.items() if k.startswith('rs:')}


def shown(key, v):
    if key.startswith('rs:'): return seedgen.shown(key[3:], {**seedgen.DEFAULTS, **rs_options(v)})
    return True


def default(row):
    return row[2] if isinstance(row[2], int) else row[4] if len(row) > 4 else 0


def load():
    """{'values': {key: index or count}, 'name', 'path'}"""
    s = {'values': {}, 'name': 'Alundra', 'path': None}
    try: s.update(json.loads(STATE.read_text(encoding='utf-8')))
    except (OSError, ValueError): pass
    return s


def save(s):
    STATE.parent.mkdir(exist_ok=True); STATE.write_text(json.dumps(s), encoding='utf-8')


def text(s):
    out = ['# Alundra player settings, made by the game\'s Archipelago menu', f'name: {s["name"]}', 'game: Alundra', '', 'Alundra:']
    rs = []
    for tab, rows in TABS:
        if not rows[-1][1].startswith('rs:'): out.append(f'  # {tab}')
        for row in rows:
            if row[1].startswith('rs:'):
                if shown(row[1], s['values']): rs.append(f'    "{row[1][3:]}": "{row[3][s["values"].get(row[1], default(row)) % len(row[3])]}"')
                continue
            v = s['values'].get(row[1], default(row))
            w = row[3][v % len(row[3])] if not isinstance(row[2], int) else v
            out.append(f'  {row[1]}: "{w}"' if w in ('yes', 'no', 'on', 'off') else f'  {row[1]}: {w}')   # (YAML reads those bare as true / false)
    out += ["  # The Randomizer menu's options (the game applies them from the patch)", '  randomizer_settings:' + ('' if rs else ' {}')] + rs
    return '\n'.join(out) + '\n'

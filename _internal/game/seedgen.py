"""The RANDOMIZER page: a seed made from the exported game by _internal/randomizer (build_seed.py) into
seeds/<hash sentence>/assets (the changed files; everything else is a junction or link to assets/), and
what the randomizer's injected code does, as hooks for the engine.  Nothing here runs unless a seed is active.
Worker:  seedgen.py --worker <options.json>"""
import json, os, shutil, struct, subprocess, sys, threading, time, traceback
from pathlib import Path
from home import HOME, CODE

SEEDS = HOME / 'seeds'
TOOL = CODE.parent / 'randomizer' if (CODE.parent / 'randomizer').is_dir() else HOME / '_internal' / 'randomizer'
OPTIONS = SEEDS / 'options.json'
CURRENT = SEEDS / 'current.txt'
PROGRESS = SEEDS / 'progress.txt'
STOCK = HOME / 'assets'
NO_WINDOW = 0x08000000

active = None                                   # the running seed's seed.json, or None
root = None                                     # its folder
bridge = None                                   # ARCHIPELAGO: the running connector (apbridge.py)
cc = None                                       # CROWD CONTROL: the running CC script (ccbridge.py)
autosave = False                                # Seeds > Auto save: a background save at each room entry (Game.auto_save)
mw = None                                       # MULTIWORLD: the room connection (mwbridge.py)


BROKEN_PRESETS = {'archB', 'archC', 'archD'}     # (the randomizer stops on them: more fixed Gilded Falcons than the pool, no solution)
USER_PRESETS = SEEDS / 'presets'                 # the player's own: <name>.json (a randomizer preset) + <name>.menu (every menu setting)


def preset_names():
    shipped = sorted((p.stem for p in (TOOL / 'presets').glob('*.json') if p.stem not in BROKEN_PRESETS), key=lambda s: (s != 'default', s.lower()))
    own = sorted((p.stem for p in USER_PRESETS.glob('*.json') if (USER_PRESETS / f'{p.stem}.menu').exists()), key=str.lower) if USER_PRESETS.is_dir() else []
    return shipped + [n for n in own if n not in shipped]


def is_user_preset(name): return name != 'default' and (USER_PRESETS / f'{name}.menu').exists()   # (Default is never deleted or saved over)


RETIRED_PRESETS = {   # (user 2026-11-08: the build ships Default only) name: sha256 (first 32 hex, CRLF read as LF) of the file once shipped
    '10hp': 'ecf8e3ce805187118f3d5e450c4f30e3', '10hpB': 'ecf8e3ce805187118f3d5e450c4f30e3', '1hp+': '805d977d9ea41cbfc48f6238085a711b',
    '1hp': 'c50314d8589b6a4c4bf74aff61409423', '5hp': '6ea2d01d2f344bceb9aed6c2fd212cba', 'arch': '0aa56d54f8a1ccedf794adfde2d4e69b',
    'archB': '4d72e0689e2a8662e14ca6a17831921f', 'archC': 'fc66078594e1bc206e3b4e6e79ee6e4f', 'archD': '7e6c57a3984af26f36c3eecd367ba2db',
    'bingo': '0491a6911a289eb1864222e7ed836f81', 'cc': '2dd4af598cd511324089904ade47f8a7', 'mw': 'a2d0eb0d6d01abd66a290ed6f4554703',
    'sky': '6a705aedc27c4f132f9d179ba388a4c1', 'skynew': 'd8cf1ab14a32eac8ddaea1609cfa27d5', 'spellcaster': '07b40ba758f1b94efdc9e1d222c4831a',
    'vessalless': 'aacbe18a5564c72d64f1a7f87c6adc0c'}


def remove_retired_presets():
    """An older build's shipped presets left in randomizer/presets: deleted when both the name and the data are that
    file's (a file of the same name with other data stays).  Default is never touched."""
    import hashlib
    for name, digest in RETIRED_PRESETS.items():
        p = TOOL / 'presets' / f'{name}.json'
        try:
            if p.is_file() and hashlib.sha256(p.read_bytes().replace(b'\r\n', b'\n')).hexdigest()[:32] == digest: p.unlink()
        except OSError: pass


remove_retired_presets()
PRESETS = preset_names()

def _counts(*values): return ('Preset',) + tuple(str(v) for v in values), (None,) + values
SMALL = tuple(range(11)); BIG = tuple(range(101)); HUGE = tuple(range(201))   # (counts by 1: user 2026-11-10)
_OLD_BIG = SMALL + tuple(range(15, 101, 5)); _OLD_HUGE = _OLD_BIG + tuple(range(110, 201, 10))   # (steps_order: saved choices)
# the preset's own value unless set: (pool item, label, counts); the upgrades count a slot's tiers, first to last
POOL = (('Life Vessel', 'Life Vessels', BIG), ('Magic Seed', 'Magic Seeds', tuple(range(21))), ('Gilded Falcon', 'Gilded Falcons', HUGE),
        ('Herbs', 'Herbs', BIG), ('Strength Tonic', 'Strength Tonics', BIG), ('Strength Elixyr', 'Strength Elixyrs', BIG),
        ('Magic Elixyr', 'Magic Elixyrs', BIG), ('Wonder Essence', 'Wonder Essences', BIG))
UPGRADES = (('sword', 'Sword upgrades', ('Sword', 'Fiend Blade', 'Holy Sword', 'Legend Sword')), ('flail', 'Flail upgrades', ('Iron Flail', 'Steel Flail')),
            ('bow', 'Bow upgrades', ("Hunter's Bow", 'Willow Bow')), ('armor', 'Armor upgrades', ('Leather Armor', 'Ancient Armor', 'Silver Armor')),
            ('earth', 'Earth magic upgrades', ('Earth Scroll', 'Earth Book')), ('water', 'Water magic upgrades', ('Water Scroll', 'Water Book')),
            ('fire', 'Fire magic upgrades', ('Fire Scroll', 'Fire Book')), ('wind', 'Wind magic upgrades', ('Wind Scroll', 'Wind Book')),
            ('boots', 'Boots upgrades', ('Long Boots', 'Merman Boots', 'Charm Boots')))   # (Progressive Boots)
BOOTS = ('Long Boots', 'Merman Boots', 'Charm Boots')
ARMORS = ('Leather Armor', 'Ancient Armor', 'Silver Armor')

# tab, label, flag, values shown, values passed (None: the shown ones in lower case); 'start-', 'pool:', 'up:' and
# 'item:' rows (and 'progressive') edit the preset (build_seed.run_logic), 'action:' rows are buttons (the menu's),
# the rest are the randomizer's options
CC_EARN = tuple(range(1, 101))                     # Crowd Control > Points per minute (10 by default)
_OLD_CC_EARN = (1, 2, 5, 10, 15, 20, 30, 50, 100)
CC_SPAWNS = (1, 2, 3, 4, 5, 10, 0)                  # Crowd Control > Spawn limit (0: no limit; 3 by default, user 2026-12-22)
CC_SPAWN_TIME = (10, 15, 30, 60, 120, 300, 600, 0)   # (0: None - no cooldown, user 2026-12-22)     # Crowd Control > Spawn cooldown, seconds (60 by default)


GROUP_DIR = {'full': 'full', 'armor': 'armor', 'enemy': 'enemies', 'buff': 'buffs', 'item': 'items', 'shop': 'shops', 'drops': 'drops', 'life': 'life'}


# Full preset (user 2026-12-19): every group preset at once, by difficulty (1 HP and Dinopony's Costs left out: user 2026-12-20)
FULL_LEVELS = {'Default': {},
               'Challenging': {'enemy': 'Switched', 'buff': 'Light (Enemy)'},
               'Hard': {'life': 'Half vessels', 'item': 'Half healing', 'enemy': 'Randomized', 'buff': 'Medium (Enemy)'},
               'Very hard': {'life': 'Quarter vessels', 'item': 'Half healing', 'drops': 'Money only', 'enemy': 'Randomized', 'buff': 'Heavy (Enemy & Boss)'},
               'Extreme': {'life': 'No vessels', 'item': 'Quarter healing', 'drops': 'Money only', 'enemy': 'Randomized', 'buff': 'Heavy (Enemy & Boss)'}}
FULL_GROUPS = ('life', 'armor', 'item', 'shop', 'drops', 'enemy', 'buff')


def group_names(g):
    d = USER_PRESETS / GROUP_DIR[g]
    try: own = sorted(f.stem for f in d.glob('*.json'))
    except OSError: own = []
    if g == 'full': fixed = tuple(n for n in FULL_LEVELS if n != 'Default')
    else: return ['Default'] + list(GROUP_BUILTIN_NAMES.get(g, ()))      # (only the Full preset is saved and named: user 2026-12-19)
    return ['Default'] + list(fixed) + [n for n in own if n != 'Default' and n not in fixed]


# The fixed choices of each group preset (user 2026-12-19), after Default and before the player's own:
# name: (row: menu index) - counts as a share of the chosen preset's own count (group_builtin).
GROUP_BUILTIN_NAMES = {'armor': ('Half strength', 'Quarter strength', 'No armor'),     # (by armor strength: user 2026-12-20)
                       'life': ('Half vessels', 'Quarter vessels', 'No vessels', '1 HP'),
                       'item': ('Half healing', 'Quarter healing', 'No healing'),
                       'shop': ('All restock', 'No restock'),               # (Shop Restock; the prices are no preset's: user 2026-12-25)
                       'drops': ('No healing drops', 'Money only'),
                       'enemy': ('Switched', 'Shuffled', 'Randomized'),    # (no boss spawns: user 2026-12-20)
                       'buff': ('Light (Enemy)', 'Medium (Enemy)', 'Heavy (Enemy)', 'Light (Enemy & Boss)', 'Medium (Enemy & Boss)', 'Heavy (Enemy & Boss)')}
BUFF_KEYS = {'random-stats', 'stat-changes', 'stat-chance', 'stat-types', 'stat-colors', 'palette-saturation'}
HEALING = ('Herbs', 'Strength Tonic', 'Strength Elixyr', 'Wonder Essence')


def cap_words(s):
    """(user 2026-12-22) A menu option's name with every word's first letter capital ("Share common keys" -> "Share Common Keys")."""
    return ' '.join(w[:1].upper() + w[1:] for w in str(s).split(' '))


def _sections(*groups):
    """A tab's rows in titled sections: a heading row each, a blank row between (action:head:, never picked)."""
    out = ()
    for i, (title, rows) in enumerate(groups):
        out += ((('', f'action:head:gap{i}', ('',), None),) if i else ()) + ((cap_words(title), 'action:head:' + title.lower(), ('',), None),) + tuple((cap_words(r[0]),) + tuple(r[1:]) for r in rows)
    return out


def _tabs(): return (                                # (every preset on the Game tab, in Presets: user 2026-12-20)
    ('Game', _sections(
        ('World Settings', (
            ('Mode', 'mode', ('Classic(Dreams Off)', 'Nightmare(Dreams On)'), ('classic', 'nightmare')),
            ('Early Lake Shrine', 'lake-shrine', ('No', 'Yes'), ('N', 'Y')),
            ('Outer Lake Shrine', 'outer-shrine', ('No', 'Yes'), ('N', 'Y')),   # (only with Early Lake Shrine, user 2026-12-25)
            ('Random Door & Warps', 'doors', ('Off', 'Dungeon Rando', 'All Doors'), ('N', 'Y', 'A')),
        ('Sluice Key Warp', 'sluice-warp', ('Off', 'On (Portal Room)'), ('N', 'Y')),
            ('Show area checks', 'area-checks', ('Yes', 'No'), ('Y', 'N')))),
        ('Starting Settings', (
            ('Weapon Start', 'start-weapon', ('Sword', 'Sword Flail or Bow', 'Random'), ('Dagger', 'sfb', 'random')),
            ('No sword start', 'no-sword', ('No', 'Yes'), ('N', 'Y')),
            ('Starting HP', 'start-hp', *_counts(*range(1, 51))),
            ('Starting MP', 'start-mp', *_counts(*range(0, 5))),
            ('Starting Gilder', 'start-gold', *_counts(*range(0, 1001, 50))))),
        ('Balance Settings', (
            ('Balance', 'seed-balance', ('JP', 'US & EU'), ('jp', 'us')),
            ('Life Vessels heal', 'vessel-heal', ('Yes', 'No'), ('Y', 'N')),
            ('Weapon Balance', 'weapon-balance', ('Original', 'Adjusted'), ('original', 'adjusted')),
            ('Late Game Boss Resistance', 'boss-resist', ('Original', 'Adjusted'), ('original', 'adjusted')),
            ('View weapon damage', 'action:damage', ('',), None))),
        ('Presets', (                                # (every group preset at once; only the Full preset is saved and deleted)
            ('Full preset', 'full-preset', tuple(group_names('full')), None),
            ('Life preset', 'life-preset', tuple(group_names('life')), None),
            ('Armor preset', 'armor-preset', tuple(group_names('armor')), None),
            ('Enemy preset', 'enemy-preset', tuple(group_names('enemy')), None),
            ('Buff preset', 'buff-preset', tuple(group_names('buff')), None),
            ('Item preset', 'item-preset', tuple(group_names('item')), None),
            ('Drops preset', 'drops-preset', tuple(group_names('drops')), None),
            ('Shop preset', 'shop-preset', tuple(group_names('shop')), None),
            ('Save full preset', 'action:gsave:full', ('',), None),
            ('Remove preset', 'action:gdelete:full', ('',), None),
            ('Reset to default', 'action:reset', ('',), None))))),
    ('Enemies', _sections(
        ('Enemies', (
            ('Random Enemies', 'enemies', ('Off', 'Switch', 'Shuffle', 'Random'), ('off', 'swap', 'shuffle', 'switch')),
            ('Boss enemy spawns', 'boss-spawns', ('Default', 'Randomized'), ('default', 'random')))),
        ('Stats', (
            ('Random stats', 'random-stats', ('Enemies', 'Enemies & Bosses', 'Off'), ('enemies', 'both', 'off')),
            ('Stat changes', 'stat-changes', ('Mixed', 'Buffs'), None),
            ('Stat chance', 'stat-chance', tuple(f'{v}%' for v in range(0, 101, 5)), tuple(str(v) for v in range(0, 101, 5))),
            ('Stat types', 'stat-types', ('HP, ATK, SPD', 'HP, ATK', 'HP', 'ATK', 'SPD', 'None'), ('hp,atk,spd', 'hp,atk', 'hp', 'atk', 'spd', 'none')),
            ('Stat colors', 'stat-colors', ('No Change', 'Changed', 'Random'), ('no-change', 'changed', 'random')),
            ('Palette Saturation', 'palette-saturation', tuple(f'{v}%' for v in range(0, 201, 5)), tuple(str(v) for v in range(0, 201, 5))))))),
    ('Item', _sections(
        ('Items', (
            ('Progressive items', 'progressive', ('Yes', 'No'), ('Y', 'N')),
            ('Progressive boots', 'progressive-boots', ('No', 'Yes'), ('N', 'Y')),   # (only with Progressive items, user 2026-12-28)
            ('Edit item counts', 'action:counts', ('',), None))),
        ('Drops', (
            ('Healing drops', 'healing-drops', ('Yes', 'No'), ('Y', 'N')),
            ('Magic drops', 'magic-drops', ('Yes', 'No'), ('Y', 'N')),
            ('Money drops', 'money-drops', ('Yes', 'No'), ('Y', 'N')))),
        ('Shops', (
            ('Shop prices', 'prices', ('Default', "Dinopony's Costs"), ('default', 'dinopony')),
            ('Shop Restock', 'shop-items', ('Consumables Only', 'All', 'None'), ('consume', 'all', 'once')),
            ('Edit item costs', 'action:costs', ('',), None))))),
    ('Dreams', _sections(
        ('Dreams', (
            ('Dream priority', 'dream-priority', ('Low', 'Default', 'High'), None),
            ("Olen's dream", 'olen-dream', ('Yes', 'No'), ('Y', 'N')))),
        ('Scenes & puzzles', (
            ('Remove cutscenes', 'dream-cutscenes', ('No', 'Yes'), ('N', 'Y')),
            ("Twins' puzzles", 'twin-puzzles', ('Original', 'Random'), None))))),
    ('Seeds', _sections(
        ('Seeds', (
            ('Load seed', 'action:seeds', ('',), None),
            ('Share seed', 'action:share', ('',), None),
            ('Enter seed code', 'action:code', ('',), None),
            ('Undo seed', 'action:undo-seed', ('',), None),     # (only while a shared seed locks the settings)
            ('Auto save', 'autosave', ('Off', 'On'), None))),
        ('Tracker', (
            ('Use built in tracker', 'builtin-tracker', ('Yes', 'No'), None),
            ('Connect tracker', 'action:tracker', ('',), None),
            ('Open tracker', 'action:open-tracker', ('',), None),
            ('Auto boot tracker', 'tracker', ('On', 'Off'), None))))),
    ('Online', ONLINE_ROWS),                         # (its own tab, user 2026-12-22)
)
# Seeds > Crowd Control's and Seeds > Multiworld's pages (user 2026-12-18: their options nested in their own menus)
CC_ROWS = _sections(
    ('Connection', (
        ('Crowd Control', 'crowd-control', ('Off', 'On'), None),
        ('Twitch channel', 'action:cc-channel', ('',), None),
        ('Use border', 'cc-border', ('No', 'Yes'), None),
        ('Crowd Control Display', 'cc-points', ('Off', 'On'), None))),
    ('Redeems', (
        ('Free redeems', 'cc-free', ('Off', 'On'), None),
        ('Users Auto Earn Points', 'cc-earn', ('Off', 'On'), None),
        ('Points per minute', 'cc-earn-rate', tuple(str(v) for v in CC_EARN), None))),
    ('Spawns', (                                     # (user 2026-12-22: spawn limits per chatter or chat, a cooldown, shrine enemies)
        ('Allow enemy spawns', 'cc-allow-spawns', ('Yes', 'No'), None),   # (user 2026-12-22: No - no spawn commands; the rest hidden)
        ('Buffed spawns', 'cc-buffed', ('Off', 'On'), None),
        ('Shrine enemies', 'cc-shrine', ('Off', 'On'), None),
        ('Spawn limit', 'cc-spawns', tuple(str(v) if v else 'No limit' for v in CC_SPAWNS), None),
        ('Spawn cooldown', 'cc-spawn-time', tuple('None' if not v else f'{v} s' if v < 60 else f'{v // 60} min' for v in CC_SPAWN_TIME), None),
        ('Limit applies to', 'cc-spawn-who', ('Each chatter', 'Whole chat'), None))))
MW_ROWS = _sections(
    ('Rules', (
        ('Multiworld', 'multiworld', ('Off', 'On'), None),
        ('Multiworld mode', 'mw-mode', ('Shared inventory', 'Shared copies', 'Exchange'), None),
        ('Keep Crests', 'mw-keep-crests', ('Off', 'On'), None),
        ('Keep Key Items', 'mw-keep-keys', ('Off', 'On'), None),
        ('Share common keys', 'mw-share-keys', ('Off', 'On'), None),
        ('Use border', 'mw-border', ('No', 'Yes'), None))),
    ('Room', (
        ('Username', 'action:mw-user', ('',), None),
        ('Room', 'action:mw-room', ('',), None))))
SUBMENUS = {'action:cc-menu': ('Crowd Control', CC_ROWS), 'action:mw-menu': ('Multiworld', MW_ROWS)}
# the Online tab (user 2026-12-22): Crowd Control and Multiworld, each its On / Off row first; the rest shown when on
ONLINE_ROWS = _sections(('Crowd Control', (('Crowd Control', 'ap-crowd-control', ('Off', 'On'), None),) + tuple(r for r in CC_ROWS if not r[1].startswith('action:head:'))),
                        ('Multiworld', (('Multiworld', 'ap-multiworld', ('Off', 'On'), None),) + tuple(r for r in MW_ROWS if not r[1].startswith('action:head:'))))
# Archipelago's Online tab: these and its own item tracker (user 2026-12-24: only there, in the Alundra Rando Tracker's place;
# how it looks is picked in its own window)
AP_ONLINE_ROWS = ONLINE_ROWS + (('', 'action:head:gap9', ('',), None),) + _sections(('Tracker', (('Visual item tracker', 'visual-tracker', ('On', 'Off'), None),)))
TABS = _tabs()
# Item > Edit item counts' page: consumables, gear, then progression
_POOL = {item: (label, n) for item, label, n in POOL}
COUNT_ROWS = (
    *((_POOL[i][0], f'pool:{i}', *_counts(*_POOL[i][1])) for i in ('Herbs', 'Strength Tonic', 'Strength Elixyr', 'Magic Elixyr', 'Wonder Essence')),
    *((label, f'up:{k}', *_counts(*range(len(tiers) + 1))) for k, label, tiers in UPGRADES),
    *((name, f'item:{name}', *_counts(0, 1)) for _, _, tiers in UPGRADES for name in tiers),
    *((_POOL[i][0], f'pool:{i}', *_counts(*_POOL[i][1])) for i in ('Life Vessel', 'Magic Seed', 'Gilded Falcon')))
def all_tabs(): return TABS + (('Item counts', COUNT_ROWS), ('Crowd Control', CC_ROWS), ('Multiworld', MW_ROWS))
DEFAULTS = {'mw-border': 1, 'cc-spawns': 2, 'cc-spawn-time': 3, 'cc-spawn-who': 0, 'cc-shrine': 1, 'boss-spawns': 0, 'mw-keep-crests': 1, 'cc-earn-rate': 9, 'remove-armor': 0, 'armor-strength': 0, 'enemies': 0, 'random-stats': 2, 'stat-changes': 1, 'stat-types': 0,
            'stat-colors': 0, 'mode': 0, 'dream-priority': 1, 'dream-cutscenes': 1, 'olen-dream': 1, 'preset': 0, 'progressive': 0, 'start-mp': 2, 'boss-resist': 1, 'stat-chance': 6, 'palette-saturation': 16, 'builtin-tracker': 1}   # (Randomizer/randomizer_ui.ini)


ABOUT = {'lake-shrine': 'Bridge up, in logic.', 'outer-shrine': 'Whether the 6 outer chests are in logic.', 'doors': 'Shuffles dungeon doors, or every door.', 'mode': 'Whether nightmares hold shuffled items.', 'dream-priority': 'Share of key items in dream chests.',
         'dream-cutscenes': 'Removes the scenes inside nightmares.', 'olen-dream': "Includes Olen's nightmare in the seed.",
         'preset': 'The base settings for the seed.', 'progressive': 'Gear is found in tier order.', 'remove-armor': 'Armor can be found, or 1 Gilder instead.',
         'armor-strength': 'How much armor reduces damage.', 'enemies': 'How enemies are randomized.',
         'random-stats': 'Who gets changed stats.', 'stat-changes': 'Mixed can weaken; Buffs only boost.',
         'boss-spawns': 'Enemies a boss calls in.', 'stat-types': 'Which stats can change.', 'stat-chance': 'The odds of a stat change.', 'stat-colors': 'The tint of buffed enemies.',
         'palette-saturation': 'Color strength of recolored enemies.', 'seed-balance': "Enemy and boss values for this seed."}
ABOUT.update({'cc-spawns': 'Spawns allowed in each cooldown time.', 'cc-spawn-time': 'How long a spawn counts toward the limit.'})
ABOUT.update({'cc-earn-rate': 'Points each user earns per minute.', 'start-hp': 'HP at the start.', 'start-mp': 'MP at the start.', 'start-gold': 'Gilder at the start.',
              'action:load': 'Puts back the preset and its settings.', 'action:save': 'Saves every setting as a preset.',
              'action:delete': 'Deletes this saved preset.', 'action:reset': 'Every setting back to its default.',
              'vessel-heal': 'No: a vessel adds health, heals none.',
              'healing-drops': 'No: nothing dropped heals.', 'magic-drops': 'No: no magic is dropped.',
              'money-drops': 'No: no money is dropped; shops in logic.', 'prices': "The prices items have in shops.",
              'action:costs': 'Sets the shop price of each item.', 'action:seeds': 'Plays a past seed, with its own saves.', 'action:share': "Copies the current seed's code to share.", 'action:code': 'Makes the seed from a shared code.', 'action:tracker': 'Links a tracker (its exe or script).', 'action:open-tracker': 'Starts the linked tracker.', 'action:counts': "Sets each item's count in the pool.", 'action:damage': 'Damage per hit with this balance.', 'action:cc-channel': 'The Twitch channel whose chat is read.'})
for _f in (r[1] for _, rows in all_tabs() for r in rows):
    if _f.startswith('pool:'): ABOUT[_f] = 'How many are in the item pool.'
    elif _f.startswith('up:'): ABOUT[_f] = 'How many upgrades are in the pool.'
    elif _f.startswith('item:'): ABOUT[_f] = 'Whether it is in the item pool.'
GENERATE_ABOUT = 'Makes the seed.'
ABOUT.update({'action:generate': 'Makes the seed.', 'action:start': 'Plays the seed made, or the current one.', 'action:undo-seed': 'Unlocks the settings the seed code set.'})
LOCKED_ABOUT = 'Set by the seed code: Undo seed unlocks it.'
# The line below the rows for the value shown (the row's ABOUT when it has none here)
ABOUT.update({'sluice-warp': 'The Sluice Key warps to the portal room.'})
ABOUT.update({'armor-preset': 'How much armor reduces damage.', 'action:gload:armor': 'Sets the armor rows below.', 'action:gsave:full': 'Saves every setting of the presets below, with a name.', 'action:gdelete:full': 'Removes this saved full preset.'})
ABOUT.update({'full-preset': 'Every preset at once, harder each step.', 'action:gload:full': 'Sets every group preset for this level.'})
ABOUT.update({f'{g}-preset': t for g, t in (('life', 'Starting HP and Life Vessels heal.'), ('item', 'Progressive items and the item counts.'),
                                           ('enemy', 'How enemies are randomized.'), ('buff', 'Random stats and their settings.'), ('shop', 'Which shop items restock.'), ('drops', 'Healing, magic and money drops.'))})
ABOUT.update({f'action:g{w}:{g}': t for g in GROUP_DIR for w, t in (('load', 'Puts back these settings only.'), ('save', 'Saves these settings only.'),
                                                                       ('delete', 'Deletes this preset.'))})
ABOUT.update({'action:cc-menu': 'Twitch chat commands act in game.', 'action:mw-menu': 'Play one seed together with others.',
              'action:mw-user': 'Your name in the room.', 'action:mw-room': 'Players in the same room play together.'})
VALUE_ABOUT = {
    'mode': ('No nightmares, the classic randomizer.', 'Nightmares are active full randomizer.'),
    'lake-shrine': ('Lake Shrine is not in logic.', 'Bridge up, in logic.'),
    'outer-shrine': ('The 6 outer chests are not in logic.', 'The 6 outer chests are in logic.'),
    'enemies': ('Enemies as in the game.', 'Enemy types switch places.', 'Every enemy trades places with another.',
                'Each enemy becomes a random enemy.'),
    'random-stats': ('Enemies get changed stats.', 'Enemies and bosses get changed stats.', 'Stats as in the game.'),
    'stat-changes': ('Stats may go up or down.', 'Stats only go up.'),
    'boss-spawns': ('Bosses call in their own enemies.', 'Bosses call in random enemies.'),
    'stat-colors': ('Buffed enemies keep their colors.', 'Buffed enemies are tinted.', 'Buffed enemies get random tints.'),
    'progressive': ('Gear is found in tier order.', 'Each gear item is found as itself.'),
    'progressive-boots': ('Each boots item is found as itself.', 'Boots come in order: Long, Merman, Charm.'),
    'sluice-warp': ('The Sluice Key is only a key.', 'Equip it, Circle: to the portal room.'),
    'vessel-heal': ('A Life Vessel fills your health.', 'A Life Vessel adds health, heals none.'),
    'no-sword': ('The Dagger can still be the start weapon.', 'The start weapon is never the Dagger.'),
    'area-checks': ('The HUD shows the locations checks.', 'No area check count on the HUD.'),
    'tracker': ('A seed opens the tracker with its file.', 'The game does not open the tracker.'),
    'visual-tracker': ('Right click the item window for options.', 'No item window.'),
    'builtin-tracker': ("Uses the game's own tracker.", 'Uses the tracker you connect.'),
    'healing-drops': ('Enemies and pots drop healing.', 'No healing drops.'),
    'magic-drops': ('Enemies and pots drop magic.', 'No magic drops.'),
    'money-drops': ('Enemies and pots drop money.', 'No money drops.'),
    'prices': ('The Default prices.', "The original randomizer's prices."),
    'boss-resist': ('Bosses their default resistance.', 'Bosses take more damage to weapons.'),
    'seed-balance': ("The Japanese release's enemy values.", 'The US and European enemy values.'),
    'weapon-balance': ('Weapons hit as in the game.', 'Nerf Wands, Buff Steel, Holy Charge 32.'),
    'start-weapon': ('You start with the Dagger.', 'A Dagger, Iron Flail or Hunter\'s Bow.', 'Starts with a random weapon type.'),
    'shop-items': ('Only consumable items restock.', 'Every shop item can be bought again.', 'Each shop item can be bought once.'),
    'remove-armor': ('Armor can be found.', '1 Gilder instead of armor.'),
    'armor-strength': ('Armor blocks as in the game.', 'Armor blocks half as much.', 'Armor blocks a quarter.'),
    'dream-priority': ('Few key items in dream chests.', 'Some key items in dream chests.', 'Many key items in dream chests.'),
    'dream-cutscenes': ('Scenes in nightmares kept.', 'Scenes in nightmares removed.'),
    'olen-dream': ("Olen's nightmare is in the seed.", "Olen's nightmare is left out."),
    'doors': ('Doors and warps are unchanged.', 'Dungeon doors lead to random dungeons.', 'Every door leads somewhere random.'),
    'twin-puzzles': ("The twins' puzzles keep their answers.", "New answers, in the other twin's room."),
    'crowd-control': ('Chat commands do nothing.', 'Chat bot commands act in game.'),
    'cc-border': ('Bottom text is outlined.', 'Most text is displayed in a text box.'),
    'cc-spawn-who': ('Each chatter has their own spawn limit.', 'The whole chat shares one spawn limit.'),
    'cc-shrine': ('Chat cannot spawn shrine enemies.', 'Chat can spawn shrine enemies.'),
    'cc-allow-spawns': ('Chat can spawn enemies.', 'No enemy spawns from chat.'),
    'cc-points': ('No Crowd Control Display.', 'Opens with the game.'),
    'cc-buffed': ('Chat spawns only normal enemies.', 'Buffed enemies cost double.'),
    'cc-free': ('Commands cost Gilder.', 'Commands cost nothing.'),
    'cc-earn': ('No points over time.', 'Users earn points each minute.'),
    'autosave': ('Only real saves.', 'Saves at dungeon entry, exit and save books.'),
    'multiworld': ('Single player.', 'Joins the room under your username.'),
    'mw-share-keys': ("Each player keeps their own keys.", 'Warning: this can soft lock the game.'),
    'ap-multiworld': ('Single player.', 'Joins the room under your username.'),
    'ap-crowd-control': ('Chat commands do nothing.', 'Chat bot commands act in game.'),
    'mw-keep-crests': ('Crests are used up.', 'Crests stay after use.'),
    'mw-border': ('Item messages are outlined.', 'Item messages are displayed in a text box.'),
    'mw-keep-keys': ('Single-use key items are used up.', 'Single-use key items stay after use.'),
    'mw-mode': ('Inventories are shared, uses included.', 'Every item found is copied to all players.', 'Each item found goes to the next player.'),
}


PRESET_ABOUT = {'shop': dict(zip(('Default', 'All restock', 'No restock'), VALUE_ABOUT['shop-items'])), 'buff': {'Default': 'The Stats rows as set.', 'Light (Enemy)': 'Enemies: 25% HP/ATK buffs.', 'Medium (Enemy)': 'Enemies: 50% HP/ATK/SPD buffs.', 'Heavy (Enemy)': 'Enemies: 75% HP/ATK/SPD buffs.', 'Light (Enemy & Boss)': 'Enemies, bosses: 25% HP/ATK buffs.', 'Medium (Enemy & Boss)': 'Enemies, bosses: 50% HP/ATK/SPD buffs.', 'Heavy (Enemy & Boss)': 'Enemies, bosses: 75% HP/ATK/SPD buffs.'}}   # (a preset's own line, by its choice: user 2026-12-20)
def about(flag, o):
    """The line for a row: its value's (VALUE_ABOUT), else the row's."""
    if flag.startswith('action:head:'): return ''      # (a section heading)
    if flag.endswith('-preset') and flag[:-7] in PRESET_ABOUT:
        t = PRESET_ABOUT[flag[:-7]].get(group_current(flag[:-7], o))
        if t: return t
    v = VALUE_ABOUT.get(flag)
    return v[o.get(flag, 0) % len(v)] if v else ABOUT.get(flag, '')
EDITS = ('progressive', 'start-', 'pool:', 'up:', 'item:')
PORT_ONLY = ('outer-shrine', 'sluice-warp', 'builtin-tracker', 'ap-crowd-control', 'ap-multiworld', 'cc-allow-spawns', 'mw-share-keys', 'seed-balance', 'twin-puzzles', 'no-sword', 'tracker', 'area-checks', 'vessel-heal', 'healing-drops', 'magic-drops', 'money-drops', 'prices', 'shop-items', 'boss-resist', 'weapon-balance', 'stat-chance', 'palette-saturation', 'boss-spawns', 'full-preset', 'armor-preset', 'enemy-preset', 'buff-preset', 'item-preset', 'shop-preset', 'drops-preset', 'life-preset', 'crowd-control', 'cc-border', 'cc-points', 'cc-buffed', 'cc-free', 'cc-earn', 'cc-earn-rate', 'cc-spawns', 'cc-spawn-time', 'cc-spawn-who', 'cc-shrine', 'autosave', 'multiworld', 'mw-mode', 'mw-keep-crests', 'mw-keep-keys', 'mw-border')   # the remake's own (seed.json / build_seed)


def sluice_warp():
    """Sluice Key Warp (user 2026-12-20): the Sluice Key is a Circle item that warps to the Megalith Portal Chamber."""
    return active is not None and bool(active.get('sluice_warp'))


def vessel_heals():
    """Life Vessels heal unless the running seed says not (Items > Life Vessels heal: No)."""
    return active is None or active.get('vessel_heal', True)


# Item > Shop Restock (seed.json 'shop', build_seed.shop_slots): a slot that sells out is remembered in game flag
# SHOP_FLAG + its number (0x7E0-0x7EF: no script, no part of the game uses them) and comes back deactivated, as
# the game deactivates Naomi's Life Vessel (op 5D) once bought.
SHOP_FLAG = 0x7E0
SHOP_BOUGHT = 0x7F0      # (+ the slot's number: set by every purchase - Archipelago's shop checks, connector_alundra.lua; 0x7F0-0x7FE: no script uses them)
RESTOCKS = {i for i, x in enumerate(json.loads((TOOL / 'item.json').read_text(encoding='utf-8')))
            if x['name'] in ('Herbs', 'Strength Tonic', 'Strength Elixyr', 'Magic Elixyr', 'Wonder Essence')}   # (Consumables Only)


def shop_given(g, st, item):
    """Event op 82 in a shop slot's script (matched by the instruction's place): Consumables Only sells out a
    repeatable slot that sold anything but Herbs, Tonics, Elixyrs and Wonder Essences; One time items every one."""
    shop = active and active.get('shop')
    if not shop: return
    for i, s in enumerate(shop['slots']):
        if s['map'] != g.map.id or s['give'] != st.ci: continue
        shown_again(g, s['entity'])
        g.set_flag(SHOP_BOUGHT + i, True)
        if shop['mode'] == 'all':
            if s.get('restock'): g.set_flag(SHOP_FLAG + i, True)     # (only remembered: the other shop maps' own flag)
            return
        if s['repeatable'] and (shop['mode'] == 'once' or (shop['mode'] == 'consume' and item not in RESTOCKS)):
            g.set_flag(SHOP_FLAG + i, True)
            for e in g.slots:
                if e is not None and getattr(e, 'ref_id', None) == s['entity']: e.estatus = 3; e.status = 'deactivated'
        return


def naomi_armor_quiet(g, m, shop):
    """Naomi's old armor slot sells a seed's item (build_seed.naomi_armor_slot): picking it up no longer makes her say the
    armor is not for sale (map 258 B 6, string 11) - it goes where her other goods do, user 2026-12-28."""
    if m != 258 or not any(s['map'] == 258 and s['entity'] == 8 for s in shop['slots']): return
    rows = g.map.scripts.get('B 6') or {}
    at = next((k for k, v in rows.items() if v[1] == bytes.fromhex('b2088b')), None)     # (the armor in his hands ...)
    if at is None or rows.get(at + 3, (0, b''))[1] != bytes.fromhex('03b501'): return     # (... then: her line)
    new = (3, bytes.fromhex('038601'), {**rows[at + 3][2], 'bytes': '038601'})            # (where 03, 04, 05, 06 in his hands go)
    rows[at + 3] = new
    if at + 3 in g.map.code: g.map.code[at + 3] = new


def shop_map(g, m):
    """A shop's map coming in: Can repurchase all puts a one-time slot's item back (its own sold flag cleared:
    Naomi's slot 4; Lurvy's slot 5 keeps its flags, which bring its two replacement slots)."""
    shop = active and active.get('shop')
    if shop: naomi_armor_quiet(g, m, shop)
    if not shop or shop['mode'] != 'all': return
    for i, s in enumerate(shop['slots']):
        if not s.get('restock'): continue
        if s['map'] == m: g.set_flag(s['restock'], False)
        elif m in s.get('restock_maps', ()): g.set_flag(s['restock'], g.flag(SHOP_FLAG + i))   # (the shop's later maps: as bought)


# The items on Merrick's table (map 134) only show what his trades give.  The randomizer takes their map programs off, and
# an item without one is a dropped item: touching it gave it for nothing (a tester's Magic Seed, user 2026-12-24).
MERRICK_SHOWN = (17, 18, 19, 20)
SHOP_ITEMS = {134: range(1, 21), 258: (3, 4, 5, 6, 8), 398: range(1, 8)}   # (Merrick's, Naomi's, Lurvy's: map: item entities)


def on_spawn(g, a):
    """A map entity taking its slot: a sold-out shop slot's item comes back deactivated."""
    if active and getattr(a, 'record', None) is not None and g.map.id == 134 and a.ref_id in MERRICK_SHOWN and not a.programs.get('C', 0) & 0x7F:
        a.sprite_programs = {**(a.sprite_programs or {}), 'A': 0, 'C': 0}   # (else an item's own program: lying there to be picked up)
    if active and getattr(a, 'record', None) is not None and a.ref_id in SHOP_ITEMS.get(g.map.id, ()) and 0x1F <= a.record['catalogue'] < 0x80 and not (a.flags >> 16) & 7:
        a.flags |= 3 << 16                          # (shop items the game gave no shadow size, in seeds without 'shop' too, user 2026-12-28)
    shop = active and active.get('shop')
    if not shop or getattr(a, 'record', None) is None: return
    for s in shop['slots']:                         # (an item the game never sold has no shadow size in its header: the
        if s['map'] == g.map.id and s['entity'] == a.ref_id and not (a.flags >> 16) & 7:   #  shop's own items' size 3, user 2026-12-22)
            a.flags |= 3 << 16
    if shop['mode'] == 'all': return
    for i, s in enumerate(shop['slots']):
        if s['map'] == g.map.id and s['entity'] == a.ref_id and g.flag(SHOP_FLAG + i):
            a.estatus = 3; a.status = 'deactivated'


def merrick_record(g, rec):
    """Merrick's table (map 134, entity 17) stands for his 15 / 25 / 35 / 45 falcon trades: it shows the item of the
    first of them not yet made (their flags 0x599 / 0x59B / 0x59D / 0x59F), as the game shows its Life Vessel."""
    t = active and active.get('merrick_table')
    if not t or g.map.id != 134 or rec.get('index') != 17: return
    for flag, catalogue in t:
        if not g.flag(flag):
            rec['catalogue'] = catalogue; return


starting = False                                 # (gamestart.py: the new game's own items going in)

# Enemies > Late Game Boss Resistance (combat.Combat.seed_adjust): Melzas, Ronan, Melzas's Brain, the Dark Dragon and
# Zorgia (their sprites' balance chains)
LATE_BOSSES = (418, 446, 463, 479, 509)


def boss_hit(combat, target, n):
    """Adjusted: Alundra's own swing with the Legend Sword (item 8) does 3/4 of its damage to a late boss."""
    if not (active and active.get('boss_resist')) or getattr(target, 'balance_index', None) not in LATE_BOSSES: return n
    p = getattr(combat, 'player', None)
    if p is None or target.touching is not p: return n
    from alundra_remake import Actor
    from engine import menu
    g = Actor.game
    return n * 3 // 4 if g is not None and menu.equipped_kind(g) == 8 else n


# Preset > Weapon Balance: the Fire Wand's (11, 12) and Ice Wand's (14, 15) shots' balance chains
WAND_SHOTS = (11, 12, 14, 15)
WAND_CHARGED = (12, 15)


def weapon_power(combat, target, p):
    """Adjusted: Alundra's own Steel Flail swing (item 10, animations 64 / 66) gets the Fiend Blade's power (+2), his
    charged Holy Sword swing (item 4, animation 24) 32 before the ring (+16)."""
    if not (active and active.get('weapon_balance')): return p
    pl = getattr(combat, 'player', None)
    if pl is None or target.touching is not pl: return p
    from alundra_remake import Actor
    from engine import menu
    g = Actor.game
    kind = menu.equipped_kind(g) if g is not None else None
    anim = getattr(combat, 'anim_b0', pl.target_anim)
    return p + 2 if kind == 10 and anim in (64, 66) else p + 16 if kind == 4 and anim == 24 else p


def weapon_hit(target, n):
    """Adjusted: a wand shot does half its damage, a charged one (chains 12, 15) a third (6 -> 4, user 2026-11-08)."""
    i = getattr(target.touching, 'balance_index', None)
    if not (active and active.get('weapon_balance')) or i not in WAND_SHOTS: return n
    return n // 3 if i in WAND_CHARGED else n // 2


# Preset > View weapon damage: the attacks Adjusted changes (name, weapon item, Alundra's animation, shot chain)
WEAPON_VIEW = (('Steel Flail', 10, 64, None), ('Holy Sword charged', 4, 24, None), ('Fire Wand', 16, 17, 11),
               ('Fire Wand charged', 16, 17, 12), ('Ice Wand', 14, 17, 14), ('Ice Wand charged', 14, 17, 15))


def weapon_view(combat):
    """Per attack, damage per hit at 16/16 in the balance in use (Cloth Armor): (name, Original, Adjusted, and the
    same with Olga's Ring)."""
    out = []
    for name, item, anim, chain in WEAPON_VIEW:
        rec = combat.record(0 if chain is None else chain)
        atk = combat.attack_for(rec, anim) if chain is None else next((a for a in rec['attacks'] if a[0]), [0, 0])
        vals = []
        for ring in (None, 51):
            p = atk[1] + (combat.equip_power(item, ring, 17, anim) if atk[0] & 0x80 else 0)
            vals += [p, max(1, p // (3 if chain in WAND_CHARGED else 2)) if chain is not None else p + (2 if item == 10 else 16)]
        out.append((name, *vals))
    return out



# Preset > View weapon damage: every weapon Alundra swings or shoots (name, weapon item)
WEAPONS = (('Dagger', 1), ('Sword', 2), ('Fiend Blade', 3), ('Holy Sword', 4), ('Legend Sword', 8), ('Iron Flail', 9),
           ('Steel Flail', 10), ("Hunter's Bow", 5), ('Willow Bow', 6), ('Fire Wand', 16), ('Ice Wand', 14))


def weapon_damage(combat, adjusted):
    """Per weapon, damage per hit at 16/16 (Cloth Armor, no ring) with Weapon Balance Original or Adjusted:
    (name, normal, charged or None)."""
    import combat as C
    def hit(item, anim, chain):
        rec = combat.record(0 if chain is None else chain)
        atk = combat.attack_for(rec, anim) if chain is None else next((a for a in rec['attacks'] if a[0]), [0, 0])
        p = atk[1] + (combat.equip_power(item, None, 17, anim) if atk[0] & 0x80 else 0)
        if not adjusted: return p
        if chain is not None: return max(1, p // (3 if chain in WAND_CHARGED else 2)) if chain in WAND_SHOTS else p   # (weapon_hit's)
        return p + 2 if item == 10 and anim in (64, 66) else p + 16 if item == 4 and anim == 24 else p
    out = []
    for name, item in WEAPONS:
        w = C.WEAPON_INIT[C.WEAPON_BY_ITEM[item]]
        shot = w[2] != 0
        out.append((name, hit(item, w[1], w[2] if shot else None),
                    hit(item, w[9], w[10] if shot else None) if w[0] else None))
    return out

def boss_responses(resp):
    """Adjusted, from a balance's own responses: the weapon hits a late boss resists (1/16) take 6/16, the wands'
    (types 6 Fire, 7 Ice) 5/16; its weakness (2-5/16: Melzas's Fire Wand, 5) 8/16; each magic (8-11) it is immune to
    takes its lowest other magic response.  Original: as given."""
    if not (active and active.get('boss_resist')): return list(resp)
    r = list(resp)
    for i in range(7):
        if r[i] == 1: r[i] = 5 if i in (5, 6) else 6
        elif 2 <= r[i] <= 5: r[i] = 8
    magic = [v for v in r[7:] if not v & 0xC0]
    for i in range(7, 11):
        if r[i] & 0xC0 == 0x80: r[i] = min(magic) if magic else 16
    return r


def start_weapon_group():
    """The weapon group a new game equips: swords (1), or a seed's Weapon Start weapon's (seed.json 'weapon_group')."""
    return (active or {}).get('weapon_group', 1)


def drops(kind):
    """Dropped items of a kind ('healing', 'magic', 'money': engine/drops.DROP_KINDS) unless the running seed says not."""
    return active is None or active.get('drops', {}).get(kind, True)


# Items > Shop prices: Default (the Archipelago randomizer's itemGilderValues, Alundra Arch's presets/default.json) or
# Dinopony's Costs (the items' own values, the original randomizer's)
ARCH_PRICES = {'Life Vessel': 250, 'Magic Seed': 500, 'Ruby Crest': 300, 'Sapphire Crest': 350, 'Topaz Crest': 400,
               'Agate Crest': 450, 'Garnet Crest': 500, 'Emerald Crest': 550, 'Diamond Crest': 600, 'Charm Boots': 150,
               'Sluice Key': 200, 'Gilded Falcon': 50, 'Sword upgrade': 200, 'Bow upgrade': 150, 'Flail upgrade': 100,
               'Sword': 150, 'Fiend Blade': 300, 'Holy Sword': 500, 'Legend Sword': 800, "Hunter's Bow": 100, 'Willow Bow': 200,
               'Iron Flail': 100, 'Steel Flail': 200, 'Fire Wand': 150, 'Ice Wand': 150,   # (the weapons: the user's prices)
               'Armor upgrade': 150, 'Boots upgrade': 150, 'Earth Magic upgrade': 200, 'Water Magic upgrade': 200,
               'Fire Magic upgrade': 200, 'Wind Magic upgrade': 200}
_ITEMS = json.loads((TOOL / 'item.json').read_text(encoding='utf-8'))
OWN_PRICES = {x['name']: x['goldValue'] for x in _ITEMS if x.get('goldValue')}
COST_ITEMS = tuple(OWN_PRICES) + tuple(n for n in ARCH_PRICES if n not in OWN_PRICES)
PRICE_STEPS = tuple(range(0, 3001, 10))           # (by 10: user 2026-11-10)
_OLD_PRICE_STEPS = (0, 5, 10, 15, 20, 25, 30, 40, 50) + tuple(range(75, 1001, 25)) + tuple(range(1100, 3001, 100))
# Edit item costs (the menu's page): an item's price in shops, the Shop prices row's unless set
COST_ROWS = tuple((n, f'cost:{n}', *_counts(*PRICE_STEPS)) for n in COST_ITEMS)
ABOUT.update({r[1]: 'Its price in shops.' for r in COST_ROWS})


def base_price(o, name):
    """An item's shop price before the Edit item costs page: Default's (ARCH_PRICES) or its own (Dinopony's Costs)."""
    own = OWN_PRICES.get(name, 0)
    return ARCH_PRICES.get(name, own) if o.get('prices', 0) % 2 == 0 else own


def prices(o):
    """Every price that is not the item's own (itemGilderValues for the randomizer): Shop prices, then the page."""
    out = {}; steps = (None,) + PRICE_STEPS
    for n in COST_ITEMS:
        v = steps[o.get(f'cost:{n}', 0) % len(steps)]
        p = base_price(o, n) if v is None else v
        if p != OWN_PRICES.get(n): out[n] = p
    return out


def load_options():
    o = dict(DEFAULTS)
    try: o.update(steps_order(json.loads(OPTIONS.read_text())))   # (the saved choices only, not the defaults)
    except (OSError, ValueError): pass
    o.setdefault('steps-order', 1)
    o.pop('appatch', None)
    o['preset'] = 0                                    # (the base preset row is gone: always Default; user 2026-12-20)
    return shop_follow(enemies_order(o))


def steps_order(o):
    """Item counts by 1, item costs by 10 and Points per minute 1-100 (user 2026-11-10): a choice saved on the old lists
    keeps its number (a price between steps: the nearest step)."""
    if o.get('steps-order'): return o
    def move(flag, old, new, preset=True):
        if flag not in o: return
        i = o[flag] % (len(old) + preset)
        if preset and i == 0: return
        v = old[i - preset]; k = min(range(len(new)), key=lambda j: abs(new[j] - v))
        o[flag] = k + preset
    for item, _, counts in POOL:
        move(f'pool:{item}', _OLD_HUGE if counts is HUGE else _OLD_BIG if counts is BIG else SMALL + (15, 20), counts)
    for n in COST_ITEMS: move(f'cost:{n}', _OLD_PRICE_STEPS, PRICE_STEPS)
    move('cc-earn-rate', _OLD_CC_EARN, CC_EARN, False)
    o['steps-order'] = 1
    return o


def enemies_order(o):
    """Random Enemies was Off / Shuffle / Random / Switch, now Off / Switch / Shuffle / Random (user 2026-11-09): a choice
    saved in the old order keeps its mode."""
    if 'enemies-order' not in o: o['enemies'] = (0, 2, 3, 1)[o.get('enemies', 0) % 4]; o['enemies-order'] = 1
    return o


def save_options(o):
    SEEDS.mkdir(exist_ok=True); OPTIONS.write_text(json.dumps(o))


MENU_AP = False                                    # (the Archipelago menu's Online tab is showing: frontend)


def online_key(flag, ap=None):
    """Crowd Control / Multiworld On / Off: the Randomizer's and Archipelago's apart, both Off at first (user 2026-12-22)."""
    if ap is None: ap = bool(active and active.get('archipelago'))
    return 'ap-' + flag if ap else flag


def shown(flag, o):
    """A row that needs another row's choice is there only with that choice (as Options' Load Delay)."""
    if flag in ('stat-changes', 'stat-chance', 'stat-types', 'stat-colors', 'palette-saturation'): return o.get('random-stats', 0) != 2
    if flag == 'armor-strength': return o.get('remove-armor', 0) == 0
    if flag == 'outer-shrine': return o.get('lake-shrine', 0) % 2 == 1
    if flag == 'boss-spawns': return o.get('enemies', 0) % 4 != 0      # (only with Random Enemies)
    if flag in ('olen-dream', 'twin-puzzles'): return o.get('mode', 0) == 1
    if flag == 'no-sword': return o.get('start-weapon', 0) % 3 != 0
    if flag == 'action:tracker': return o.get('builtin-tracker', 1) == 1
    if flag in ('crowd-control', 'multiworld') and MENU_AP: return False      # (Archipelago's menu: its own rows)
    if flag in ('ap-crowd-control', 'ap-multiworld') and not MENU_AP: return False
    if flag in ('cc-buffed', 'cc-spawns', 'cc-spawn-time', 'cc-spawn-who', 'cc-shrine') and o.get('cc-allow-spawns', 0) % 2 == 1: return False
    if flag in ('action:cc-channel', 'cc-border', 'cc-points', 'cc-buffed', 'cc-free', 'cc-earn', 'cc-spawns', 'cc-spawn-time', 'cc-spawn-who', 'cc-shrine', 'cc-allow-spawns'): return o.get(online_key('crowd-control', MENU_AP), 0) % 2 == 1
    if flag in ('mw-mode', 'mw-keep-crests', 'mw-keep-keys', 'mw-share-keys', 'mw-border', 'action:mw-user', 'action:mw-room'): return o.get(online_key('multiworld', MENU_AP), 0) % 2 == 1
    if flag == 'cc-earn-rate': return o.get(online_key('crowd-control', MENU_AP), 0) % 2 == 1 and o.get('cc-earn', 0) % 2 == 1
    if flag == 'tracker': return __import__('tracker_link').chosen(o) is not None   # (once a tracker is linked)
    if flag == 'action:open-tracker': return __import__('tracker_link').exe_path(o) is not None
    if flag == 'action:delete': return is_user_preset(current_preset(o))
    if flag == 'action:undo-seed': return bool(o.get('seedcode'))
    if flag == 'action:gdelete:full': return group_current('full', o) not in FULL_LEVELS
    armor = o.get('remove-armor', 0) == 0
    if flag == 'progressive-boots': return o.get('progressive', 0) == 0
    if flag == 'up:boots' or (flag.startswith('item:') and flag[5:] in BOOTS): return (flag == 'up:boots') == tiered_boots(o)
    if flag.startswith('up:'): return o.get('progressive', 0) == 0 and (flag != 'up:armor' or armor)
    if flag.startswith('item:'): return o.get('progressive', 0) == 1 and (flag[5:] not in ARMORS or armor)
    return True


def tiered_boots(o):
    """Item > Progressive Boots: Boots upgrades, each pair with the ones before it (the randomizer places them so only with
    Progressive Items on).  Else each boots item is its own, for its own floor."""
    return o.get('progressive', 0) == 0 and o.get('progressive-boots', 0) % 2 == 1


def preset_edit(o):
    """The rows that edit the preset, as build_seed.run_logic takes them: settings and item pool counts (None: the
    preset's).  Only the rows shown count (upgrades with progressive items, single items without)."""
    e = {'progressiveItems': o.get('progressive', 0) == 0, 'splitBootsEffects': not tiered_boots(o), 'pool': {}, 'moneyDrops': o.get('money-drops', 0) % 2 == 0,
         'itemGilderValues': prices(o)}
    for _, rows in all_tabs():
        for _, flag, shown_, passed in rows:
            if not flag.startswith(EDITS[1:]) or not shown(flag, o): continue
            v = passed[o.get(flag, 0) % len(shown_)]
            if v is None: continue
            if flag == 'start-weapon':
                if v != 'Dagger':                                # (sfb / random: chosen by build_seed.run_logic;
                    e['startWeapon'] = v + ('-ns' if o.get('no-sword', 0) % 2 else '')   # No sword start: never the Dagger)
            elif flag.startswith('start-'): e[{'start-hp': 'startingHealth', 'start-mp': 'startingMana', 'start-gold': 'startingGold'}[flag]] = v
            elif flag.startswith('pool:') or flag.startswith('item:'): e['pool'][flag.split(':', 1)[1]] = v
            else:
                tiers = next(t for k, _, t in UPGRADES if k == flag[3:])
                for i, name in enumerate(tiers): e['pool'][name] = 1 if i < v else 0
    return e


def flags(o):
    out = []
    for _, rows in all_tabs():
        for _, flag, shown_, passed in rows:
            if flag.startswith(EDITS + ('action:', 'cost:')) or flag in PORT_ONLY: continue
            i = o.get(flag, 0) % len(shown_) if flag != 'armor-strength' or o.get('remove-armor', 0) == 0 else 0
            out.append(f'--{flag}={(passed or [s.lower() for s in shown_])[i]}')
    out.append('--preset=default')                     # (no Preset row: always Default)
    out.append('--remove-armor=' + 'NY'[o.get('remove-armor', 0) % 2])   # (no row: the Armor preset's No armor sets it)
    out.append('--armor-strength=' + (('full', 'half', 'quarter')[o.get('armor-strength', 0) % 3] if o.get('remove-armor', 0) == 0 else 'full'))   # (no row: the Armor preset sets it)
    out.append(f"--vessel-heal={'YN'[o.get('vessel-heal', 0) % 2]}")
    out.append(f"--outer-shrine={'NY'[o.get('outer-shrine', 0) % 2 if o.get('lake-shrine', 0) % 2 else 0]}")
    out.append(f"--sluice-warp={'NY'[o.get('sluice-warp', 0) % 2]}")
    out.append('--drops=' + ','.join(k for k in ('healing', 'magic', 'money') if o.get(f'{k}-drops', 0) % 2 == 0))
    out.append('--shop=' + ('consume', 'all', 'once')[o.get('shop-items', 0) % 3])
    out.append(f"--boss-resist={'NY'[o.get('boss-resist', 1) % 2]}")
    out.append(f"--balance={('jp', 'us')[o.get('seed-balance', 0) % 2]}")
    out.append(f"--weapon-balance={'NY'[o.get('weapon-balance', 0) % 2]}")
    out.append(f"--stat-chance={5 * (o.get('stat-chance', 6) % 21)}")
    out.append(f"--boss-spawns={('default', 'random')[o.get('boss-spawns', 0) % 2 if o.get('enemies', 0) % 4 else 0]}")
    out.append(f"--palette-saturation={5 * (o.get('palette-saturation', 16) % 41)}")
    out.append(f"--twin-puzzles={'NY'[o.get('twin-puzzles', 0) % 2 if o.get('mode', 0) == 1 else 0]}")
    return out +['--instant-text=N', '--fast-loads=N', '--preset-edit=' + json.dumps(preset_edit(o), separators=(',', ':'))]


# ------------------------------------------------------------------- the player's presets --
def current_preset(o): return PRESETS[o.get('preset', 0) % len(PRESETS)]


def refresh_presets():
    global PRESETS, TABS
    PRESETS = preset_names(); TABS = _tabs(); _PRESET_DATA.clear()


_PRESET_DATA = {}


def preset_data(name):
    """A preset's settings (read once)."""
    if name not in _PRESET_DATA:
        sys.path.insert(0, str(TOOL)); import build_seed
        _PRESET_DATA[name] = build_seed.read_preset(USER_PRESETS / f'{name}.json' if is_user_preset(name) else TOOL / 'presets' / f'{name}.json')
    return _PRESET_DATA[name]


def effective(o):
    """The preset as the seed will use it: the menu's edits made, the pool balanced (as build_seed.edit_preset);
    the preset alone when the edits cannot fit."""
    import copy
    sys.path.insert(0, str(TOOL)); import build_seed
    p = preset_data(current_preset(o))
    try: return build_seed.edit_preset(copy.deepcopy(p), preset_edit(o))
    except RuntimeError: return p


def row_value(eff, flag, o=None):
    """What an edit row's 'the preset's' stands for: its number in the preset as used (effective); a cost row's,
    the price before the page (base_price)."""
    if flag.startswith('cost:'): return base_price(o or {}, flag[5:])
    gs = eff.get('gameSettings', {}); dist = eff.get('randomizerSettings', {}).get('itemsDistribution', {})
    if flag.startswith('start-'): return gs.get({'start-hp': 'startingHealth', 'start-mp': 'startingMana', 'start-gold': 'startingGold'}[flag], 0)
    if flag.startswith('up:'): return sum(dist.get(t, 0) for k, _, tiers in UPGRADES if k == flag[3:] for t in tiers)
    return dist.get(flag.split(':', 1)[1], 0)


def save_preset(o):
    """Every setting under a name: a preset of its own playing the randomizer (the chosen preset with the menu's edits,
    the pool kept one item a chest: build_seed.edit_preset) and the menu's settings.  A saved preset is saved over;
    otherwise the next free 'Custom n'.  Returns the name."""
    sys.path.insert(0, str(TOOL)); import build_seed
    base = current_preset(o)
    name = base if is_user_preset(base) else next(f'Custom {n}' for n in range(1, 1000) if f'Custom {n}' not in PRESETS)
    src = USER_PRESETS / f'{base}.json' if is_user_preset(base) else TOOL / 'presets' / f'{base}.json'
    p = build_seed.edit_preset(build_seed.read_preset(src), preset_edit(o))
    USER_PRESETS.mkdir(parents=True, exist_ok=True)
    (USER_PRESETS / f'{name}.json').write_text(json.dumps(p, indent=1), encoding='utf-8')
    (USER_PRESETS / f'{name}.menu').write_text(json.dumps({**o, 'preset': name}), encoding='utf-8')
    refresh_presets(); o['preset'] = PRESETS.index(name)
    return name


# Group presets (user 2026-12-19): a few settings under a name, loaded all at once, beside the full presets -
# Life (Preset tab: starting HP, Life Vessels heal), Item (progressive items and the
# item counts), Enemy (the Enemies tab), Shop (what restocks), Drops (healing, magic, money).
# seeds/presets/<group>/<name>.json; 'Default' puts that group's settings back to their defaults.
GROUP_ROWS = {'life': ('start-hp', 'vessel-heal', 'pool:Life Vessel'),
              'armor': ('remove-armor', 'armor-strength', 'up:armor') + tuple(f'item:{a}' for a in ARMORS),
              'item': ('progressive', 'progressive-boots'), 'shop': ('shop-items',), 'drops': ('healing-drops', 'magic-drops', 'money-drops')}
GROUP_KEYS = ('full-preset', 'armor-preset', 'enemy-preset', 'buff-preset', 'item-preset', 'shop-preset', 'drops-preset', 'life-preset')


def group_keys(g, o=None):
    """The menu keys a group preset holds."""
    if g in ('enemy', 'buff'):
        tab = {f for _, f, _, _ in dict(TABS)['Enemies'] if not f.startswith('action:') and f not in GROUP_KEYS}
        return tab & BUFF_KEYS if g == 'buff' else (tab - BUFF_KEYS - {'boss-spawns'}) | {'enemies-order'}
    keys = set(GROUP_ROWS[g])
    if g == 'armor': keys = {'armor-strength', 'remove-armor'}   # (armor strength, or no armor: user 2026-12-20)
    if g == 'item': keys |= ({f for _, f, _, _ in COUNT_ROWS if not f.startswith('action:')} | {k for k in (o or {}) if k.startswith(('pool:', 'up:', 'item:'))}) - {'pool:Life Vessel'} - set(GROUP_ROWS['armor'])   # (vessels: Life; armor: Armor)
    return keys


def cost_keys(o=None):
    """Shop prices and the item costs: in a saved full preset, but no group's (Shop is what restocks: user 2026-12-25)."""
    return {'prices'} | {f for _, f, _, _ in COST_ROWS} | {k for k in (o or {}) if k.startswith('cost:')}


def shop_follow(o):
    """The Shop preset a saved choice means: the one its Shop Restock makes (the old Dinopony's Costs preset only set prices)."""
    o['shop-preset'] = o.get('shop-items', 0) % 3
    return o


def group_builtin(g, name, o):
    """A fixed choice's settings as menu indexes."""
    def count(item, share):                               # (a count row: index 0 is Preset, then 0, 1, 2 ...)
        n = row_value(preset_data(current_preset(o)), f'pool:{item}')
        return 1 + int(n * share)
    if g == 'life':
        share = {'Half vessels': 0.5, 'Quarter vessels': 0.25, 'No vessels': 0, '1 HP': 0}[name]
        out = {'pool:Life Vessel': count('Life Vessel', share)}
        if name == '1 HP': out['start-hp'] = 1                   # (Starting HP 1, no vessels: one hit point all game)
        return out
    if g == 'item':
        share = {'Half healing': 0.5, 'Quarter healing': 0.25, 'No healing': 0}[name]
        return {f'pool:{i}': count(i, share) for i in HEALING}
    if g == 'shop': return {'shop-items': {'All restock': 1, 'No restock': 2}[name]}
    if g == 'armor': return {'Half strength': {'armor-strength': 1}, 'Quarter strength': {'armor-strength': 2}, 'No armor': {'remove-armor': 1}}[name]
    # enemy: Random Enemies (0 Off, 1 Switch, 2 Shuffle, 3 Random), Random stats (0 Enemies, 1 & Bosses, 2 Off),
    # Stat changes (0 Mixed, 1 Buffs), Stat chance (tens), Stat colors (0 none, 1 changed, 2 random), Boss enemy spawns
    if g == 'drops':                                       # (Yes 0 / No 1)
        return {'No healing drops': {'healing-drops': 1}, 'Money only': {'healing-drops': 1, 'magic-drops': 1}}[name]
    if g == 'enemy':
        return {'enemies': {'Switched': 1, 'Shuffled': 2, 'Randomized': 3}[name]}
    # buff: Random stats (0 Enemies, 1 & Bosses, 2 Off), Stat changes (0 Mixed, 1 Buffs), Stat chance (tens),
    # Stat types (0 HP ATK SPD, 1 HP ATK, 2 HP, 3 ATK, 4 SPD), Stat colors (0 none, 1 changed, 2 random)
    return {'Light (Enemy)': {'random-stats': 0, 'stat-changes': 1, 'stat-chance': 5, 'stat-types': 1, 'stat-colors': 1},
            'Medium (Enemy)': {'random-stats': 0, 'stat-changes': 1, 'stat-chance': 10, 'stat-types': 0, 'stat-colors': 1},
            'Heavy (Enemy)': {'random-stats': 0, 'stat-changes': 1, 'stat-chance': 15, 'stat-types': 0, 'stat-colors': 1},
            'Light (Enemy & Boss)': {'random-stats': 1, 'stat-changes': 1, 'stat-chance': 5, 'stat-types': 1, 'stat-colors': 1},
            'Medium (Enemy & Boss)': {'random-stats': 1, 'stat-changes': 1, 'stat-chance': 10, 'stat-types': 0, 'stat-colors': 1},
            'Heavy (Enemy & Boss)': {'random-stats': 1, 'stat-changes': 1, 'stat-chance': 15, 'stat-types': 0, 'stat-colors': 1}}[name]


def group_current(g, o):
    names = group_names(g); return names[o.get(f'{g}-preset', 0) % len(names)]


def group_custom(g, o):
    """True when the settings were changed by hand since the chosen one: the row shows 'Custom'."""
    t = dict(o)
    try: group_load(g, t)
    except (OSError, ValueError, KeyError): return False
    keys = set().union(*(group_keys(x, o) for x in FULL_GROUPS)) if g == 'full' else group_keys(g, o)
    if g == 'full' and group_current(g, o) not in FULL_LEVELS: keys |= cost_keys(o)
    norm = lambda d, k: d.get(k, DEFAULTS.get(k, 0))
    if g == 'buff' or (g == 'full' and group_current(g, o) in FULL_LEVELS): keys -= buff_idle(norm(t, 'random-stats'), norm(o, 'random-stats'))
    return any(norm(t, k) != norm(o, k) for k in keys if k != 'enemies-order')


def buff_idle(a, b):
    """The Stats rows that do not make another buff preset: the looks, and with Random stats off in both all the rest."""
    return BUFF_KEYS - {'random-stats'} if a == b == 2 else {'stat-colors', 'palette-saturation'}


def group_follow(flag, o):
    """A row of the Enemies tab or Shop Restock changed: the Enemy / Buff / Shop preset is the one these rows now make (user 2026-12-24); none: it
    stays, shown as Custom."""
    for g in ('enemy', 'buff', 'shop'):
        if flag not in group_keys(g, o): continue
        for i in range(len(group_names(g))):
            if not group_custom(g, {**o, f'{g}-preset': i}): o[f'{g}-preset'] = i; break


def group_save(g, o):
    """Saves over the chosen one (not Default), else the next free 'Custom n'.  Returns the name."""
    names = group_names(g); cur = group_current(g, o)
    name = cur if cur not in FULL_LEVELS else next(f'Custom {n}' for n in range(1, 1000) if f'Custom {n}' not in names)
    d = USER_PRESETS / GROUP_DIR[g]; d.mkdir(parents=True, exist_ok=True)
    keys = set().union(*(group_keys(x, o) for x in FULL_GROUPS)) if g == 'full' else group_keys(g, o)
    if g == 'full': keys |= cost_keys(o)
    keep = {k: o[k] for k in sorted(keys) if k in o}
    if g in ('enemy', 'full'): keep['enemies-order'] = 1                  # (the menu's order of Random Enemies' values)
    (d / f'{name}.json').write_text(json.dumps(keep), encoding='utf-8')
    refresh_presets(); o[f'{g}-preset'] = group_names(g).index(name)
    return name


def group_load(g, o):
    if g == 'full':                                        # (each group's choice, Default where the level names none)
        names = group_names('full'); name = names[o.get('full-preset', 0) % len(names)]
        level = FULL_LEVELS.get(name, {})
        for sub in FULL_GROUPS:
            o[f'{sub}-preset'] = group_names(sub).index(level.get(sub, 'Default')); group_load(sub, o)
        if name not in FULL_LEVELS:                          # (the player's own: every group's settings as saved)
            for k in cost_keys(o): o.pop(k, None)
            o.update({k: v for k, v in DEFAULTS.items() if k in cost_keys()})
            o.update(json.loads((USER_PRESETS / 'full' / f'{name}.json').read_text(encoding='utf-8'))); enemies_order(o); shop_follow(o)
        o['full-preset'] = names.index(name)
        return name
    name = group_current(g, o)
    for k in group_keys(g, o): o.pop(k, None)
    o.update({k: v for k, v in DEFAULTS.items() if k in group_keys(g)})
    if name == 'Default': pass
    elif name in GROUP_BUILTIN_NAMES.get(g, ()):
        o.update(group_builtin(g, name, o))
        if g == 'enemy': o['enemies-order'] = 1
    else:
        o.update(json.loads((USER_PRESETS / GROUP_DIR[g] / f'{name}.json').read_text(encoding='utf-8')))
        if g == 'enemy': enemies_order(o)
    o[f'{g}-preset'] = group_names(g).index(name)
    return name


def group_delete(g, o):
    name = group_current(g, o)
    if name == 'Default' or name in GROUP_BUILTIN_NAMES.get(g, ()) or name in FULL_LEVELS: return None
    (USER_PRESETS / GROUP_DIR[g] / f'{name}.json').unlink(missing_ok=True)
    refresh_presets(); o[f'{g}-preset'] = 0
    return name


def group_rename(g, o, new):
    old = group_current(g, o); new = ' '.join(new.split())
    if new == old: return new
    if not new or any(c in new for c in '\\/:*?"<>|') or new.endswith('.'): raise ValueError('That name cannot be a file name.')
    if new in group_names(g): raise ValueError(f'{new} already exists.')
    d = USER_PRESETS / GROUP_DIR[g]; (d / f'{old}.json').rename(d / f'{new}.json')
    refresh_presets(); o[f'{g}-preset'] = group_names(g).index(new)
    return new


def rename_preset(o, new):
    """The preset just saved (a 'Custom n') takes the name typed for it."""
    old = current_preset(o); new = ' '.join(new.split())
    if new == old: return new
    if not new or any(c in new for c in '\\/:*?"<>|') or new.endswith('.'): raise ValueError('That name cannot be a file name.')
    if new in PRESETS: raise ValueError(f'{new} already exists.')
    (USER_PRESETS / f'{old}.json').rename(USER_PRESETS / f'{new}.json')
    m = json.loads((USER_PRESETS / f'{old}.menu').read_text(encoding='utf-8')); m['preset'] = new
    (USER_PRESETS / f'{new}.menu').write_text(json.dumps(m), encoding='utf-8'); (USER_PRESETS / f'{old}.menu').unlink()
    refresh_presets(); o['preset'] = PRESETS.index(new)
    return new


def load_preset(o):
    """A saved preset: every setting back as it was saved.  One of the randomizer's: its own values (the edits back
    to Preset)."""
    name = current_preset(o)
    if is_user_preset(name):
        m = json.loads((USER_PRESETS / f'{name}.menu').read_text(encoding='utf-8'))
        o.clear(); o.update(DEFAULTS); o.update(steps_order(m)); shop_follow(enemies_order(o))
    else:
        for k in [k for k in o if k.startswith(EDITS[1:])]: o[k] = 0
    o['preset'] = PRESETS.index(name)
    return name


def reset_options(o):
    """Every setting as on first start: the Default preset, its own values, the default options."""
    o.clear(); o.update(DEFAULTS)
    return 'Default'


def delete_preset(o):
    name = current_preset(o)
    if not is_user_preset(name): return None
    for ext in ('json', 'menu'): (USER_PRESETS / f'{name}.{ext}').unlink(missing_ok=True)
    refresh_presets(); o['preset'] = 0
    return name


# ------------------------------------------------------------------- the game side --
def latest():
    try:
        d = SEEDS / CURRENT.read_text(encoding='utf-8').strip()
        return d if (d / 'seed.json').exists() else None
    except OSError:
        return None


def _modules():
    return [m for n, m in list(sys.modules.items()) if m is not None and (n in ('__main__', 'alundra_remake', 'frontend', 'history_book', 'speedrun', 'combat', 'inventory_ui', 'jp_text', 'bizhawk_state', 'home') or n.startswith('engine.'))]


def _point_at(base, saves):
    from engine import rodata
    rodata._IMG = None
    for m in _modules():
        if hasattr(m, 'ASSETS'): m.ASSETS = base
        if hasattr(m, 'SAVES'): m.SAVES = saves
        sp = getattr(m, 'Sprite', None)
        if sp is not None and hasattr(sp, 'cache'): sp.cache.clear()
        if hasattr(m, 'GLOBAL_HEADERS'):
            m.GLOBAL_HEADERS = json.loads((base / 'sprites' / 'global_headers.json').read_text()).get('sprite_headers', {})
        if hasattr(m, 'MAP_SIZES'):
            m.MAP_SIZES = {int(k): v for k, v in json.loads((base / 'maps' / 'map_sizes.json').read_text()).items()}
        if isinstance(getattr(m, 'ITEMS', None), dict) and (base / 'text' / 'etc_usa.json').exists():
            m.ITEMS = json.loads((base / 'text' / 'etc_usa.json').read_text(encoding='utf-8')).get('items', {})
        game = getattr(m, 'Game', None)
        if game is not None and hasattr(game, '_EU'): game._EU = {}
        if game is not None and hasattr(game, '_JP_MAPS'): game._JP_MAPS = None   # (a seed's own JP lines: lang_text.py)


def activate(folder):
    global active, root
    root = Path(folder); active = json.loads((root / 'seed.json').read_text(encoding='utf-8'))
    (root / 'saves').mkdir(exist_ok=True)
    _point_at(root / 'assets', root / 'saves')
    __import__('tracker_link').start(root)          # (Seeds > Tracker: on, the linked tracker starts with this seed)
    global bridge
    if bridge is not None: bridge.stop(); bridge = None
    if active.get('archipelago'):
        import apbridge
        bridge = apbridge.Bridge(root)
    start_cc()
    start_mw()
    global autosave
    autosave = load_options().get('autosave', 0) % 2 == 1


def has_saves():
    """Does the running seed have a saved game (a file on one of its memory cards)?"""
    for n in ('card1.mcd', 'card2.mcd'):
        try: raw = (root / 'saves' / n).read_bytes()
        except (OSError, TypeError): continue
        if raw[:11] == b'123-456-STD': raw = raw[0x80:]
        if raw[:2] == b'MC' and any(raw[i * 0x80:i * 0x80 + 1] == b'\x51' for i in range(1, 16)): return True
    return False


def seed_id():
    """The running seed, the same on every computer that made it (its name and what it changes): Multiworld's room key."""
    if active is None or active.get('archipelago'): return ''   # (Archipelago: each player's own seed - no check, user 2026-12-22)
    import hashlib
    return hashlib.md5(json.dumps([active.get(k) for k in ('name', 'writes', 'shop', 'variants')], sort_keys=True, default=str).encode()).hexdigest()[:12]


def start_mw():
    """Seeds > Multiworld: on (with a username), the game joins the room."""
    global mw
    if mw is not None: mw.stop()
    mw = None
    o = load_options()
    if o.get(online_key('multiworld'), 0) % 2 == 0 or not str(o.get('mw-user', '') or '').strip(): return
    import mwbridge
    mw = mwbridge.Multiworld(o['mw-user'], str(o.get('mw-room', '') or ''), (2, 0, 1)[o.get('mw-mode', 0) % 3],
                            keep_crests=o.get('mw-keep-crests', 1) % 2 == 1, keep_keys=o.get('mw-keep-keys', 0) % 2 == 1, seed=seed_id(), share_keys=o.get('mw-share-keys', 0) % 2 == 1,
                            border=o.get('mw-border', 1) % 2 == 1)


def mw_claim(flag):
    """MULTIWORLD: a chest opened here taken in the room first ('won' / 'lost' / 'wait'); no room: 'won'."""
    r = mw.claim(flag) if mw is not None and not getattr(mw, 'other_seed', False) else 'won'
    if r == 'lost':                                # (the one who lost it is told why it is empty)
        who = getattr(mw, 'claim_by', {}).get(flag & 0x7FFF)
        mw._say(f'Chest already opened by {who}' if isinstance(who, str) and who else 'Chest already opened by another player')
    return r


def start_cc():
    """Seeds > Crowd Control: on, a randomizer seed (not Archipelago) runs the CC script."""
    global cc
    if cc is not None: cc.stop()
    cc = None
    o = load_options()
    if active is None or o.get(online_key('crowd-control'), 0) % 2 == 0: return
    import ccbridge
    cc = ccbridge.CrowdControl(border=o.get('cc-border', 0) % 2 == 1, channel=str(o.get('cc-channel', '') or ''),
                               points=o.get('cc-points', 0) % 2 == 1, buffed=o.get('cc-buffed', 0) % 2 == 1, free=o.get('cc-free', 0) % 2 == 1,
                               earn=CC_EARN[o.get('cc-earn-rate', 9) % len(CC_EARN)] if o.get('cc-earn', 0) % 2 == 1 else 0,
                               spawns=CC_SPAWNS[o.get('cc-spawns', 2) % len(CC_SPAWNS)], window=CC_SPAWN_TIME[o.get('cc-spawn-time', 3) % len(CC_SPAWN_TIME)],
                               spawn_all=o.get('cc-spawn-who', 0) % 2 == 1, shrine=o.get('cc-shrine', 1) % 2 == 1, allow=o.get('cc-allow-spawns', 0) % 2 == 0)


def deactivate():
    global active, root
    global bridge, cc
    if bridge is not None: bridge.stop(); bridge = None
    if cc is not None: cc.stop()
    cc = None
    global mw
    if mw is not None: mw.stop()
    mw = None
    if active is None: return
    active = root = None
    _point_at(STOCK, HOME / 'saves')


def exe_data():
    return (root / 'assets' if active else STOCK) / 'exe_data.bin'


def new_game_start():
    TW, TH = 24, 16
    return active['map'], (active['x'] * TW + TW // 2, active['y'] * TH + TH // 2, 0)


def after_flags_reset(g):
    """The injected init (PatchNewGame): the starting flags, the map variants, the item objects' physics."""
    if active is None: return
    m = g.mem
    for a, v in active['writes']: m.w16(a, v)
    for a in range(0x800CC004, 0x800CC168, 4):
        p = m.u32(a)
        if p != 0xFFFFFFFF and 0x80000000 <= p < 0x801FFFF8:
            m.w32(p, 0x800FEFB4); m.w32(p + 4, 0x800FEFFC)


def new_game(g, calls, x, y, z):
    """A new game's map, respawn point and starting stats (the patched immediates)."""
    if active is None: return x, y, z
    m = g.mem; c = active
    m.w32(0x801DD324, c['map']); m.w32(0x801DD328, c['x']); m.w32(0x801DD32C, c['y']); m.w32(0x801DD330, 0)
    calls.call(g, 0x8004F2DC, c['hp']); calls.call(g, 0x8004F3A8, c['hp'])
    calls.call(g, 0x8004F474, c['mp']); calls.call(g, 0x8004F540, c['mp']); calls.call(g, 0x8004F60C, c['gold'])
    return c['x'], c['y'], 0


def progressive(g, n):
    """PatchProgressiveItems' injected function: an upgrade gives the next tier of its slot.  (Not for the items a new
    game starts with, gamestart.py: the game obtains those without it.)"""
    if active is None or not active.get('progressive') or starting: return n
    if active.get('split_boots'):
        if n > 0x18 or 0x19 <= n <= 0x1C: return n
    elif n > 0x1D: return n
    from engine import rodata as R, menu
    REC = 0x800BBE50
    slot = g.mem.s16(REC + 10 * n)
    best = menu.best_of_group(g, slot)
    if n in UPGRADE_FIRST and best in UPGRADE_FIRST:             # (one too many, got before 2026-12-28: his best real tier)
        had = [k for k in range(61) if k not in UPGRADE_FIRST and g.mem.s16(REC + 10 * k) == slot and menu.has_item(g, k)]
        best = max(had, key=lambda k: g.mem.s16(REC + 10 * k + 4), default=-1)
    tier = 0 if best < 0 else g.mem.s16(REC + 10 * best + 4) + 1
    for k in range(61):
        if g.mem.s16(REC + 10 * k) == slot and g.mem.s16(REC + 10 * k + 4) == tier: return k
    return best if n in UPGRADE_FIRST and best >= 0 else n       # (all had, a shop's restocked slot: the raw upgrade, rank 64, took his best one's place)


# An upgrade shows the item it would give now (user 2026-12-28): the seed's files hold its first tier's picture
# (build_seed.UPGRADE_LOOK), the port draws the next tier's over it - in old seeds too.  upgrade: the item of that picture.
UPGRADE_FIRST = {11: 2, 12: 9, 13: 5, 15: 19, 21: 43, 22: 45, 23: 47, 24: 49, 29: 25}
_SHOWN_AT = None


def upgrades_mended(g):
    """A save with a raw upgrade in the inventory (one too many bought before 2026-12-28: it stood in for his best weapon
    or armor): it goes, for the tier he lacks if there is one.  At every map coming in and save state loaded."""
    if active is None or not active.get('progressive'): return
    from engine import menu
    inv = g.mem.u32(0x80119AEC)                      # (0: before the game's memory is set up)
    if not inv: return
    for n in UPGRADE_FIRST:
        if (n == 29 and active.get('split_boots')) or g.mem.s16(inv + 4 * n + 2) <= 0: continue
        g.mem.w16(inv + 4 * n + 2, 0)
        k = progressive(g, n)
        if k != n and not menu.has_item(g, k): g.mem.w16(inv + 4 * k + 2, 1)


def upgrade_shown(g, n):
    """The item whose picture item n shows: the one he would get; all had, his best."""
    if active is None or not active.get('progressive'): return n
    return progressive(g, n)


def shown_global(g, catalogue):
    """The global sprite drawn for an item's (item + 0x1E) that rises from a chest or drops."""
    return upgrade_shown(g, catalogue - 0x1E) + 0x1E if 0x1F <= catalogue <= 0x3B else catalogue


def shown_place(g, m, index, catalogue):
    """The same for an item lying on a map (shops, tables: the randomizer's own places)."""
    global _SHOWN_AT
    if active is None or not active.get('progressive') or not 0x1F <= catalogue < 0x80: return catalogue
    if _SHOWN_AT is None:
        import gzip
        T = json.loads(gzip.decompress((TOOL / 'tables' / 'tables.json.gz').read_bytes()))
        _SHOWN_AT = {(p['map'], p['index']) for e in T['places'].values() for p in e.get('spriteAddress', ())} | {(134, 17), (258, 8)}   # (Merrick's table, Naomi's armor slot)
    if (m, index) not in _SHOWN_AT: return catalogue
    n = catalogue - 0x1E
    up = next((u for u, first in UPGRADE_FIRST.items() if first == n and not (u == 29 and active.get('split_boots'))), n)
    return upgrade_shown(g, up) + 0x1E


def shown_again(g, but=None):
    """An upgrade was got: the ones still lying here show their next (but: the slot being sold - he holds it up as it
    was; its script then puts a new one on the counter, whose picture make_actor picks)."""
    if active is None or not active.get('progressive'): return
    from alundra_remake import Sprite
    for a in g.slots:
        rec = getattr(a, 'record', None) if a is not None else None
        if rec is None or rec['index'] == but or not a.alive or not 0x1F <= rec['catalogue'] < 0x80: continue
        cat = shown_place(g, g.map.id, rec['index'], rec['catalogue'])
        if (g.map.id, rec['index']) in _SHOWN_AT:
            sp = Sprite.get(g.map.sprite_folder(cat))
            if sp is not None: a.anim.sprite = sp


DREAM_ROOMS = {r: i for i, rooms in enumerate(((44, 45, 46), (41, 42, 43, 47), (100, 101, 102, 103, 104, 105, 106, 107, 108, 449),
               (123, 124, 125, 126, 127, 128), (109, 110, 111, 112, 113, 114), (48, 49, 50, 51, 52, 53, 54, 435, 436, 437, 438, 469),
               (308, 309, 310, 440, 441, 442, 468), (362, 363))) for r in rooms}
DREAM_TARGETS = {179: 0, 196: 1, 240: 2, 229: 3, 147: 4, 270: 5, 393: 6, 366: 7}
DREAM_DOORS = ((5, 33), (15, 52), (12, 33), (46, 52), (5, 33), (47, 35), (26, 54), (20, 18))


def dream_warp(g):
    """PatchDreamDungeon's wrapper of op 53: a nightmare's completion warp lands outside its door in
    Inoa (map 241) with movement unlocked."""
    if active is None or not active.get('dreams'): return
    i = DREAM_ROOMS.get(g.cur_map)
    if i is None or DREAM_TARGETS.get(g.warp_map) != i: return
    x, y = DREAM_DOORS[i]
    m, x, y, z = active.get('dream_exits', {}).get(str(i)) or (241, x, y + 1, 0)   # (Dungeon Rando: outside the door that leads to it)
    g.warp_map = m; g.warp_x = (x * 24 + 12) << 16; g.warp_y = (y * 16 + 8) << 16; g.warp_z = (z * 16) << 16
    g.mode_flags &= ~4                                   # (the movement lock, 0x801F0060 bit 2)
    g.player_locked = False                              # (the port's mirror of it, what MovePlayer reads)


def install_ops(handlers):
    """The injected event instructions: C5 (5 bytes) and C6 (3 bytes) do nothing."""
    stock5, stock6 = handlers.get(0xC5), handlers.get(0xC6)
    def c5(vm, lg, ow, v, st, row): return 5 if active is not None else stock5(vm, lg, ow, v, st, row)
    def c6(vm, lg, ow, v, st, row): return 3 if active is not None else stock6(vm, lg, ow, v, st, row)
    def c7(vm, lg, ow, v, st, row):                     # (a seed's door to Melzas: has all of these items)
        from engine import menu
        st.result = int(all(menu.has_item(vm.g, i) > 0 for i in v[1:10] if i))
        return 10
    handlers[0xC5] = c5; handlers[0xC6] = c6; handlers[0xC7] = c7


WORKER_PID = SEEDS / 'worker.pid'


def stop_worker():
    """Ends the worker an earlier Generate started (still running after the game closed, or a second press)."""
    try: pid = int(WORKER_PID.read_text())
    except (OSError, ValueError): return
    try:
        out = subprocess.run(['wmic', 'process', 'where', f'ProcessId={pid}', 'get', 'CommandLine'], capture_output=True, text=True, creationflags=NO_WINDOW).stdout
        if '--worker' in out: subprocess.run(['taskkill', '/F', '/T', '/PID', str(pid)], capture_output=True, creationflags=NO_WINDOW)
    except OSError: pass
    try: WORKER_PID.unlink()
    except OSError: pass


class Generator:
    """The worker process, seen from the menu."""
    def __init__(self, options):
        SEEDS.mkdir(exist_ok=True)
        stop_worker()                                    # (one worker at a time: two in one work folder break each other, user 2026-12-21)
        OPTIONS.write_text(json.dumps(options)); PROGRESS.write_text('Starting')
        cmd = [sys.executable, '--run-script'] if getattr(sys, 'frozen', False) else [sys.executable, '-u']
        self.p = subprocess.Popen([*cmd, str(Path(__file__).resolve()), '--worker'], cwd=str(SEEDS), creationflags=NO_WINDOW,
                                  stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        WORKER_PID.write_text(str(self.p.pid))
        import atexit; atexit.register(self.cancel)      # (closing the game ends its worker: none left running, user 2026-12-21)

    def read(self):
        """progress.txt (the percent, then the text); a read that meets the worker's write keeps the last one."""
        try: t = PROGRESS.read_text(encoding='utf-8')
        except OSError: t = ''
        if t and t.split('\n', 1)[-1].strip(): self.last = t      # (a read mid-write: the last whole one)
        return getattr(self, 'last', '')

    def status(self):
        t = self.read(); return t.split('\n', 1)[1] if '\n' in t else t

    def percent(self):
        t = self.read(); return int(t.split('\n', 1)[0]) if '\n' in t else None

    def finished(self): return self.p.poll() is not None

    def cancel(self):
        """Ends the worker (and its children) if it is still running."""
        if self.p.poll() is None:
            try: subprocess.run(['taskkill', '/F', '/T', '/PID', str(self.p.pid)], capture_output=True, creationflags=NO_WINDOW)
            except OSError: self.p.kill()
            try: PROGRESS.write_text('Cancelled')
            except OSError: pass


def find_patch():
    import tkinter as tk
    from tkinter import filedialog
    r = tk.Tk(); r.withdraw()
    p = filedialog.askopenfilename(title='Your Archipelago patch', filetypes=[('Alundra patch', '*.apalundra')])
    r.destroy()
    return Path(p) if p else None


# --------------------------------------------------------------------- the worker --
SAID = [0, 0.0]                                     # (the worker's last percent: a line without one keeps it)


def say(t, p=None):
    if p is not None: SAID[0] = p
    import time; now = time.monotonic()
    if t.startswith('All Doors: mixing') and now - SAID[1] < 0.1: return   # (hundreds a second: the file is written ten times a second, user 2026-12-21)
    SAID[1] = now
    PROGRESS.write_text(f'{SAID[0]}\n{t}', encoding='utf-8')


def merge(stock, over, pool=None, todo=None):
    """Whatever the seed did not keep comes from assets/: junctions for folders it lacks, hard links for
    files, at every depth (a folder's frames are read from its pack when it has one: game/packs.py).
    pool: the folders below are merged on its threads, their futures added to todo."""
    import _winapi
    packed = (stock / '_pack.bin').exists()
    for e in stock.iterdir():
        if packed and e.suffix == '.png' and e.name[0].isdigit(): continue
        t = over / e.name
        if e.is_dir():
            if not t.exists(): _winapi.CreateJunction(str(e), str(t))
            elif not os.stat(t, follow_symlinks=False).st_reparse_tag:
                if pool is None: merge(e, t)
                else: todo.append(pool.submit(merge, e, t, pool, todo))
        elif not t.exists():
            try: os.link(e, t)
            except OSError: shutil.copyfile(e, t)


def worker():
    sys.path.insert(0, str(TOOL))
    import build_seed
    patch = json.loads(OPTIONS.read_text()).get('appatch')
    work = SEEDS / 'work'; shutil.rmtree(work, ignore_errors=True); (work / 'out').mkdir(parents=True)
    names = {}; code = None
    if patch:
        placements, names, settings = read_patch(patch)
        (work / 'placements.json').write_text(json.dumps(placements))
        (work / 'foreign_names.json').write_text(json.dumps(names))   # (the shops' texts: other players' items by name)
        args = [*patch_flags(settings), f"--placements={work / 'placements.json'}", f"--foreign-names={work / 'foreign_names.json'}"]
        if settings.get('twins_gate') != 'fire_wand': args.append('--twins=crests')   # (placed for the twins' old gate, before 2026-12-24)
        if settings.get('nava_sword') == 'Y': args.append('--nava-sword=Y')           # (Nava's Keep: filled asking for a blade, 2026-12-25)
    else:
        opts = load_options(); code = opts.get('seedcode')    # (the code stays: its settings locked until Undo seed)
        args = code_args(code, work) if code else flags(opts)
    try:
        spoiler, seed = build_seed.build(args, STOCK, work / 'out', say)
        name = spoiler['hashSentence']
        if patch:
            seed['foreign'] = build_seed.chest_names(STOCK, names); seed['archipelago'] = True; name = seed['name'] = 'AP ' + Path(patch).stem
            spoiler = {'archipelago': str(patch), 'gameSettings': spoiler['gameSettings']}
        say('Finishing', 66)
        if not patch and code:                               # (a shared seed never replaces one with saves)
            base = name; k = 2
            while (SEEDS / name).exists(): name = seed['name'] = f'{base} ({k})'; k += 1
        folder = SEEDS / name
        if patch and (folder / 'saves').is_dir() and not (work / 'saves').exists():   # (Apply Patch again, the same room: its saves stay)
            shutil.move(str(folder / 'saves'), str(work / 'saves'))
        shutil.rmtree(folder, ignore_errors=True); folder.mkdir()
        if (work / 'saves').is_dir(): shutil.move(str(work / 'saves'), str(folder / 'saves'))
        if not patch and build_seed.LAST_PRESET is not None:
            preset = {**build_seed.LAST_PRESET, 'seed': build_seed.permalink_seed(spoiler['permalink'])}
            (folder / 'share.json').write_text(json.dumps({'preset': preset, 'args': share_args(args), 'menu': seed_menu(opts)}), encoding='utf-8')
        shutil.move(str(work / 'out'), str(folder / 'assets'))
        import packs                                     # the maps the seed changed: their own map packs
        from concurrent.futures import ThreadPoolExecutor
        with ThreadPoolExecutor(8) as pool:              # (file system waits: on threads)
            todo = []; merge(STOCK, folder / 'assets', pool, todo)
            while todo: todo.pop().result()
            say('Finishing', 99)
            # (user 2026-12-21: no map packs - the stock maps have none either, their files are read as they are; packing every
            #  map took 15 s of each seed)
        (folder / 'spoiler.json').write_text(json.dumps(spoiler, indent=1), encoding='utf-8')
        (folder / 'seed.json').write_text(json.dumps(seed), encoding='utf-8')
        CURRENT.write_text(name, encoding='utf-8')
    finally:
        shutil.rmtree(work, ignore_errors=True)
    say('Done', 100)



# ------------------------------------------------------------------- shared seeds --
CODE_PREFIX = 'ALUNDRA1-'
_OLD_LEAKS = ('--ap-crowd-control=', '--ap-multiworld=', '--cc-allow-spawns=', '--mw-share-keys=')   # (in seeds made before 2026-12-24)
_NOT_SHARED = ('--preset=', '--preset-edit=', '--user-presets=', '--permalink=', '--placements=')


def share_args(args):
    """The arguments a code carries besides the permalink: the options the permalink does not hold (the port's)."""
    return [a for a in args if not a.startswith(_NOT_SHARED + _OLD_LEAKS)]


def seed_folders():
    """The seeds made before, newest first: [(name, folder)]."""
    try: found = [d for d in SEEDS.iterdir() if d.is_dir() and (d / 'seed.json').exists()]
    except OSError: return []
    return [(d.name, d) for d in sorted(found, key=lambda d: (d / 'seed.json').stat().st_mtime, reverse=True)]


def share_code(folder):
    """The code that makes the same seed elsewhere (None: an Archipelago seed, or no seed)."""
    import base64, zlib
    if folder is None: return None
    try: share = json.loads((Path(folder) / 'share.json').read_text(encoding='utf-8'))
    except (OSError, ValueError):
        try: spoiler = json.loads((Path(folder) / 'spoiler.json').read_text(encoding='utf-8'))
        except (OSError, ValueError): return None
        if 'permalink' not in spoiler: return None
        share = {'permalink': spoiler['permalink'], 'args': []}          # (a seed made before codes: the permalink only)
    short = short_code(share)
    if short: return short
    raw = zlib.compress(json.dumps(share, separators=(',', ':')).encode('utf-8'), 9)
    return CODE_PREFIX + base64.urlsafe_b64encode(raw).decode('ascii').rstrip('=')


# Short codes (user 2026-12-22: "make the share seed shorter somehow"): the seed number and the menu choices that differ
# from DEFAULTS, each choice as (crc16 of its name, its value) - not the whole preset (~1940 characters before, ~90 now).
# The other game rebuilds the preset and arguments from those choices (build_seed.seed_preset, flags); whatever does
# not rebuild the same (a random start weapon, a player preset) rides along as a JSON difference.
SHORT_PREFIX = 'A2-'


def _crc16(t):
    import zlib
    return zlib.crc32(t.encode('utf-8')) & 0xFFFF


def _menu_keys():
    """{crc16: flag} of every seed choice (the menu's rows, the item counts, the shop prices)."""
    keys = {flag for _, rows in all_tabs() + (('Costs', COST_ROWS),) for _, flag, *_ in rows if seed_flag(flag)} | set(DEFAULTS)
    return {_crc16(k): k for k in sorted(k for k in keys if seed_flag(k))}


def _rebuilt(menu):
    """The preset and arguments these menu choices make (as the maker's game made them, before its seed number)."""
    sys.path.insert(0, str(TOOL)); import build_seed as bs
    o = dict(DEFAULTS); o.update(menu)
    args = flags(o)
    edit = next(json.loads(a.split('=', 1)[1]) for a in args if a.startswith('--preset-edit='))
    name = next((a.split('=', 1)[1] for a in args if a.startswith('--preset=')), 'default')
    pf = TOOL / 'presets' / f'{name}.json'
    base = bs.read_preset(pf) if pf.exists() else {}
    return bs.seed_preset(base, edit, args, '--doors=A' in args), share_args(args)


def _diff(a, b):
    """What turns a into b (dicts key by key; '-': keys b lacks)."""
    if isinstance(a, dict) and isinstance(b, dict):
        out = {k: _diff(a.get(k), v) for k, v in b.items() if a.get(k) != v}
        gone = [k for k in a if k not in b]
        if gone: out['-'] = gone
        return out
    return b


def _undiff(a, d):
    if not isinstance(d, dict) or not isinstance(a, dict): return d
    out = {k: v for k, v in a.items() if k not in d.get('-', [])}
    for k, v in d.items():
        if k != '-': out[k] = _undiff(a.get(k), v)
    return out


def _varint(n, out):
    n = (n << 1) ^ (n >> 63)                       # (zigzag: negatives too)
    while True:
        b = n & 0x7F; n >>= 7
        out.append(b | (0x80 if n else 0))
        if not n: return


def _unvarint(data, i):
    n = shift = 0
    while True:
        b = data[i]; i += 1; n |= (b & 0x7F) << shift; shift += 7
        if not b & 0x80: return (n >> 1) ^ -(n & 1), i


def short_code(share):
    """A share's short code, or None (no menu kept with it, or a choice that is not a whole number)."""
    import base64, zlib
    menu = share.get('menu'); preset = share.get('preset')
    if not isinstance(menu, dict) or not isinstance(preset, dict) or 'seed' not in preset: return None
    keys = _menu_keys(); crc = {v: k for k, v in keys.items()}
    # (a choice no menu has any more is left out: what the code rebuilds is compared below)
    md = {k: v for k, v in menu.items() if k in crc and DEFAULTS.get(k) != v}
    if any(not isinstance(v, int) or isinstance(v, bool) for k, v in md.items()): return None
    try: built, args = _rebuilt(menu)
    except Exception: return None
    extra = _diff(built, preset); extra.pop('seed', None)
    if args != share_args(share.get('args', args)): return None            # (the options would not rebuild the same: the long code)
    out = bytearray([2]); _varint(int(preset['seed']), out); _varint(len(md), out)
    for k, v in sorted(md.items()):
        out += crc[k].to_bytes(2, 'little'); _varint(v, out)
    if extra: out += zlib.compress(json.dumps(extra, separators=(',', ':')).encode('utf-8'), 9)
    out.append(zlib.crc32(bytes(out)) & 0xFF)
    return SHORT_PREFIX + base64.urlsafe_b64encode(bytes(out)).decode('ascii').rstrip('=')


def read_short(body):
    """A short code's share {'preset', 'args', 'menu'} (ValueError: damaged, or made by another version's menu)."""
    import base64, zlib, binascii
    try: data = base64.urlsafe_b64decode(body + '=' * (-len(body) % 4))
    except (binascii.Error, ValueError): raise ValueError('That seed code is damaged.')
    if len(data) < 4 or data[0] != 2 or zlib.crc32(data[:-1]) & 0xFF != data[-1]: raise ValueError('That seed code is damaged.')
    data = data[:-1]; keys = _menu_keys()
    try:
        seed, i = _unvarint(data, 1); n, i = _unvarint(data, i); menu = {}
        for _ in range(n):
            c = int.from_bytes(data[i:i + 2], 'little'); v, i = _unvarint(data, i + 2)
            if c not in keys: raise ValueError('That seed code was made by another version of the game.')
            menu[keys[c]] = v
        extra = json.loads(zlib.decompress(data[i:])) if i < len(data) else {}
    except (IndexError, zlib.error): raise ValueError('That seed code is damaged.')
    built, args = _rebuilt(menu)
    preset = _undiff(built, extra); preset['seed'] = seed
    return {'preset': preset, 'args': args, 'menu': menu}


def read_code(code):
    """A shared code's {'permalink', 'args'}; ValueError when it is not one."""
    import base64, zlib, binascii
    code = ''.join(code.split())
    if code.startswith(SHORT_PREFIX): return read_short(code[len(SHORT_PREFIX):])
    if not code.startswith(CODE_PREFIX): raise ValueError('That is not a seed code.')
    body = code[len(CODE_PREFIX):]
    try: share = json.loads(zlib.decompress(base64.urlsafe_b64decode(body + '=' * (-len(body) % 4))))
    except (binascii.Error, zlib.error, ValueError): raise ValueError('That seed code is damaged.')
    if not isinstance(share, dict) or not isinstance(share.get('args', []), list) or \
            not (isinstance(share.get('preset'), dict) or isinstance(share.get('permalink'), str)):
        raise ValueError('That seed code is damaged.')
    return share


def code_args(code, work):
    """The randomizer's arguments for a code: its preset (with the seed number) as a player preset, and its options."""
    share = read_code(code)
    if 'preset' not in share: return [*share_args(share.get('args', [])), f"--permalink={share['permalink']}"]   # (a seed made before codes)
    own = Path(work) / 'shared_preset'; own.mkdir(parents=True, exist_ok=True)
    (own / '_shared.json').write_text(json.dumps(share['preset']), encoding='utf-8')
    return [*share_args(share.get('args', [])), '--preset=_shared', f'--user-presets={own}']


# (user 2026-12-20: "Shared seed when entered locks the setting to that seeds settings pick by the person who made the
#  seed, the options undo seed show in seed settings to unlock the settings again")
def _personal():                                   # (the player's own rows - Seeds tab, Crowd Control, Multiworld: never locked)
    out = {'ap-crowd-control', 'ap-multiworld', 'cc-channel', 'mw-user', 'mw-room', 'seedcode', 'unlocked', 'steps-order', 'enemies-order', 'appatch', 'visual-tracker', 'visual-layout', 'visual-size', 'visual-colour', 'visual-top', 'visual-cons', 'share-tools'}
    for name, rows in TABS:
        if name in ('Seeds', 'Online'): out |= {r[1] for r in rows}
    return out | {r[1] for r in CC_ROWS + MW_ROWS}


def seed_flag(flag):
    """A choice the seed is made from (what a seed code carries and locks)."""
    return not flag.startswith('action:') and flag not in _personal()


def seed_menu(o): return {k: v for k, v in o.items() if seed_flag(k)}


def lock_code(o, code):
    """A seed code entered: its maker's choices replace the menu's (the player's are kept to put back), locked."""
    share = read_code(code)
    if not o.get('seedcode'): o['unlocked'] = seed_menu(o)
    menu = share.get('menu')
    if isinstance(menu, dict):
        for k in [k for k in o if seed_flag(k)]: del o[k]
        o.update({k: v for k, v in DEFAULTS.items() if seed_flag(k)}); o.update({k: v for k, v in menu.items() if seed_flag(k)})
        if o.get('full-preset', 0) >= len(FULL_LEVELS): o['full-preset'] = 0   # (the maker's own saved preset: Custom here)
    o['seedcode'] = ''.join(code.split())


def unlock_code(o):
    """Undo seed: the player's own choices back, unlocked."""
    back = o.pop('unlocked', None); o.pop('seedcode', None)
    if isinstance(back, dict):
        for k in [k for k in o if seed_flag(k)]: del o[k]
        o.update({k: v for k, v in DEFAULTS.items() if seed_flag(k)}); o.update(back)


def copy_text(text):
    """To the clipboard (Windows' clip)."""
    subprocess.run(['clip'], input=text.encode('utf-16-le'), creationflags=NO_WINDOW, check=True)

AP_NAMES = {'Mining Bomb': 'Bomb', 'Magic Elixir': 'Magic Elixyr', 'Strength Elixir': 'Strength Elixyr', 'Earth Magic': 'Earth Magic upgrade', 'Water Magic': 'Water Magic upgrade',
            'Fire Magic': 'Fire Magic upgrade', 'Wind Magic': 'Wind Magic upgrade', 'Sword Upgrade': 'Sword upgrade', 'Flail Upgrade': 'Flail upgrade', 'Bow Upgrade': 'Bow upgrade', 'Armor Upgrade': 'Armor upgrade', 'Boots Upgrade': 'Boots upgrade'}


AP_HOLDER, AP_HOLDER_ID = 'Book of Elna', 88              # (the item an other player's item is placed as)


def read_patch(patch):
    """The .apalundra's placements (in the randomizer's item names), other players' names and options."""
    import zipfile
    with zipfile.ZipFile(patch) as z:
        get = lambda n: json.loads(z.read(n)) if n in z.namelist() else {}
        placements = get('placements.json')['placements']
        foreign = get('foreign.json')
        # (an other player's item: the Book of Elna holds it, whatever an older patch wrote there - the Sluice
        # Key is the Sluice Key again, user 2026-12-20)
        old = not foreign                                    # (a patch without foreign.json wrote 'Sluice Key' for them)
        return {k: AP_HOLDER if k in foreign or (old and v == 'Sluice Key') else AP_NAMES.get(v, v) for k, v in placements.items()}, foreign, get('settings.json')


def patch_flags(settings):
    """The yaml's port options as the randomizer's arguments."""
    if isinstance(settings.get('randomizer'), dict): return ap_flags(settings['randomizer'])
    types = {'hp_atk_spd': 'hp,atk,spd', 'hp_atk': 'hp,atk'}
    g = settings.get; yn = lambda k, d: 'YN'[g(k, d) != 'yes']
    drops = [k for k in ('healing', 'magic') if g(f'{k}_drops', 'yes') == 'yes'] + ['money']   # (Money drops: in logic, always on)
    return ['--preset=default', '--mode=classic', '--instant-text=N', '--remove-armor=N', '--fast-loads=N', f"--armor-strength={g('armor_strength', 'full')}",
            f"--enemies={g('random_enemies', 'off')}", f"--boss-spawns={g('boss_spawns', 'default') if g('random_enemies', 'off') != 'off' else 'default'}", f"--random-stats={g('random_stats', 'off')}", f"--stat-changes={g('stat_changes', 'buffs')}",
            f"--stat-types={types.get(g('stat_types'), g('stat_types', 'hp,atk,spd'))}", f"--stat-colors={g('stat_colors', 'no_change').replace('_', '-')}",
            f"--stat-chance={int(g('stat_chance', 100))}", f"--palette-saturation={int(g('palette_saturation', 80))}", f"--balance={g('enemy_balance', 'jp')}", f"--boss-resist={'NY'[g('boss_resist', 'adjusted') == 'adjusted']}",
            f"--weapon-balance={'NY'[g('weapon_balance', 'original') == 'adjusted']}", f"--vessel-heal={yn('vessel_heal', 'yes')}", f"--sluice-warp={'NY'[g('sluice_key_warp', 'off') == 'on']}", '--drops=' + ','.join(drops),
            '--preset-edit=' + json.dumps({'itemGilderValues': prices(dict(DEFAULTS))}, separators=(',', ':'))]   # (the Default shop prices, user 2026-12-20)


AP_FIXED = {'dream-priority': 1, 'lake-shrine': 0, 'outer-shrine': 0, 'doors': 0, 'preset': 0, 'progressive': 0, 'remove-armor': 0, 'money-drops': 0}   # (Archipelago's logic and pool: apyaml.AP_FIXED)


def ap_flags(rs):
    """The yaml's randomizer_settings (the Randomizer menu's flag: value written) as the randomizer's arguments:
    the menu's own flags(), with the rows Archipelago decides fixed and no item pool edits (the patch places every item)."""
    o = dict(DEFAULTS)
    for _, rows in all_tabs() + (('Costs', COST_ROWS),):
        for _, flag, shown_, passed in rows:
            if flag not in rs or flag in AP_FIXED: continue
            vals = [str(v).lower() if v is not None else 'preset' for v in (passed or shown_)]
            if str(rs[flag]).lower() in vals: o[flag] = vals.index(str(rs[flag]).lower())
    if str(rs.get('armor-strength', '')).lower() in ('full', 'half', 'quarter'):   # (no menu row: the Armor preset's)
        o['armor-strength'] = ('full', 'half', 'quarter').index(str(rs['armor-strength']).lower())
    o.update(AP_FIXED)
    out = [a for a in flags(o) if not a.startswith(('--preset-edit=', '--user-presets='))]
    e = preset_edit(o); e['pool'] = {}
    return out + ['--preset-edit=' + json.dumps(e, separators=(',', ':'))]


def foreign_text(g, msg, flag):
    """ARCHIPELAGO: the chest's Book of Elna text (AP_HOLDER) names what the other player gets."""
    t = active.get('foreign', {}).get(str(flag & 0xFFFF)) if active is not None else None
    if not t: return
    from engine import message
    old = message._cstr(g, msg)
    key = message._cstr(g, g.mem.u32(0x800C7DE4 + 8 * AP_HOLDER_ID))   # (the holder's name in the language being played)
    if key not in old: return
    t = t.encode('ascii', 'replace')[:44]
    if len(t) > 22 and b"'s " in t: t = t.replace(b"'s ", b"'s\\N", 1)     # (two lines, as the game's own long names)
    message._write_str(g, msg, old.replace(key, t))


if __name__ == '__main__':
    if '--worker' in sys.argv:
        try:
            worker()
        except BaseException as e:
            SEEDS.mkdir(exist_ok=True)
            (SEEDS / 'error.log').write_text(traceback.format_exc(), encoding='utf-8')
            say(str(e) if isinstance(e, RuntimeError) and '\n' not in str(e) else 'Failed: see seeds/error.log')
            sys.exit(1)

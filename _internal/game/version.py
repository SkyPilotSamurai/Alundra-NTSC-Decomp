"""The game's version: shown at Options > Update Game, and told to the other players of a Multiworld room (mwbridge)."""
GAME = '0.9.9'


def parts(v):
    """'0.9.9' as (0, 9, 9); anything that is no version: ()."""
    try: return tuple(int(p) for p in str(v or '').split('.')) if v else ()
    except ValueError: return ()


def compare(theirs, mine=None):
    """-1: theirs is older than mine (also a game from before versions, which tells none), 0 the same, 1 newer."""
    a, b = parts(theirs), parts(mine or GAME)
    return (a > b) - (a < b)

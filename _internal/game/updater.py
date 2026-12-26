"""Options > Update Game: brings the game's files up to GitHub's copy (the New Port repository, branch main).
GitHub's file list (with each file's git hash) is compared with the files here; only those that differ are
downloaded.  Nothing here that GitHub does not have is touched (seeds, saves, settings).  A file in use (the exe,
a loaded library) is renamed to <name>.old and replaced; the .old files go at the next start."""
import hashlib, json, os, threading, urllib.parse, urllib.request
from pathlib import Path
from home import HOME

REPO = 'SkyPilotSamurai/Alundra-NTSC-Decomp'
BRANCH = 'main'
SKIP = {'.gitignore', 'PUSH_TO_GITHUB2.cmd'}
SKIP_NAMES = {'log.txt', 'location.txt', 'tracker.txt', 'pc_seed.txt'}     # (the tracker's own files)
AGENT = {'User-Agent': 'AlundraPC-Updater'}

state = None          # None, or (stage, done, total): 'check', 'get', 'done', 'same', 'fail'


def _get(url, timeout=60):
    with urllib.request.urlopen(urllib.request.Request(url, headers=AGENT), timeout=timeout) as r: return r.read()


def blob_sha(data): return hashlib.sha1(b'blob %d\0' % len(data) + data).hexdigest()


def remote_files():
    """{path: git hash} of GitHub's copy."""
    tree = json.loads(_get(f'https://api.github.com/repos/{REPO}/git/trees/{BRANCH}?recursive=1'))
    if tree.get('truncated'): raise RuntimeError('file list truncated')
    return {t['path']: t['sha'] for t in tree['tree'] if t['type'] == 'blob'
            and t['path'] not in SKIP and t['path'].rsplit('/', 1)[-1] not in SKIP_NAMES}


def changed(files, root=HOME):
    """The paths whose file here is missing or differs."""
    out = []
    for p, sha in files.items():
        f = root / p
        try:
            if f.is_file():
                data = f.read_bytes()
                if blob_sha(data) == sha or blob_sha(data.replace(b'\r\n', b'\n')) == sha: continue   # (Windows line ends: the same file)
        except OSError: pass
        out.append(p)
    return out


def _put(f, data):
    f.parent.mkdir(parents=True, exist_ok=True)
    tmp = f.with_name(f.name + '.new'); tmp.write_bytes(data)
    try: os.replace(tmp, f)
    except PermissionError:                             # (in use: moved aside, gone at the next start)
        old = f.with_name(f.name + '.old')
        try: old.unlink()
        except OSError: pass
        os.replace(f, old); os.replace(tmp, f)


def run(root=HOME):
    global state
    try:
        state = ('check', 0, 0)
        files = remote_files(); todo = changed(files, root)
        if not todo: state = ('same', 0, 0); return
        for i, p in enumerate(todo):
            state = ('get', i, len(todo))
            data = _get(f'https://raw.githubusercontent.com/{REPO}/{BRANCH}/' + urllib.parse.quote(p))
            if blob_sha(data) != files[p]: raise RuntimeError(f'{p}: bad download')
            _put(root / p, data)
        state = ('done', len(todo), len(todo))
    except Exception:
        state = ('fail', 0, 0)


def start():
    """Starts an update in the background (False: one is already running)."""
    if state is not None and state[0] in ('check', 'get'): return False
    threading.Thread(target=run, daemon=True).start(); return True


def text():
    """The line Options shows for the update."""
    if state is None: return ''
    stage, i, n = state
    return {'check': 'Checking for updates', 'get': f'Downloading {i + 1} / {n}', 'done': 'Updated: restart the game',
            'same': 'Up to date', 'fail': 'Update failed'}[stage]


def clean(root=HOME):
    """At start: the .old files an update left."""
    for f in list(root.glob('*.old')) + list((root / '_internal').rglob('*.old')):
        try: f.unlink()
        except OSError: pass

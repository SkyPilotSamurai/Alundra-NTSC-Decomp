"""Options > Filter and what it is set with: how the 320 x 240 picture is scaled to the window (user 2026-12-25).

Filter
  None            nearest neighbour (every game pixel a block)
  Bilinear        the whole picture smoothed (soft, like a cheap LCD upscale)
  HQ2X            doubled with slanted edges drawn smooth (hq2x.dll: tools/hq2x), then the largest whole multiple, bilinear for the rest
CRT Mode          On / Off, over whichever Filter is set (user 2026-12-25): an old television, with
                    Scanlines        0-100%: the dark gap between the game's lines
                    Triads           0-100%: the red / green / blue stripes of the tube
                    Curved Screen    On / Off, and its Curve Amount 0-100% (the corners a little darker)
                  and, on None, a TV's light bleed across each line (the other two are soft already)
                    Brightness Comp. 0-100%: how much of the light the scanlines and triads take is given back:
at 90% the starting amounts are as bright as without them, measured on 34 maps; it starts at 80%, the user's choice (_lift, over the finished lines: user 2026-12-25, "kinda weak").
The other formulas and the amounts it starts with are the Tenchu 2 port's shader's.

Speed: the line bleed is worked at 320 x 240; the scanlines, the light given back, the triads and the darker corners are one
kept mask, and the curve one kept list of where each pixel comes from; hq2x.dll scales (or bends) and lights the picture in one
pass on a few threads, straight into the window (user 2026-12-25).  Without the DLL: the same by blits, slower."""
import ctypes, os
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
import numpy as np
import pygame

FILTERS = ['sharp', 'smooth', 'hq2x']
FILTER_NAME = {'sharp': 'None', 'smooth': 'Bilinear', 'hq2x': 'HQ2X'}
CRT_DEFAULTS = {'scanlines': 35, 'crt_mask': 20, 'crt_curved': False, 'crt_curve': 20, 'brightness': 80}
CURVE_MAX = 0.2                                # the curve at 100%

_cache = {}
_work = {}
_pool = None


def norm_filter(f):
    return f if f in FILTERS else 'sharp'


def update_old(d):
    """A settings file from before: CRT was one of the filters; before that, without the percentages, Scanlines was a row of
    its own (0-3) and Brightness 0 / 3 / 1 / 2."""
    if 'filter' not in d: return
    if 'crt_mask' not in d:
        sl, br = d.get('scanlines', 0), d.get('brightness', 0)
        if d['filter'] != 'crt' and sl in (1, 2, 3): d['filter'] = 'scanlines'
        if d['filter'] in ('crt', 'scanlines'):
            d['scanlines'] = {1: 20, 2: 40, 3: 65}.get(sl, 0); d['brightness'] = {3: 40, 1: 70, 2: 100}.get(br, 0)
        else: d.pop('scanlines', None); d.pop('brightness', None)
    if d['filter'] == 'crt': d['filter'] = 'sharp'; d['crt_mode'] = True
    if d['filter'] == 'scanlines': d['filter'] = 'sharp'      # (a filter once: only in CRT Mode now, user 2026-12-25)


def _smooth(src, size, dest=None):
    if src.get_bitsize() < 24: src = src.convert(32)
    try:
        return pygame.transform.smoothscale(src, size, dest) if dest is not None else pygame.transform.smoothscale(src, size)
    except (ValueError, pygame.error):
        return pygame.transform.scale(src, size, dest) if dest is not None else pygame.transform.scale(src, size)


def _scale(src, size, dest=None):
    return pygame.transform.scale(src, size, dest) if dest is not None else pygame.transform.scale(src, size)


def _kept(key, build, most=3):
    """build()'s result, kept (the last few: they are as large as the window)."""
    v = _cache.get(key)
    if v is None:
        while sum(k[0] == key[0] for k in _cache) >= most: del _cache[next(k for k in _cache if k[0] == key[0])]
        v = _cache[key] = build()
    return v


def _split(H, job):
    """job(first row, end row) over H rows on a few threads (numpy lets them run side by side)."""
    global _pool
    n = min(4, os.cpu_count() or 1)
    if _pool is None: _pool = ThreadPoolExecutor(n)
    list(_pool.map(lambda i: job(i * H // n, (i + 1) * H // n), range(n)))


def _warp(size, curve):
    """Where each window pixel looks in the picture: (across, down), 0-1, outside it past the edges; and the light left there
    (the corners darker, nothing outside)."""
    def build():
        W, H = size; u, v, light = (np.empty((H, W), np.float32) for _ in range(3))
        x = ((np.arange(W, dtype=np.float32) + .5) / W * 2 - 1)[None, :]; y = ((np.arange(H, dtype=np.float32) + .5) / H * 2 - 1)[:, None]
        def job(a, b):
            q = y[a:b]; p, r = u[a:b], v[a:b]
            p[:] = (x * (1 + curve * q * q)) * .5 + .5; r[:] = (q * (1 + curve * x * x)) * .5 + .5
            e = np.maximum(p * (1 - p), 0) * np.maximum(r * (1 - r), 0) * 40
            light[a:b] = np.minimum(np.sqrt(np.sqrt(e)) ** .6, 1)                 # (e to the 0.15)
        _split(H, job)
        return u, v, light
    return _kept(('warp', size, curve), build, 1)


def _lift(scan, triads):
    """How many times brighter the picture must be to give off the light it had before the scanlines and the triads (in the
    eye's measure: light is the value to the 2.2), with a little over for the whites, which cannot go past full."""
    m = 1 - scan * (.5 + .5 * np.cos(np.arange(64) * (2 * np.pi / 64)))
    lost = float((m ** 2.2).mean()) * (1 + 2 * (1 - triads) ** 2.2) / 3
    return min(4, max(lost, .01) ** (-1.15 / 2.2))


def _mask(size, src_h, scan, triads, curve, by=1):
    """One multiply mask: the scanline gaps, the triads and, curved, the darker corners and the black outside; all of it times by."""
    def build():
        W, H = size; two = H < src_h * 2.5
        wave = 1 - scan * (.5 + .5 * np.cos(2 * np.pi * (np.arange(1024, dtype=np.float32) / 1024 - (.25 if two else 0))))   # (2 pixels a line:
        if curve: _, v, light = _warp(size, curve)                                                                         # one lit, one dark)
        else: v = ((np.arange(H, dtype=np.float32) + .5) / H)[:, None]; light = None
        pix = np.empty((H, W), np.uint32)
        def job(a, b):
            m = wave[(v[a:b] * (src_h * 1024)).astype(np.int32) & 1023]
            if light is not None: m = m * light[a:b]
            if by != 1: m = m * by
            hi = np.broadcast_to((m * 255 + .5).astype(np.uint32), (b - a, W)); lo = np.broadcast_to((m * ((1 - triads) * 255) + .5).astype(np.uint32), (b - a, W))
            for c in range(3):                                                    # (each column: its own colour whole)
                r, g, bl = ((hi if c == k else lo)[:, c::3] for k in range(3)); pix[a:b, c::3] = r << 16 | g << 8 | bl
        _split(H, job)
        s = pygame.Surface(size, 0, 32, (0xFF0000, 0xFF00, 0xFF, 0)); np.frombuffer(s.get_buffer(), np.uint32).reshape(H, -1)[:, :W] = pix
        return s
    return _kept(('mask', size, src_h, scan, triads, curve, by), build)


def _bend(src, size, curve, mask, out, soft):
    """src on a curved screen, lit by the mask, into out (what is outside it: any pixel, the mask blacks it).  Taken straight from
    a picture 4 times as wide, so that its columns bend smoothly; its lines meet in the scanlines' gaps (soft: 4 times as
    high too, smooth both ways)."""
    W, H = size; w, h = src.get_size(); big = soft or (w * 4, h)
    if soft: wide = _stretch(src, big, 1, 1, _buf32('soft', big))
    else: wide = _stretch(src, big, 2, 1, _buf32('wide', big))
    w, h = big; step = wide.get_pitch() // 4
    def build():
        u, v, _ = _warp(size, curve); at = np.empty((H, W), np.int32)
        def job(a, b): at[a:b] = np.clip(v[a:b] * h, 0, h - 1).astype(np.int32) * step + np.clip(u[a:b] * w, 0, w - 1).astype(np.int32)
        _split(H, job)
        return at
    at = _kept(('at', size, step, w, h, curve), build, 1)
    L = _hq_lib()
    if L is not None:
        s, k, d, m, dp, mp = wide._pixels_address, at.ctypes.data, out._pixels_address, mask._pixels_address, out.get_pitch() // 4, mask.get_pitch() // 4
        _split(H, lambda p, q: L.bend_rows(s, k, d, dp, W, m, mp, p, q)); return
    a = np.frombuffer(wide.get_buffer(), np.uint32); flat = _buf32('bend', size); o = np.frombuffer(flat.get_buffer(), np.uint32).reshape(H, -1)
    _split(H, lambda p, q: o[p:q, :W].__setitem__(slice(None), a[at[p:q]]))
    a = o = None                                    # (they hold the surfaces locked)
    out.blit(flat, (0, 0)); _lit(out, mask)


def unbend(pos, rect, settings):
    """A place in the window -> the one of the flat picture shown there (the mouse on a curved screen)."""
    c = curve_of(settings)
    if not c or not rect.w or not rect.h: return pos
    x = (pos[0] - rect.x) / rect.w * 2 - 1; y = (pos[1] - rect.y) / rect.h * 2 - 1
    return rect.x + (x * (1 + c * y * y) + 1) / 2 * rect.w, rect.y + (y * (1 + c * x * x) + 1) / 2 * rect.h


def _buf32(name, size):
    b = _work.get(name)
    if b is None or b.get_size() != size: b = _work[name] = pygame.Surface(size, 0, 32)
    return b


def _buf(name, size):
    b = _work.get(name)
    if b is None or b.get_size() != size:
        b = _work[name] = pygame.Surface(size).convert() if pygame.display.get_surface() else pygame.Surface(size)
    return b


def _hq_lib():
    """hq2x.dll (None: it cannot be loaded here - the picture is smoothed only)."""
    if 'dll' not in _work:
        try:
            L = ctypes.CDLL(str(Path(__file__).resolve().parent / 'hq2x.dll')); V, I = ctypes.c_void_p, ctypes.c_int
            L.hq2x_yuv.argtypes = [V, I, I, V, I, I]; L.hq2x_rows.argtypes = [V, I, I, I, V, V, I, I, I]; L.hq2x_init()
            L.stretch_rows.argtypes = [V, I, I, I, I, I, V, I, I, I, V, I, I, I]; L.bend_rows.argtypes = [V, V, V, I, I, V, I, I, I]
        except (OSError, AttributeError): L = None
        _work['dll'] = L
    return _work['dll']


def _hq2x(src, step):
    """src doubled by HQ2x (step: which of its kept buffers)."""
    L = _hq_lib()
    if L is None: return src
    w, h = src.get_size(); a = _buf32(f'hq{step}', (w, h)); a.blit(src, (0, 0)); o = _buf32(f'hq{step}o', (w * 2, h * 2))
    y = _work.get(f'hq{step}y')
    if y is None or y.size != w * h: y = _work[f'hq{step}y'] = np.empty(w * h, np.uint32)
    s, d, sp, dp = a._pixels_address, o._pixels_address, a.get_pitch() // 4, o.get_pitch() // 4
    _split(h, lambda p, q: L.hq2x_yuv(s, sp, w, y.ctypes.data, p, q))
    _split(h, lambda p, q: L.hq2x_rows(s, sp, w, h, y.ctypes.data, d, dp, p, q))
    return o


def _plain(s):
    """Is this surface laid out as hq2x.dll wants it (32 bits, red / green / blue)?"""
    return s.get_bitsize() == 32 and s.get_masks()[:3] == (0xFF0000, 0xFF00, 0xFF)


def _stretch(src, size, kx, ky, out, mask=None):
    """src with every pixel a block of kx x ky, bilinear for the rest (0 x 0: the nearest pixel), times twice the mask, into out: hq2x.dll in one go on a few
    threads (or the same by blits)."""
    L = _hq_lib(); (w, h), (W, H) = src.get_size(), size
    if L is not None:
        s, d, sp, dp = src._pixels_address, out._pixels_address, src.get_pitch() // 4, out.get_pitch() // 4
        m, mp = (mask._pixels_address, mask.get_pitch() // 4) if mask is not None else (None, 0)
        _split(H, lambda p, q: L.stretch_rows(s, sp, w, h, kx, ky, d, dp, W, H, m, mp, p, q)); return out
    if kx > 1 or ky > 1: src = _scale(src, (w * kx, h * ky))
    out.blit((_smooth if kx else _scale)(src, size), (0, 0))
    if mask is not None: _lit(out, mask)
    return out


def _lit(out, mask):
    """out times twice the mask, by blits."""
    out.blit(mask, (0, 0), special_flags=pygame.BLEND_RGB_MULT)
    out.blit(out.copy(), (0, 0), special_flags=pygame.BLEND_RGB_ADD)   # (a copy: a part of the window cannot be added to itself)


def _prepare(src, crt, gain):
    """The 320 x 240 work: the beam's bleed along each line (CRT) and the light given back."""
    if not crt and not gain: return src
    w, h = src.get_size()
    out = _buf('out', (w, h)); out.blit(src, (0, 0))
    if crt:
        soft = _smooth(_smooth(src, (w // 2, h)), (w, h))
        soft.set_alpha(90); out.blit(soft, (0, 0))
    k = min(255, int(255 * gain))
    if k:
        add = _buf('add', (w, h)); add.blit(out, (0, 0))
        add.fill((k, k, k), special_flags=pygame.BLEND_RGB_MULT)
        out.blit(add, (0, 0), special_flags=pygame.BLEND_RGB_ADD)
    return out


def curve_of(settings):
    if not settings.get('crt_mode') or not settings.get('crt_curved'): return 0
    return settings.get('crt_curve', 20) / 100 * CURVE_MAX


def upscale(src, size, settings, dest=None):
    """src scaled to size the way the options ask (into dest, a surface of that size, if given)."""
    size = (int(size[0]), int(size[1]))
    if dest is not None and dest.get_size() != size: dest = None
    f = norm_filter(settings.get('filter', 'sharp')); crt = bool(settings.get('crt_mode')); soft = f in ('smooth', 'hq2x')
    lines = crt and size[1] >= src.get_height() * 2  # (smaller: no room for a gap)
    scan = settings.get('scanlines', 35) / 100 if lines else 0
    triads = settings.get('crt_mask', 20) / 100 if crt else 0
    curve = curve_of(settings)
    lift = 1 + settings.get('brightness', 80) / 100 * (_lift(scan, triads) - 1) if scan or triads else 1
    twice = min(lift, 2)                             # (the mask at half of this, then the picture added to itself: bright lines swell
    pic = _prepare(src, crt and not soft, lift / twice - 1)       #  into their gaps as a tube's do; past 2, the rest before)
    if not (scan or triads or curve or soft or crt) and _hq_lib() is None: return _scale(pic, size, dest)          # (None)
    mask = _mask(size, src.get_height(), scan, triads, curve, round(twice / 2, 4)) if scan or triads or curve else None
    if f == 'hq2x': pic = _hq2x(pic, 1)
    elif not _plain(pic): a = _buf32('in', pic.get_size()); a.blit(pic, (0, 0)); pic = a
    out = dest if dest is not None and _plain(dest) else _buf32('lit', size)                 # (straight into the window)
    if curve: _bend(pic, size, curve, mask, out, (src.get_width() * 4, src.get_height() * 4) if soft else None)
    else:                                            # (Bilinear: smoothed from the game's pixels; None, Scanlines: the nearest; the others: from the largest whole blocks)
        w, h = pic.get_size(); k = 1 if f == 'smooth' else 0 if not crt and f != 'hq2x' else max(1, min(size[0] // w, size[1] // h))
        _stretch(pic, size, k, k, out, mask)
    if dest is not None and out is not dest: dest.blit(out, (0, 0)); out = dest
    return out

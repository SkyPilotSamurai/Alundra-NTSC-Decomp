"""Gives the focus back to the game window when a window this game just started (the tracker, the Crowd Control
Points Display) takes it: for a few seconds after the start, a window of that process in front goes behind the game."""
import threading, time


def after(proc, seconds=8.0):
    """proc: the started Popen (None: nothing).  Call from the game's thread (the game window is read here)."""
    if proc is None: return
    try:
        import pygame
        game = pygame.display.get_wm_info().get('window')
    except Exception:
        return
    if not game: return
    threading.Thread(target=_watch, args=(proc.pid, game, seconds), daemon=True).start()


def _watch(pid, game, seconds):
    import ctypes
    from ctypes import wintypes
    u = ctypes.windll.user32; k = ctypes.windll.kernel32
    end = time.time() + seconds
    while time.time() < end:
        time.sleep(0.1)
        fg = u.GetForegroundWindow()
        if not fg or fg == game: continue
        owner = wintypes.DWORD(); fg_thread = u.GetWindowThreadProcessId(fg, ctypes.byref(owner))
        if owner.value != pid: continue
        me = k.GetCurrentThreadId()
        u.AttachThreadInput(me, fg_thread, True)          # (Windows lets the thread sharing the front window's input take the front)
        try:
            u.SetForegroundWindow(game); u.BringWindowToTop(game)
        finally:
            u.AttachThreadInput(me, fg_thread, False)

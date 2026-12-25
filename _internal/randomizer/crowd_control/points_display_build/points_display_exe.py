"""Crowd Control Points Display.exe (user 2026-12-22: its own program with its own icon): runs Points_Display.pyw
from the folder the exe sits in (the crowd_control folder), and ends when the game that started it does
(--parent <pid>).  Built by build_points_display.py."""
import ast, json, os, re, sys, threading, time, ctypes, tkinter, tkinter.ttk, tkinter.font, tkinter.messagebox, tkinter.filedialog, tkinter.colorchooser   # (what the display uses: bundled)
from PIL import Image, ImageTk                                                  # noqa: F401
HERE = os.path.dirname(os.path.abspath(sys.executable if getattr(sys, 'frozen', False) else __file__))
if not getattr(sys, 'frozen', False): HERE = os.path.dirname(HERE)
if '--parent' in sys.argv:
    k = ctypes.windll.kernel32; h = k.OpenProcess(0x00100000, False, int(sys.argv[sys.argv.index('--parent') + 1]))
    def watch():
        while True:
            if not h or k.WaitForSingleObject(h, 0) != 0x102: os._exit(0)
            time.sleep(2)
    threading.Thread(target=watch, daemon=True).start()
os.chdir(HERE)
ICO = os.path.join(getattr(sys, '_MEIPASS', os.path.dirname(os.path.abspath(__file__))), 'points_display.ico')
_tk_init = tkinter.Tk.__init__
def _with_icon(self, *a, **k):                   # (every window of the display: the Gilder icon, not tkinter's feather)
    _tk_init(self, *a, **k)
    try: self.iconbitmap(default=ICO)
    except Exception: pass
tkinter.Tk.__init__ = _with_icon
src = os.path.join(HERE, 'Points_Display.pyw')
g = {'__name__': '__main__', '__file__': src}
exec(compile(open(src, encoding='utf-8').read(), src, 'exec'), g)

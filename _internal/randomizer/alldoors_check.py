"""(2026-12-22) A helper process for alldoors.plan(): the same world and placement, then layouts checked on request
(stdin / stdout, pickled) - All Doors' grow() checks PAR layouts at a time."""
import pickle, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import alldoors
inp, out = sys.stdin.buffer, sys.stdout.buffer
spoiler, seed_text = pickle.load(inp)
alldoors.plan(spoiler, seed_text, serve=(inp, out))

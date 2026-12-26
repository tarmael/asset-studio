"""Run every tests/test_*.py, a few at a time, and show the whole output of any that fail.

  python tests/run.py
"""
import glob, os, subprocess, sys, time
from concurrent.futures import ThreadPoolExecutor
HERE = os.path.dirname(os.path.abspath(__file__))
def run(f):
    t = time.time(); r = subprocess.run([sys.executable, "-B", f], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, encoding="utf-8", errors="replace")
    return f, r.returncode, r.stdout, time.time() - t
bad = 0
with ThreadPoolExecutor(min(4, os.cpu_count() or 1)) as pool:
    for f, rc, out, secs in pool.map(run, sorted(glob.glob(os.path.join(HERE, "test_*.py")))):
        bad += rc != 0; print(f"{'FAIL' if rc else 'ok  '} {os.path.basename(f)} ({secs:.0f}s)", flush=True)
        if rc: print(out[-8000:], flush=True)
sys.exit(bad)

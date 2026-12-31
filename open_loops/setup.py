"""`loops setup`: the wake script inside the Hermes home and the cron job that runs it. Safe to repeat."""
import json, os, shlex, shutil, subprocess, sys

from . import core as c

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
JOB, SCRIPT, SKILL = "Open loops wake", "open-loops-gate.py", "open-loops:open-loops"
PROMPT = "Run the open-loops wake following the open-loops skill. If there is nothing to send to the user, reply with exactly [SILENT]."
WRAPPER = '''#!/usr/bin/env python3
"""Written by `loops setup` (plugin open-loops)."""
import os, sys
os.environ.setdefault("HERMES_HOME", {home!r}){state}
sys.path.insert(0, {root!r})
from open_loops.cli import main
sys.exit(main(sys.argv[1:]{default}))
'''


def write(path, default):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    state = f'\nos.environ.setdefault("LOOPS_STATE_DIR", {os.environ["LOOPS_STATE_DIR"]!r})' if os.environ.get("LOOPS_STATE_DIR") else ""
    with open(path, "w") as f: f.write(WRAPPER.format(home=c.HOME, root=ROOT, state=state, default=default))
    os.chmod(path, 0o755); print("written", path)


def jobs():
    try:
        with open(f"{c.HOME}/cron/jobs.json") as f: return json.load(f).get("jobs", [])
    except (FileNotFoundError, ValueError): return []


def run(a):
    write(f"{c.HOME}/scripts/{SCRIPT}", ' or ["gate"]')
    if a.bin: write(os.path.join(os.path.abspath(os.path.expanduser(a.bin)), "loops"), "")
    old = [j for j in jobs() if j.get("script") == SCRIPT]
    if old: print(f"the routine already exists: {old[0]['id']} ({old[0].get('name')})"); return
    cmd = ["cron", "create", f"every {a.every}", PROMPT, "--name", JOB, "--skill", SKILL, "--script", SCRIPT, "--deliver", a.deliver]
    if a.model: cmd += ["--model", a.model]
    if a.provider: cmd += ["--provider", a.provider]
    exe = shutil.which("hermes")
    if not exe: raise c.LoopsError("`hermes` is not on the PATH; create the job by hand: hermes " + shlex.join(cmd))
    r = subprocess.run([exe, *cmd], capture_output=True, text=True, env={**os.environ, "HERMES_HOME": c.HOME})
    if r.returncode or not any(j.get("script") == SCRIPT for j in jobs()): raise c.LoopsError("the routine was not created: " + (r.stderr or r.stdout).strip()[-300:])
    print(f"routine created: every {a.every}, messages to {a.deliver}. Next: loops config user NAME")

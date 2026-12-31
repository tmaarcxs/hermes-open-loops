"""Command line for open loops. `loops -h` lists the commands, `loops COMMAND -h` the options."""
import argparse, json, os, sys, uuid
from collections import Counter
from datetime import timedelta

from . import core as c

EXAMPLES = """examples:
  loops add "Ryanair refund" --kind claim --intent "get the 90 EUR back" --watch "Gmail from ryanair" --review 3d
  loops due                          loops that need a look now
  loops search aliexpress            find one by any word (add --all for closed ones)
  loops show c550cc                  everything about it
  loops note c550cc "no mail yet"    add a note (the date is added for you)
  loops snooze c550cc "tomorrow 18:00" -m "wait for their mail"
  loops done c550cc -m "money arrived"

dates: 3d, 2w, 6h, 45m, 18:00, "tomorrow 18:00", 2027-01-02, 2027-01-02T18:00 (Madrid time)
ids can be shortened while they stay unique"""


def dump(loops): print(json.dumps(loops, ensure_ascii=False, indent=1))


def by_review(loops): return sorted(loops, key=lambda l: c.parse(l["next_review"]))


def out(loops, a, empty="(none)"):
    if getattr(a, "json", False): dump(loops)
    else: print("\n".join((c.show if getattr(a, "verbose", False) else c.line)(l) for l in loops) or empty)


# --- read (no lock, nothing written)

def cmd_status(a):
    act = by_review(c.active(c.expire(c.load(c.LOOPS, [])))); t = c.now()
    due = [l for l in act if c.parse(l["next_review"]) <= t]; later = act[len(due):]
    m = c.load(c.META, {}); m = m if m.get("day") == t.strftime("%Y-%m-%d") else {}
    print(f"{len(act)} open, {len(due)} due | today: {m.get('wakes', 0)} wakes, {m.get('msgs', 0)} messages")
    if due: print("\ndue now:"); print("\n".join(map(c.line, due)))
    if later: print("\nnext:"); print("\n".join(map(c.line, later[:5])))
    if len(later) > 5: print(f"... and {len(later) - 5} more: loops list")


def cmd_list(a):
    loops = c.expire(c.load(c.LOOPS, []))
    sel = loops if a.all else [l for l in loops if l not in c.active(loops)] if a.closed else c.active(loops)
    if a.due: sel = [l for l in sel if c.parse(l["next_review"]) <= c.now()]
    if a.kind: sel = [l for l in sel if l["kind"] == a.kind]
    out(by_review(sel), a)


def cmd_due(a): a.all = a.closed = False; a.due = True; a.kind = None; cmd_list(a)


def cmd_show(a):
    loops = c.load(c.LOOPS, []); sel = [c.find(loops, i) for i in a.ids]
    if a.json: return dump(sel)
    for l in sel:
        print(f"{c.line(l)}\n  created: {l['created'][:16]}  messages without answer: {l['unanswered']}\n  intent: {l['intent']}\n  literal: {l['literal']}\n  watch: {l['watch'] or '-'}")
        if l.get("source"): print(f"  source: {l['source']}")
        print("  notes:" + ("".join(f"\n   - {n}" for n in l["notes"]) or " -"))


def cmd_search(a):
    words = " ".join(a.text).lower().split(); loops = c.load(c.LOOPS, [])
    hay = lambda l: " ".join([l["id"], l["title"], l["intent"], l["literal"], l["watch"], l["kind"], *l["notes"]]).lower()
    out(by_review(l for l in (loops if a.all else c.active(loops)) if all(w in hay(l) for w in words)), a,
        "(no match)" if a.all else "(no match among open loops; add --all to include closed ones)")


def cmd_logs(a):
    rows = [json.loads(x) for x in open(c.LOG)] if os.path.exists(c.LOG) else []
    if a.loop: rows = [r for r in rows if (r["loop"] or "").startswith(a.loop)]
    if a.kind: rows = [r for r in rows if r["kind"] == a.kind]
    for r in rows[-a.n:]: print(f"{r['at'][:16]} {r['kind']} {r['loop'] or '-'} {r['text']}")


# --- write (under the lock)

def edit(ids, fn, log=None):
    loops = c.load(c.LOOPS, []); sel = [c.find(loops, i) for i in ids]   # every id is checked before anything changes
    for l in sel: fn(l)
    c.save(c.LOOPS, loops)
    for l in sel:
        if log: c.append_log(log[0], log[1], l["id"])
        print(c.line(l))


def cmd_add(a):
    title = a.title_opt or a.title
    if not title: raise c.LoopsError("a title is needed: loops add \"TITLE\" --intent \"...\"")
    loops = c.load(c.LOOPS, []); t = c.now(); until = c.when(a.until, at="23:59") if a.until else None
    same = [l for l in c.active(loops) if l["title"].strip().lower() == title.strip().lower()]
    if same: raise c.LoopsError(f"already open as {same[0]['id']}; use: loops note {same[0]['id']} \"...\"")
    l = {"id": uuid.uuid4().hex[:6], "created": c.iso(t), "title": title, "intent": a.intent, "literal": a.literal or title,
         "kind": a.kind, "watch": a.watch or "", "source": a.source or "", "status": "open", "next_review": c.iso(c.when(a.review)),
         "until": c.iso(until) if until else None,
         "expires": c.iso(until + timedelta(days=c.DATED_GRACE_DAYS)) if until else c.iso(t + timedelta(days=a.ttl)),
         "unanswered": 0, "last_msg": None, "notes": [], "same": 0}
    loops.append(l); c.save(c.LOOPS, loops); c.append_log("add", title, l["id"]); print(c.line(l))


def cmd_update(a):
    review = c.when(a.review) if a.review else None; until = c.when(a.until, at="23:59") if a.until else None
    said = []
    def fn(l):
        if until: l["until"] = c.iso(until); l["expires"] = c.iso(until + timedelta(days=c.DATED_GRACE_DAYS))
        checked = c.parse(l["next_review"]) <= c.now()   # only a loop that was due has really been checked
        if a.changed or a.answered: l["same"] = 0
        if a.changed: c.add_note(l, "CHANGED: " + a.changed)
        if review:
            if l["status"] not in ("open", "sleeping"): raise c.LoopsError(f"{l['id']} is {l['status']}; to bring it back: loops reopen {l['id']} WHEN")
            at, msg = (review, None) if a.changed or a.answered or not checked else c.brake(l, review)
            l["next_review"] = c.iso(at); l["status"] = "open"
            if msg: said.append(msg)
        if a.note: c.add_note(l, a.note)
        for k in ("title", "intent", "watch"):
            if getattr(a, k): l[k] = getattr(a, k)
        if a.extend: l["expires"] = c.iso(c.parse(l["expires"]) + timedelta(days=a.extend))
        if a.answered:
            l["unanswered"] = 0
            if not l.get("until"): l["expires"] = c.iso(c.now() + timedelta(days=c.DEFAULT_TTL_DAYS))
    edit([a.id], fn)
    for x in said: print(x)


def cmd_note(a): edit([a.id], lambda l: c.add_note(l, " ".join(a.text)))


def cmd_snooze(a):
    a.review = a.when; a.until = a.title = a.intent = a.watch = a.extend = None; a.answered = False; cmd_update(a)


def close(ids, how, note):
    def fn(l):
        l["status"] = how
        if note: c.add_note(l, note)
    edit(ids, fn, ("close", f"{how}: {note or ''}"))


def cmd_close(a): close([a.id], a.how, a.note)
def cmd_done(a): close(a.ids, "done", a.note)
def cmd_drop(a): close(a.ids, "dropped", a.note)


def cmd_reopen(a):
    t = c.iso(c.when(a.when))
    def fn(l):
        l["status"] = "open"; l["next_review"] = t; l["expires"] = c.iso(c.now() + timedelta(days=c.DEFAULT_TTL_DAYS))
        if a.note: c.add_note(l, a.note)
    edit([a.id], fn, ("reopen", a.note or ""))


def cmd_config(a):
    cfg = c.settings()
    if a.key:
        if a.key not in cfg: raise c.LoopsError(f"unknown setting {a.key!r}; there are: {', '.join(cfg)}")
        if a.value is None: print(cfg[a.key]); return
        v = a.value.strip()
        if isinstance(cfg[a.key], bool):
            if v.lower() not in ("on", "off", "true", "false"): raise c.LoopsError(f"{a.key} is on or off")
            v = v.lower() in ("on", "true")
        elif a.key == "quiet_hours" and v and not c.re.fullmatch(r"([01]?\d|2[0-3])-([01]?\d|2[0-3])", v): raise c.LoopsError("quiet_hours looks like 23-8, or empty for none")
        elif a.key == "timezone" and v:
            try: c.ZoneInfo(v)
            except Exception: raise c.LoopsError(f"unknown time zone {v!r}; use a name like Europe/Madrid")
        cfg[a.key] = v; c.save(c.SETTINGS, cfg)
    for k, v in cfg.items(): print(f"{k} = {v!r}")


def cmd_setup(a):
    from .setup import run
    run(a)


def parser():
    p = argparse.ArgumentParser(prog="loops", description="Open loops: things left pending, with a date to look at them again.",
                                epilog=EXAMPLES, formatter_class=argparse.RawDescriptionHelpFormatter)
    s = p.add_subparsers(dest="cmd", metavar="COMMAND")
    def cmd(name, fn, text, write=False, **kw):
        q = s.add_parser(name, help=text, description=text, **kw); q.set_defaults(f=fn, write=write); return q
    def note(q): q.add_argument("-m", "--note", help="note to add")
    def fmt(q): q.add_argument("--json", action="store_true"); q.add_argument("-v", "--verbose", action="store_true", help="full detail")

    cmd("status", cmd_status, "overview: what is due and what comes next (default)")
    q = cmd("list", cmd_list, "open loops by review date, one per line"); fmt(q)
    q.add_argument("--all", action="store_true", help="closed ones too"); q.add_argument("--closed", action="store_true", help="only closed ones")
    q.add_argument("--due", action="store_true"); q.add_argument("--kind")
    q = cmd("due", cmd_due, "loops whose review date has passed"); fmt(q)
    q = cmd("show", cmd_show, "full detail of one or more loops"); q.add_argument("ids", nargs="+", metavar="ID"); q.add_argument("--json", action="store_true")
    q = cmd("search", cmd_search, "open loops containing every word"); q.add_argument("text", nargs="+"); q.add_argument("--all", action="store_true", help="closed ones too"); fmt(q)

    q = cmd("add", cmd_add, "open a loop", True); q.add_argument("title", nargs="?"); q.add_argument("--title", dest="title_opt", help=argparse.SUPPRESS)
    q.add_argument("--intent", required=True, help="what they really want"); q.add_argument("--literal", help="what they said, word for word")
    q.add_argument("--kind", default="other"); q.add_argument("--watch", help="how to check it"); q.add_argument("--source")
    q.add_argument("--review", default="2d", help="when to look again (default 2d)"); q.add_argument("--until", help="real deadline")
    q.add_argument("--ttl", type=int, default=c.DEFAULT_TTL_DAYS, help="days to live without a deadline")
    q = cmd("note", cmd_note, "add a note", True); q.add_argument("id"); q.add_argument("text", nargs="+")
    q = cmd("snooze", cmd_snooze, "look at it again later", True); q.add_argument("id"); q.add_argument("when"); note(q)
    q.add_argument("--changed", metavar="WHAT", help="something changed: resets the brake and keeps the date asked for")
    q = cmd("update", cmd_update, "change any field", True); q.add_argument("id"); note(q)
    for k in ("review", "until", "title", "intent", "watch"): q.add_argument(f"--{k}")
    q.add_argument("--changed", metavar="WHAT", help="something changed: resets the brake")
    q.add_argument("--extend", type=int, metavar="DAYS"); q.add_argument("--answered", action="store_true", help="they replied: reset the unanswered counter")
    q = cmd("done", cmd_done, "close: solved", True); q.add_argument("ids", nargs="+", metavar="ID"); note(q)
    q = cmd("drop", cmd_drop, "close: no longer wanted", True); q.add_argument("ids", nargs="+", metavar="ID"); note(q)
    q = cmd("close", cmd_close, "same as done/drop, long form", True); q.add_argument("id"); q.add_argument("how", choices=["done", "dropped"]); note(q)
    q = cmd("reopen", cmd_reopen, "bring a closed loop back", True); q.add_argument("id"); q.add_argument("when", nargs="?", default="1d"); note(q)

    q = cmd("sent", c.cmd_sent, "register a message BEFORE handing it over (ID, mail, news or spark)", True); q.add_argument("id"); q.add_argument("--text")
    q.add_argument("--new", metavar="WHAT", help="what changed since they last heard about it (required for a loop)")
    q = cmd("log", c.cmd_log, "write why a wake stayed silent", True); q.add_argument("text"); q.add_argument("--loop"); q.add_argument("--kind")
    q = cmd("logs", cmd_logs, "last log lines"); q.add_argument("-n", type=int, default=20); q.add_argument("--loop"); q.add_argument("--kind", help="add, close, sent, quiet...")
    q = cmd("captured", c.cmd_captured, "conversations reviewed up to this epoch", True); q.add_argument("until")
    q = cmd("mail-seen", c.cmd_mail_seen, "mark triaged mails", True); q.add_argument("ids", nargs="+")
    q = cmd("mail-scan", c.cmd_mail_scan, "preview the inbox scan, changes nothing"); q.add_argument("--since", default="24h")
    q = cmd("news-seen", c.cmd_news_seen, "mark judged news", True); q.add_argument("items", nargs="+")
    q = cmd("news-config", c.cmd_news_config, "when to look for news", True); q.add_argument("--times", help="'random', or comma list HH:MM; empty = off")
    q = cmd("config", cmd_config, "show or change the settings", True); q.add_argument("key", nargs="?"); q.add_argument("value", nargs="?")
    q = cmd("setup", cmd_setup, "create the routine that wakes the agent (run once after installing)")
    q.add_argument("--deliver", default="bot-chat", help="where its messages go: bot-chat, telegram, discord... (default bot-chat)")
    q.add_argument("--every", default="30m", help="how often to look; it only wakes the agent if something is due (default 30m)")
    q.add_argument("--model"); q.add_argument("--provider"); q.add_argument("--bin", metavar="DIR", help="also put a `loops` command in this folder of the PATH")
    cmd("gate", c.cmd_gate, "what the cron runs: prints the wake reasons (changes the state, not for manual use)")
    return p


def main(argv=None):
    a = parser().parse_args(argv or ["status"])
    try:
        if a.write:
            with c.locked(): a.f(a)
        else: a.f(a)
    except c.LoopsError as e:
        print(e, file=sys.stderr); return 1
    except BrokenPipeError:
        os.dup2(os.open(os.devnull, os.O_WRONLY), 1)
    return 0

"""Run from the plugin folder: python3 -m unittest discover -s tests"""
import json, os, re, subprocess, sys, tempfile, time, unittest
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta

os.environ["TZ"] = "Europe/Madrid"; time.tzset()   # the dates below are written for this zone

os.environ.setdefault("LOOPS_CODE", os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
RUN = "import os, sys; sys.path.insert(0, os.environ['LOOPS_CODE']); from open_loops.cli import main; sys.exit(main(sys.argv[1:]))"


class Loops(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); self.dir = self.tmp.name; self.addCleanup(self.tmp.cleanup)

    def run_(self, *args, code=0):
        r = subprocess.run([sys.executable, "-B", "-c", RUN, *args], capture_output=True, text=True, env={**os.environ, "LOOPS_STATE_DIR": self.dir, "HERMES_HOME": self.dir})
        self.assertEqual(r.returncode, code, r.stdout + r.stderr); self.assertNotIn("Traceback", r.stderr)
        return r.stdout + r.stderr

    def add(self, title="Pedido", *more):
        return re.match(r"\[(\w{6})\]", self.run_("add", title, "--intent", "x", *more))[1]

    def loop(self, i): return json.loads(self.run_("show", i, "--json"))[0]

    def test_life_cycle(self):
        i = self.add("Pedido Amazon", "--kind", "compra", "--watch", "correo")
        self.run_("note", i, "sin", "novedad"); self.run_("snooze", i, "3d", "-m", "sigue igual")
        l = self.loop(i); self.assertEqual(len(l["notes"]), 2)
        self.assertIn("status=done", self.run_("done", i, "-m", "llegó")); self.assertNotIn(i, self.run_("list"))
        self.assertIn(i, self.run_("list", "--closed")); self.assertIn("reopen", self.run_("snooze", i, "1d", code=1))
        self.assertIn("status=open", self.run_("reopen", i))

    def test_old_syntax_still_works(self):
        i = re.match(r"\[(\w{6})\]", self.run_("add", "--title", "T", "--intent", "i", "--literal", "l", "--review", "2027-01-02T18:00+01:00", "--ttl", "5"))[1]
        self.assertIn("review=Sat 2027-01-02T18:00", self.run_("update", i, "--note", "n", "--review", "2027-01-02T18:00+01:00"))
        self.assertIn("OK, send it", self.run_("sent", i, "--text", "x", "--new", "llegó")); self.assertEqual(self.loop(i)["unanswered"], 1)
        self.run_("update", i, "--answered"); self.assertEqual(self.loop(i)["unanswered"], 0)
        self.assertIn("status=dropped", self.run_("close", i, "dropped", "--note", "ya no"))
        self.assertIn("ya no", self.run_("logs")); self.run_("log", "nada"); self.assertIn("OK, send it", self.run_("sent", "mail", "--text", "x"))

    def test_note_date_is_not_repeated(self):
        i = self.add(); d = datetime.now(); self.run_("note", i, f"{d:%m-%d} {d:%d/%m} hola")
        self.assertEqual(self.loop(i)["notes"], [f"{d:%m-%d} hola"])

    def test_dates(self):
        i = self.add(); tomorrow = f"{datetime.now() + timedelta(days=1):%Y-%m-%d}"
        for spec, want in (("tomorrow 18:00", f"{tomorrow}T18:00"), ("tomorrow", f"{tomorrow}T10:00"), ("2099-01-02", "2099-01-02T10:00"), ("2099-07-02T09:30", "2099-07-02T09:30+02:00")):
            self.run_("snooze", i, spec); self.assertTrue(self.loop(i)["next_review"].startswith(want), spec)
        self.run_("update", i, "--until", "2099-01-02"); self.assertIn("2099-01-02T23:59", self.loop(i)["until"])
        for bad in ("pronto", "25:99", "2026-13-40"): self.assertIn("cannot read the date", self.run_("snooze", i, bad, code=1))

    def test_ids(self):
        i = self.add(); self.assertIn(i, self.run_("show", i[:4])); self.assertIn("no loop", self.run_("show", "zzz", code=1)); self.assertIn("no loop", self.run_("show", "", code=1))
        ls = json.load(open(f"{self.dir}/loops.json")); ls.append({**ls[0], "id": i[:4] + "zz", "title": "Otro"}); json.dump(ls, open(f"{self.dir}/loops.json", "w"))
        self.assertIn("several", self.run_("done", i[:4], code=1)); self.assertEqual(self.loop(i)["status"], "open")

    def test_one_bad_id_changes_nothing(self):
        i = self.add(); self.run_("done", i, "nope", code=1); self.assertEqual(self.loop(i)["status"], "open")

    def test_same_title_is_refused(self):
        i = self.add("Pedido"); self.assertIn(i, self.run_("add", "pedido", "--intent", "x", code=1))

    def test_search(self):
        i = self.add("Póster GT3", "--watch", "Amazon"); self.add("Otra")
        self.assertIn(i, self.run_("search", "amazon", "gt3")); self.assertIn("no match", self.run_("search", "amazon", "otra"))

    def due(self, i):
        p = f"{self.dir}/loops.json"; d = json.load(open(p))
        for l in d:
            if l["id"] == i: l["next_review"] = "2026-01-01T10:00+01:00"
        json.dump(d, open(p, "w"))

    def days(self, i): return round((datetime.fromisoformat(self.loop(i)["next_review"]) - datetime.now().astimezone()).total_seconds() / 86400)

    def test_brake_after_three_checks_without_change(self):
        i = self.add(); got = []
        for _ in range(5): self.due(i); out = self.run_("snooze", i, "1d", "-m", "igual"); got.append(self.days(i))
        self.assertEqual(got, [1, 1, 7, 30, 30]); self.assertIn("brake", out)
        self.due(i); self.run_("snooze", i, "2d", "--changed", "ha contestado"); self.assertEqual((self.days(i), self.loop(i)["same"]), (2, 0))

    def test_brake_ignores_edits_and_respects_deadlines(self):
        i = self.add()
        for _ in range(6): self.run_("snooze", i, "3d")   # not due: moving the date is not a check
        self.assertEqual((self.days(i), self.loop(i)["same"]), (3, 0))
        j = self.add("Plazo", "--until", "4d")
        for _ in range(4): self.due(j); self.run_("snooze", j, "6h")
        self.assertEqual(self.days(j), 1)

    def test_no_news_is_refused(self):
        i = self.add()
        self.assertIn("REFUSED", self.run_("sent", i, "--text", "x", code=1)); self.assertIn("REFUSED", self.run_("sent", i, "--text", "x", "--new", "Nada nuevo sobre esto", code=1))
        self.assertIn("REFUSED", self.run_("sent", "news", "--text", "Sin novedades", code=1)); self.assertEqual(self.loop(i)["unanswered"], 0)
        self.assertIn("OK, send it", self.run_("sent", i, "--text", "x", "--new", "ha llegado el dinero"))

    def core(self, code):
        r = subprocess.run([sys.executable, "-B", "-c", "import os, sys; sys.path.insert(0, os.environ['LOOPS_CODE']); from open_loops import core as c\n" + code], capture_output=True, text=True, env={**os.environ, "LOOPS_STATE_DIR": self.dir, "HERMES_HOME": self.dir})
        self.assertEqual(r.returncode, 0, r.stderr); return r.stdout.split()

    def test_conversations_every_three_hours(self):
        self.assertEqual(self.core("t=c.now().timestamp()\nfor h in (0,1,2.9,3.1): print(c.capture_ready({'capture_listed':t-h*3600}))\nprint(c.capture_ready({}))"), ["False", "False", "False", "True", "True"])

    def test_settings(self):
        self.assertIn("user = 'the user'", self.run_("config")); self.run_("config", "user", "Ana"); self.assertEqual(self.run_("config", "user").strip(), "Ana")
        self.run_("config", "quiet_hours", ""); self.run_("config", "sparks", "off"); self.run_("config", "nope", "1", code=1); self.run_("config", "timezone", "Mars/Base", code=1); self.run_("config", "quiet_hours", "99-1", code=1)
        self.assertEqual(self.core("print(c.USER, c.QUIET, c.CFG['sparks'], len(c.meta_today()['random_slots']))"), ["Ana", "None", "False", "0"])

    def test_mail_is_optional_and_reads_any_command(self):
        self.assertEqual(self.core("print(c.mail_fetch())"), ["None"])
        self.run_("config", "mail_command", """echo 'log line'; echo '[{"id": 7, "ms": 5, "from": "a@b.c", "subject": "Hola"}]'""")
        self.assertEqual(self.core("m=c.mail_fetch()[0]; print(m['id'], m['from'], m['subject'])"), ["7", "a@b.c", "Hola"])
        self.run_("config", "mail_command", """echo '{"threads":[{"messages":[{"id":"x","internalDate":"9","sender":"s","subject":"T"}]}]}'""")
        self.assertEqual(self.core("m=c.mail_fetch()[0]; print(m['id'], m['ms'], m['from'])"), ["x", "9", "s"])

    def test_own_guides(self):
        os.mkdir(f"{self.dir}/g"); open(f"{self.dir}/g/news.md", "w").write("MY NEWS RULES"); self.run_("config", "guides", f"{self.dir}/g")
        out = " ".join(self.core("print(c.guide('news'), c.guide('mail-triage'))")); self.assertIn("MY NEWS RULES", out); self.assertIn("The gate lists new mail", out)

    def test_gate(self):
        for k, v in (("quiet_hours", ""), ("sparks", "off")): self.run_("config", k, v)
        self.assertIn('{"wakeAgent": false}', self.run_("gate")); i = self.add(); self.due(i); out = self.run_("gate")
        self.assertIn("1 loop(s) due", out); self.assertIn(i, out); self.assertIn('{"wakeAgent": true}', out)

    def test_damaged_file_is_never_overwritten(self):
        self.add(); p = f"{self.dir}/loops.json"; open(p, "w").write('[{"id": "abc')
        for args in (("add", "B", "--intent", "x"), ("list",)): self.assertIn("damaged", self.run_(*args, code=1))
        self.assertEqual(open(p).read(), '[{"id": "abc')

    def test_daily_copy(self):
        i = self.add(); os.makedirs(f"{self.dir}/backup")
        for n in range(1, 21): open(f"{self.dir}/backup/loops-2020-01-{n:02d}.json", "w").close()
        self.run_("note", i, "a"); self.run_("note", i, "b"); d = sorted(os.listdir(f"{self.dir}/backup"))
        self.assertEqual(len(d), 14)
        with open(f"{self.dir}/backup/{d[-1]}") as f: self.assertEqual(json.load(f)[0]["notes"], [])   # the state before today's first change

    def test_parallel_writers_lose_nothing(self):
        i = self.add()
        with ThreadPoolExecutor(12) as ex: list(ex.map(lambda n: self.run_("note", i, f"nota{n}"), range(24)))
        self.assertEqual(sorted(n.split()[1] for n in self.loop(i)["notes"]), sorted(f"nota{n}" for n in range(24)))

    def test_reading_writes_nothing(self):
        self.add(); before = os.stat(f"{self.dir}/loops.json").st_mtime_ns
        for args in ((), ("list", "--all", "-v"), ("due", "--json"), ("logs",), ("search", "x")): self.run_(*args)
        self.assertEqual(os.stat(f"{self.dir}/loops.json").st_mtime_ns, before)

    def test_first_news_check_is_in_the_morning(self):
        code = ("import os, sys; sys.path.insert(0, os.environ['LOOPS_CODE']); from open_loops.core import roll_news_slots as r; "
                "b = [r() for _ in range(500)]; m = lambda s: int(s[:2]) * 60 + int(s[3:]); "
                "assert all('09:00' <= d[0] < '10:30' and d[-1] < '23:00' and len(d) in (2, 3, 4) for d in b); "
                "assert all(m(y) - m(x) >= 90 for d in b for x, y in zip(d, d[1:]))")
        r = subprocess.run([sys.executable, "-B", "-c", code], capture_output=True, text=True, env={**os.environ, "LOOPS_STATE_DIR": self.dir})
        self.assertEqual(r.returncode, 0, r.stderr)


class HermesCommand(unittest.TestCase):
    """The SDK declarations that `hermes loops` is built from."""

    @classmethod
    def setUpClass(cls):
        try:
            import hermes_sdk  # noqa: F401
        except ImportError:
            raise unittest.SkipTest("needs a Hermes with hermes_sdk")
        import importlib.util
        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        spec = importlib.util.spec_from_file_location("open_loops_plugin", os.path.join(root, "__init__.py"), submodule_search_locations=[root])
        cls.mod = sys.modules["open_loops_plugin"] = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(cls.mod)

    def argv(self, command, **values):
        sub = next(a for a in self.mod.parser()._actions if a.dest == "cmd").choices[command]
        return self.mod._argv(command, [a for a in sub._actions if a.dest != "help"], values)

    def test_values_become_the_same_command_line(self):
        self.assertEqual(self.argv("done", ids="a1 b2", note="it's done"), ["done", "--note=it's done", "--", "a1", "b2"])
        self.assertEqual(self.argv("note", id="a1", text="two words"), ["note", "--", "a1", "two words"])
        self.assertEqual(self.argv("logs", n=5), ["logs", "-n5"])
        self.assertEqual(self.argv("list", all=True, due=False), ["list", "--all"])

    def test_errors_keep_their_exit_status(self):
        self.assertEqual(self.mod._call(["nonsense"]).status, 2)

if __name__ == "__main__": unittest.main()

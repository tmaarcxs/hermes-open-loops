"""Open loops for Hermes: the `hermes loops` command and the skill that explains it to the agent."""
import argparse
from pathlib import Path


def _setup(parser):
    parser.add_argument("args", nargs=argparse.REMAINDER, help="see: hermes loops help")


def _run(args):
    from .open_loops.cli import main

    rest = list(args.args)
    raise SystemExit(main(["-h"] if rest == ["help"] else rest))


def register(ctx):
    ctx.register_cli_command("loops", "Things left pending, reviewed by the agent", _setup, _run)
    ctx.register_skill("open-loops", Path(__file__).resolve().parent / "skills" / "open-loops" / "SKILL.md")

"""Open loops for Hermes: the `hermes loops` command and the skill that explains it to the agent."""
import argparse
import io
from contextlib import redirect_stderr, redirect_stdout

from hermes_sdk import CliArgument, CliContext, CliResult, Plugin

from .open_loops.cli import main, parser

plugin = Plugin()
plugin.skill("open-loops", "skills/open-loops/SKILL.md")


def _call(argv):
    """Run the shared command line and give Hermes its text and exit status."""
    text = io.StringIO()
    with redirect_stdout(text), redirect_stderr(text):
        try:
            status = main(argv)
        except SystemExit as e:
            status = e.code if isinstance(e.code, int) else int(e.code is not None)
            if isinstance(e.code, str):
                print(e.code)
    return CliResult(text.getvalue().rstrip("\n"), status or 0)


def _name(action):
    if not action.option_strings:
        return action.dest
    return next((o for o in action.option_strings if o.startswith("--")), action.option_strings[0])


def _declare(action):
    """One argparse argument as an SDK argument. The SDK has no lists, so `ID...` is one quoted value."""
    name, text = _name(action), action.help or ""
    if action.nargs == "+":
        text = (text + " (quote several)").strip()
    if not action.option_strings:
        return CliArgument(name, help=text, optional=action.nargs == "?", choices=tuple(action.choices or ()))
    return CliArgument(name, help=text, flag=action.nargs == 0, kind=action.type or str,
                       aliases=tuple(o for o in action.option_strings if o != name))


def _argv(command, actions, values):
    options, words = [], []
    for action in actions:
        name = _name(action)
        value = values.get(name.lstrip("-").replace("-", "_"))
        if value is None or value is False:
            continue
        if not action.option_strings:
            words += value.split() if action.nargs == "+" and action.dest == "ids" else [value]
        elif value is True:
            options.append(name)
        else:
            options.append(f"{name}={value}" if name.startswith("--") else f"{name}{value}")
    return [command, *options, *(["--", *words] if words else [])]


def _add(command, sub):
    actions = [a for a in sub._actions if a.dest != "help" and a.help != argparse.SUPPRESS]

    @plugin.cli_command(f"loops {command}", sub.description or command, arguments=tuple(map(_declare, actions)))
    def run(ctx: CliContext, args):
        return _call(_argv(command, actions, args))


@plugin.cli_command("loops", "Things left pending, reviewed by the agent")
def overview(ctx: CliContext, args):
    return _call(["status"])


for _command, _sub in next(a for a in parser()._actions if isinstance(a, argparse._SubParsersAction)).choices.items():
    _add(_command, _sub)

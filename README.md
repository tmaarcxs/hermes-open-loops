# Open loops for Hermes

A list of things left pending. The agent reviews it by itself and speaks only when something changed. A script does the watching, so a wake with nothing due costs no tokens.

## Install

1. `hermes plugins install tmaarcxs/hermes-open-loops --enable`
2. Create the routine: `hermes loops setup --deliver bot-chat --bin ~/.local/bin`
3. Say who it is for: `loops config user NAME`

Use `--model` and `--provider` in step 2 to run the wakes on a cheaper model.

## Settings

`loops config` lists them, `loops config KEY VALUE` changes one.

| Setting | What it does |
|---|---|
| `user` | Name used in the wake text |
| `timezone` | For example `Europe/Madrid`. Empty: the one of the machine |
| `quiet_hours` | `23-8` by default. Empty: never quiet |
| `sparks` | A few random wakes a day. `off` to disable |
| `mail_command` | Command that prints the recent inbox as JSON. Empty: mail is not checked |
| `guides` | Folder with your own `mail-triage.md`, `news.md` or `spark.md`, used instead of the ones included |
| `sources` | Chats scanned for loose ends |

`mail_command` prints a list of `{"id", "ms", "from", "subject", "snippet"}`, where `ms` is the date in epoch milliseconds, or Gmail threads.

## Data

Everything is in `<hermes home>/plugin-data/open-loops`, with 14 daily copies in `backup`. Set `LOOPS_STATE_DIR` before `setup` to use another folder.

## Limits

- Linux and macOS only: the state is locked with `fcntl`.
- Needs a Hermes that includes the plugin SDK (`hermes_sdk`).
- In `hermes loops`, quote several values as one: `hermes loops done "ID ID"`. The `loops` command takes them loose.

## Uninstall

Delete the "Open loops wake" job with `hermes cron`, then `hermes plugins remove open-loops`. The data stays.

## Tests

`python3 -m unittest discover -s tests`

## License

MIT

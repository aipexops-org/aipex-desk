# AIPEX Desk

A small local web page to open and work in all your projects. It is only a launcher: it knows each project's name, path and category, and never reads or shows a project's own tasks, dates or progress. The projects, notes and prompts are kept in a separate data folder, never here.

- `README.md`: for users: what it does, install, safety, uninstall. Keep it true when the code changes
- `server.py`: the web server and what the buttons do (Python standard library only)
- `index.html`: the page
- `t`: sends a prompt to Claude in a tmux session, and starts the session if it is missing; used by send and by the copy command
- `hooks/session_state.py`: the Claude hook that records session states
- `gnome-extension/`: lets the tool bring kitty to the front on Wayland; linked as `~/.local/share/gnome-shell/extensions/hub-focus@local`, loaded at login
- `aipex-desk.service`: the service, linked into `~/.config/systemd/user`. It expects this folder at `~/Projects/aipex-desk`
- `example/`: a made-up starter data folder, which the README has new users copy
- `LICENSE`: MIT

## Data folder

`~/.config/aipex-desk/config.json` names it: `{"data": "/full/path", "projects": "/full/path"}`. It is read on every request, so a change needs no restart; if it is missing or wrong, the page and the log say so. The data folder holds `projects.json`, `notes/` and `prompts/`; the README describes its lines. A `hub` line is optional: its buttons show in the page header.

`projects` is the folder where Add project creates new folders. Only Add needs it: without it, everything else works.

## Add and remove a project

Both are in the settings menu, the gear next to the title. Future settings go there too.

- Add project creates an empty folder and adds one line to `projects.json`. If the folder exists, it asks first and changes nothing inside it.
- Remove project only takes the line out; the folder, notes and prompts stay. It refuses a project with an open tmux session, and the hub line.
- Both edit `projects.json` as text, so it must keep one line per project; otherwise they refuse and change nothing.

## Start

It runs as the systemd user service `aipex-desk` and starts at login. Open http://127.0.0.1:8789.

    systemctl --user start aipex-desk     # or stop, restart
    journalctl --user -u aipex-desk -f    # log

Stopping or restarting it leaves open sessions running. Restart it after changing `server.py`.

## Rules

- Keep it minimal: no frameworks, no extra dependencies, localhost only.
- No personal data here: no names, home paths, real project names, notes or prompts. `example/` is made up.
- Session states (busy, waiting, idle) come from Claude hooks, which write to `~/.cache/me/sessions/`.
- No red in the colours: it is kept for a possible overdue marker.

# AIPEX Desk

A small web page on your own computer that lists your projects and opens them in Claude Code. Each project gets one row of buttons: its terminal, your notes and your saved prompts.

It is for people who use Claude Code on a Linux desktop and switch between many projects. It is only a launcher: it keeps each project's name, folder and category, and never shows a project's own tasks or progress.

## What the buttons do

The page is titled "Hub". Each project row has:

- **Notes**: a plain text note for the project.
- **Tab**: asks for Haiku, Sonnet, Opus or Shell, then opens the project's folder in a tmux session in a new kitty tab and starts Claude there (Shell starts none). When the session is open, Tab closes it, after asking once. It does not close a session where Claude is busy or waiting for you.
- **busy, waiting, idle** and so on: the state of an open session. Click it to go to its terminal.
- **Chat**: opens a new Claude desktop chat with a starting text that names the project and its folder. Nothing is sent to Claude Code.
- **Pmts**: your saved prompts for the project. Tick, edit or delete them, or use:
  - **copy**: copies a terminal command that sends the prompt to Claude in the project's session. It starts the session with Opus if there is none.
  - **send**: sends the prompt to the project's open session, if Claude there is idle. You can edit the text first.
  - **details**: Claude Sonnet reads the project's files and explains what the prompt involves. It can only read.

The gear next to the title has **Add project** (makes an empty folder and adds it to the list) and **Remove project** (only takes it off the list; the folder, notes and prompts stay). Open tmux sessions that belong to no project are shown above the filter.

## What you need

- Linux with systemd and a graphical desktop
- Python 3, at `/usr/bin/python3`. There is nothing else to install for it
- [tmux](https://github.com/tmux/tmux)
- [kitty](https://sw.kovidgoyal.net/kitty/), the terminal the tabs open in
- [Claude Code](https://code.claude.com/docs), installed and signed in, with `claude` on your PATH
- `git`, `gdbus` and `pgrep`, which most desktops already have

Optional:

- GNOME Shell 51, for the extension in `gnome-extension/`. It lists only version 51; others are untested
- Claude desktop for Linux, for Chat. The command `claude-desktop` must exist

It was made on Ubuntu 26.10 with Python 3.14, tmux 3.7, kitty 0.48 and Claude Code 2.1. Older versions are untested.

## Install

1. **Get the code.** The service expects it in this folder:

   ```sh
   mkdir -p ~/Projects
   git clone https://github.com/aipexops-org/aipex-desk.git ~/Projects/aipex-desk
   ```

   To keep it somewhere else, change the path in `aipex-desk.service`, and in steps 5 and 7.

2. **Make your data folder** from the example. It holds your project list, notes and prompts, apart from the code:

   ```sh
   cp -r ~/Projects/aipex-desk/example ~/aipex-desk-data
   ```

3. **Write the config.** `data` is that folder. `projects` is where Add project makes new folders. Both must exist, and both must be full paths:

   ```sh
   mkdir -p ~/.config/aipex-desk
   echo "{\"data\": \"$HOME/aipex-desk-data\", \"projects\": \"$HOME/Projects\"}" > ~/.config/aipex-desk/config.json
   ```

4. **Let the page control kitty.** Add these lines to `~/.config/kitty/kitty.conf`, then close every kitty window and open kitty again:

   ```
   allow_remote_control socket-only
   listen_on unix:/tmp/mykitty
   ```

   The name `/tmp/mykitty` matters: the page looks for it. Any program you run can then control kitty through it.

5. **Add the Claude hooks.** They tell the page whether Claude is busy, waiting or idle. Put this in `~/.claude/settings.json`. If you already have that file, add each line to its `hooks` part instead of replacing the file:

   ```json
   {
     "hooks": {
       "SessionStart": [{"hooks": [{"type": "command", "command": "python3 -I \"$HOME\"/Projects/aipex-desk/hooks/session_state.py start"}]}],
       "UserPromptSubmit": [{"hooks": [{"type": "command", "command": "python3 -I \"$HOME\"/Projects/aipex-desk/hooks/session_state.py prompt"}]}],
       "Notification": [{"hooks": [{"type": "command", "command": "python3 -I \"$HOME\"/Projects/aipex-desk/hooks/session_state.py notify"}]}],
       "Stop": [{"hooks": [{"type": "command", "command": "python3 -I \"$HOME\"/Projects/aipex-desk/hooks/session_state.py stop"}]}],
       "SessionEnd": [{"hooks": [{"type": "command", "command": "python3 -I \"$HOME\"/Projects/aipex-desk/hooks/session_state.py end"}]}]
     }
   }
   ```

6. **Start the service.** It also starts at each login:

   ```sh
   systemctl --user enable --now ~/Projects/aipex-desk/aipex-desk.service
   ```

   Open http://127.0.0.1:8789. You should see three made-up projects.

7. **Optional: the GNOME extension.** Link it, log out and in again, then turn it on:

   ```sh
   mkdir -p ~/.local/share/gnome-shell/extensions
   ln -s ~/Projects/aipex-desk/gnome-extension ~/.local/share/gnome-shell/extensions/hub-focus@local
   ```

   ```sh
   gnome-extensions enable hub-focus@local
   ```

8. **Add your own projects.** Use Add project, or edit `~/aipex-desk-data/projects.json`, then take the made-up ones out with Remove project.

The first time Claude opens a folder, it asks whether you trust it. Answer in the terminal; until then, copy and send cannot deliver a prompt.

If something does not work, look at the message on the page and at the log: `journalctl --user -u aipex-desk -e`. Details runs `claude` from the service, so `claude` must also be on the PATH that `systemctl --user show-environment` lists.

## The project list

`projects.json` has one line per project. Keep it that way, or Add and Remove refuse to change it. Changes show without a restart.

- `name`: also the name of its tmux session
- `path`: the full path of its folder
- `category`: `builds`, `business`, `personal`, `tools` or `hub`
- `board`: optional. A web address, if the project has its own page; its name then opens it

At most one project should be `hub`. Its buttons show in the page header instead of a row, which suits the data folder itself. You don't need one.

## The optional parts

| Part | What it adds | Without it |
|---|---|---|
| Claude hooks | The busy, waiting and idle states | The state is "unknown", and send refuses because Claude may be busy. Tab, copy, Notes and details still work |
| GNOME extension | Brings the kitty window to the front | The right kitty tab is picked, but kitty may stay behind your browser |
| Claude desktop | The Chat buttons | Chat says that Claude desktop is not installed |

## Safety

- The page listens only on `127.0.0.1`, so other computers cannot reach it.
- **It has no login.** Any program or user on your computer that can open the address can read your notes and prompts, open and close sessions, and send prompts to Claude. Do not use it on a computer you share with people you don't trust, and do not put it on a network.
- Other websites cannot press its buttons: it checks the address, and a header that only its own page sends.
- Notes and prompts are plain text files in your data folder. Send, copy, details and Chat pass their text to Claude, which uses your Claude account. Each use of details can spend up to $0.50.

## Uninstall

Close your sessions, then:

```sh
systemctl --user disable --now aipex-desk
rm ~/.local/share/gnome-shell/extensions/hub-focus@local    # only if you linked the extension
rm -r ~/.config/aipex-desk ~/.cache/me/sessions
```

Take the five hooks out of `~/.claude/settings.json` and the two lines out of `kitty.conf`. Then delete `~/Projects/aipex-desk`, and `~/aipex-desk-data` if you no longer want your notes and prompts. Your projects' own folders are not touched.

## Problems and contributions

Report a problem at https://github.com/aipexops-org/aipex-desk/issues. Say what you clicked, what you expected and what happened, with your Linux, kitty and tmux versions and the log lines. Take out anything private first.

To change something, open an issue before a pull request. Keep it small: Python standard library only, no frameworks, and this computer only. `CLAUDE.md` has the rules and explains the files.

## Licence

MIT. See [LICENSE](LICENSE).

#!/usr/bin/env python3
# Claude Code hook: records each session's state for the console's session strip.
#   session_state.py prompt   UserPromptSubmit   -> busy
#   session_state.py stop     Stop               -> idle
#   session_state.py notify   Notification       -> waiting (permission prompt) or idle (waiting for input)
#   session_state.py start    SessionStart       -> idle
#   session_state.py end      SessionEnd         -> file removed
# Writes ~/.cache/me/sessions/<session_id>.json. Never blocks or fails Claude: every error is swallowed, exit 0.
import json, os, subprocess, sys, tempfile, time

DIR = os.path.join(os.path.expanduser('~'), '.cache', 'me', 'sessions')


def tmux_session():
    # The tmux session this Claude runs in, if any.
    pane = os.environ.get('TMUX_PANE')
    if not pane or not os.environ.get('TMUX'): return ''
    try:
        r = subprocess.run(['tmux', 'display-message', '-p', '-t', pane, '#S'], capture_output=True, text=True, timeout=2)
        return r.stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return ''


def main(kind):
    try: data = json.load(sys.stdin)
    except ValueError: data = {}
    sid = str(data.get('session_id') or '')
    if not sid or '/' in sid or sid.startswith('.'): return
    path = os.path.join(DIR, sid + '.json')
    if kind == 'end':
        try: os.remove(path)
        except OSError: pass
        return
    state = {'prompt': 'busy', 'stop': 'idle', 'start': 'idle'}.get(kind)
    msg = ''
    if kind == 'notify':
        msg = str(data.get('message') or '')[:200]
        state = 'waiting' if data.get('notification_type') == 'permission_prompt' or 'permission' in msg.lower() else 'idle'
    if not state: return
    rec = dict(session_id=sid, state=state, event=kind, message=msg, cwd=str(data.get('cwd') or os.getcwd()),
               tmux=tmux_session(), at=time.time())
    os.makedirs(DIR, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=DIR, prefix='.' + sid)
    with os.fdopen(fd, 'w') as f: json.dump(rec, f)
    os.replace(tmp, path)


if __name__ == '__main__':
    try: main(sys.argv[1] if len(sys.argv) > 1 else '')
    except Exception: pass
    sys.exit(0)

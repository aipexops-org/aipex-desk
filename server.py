#!/usr/bin/env python3
# AIPEX Desk: http://127.0.0.1:8789 (this machine only). A launcher for the projects in the data folder's projects.json.
import glob, http.server, json, os, pathlib, re, shlex, shutil, subprocess, tempfile, threading, time, urllib.parse

HERE = pathlib.Path(__file__).resolve().parent
PORT = 8789
HOSTS = {f'127.0.0.1:{PORT}', f'localhost:{PORT}'}
CATEGORIES = ('builds', 'business', 'personal', 'tools', 'hub')
CONFIG = pathlib.Path.home() / '.config/aipex-desk/config.json'   # {"data": "<folder>", "projects": "<folder>"}: where projects.json, notes/ and prompts/ are, and where new projects are made
NAME = re.compile(r'[a-z][a-z0-9-]*')   # a new project's name
PROMPT = re.compile(r'- \[([ xX])\] P(\d+) (.*)')
LAST = re.compile(r'<!-- last ID: P(\d+) -->')   # its first line, so the ID of a deleted prompt is not used again
T = HERE / 't'   # `t p <session> "<text>"` types a prompt into the session's Claude
MODELS = ('haiku', 'sonnet', 'opus')   # what the Tab button offers
SHELLS = ('bash', 'zsh', 'sh', 'fish')
STATES = pathlib.Path.home() / '.cache/me/sessions'   # busy, waiting or idle, written by the Claude hooks in ~/.claude/settings.json
LOCK = threading.Lock()   # one open or close at a time, so a double click never starts two sessions
CHAT = """This chat is about my project {name}. Its folder on my computer is {path}. If you can read that folder, read its CLAUDE.md first. If you can't, ask me to add the folder to this chat. Don't change any files. When something should change, give me a prompt to paste into Claude Code."""
CHAT_READY = " Start with one line saying you're ready, then wait for me."
CHAT_PROMPT = """

I want to improve this prompt with you. It is {id} in my own list of prompts, which is kept outside that folder, so don't look for {id} there.

Prompt {id}:
{text}{notes}

Say in under 100 words what is unclear, missing or unrealistic in it. Once we agree, give me the final wording to paste back."""
SEND = "Do prompt {id} from my hub prompts: {text}. The prompts are kept outside this folder, so don't look for {id} here or tick it. Follow this project's CLAUDE.md, and tell me what you changed."
ASK = """Explain the work this prompt asks for in the {name} project, so the user can act on it. Prompt {id}: "{text}"
It is from the user's own hub prompts, which are kept outside this folder; {id} in any file here is something else.
Look up what it is about in this folder's CLAUDE.md, README.md and whichever tracking files it has, such as PROGRESS.md, TODO.md, LOG.md, BAU.md or HANDOFF.md (grep for the key words).
Reply in plain markdown, under 200 words, starting directly with **What and why** (1-2 lines), then **Steps** (numbered, concrete: who, which file, what to check), then **Done when** (1 line).
No other preamble or summary. If the files don't say, say what is unknown; don't guess. Read-only: change nothing."""
EXPLAINED = {}   # what details answered, so the same prompt is not asked about twice


# Runs a program in its own systemd scope. tmux ties its panes to the unit its server started in, so a tmux server
# started inside aipex-desk would lose every session when the service stops.
OWN_SCOPE = ('systemd-run', '--user', '--scope', '--collect', '--quiet')


class Refused(Exception): pass


def check(ok, msg):
    if not ok: raise Refused(msg)


def run(*a, timeout=20, cwd=None):
    return subprocess.run(a, stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=timeout, cwd=cwd)


def must(r):
    check(r.returncode == 0, f'{r.args[0]}: {(r.stderr or r.stdout).strip()}')
    return r.stdout.strip()


# ---------- projects and sessions ----------

def setting(key):
    # A folder named in the config. Read each time, so a corrected config needs no restart.
    want = f'It must have "{key}": "/full/path/of/an/existing/folder"'
    try: d = json.loads(CONFIG.read_text())[key]
    except FileNotFoundError: raise Refused(f'{CONFIG} is missing. {want}')
    except KeyError: raise Refused(f'{CONFIG} has no "{key}" setting. {want}')
    except (OSError, ValueError, TypeError) as e: raise Refused(f'{CONFIG} cannot be read: {e!r}. {want}')
    check(isinstance(d, str) and os.path.isabs(d) and os.path.isdir(d), f'{CONFIG}: {key} is {d!r}, which is not the full path of an existing folder')
    return pathlib.Path(d)


def data(): return setting('data')


def projects():
    file = data() / 'projects.json'
    try:
        ps = [dict(name=p['name'], path=p['path'], category=p['category'], board=p.get('board')) for p in json.loads(file.read_text())]
    except (OSError, ValueError, KeyError, TypeError) as e: raise Refused(f'{file} cannot be read: {e!r}')
    for p in ps: check(p['category'] in CATEGORIES, f"projects.json: {p['name']} has category {p['category']!r}; use one of {', '.join(CATEGORIES)}")
    check(len({p['name'] for p in ps}) == len(ps), 'projects.json: two projects have the same name')
    return ps


def project(name):
    p = next((p for p in projects() if p['name'] == name), None)
    check(p, 'unknown project')
    return p


def sessions():
    # Every tmux session with its state: busy, waiting, idle, shell (no Claude) or unknown (no hook record).
    r = run('tmux', 'list-sessions', '-F', '#{session_name}\t#{session_created}\t#{pane_current_command}\t#{session_path}')
    recs = []
    for f in STATES.glob('*.json'):
        try: recs.append(json.loads(f.read_text()))
        except (OSError, ValueError): pass
    recs.sort(key=lambda x: x.get('at', 0))
    out = []
    for line in r.stdout.splitlines() if r.returncode == 0 else []:
        name, created, cmd, path = line.split('\t')
        # A record from before the session began belongs to an older session of the same name.
        rec = next((x for x in reversed(recs) if x.get('tmux') == name and x.get('at', 0) >= int(created)), {})
        out.append(dict(name=name, path=path, state='shell' if cmd in SHELLS else rec.get('state', 'unknown')))
    return out


def outside():
    # Interactive Claude sessions not in tmux: {folder: environment}. One in a kitty window is preferred.
    out = {}
    for c in glob.glob('/proc/[0-9]*/comm'):
        p = pathlib.Path(c).parent
        try:
            if p.joinpath('comm').read_text().strip() != 'claude': continue
            args = p.joinpath('cmdline').read_bytes().split(b'\0')
            env = dict(x.split('=', 1) for x in p.joinpath('environ').read_text(errors='replace').split('\0') if '=' in x)
            d = os.path.realpath(os.readlink(p / 'cwd'))
        except OSError: continue
        if 'TMUX' in env or b'-p' in args or b'--print' in args: continue
        if d not in out or 'KITTY_WINDOW_ID' in env: out[d] = env
    return out


def session_of(p, ss):
    # The project's session: the one with its name, else another one started in its folder (not orch's own).
    d = os.path.realpath(p['path'])
    return (next((s for s in ss if s['name'] == p['name']), None)
            or next((s for s in ss if os.path.realpath(s['path']) == d and not s['name'].endswith(('-orch', '-decider'))), None))


def state():
    ss, out, ps, notes = sessions(), outside(), projects(), data() / 'notes'
    for p in ps:
        s = session_of(p, ss)
        p['session'] = s and s['name']
        p['state'] = s['state'] if s else 'outside' if os.path.realpath(p['path']) in out else ''
        p['notes'] = (f := notes / (p['name'] + '.txt')).exists() and f.stat().st_size > 0
        p['prompts'] = sum(not t['done'] for t in prompts(p))
    return dict(projects=ps, sessions=ss)


# ---------- kitty ----------

def kitty_socket():
    # The newest socket that answers; a kitty that died can leave its socket file behind.
    for s in sorted(glob.glob('/tmp/mykitty-*'), key=os.path.getmtime, reverse=True):
        if run('kitten', '@', '--to', 'unix:' + s, 'ls').returncode == 0: return 'unix:' + s


def kitty(*a):
    sock = kitty_socket()
    if not sock:
        # In its own unit, so it gets the desktop's environment and outlives the hub.
        must(run('systemd-run', '--user', '--collect', '--property=KillMode=process', 'kitty'))
        for _ in range(50):
            time.sleep(0.2)
            sock = kitty_socket()
            if sock: break
        check(sock, 'kitty started, but does not answer (/tmp/mykitty-*)')
    return must(run('kitten', '@', '--to', sock, *a))


def raise_kitty(wid):
    # Picks the window in kitty, then has the GNOME extension (gnome-extension/) put kitty in front. Without it, only the first happens.
    kitty('focus-window', '--match', f'id:{wid}')
    title = next((w['title'] for o in json.loads(kitty('ls')) for t in o['tabs'] for w in t['windows'] if w['id'] == int(wid)), '')
    run('gdbus', 'call', '--session', '--dest', 'org.gnome.Shell', '--object-path', '/local/HubFocus', '--method', 'local.HubFocus.Raise', json.dumps(title))


def go_to(name, d):
    # Brings the kitty window showing the tmux session to the front, or opens a tab for it.
    r = run('tmux', 'list-clients', '-t', '=' + name, '-F', '#{client_pid}')
    pids = {int(x) for x in must(r).split()}
    if pids:
        wins = [w for o in json.loads(kitty('ls')) for t in o['tabs'] for w in t['windows']] if kitty_socket() else []
        # tmux is the window's own process in a tab opened here, or runs in its shell.
        w = next((w['id'] for w in wins if pids & {w['pid'], *(f['pid'] for f in w['foreground_processes'])}), None)
        check(w is not None, f'{name} is attached outside kitty (e.g. over ssh); nothing opened')
        raise_kitty(w)
        return f'{name} brought to the front'
    # No shell after tmux: the tab closes by itself when the session ends.
    w = kitty('launch', '--type=tab', f'--tab-title={name}', f'--cwd={d}', 'tmux', 'attach', '-t', '=' + name)
    raise_kitty(w)   # launch picks the tab but leaves the browser in front
    return f'{name} opened in a kitty tab'


def splits(name):
    # The other windows of the kitty tab opened here for the session: closing the session leaves the tab open while it has any.
    pids = {int(x) for x in run('tmux', 'list-clients', '-t', '=' + name, '-F', '#{client_pid}').stdout.split()}
    if not pids or not kitty_socket(): return []
    return [w for o in json.loads(kitty('ls')) for t in o['tabs'] if pids & {w['pid'] for w in t['windows']} for w in t['windows'] if w['pid'] not in pids]


def idle_shell(w):
    return os.path.basename(w['cmdline'][0]) in SHELLS and run('pgrep', '-P', str(w['pid'])).returncode == 1


# ---------- buttons ----------

def open_project(b):
    p, model = project(b.get('project')), b.get('model')
    check(model is None or model in MODELS, 'unknown model')
    d = os.path.realpath(p['path'])
    s = session_of(p, sessions())
    if s: return go_to(s['name'], d)
    check(os.path.isdir(d), f'folder not found: {p["path"]}')
    env = outside().get(d)
    if env and 'KITTY_WINDOW_ID' in env and env.get('KITTY_LISTEN_ON'):
        must(run('kitten', '@', '--to', env['KITTY_LISTEN_ON'], 'focus-window', '--match', f'id:{env["KITTY_WINDOW_ID"]}'))
        return f"{p['name']} already runs in a kitty window: brought to the front"
    must(run(*OWN_SCOPE, 'tmux', 'new-session', '-d', '-s', p['name'], '-c', d))
    # Typed into its shell, so the session stays open when Claude ends.
    if model: must(run('tmux', 'send-keys', '-t', f"={p['name']}:", f'claude --model {model}', 'Enter'))
    return go_to(p['name'], d)


def find(b):
    s = next((s for s in sessions() if s['name'] == b.get('session')), None)
    check(s, 'that session is not running')
    return s


def attach(b):
    s = find(b)
    return go_to(s['name'], s['path'])


def close(b):
    s = find(b)
    check(s['state'] not in ('busy', 'waiting'), f"{s['name']} is {s['state']}; not closed")
    others = splits(s['name'])
    must(run('tmux', 'kill-session', '-t', '=' + s['name']))
    if not all(idle_shell(w) for w in others): return f"{s['name']} closed; its kitty tab stays open, something still runs in a split"
    for w in others: kitty('close-window', '--ignore-no-match', '--match', f"id:{w['id']}")
    return f"{s['name']} closed"


def chat(b):
    # Only opens a Claude desktop chat with a starting text; nothing is sent to any session.
    p = project(b.get('project'))
    check(shutil.which('claude-desktop'), 'Claude desktop is not installed (claude-desktop was not found), so no chat was opened')
    q = CHAT.format(**p)
    if b.get('prompt'):
        n = b.get('notes') if isinstance(b.get('notes'), str) else ''
        q += CHAT_PROMPT.format(**prompt(p, b['prompt']), notes=n and f'\n\nExplanation drafted by Sonnet from the project files (may be wrong):\n{n[:1500]}')
    else: q += CHAT_READY
    subprocess.Popen([*OWN_SCOPE, 'claude-desktop', 'claude://claude.ai/new?q=' + urllib.parse.quote(q)], stdin=subprocess.DEVNULL,
                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
    return f"{p['name']}: chat opened in Claude desktop"


def notes_file(name):
    # One file per project: <project>.txt. Only names in projects.json, so a request cannot reach any other file.
    return data() / 'notes' / (project(name)['name'] + '.txt')


def read_notes(name):
    f = notes_file(name)
    return f.read_text(encoding='utf-8') if f.exists() else ''


def save(file, text):
    file.parent.mkdir(exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=file.parent, prefix='.')
    with os.fdopen(fd, 'w', encoding='utf-8') as f: f.write(text)
    os.replace(tmp, file)


def save_notes(b):
    file = notes_file(b.get('project'))
    check(isinstance(b.get('text'), str), 'no text')
    save(file, b['text'])
    return f'Saved notes/{file.name}'


# ---------- add and remove a project ----------

def change_projects(add=None, remove=None):
    # Adds one line to projects.json, above the last one, or removes one. Every other line stays as it is.
    file = data() / 'projects.json'
    text = file.read_text(encoding='utf-8')
    want, lines = json.loads(text), text.split('\n')
    rows = [i for i, line in enumerate(lines) if line.lstrip().startswith('{')]
    msg = f'{file} does not have one line per project, so it was not changed'
    check(len(rows) == len(want), msg)
    if add:
        line = '  ' + json.dumps(add)
        if rows: lines.insert(rows[-1], line + ',')
        else: lines = ['[', line, ']', '']
        want.insert(len(want) - 1 if want else 0, add)
    else:
        n = next(n for n, p in enumerate(want) if p['name'] == remove)
        if n and n == len(want) - 1: lines[rows[n - 1]] = lines[rows[n - 1]].rstrip().removesuffix(',')   # the new last line
        del lines[rows[n]], want[n]
    text = '\n'.join(lines)
    try: same = json.loads(text) == want
    except ValueError: same = False
    check(same, msg)
    save(file, text)


def add_project(b):
    # Returns the folder. If it was there already, nothing is changed until the request says existing.
    name, category = b.get('name'), b.get('category')
    check(isinstance(name, str) and NAME.fullmatch(name), 'The name can have only lowercase letters, digits and hyphens, and must start with a letter')
    check(category in CATEGORIES and category != 'hub', 'unknown category')
    d, ps = setting('projects') / name, projects()
    check(all(p['name'] != name for p in ps), f'{name} is already in projects.json')
    check(all(s['name'] != name for s in sessions()), f'A tmux session named {name} is running; use another name or close it first')
    same = next((p for p in ps if os.path.realpath(p['path']) == os.path.realpath(d)), None)
    check(not same, f"{d} is already the folder of {same and same['name']}")
    new = not d.is_dir()
    if not new and b.get('existing') is not True: return dict(path=str(d), exists=True)
    if new:
        try: d.mkdir()
        except OSError as e: raise Refused(f'{d} cannot be created: {e.strerror}')
    try: change_projects(add=dict(name=name, path=str(d), category=category))
    except BaseException:
        if new: d.rmdir()
        raise
    return dict(path=str(d), exists=False)


def remove_project(b):
    # Only its line in projects.json: the folder, notes and prompts stay.
    p = project(b.get('project'))
    check(p['category'] != 'hub', 'The hub itself cannot be removed')
    s = session_of(p, sessions())
    check(not s, f"{p['name']} has an open session ({s and s['name']}); close it first")
    change_projects(remove=p['name'])
    return f"{p['name']} removed from the list. Its folder, notes and prompts are kept"


# ---------- prompts ----------

def prompts_file(p):
    # One file per project: <project>.md, with lines like "- [ ] P1 Prompt text".
    return data() / 'prompts' / (p['name'] + '.md')


def prompt_lines(p):
    f = prompts_file(p)
    return f.read_text(encoding='utf-8').rstrip('\n').split('\n') if f.exists() else []


def parse_prompts(lines):
    # A prompt's further lines are indented by two spaces under it. at: its first line and the one after its last.
    out, cur = [], None
    for i, line in enumerate(lines):
        m = PROMPT.fullmatch(line)
        if m:
            cur = dict(id='P' + m[2], text=m[3], done=m[1] != ' ', at=(i, i + 1))
            out.append(cur)
        elif cur and line.startswith('  ') and line.strip():
            blank = i - cur['at'][1]   # empty lines inside the text
            cur.update(text=cur['text'] + '\n' * (blank + 1) + line[2:], at=(cur['at'][0], i + 1))
        elif line.strip(): cur = None
    return out


def prompts(p):
    return [{k: t[k] for k in ('id', 'text', 'done')} for t in parse_prompts(prompt_lines(p))]


def prompt(p, tid):
    t = next((t for t in prompts(p) if t['id'] == tid), None)
    check(t, f"{p['name']} has no prompt {tid}")
    return dict(id=t['id'], text=t['text'])


def show_prompts(p):
    # Each prompt with its copy command and the text send starts with. `t p` starts a missing session in the
    # current folder, hence the cd. The brackets leave the terminal's own folder as it is.
    return [t | dict(send=SEND.format(**t), copy=f"(cd {shlex.quote(p['path'])} && {shlex.quote(str(T))} p --model opus {shlex.quote(p['name'])} {shlex.quote(t['text'] + ' (' + t['id'] + ')')})")
            for t in prompts(p)]


def change_prompts(b):
    # Adds a prompt (text), or changes the text or the tick (done) of one (id), or deletes it. Every other line stays as it is.
    p = project(b.get('project'))
    lines, tid = prompt_lines(p), b.get('id')
    head = LAST.fullmatch(lines[0]) if lines else None
    if head: del lines[0]
    ts = parse_prompts(lines)
    last = max([int(head[1]) if head else 0, *(int(t['id'][1:]) for t in ts)])
    if 'text' in b:
        check(isinstance(b['text'], str), 'no text')
        text = '\n'.join(x.rstrip() for x in b['text'].strip().splitlines())
        check(text and len(text) <= 5000, 'the prompt is empty or over 5000 characters')
    if tid is None:
        check('text' in b, 'no text')
        last += 1
        t = dict(id=f'P{last}', text=text, done=False, at=(len(lines), len(lines)))
    else:
        t = next((t for t in ts if t['id'] == tid), None)
        check(t, f"{p['name']} has no prompt {tid}")
        if 'text' in b: t['text'] = text
        if 'done' in b: t['done'] = b['done'] is True
    lines[slice(*t['at'])] = [] if tid and b.get('delete') is True else f"- [{'x' if t['done'] else ' '}] {t['id']} {t['text']}".replace('\n', '\n  ').split('\n')
    save(prompts_file(p), '\n'.join([f'<!-- last ID: P{last} -->', *lines]) + '\n')
    return show_prompts(p)


def send(b):
    # Only to a Claude that is running and idle: nothing is started or queued.
    p, text = project(b.get('project')), b.get('text')
    check(isinstance(text, str) and len(text) <= 8000 and text.strip() not in ('', '-', '-f'), 'the text is empty or too long')
    s = session_of(p, sessions())
    if not s:
        check(os.path.realpath(p['path']) not in outside(), f"Claude for {p['name']} runs outside tmux, so the hub cannot send to it")
        raise Refused(f"{p['name']} has no session; open it with Tab first")
    name, state = s['name'], s['state']
    check(state == 'idle', {'busy': f'Claude in {name} is busy', 'waiting': f'Claude in {name} is waiting for you', 'shell': f'Claude is not running in {name}'}
          .get(state, f'the state of Claude in {name} is unknown, so it may be busy'))
    out = must(run(str(T), 'p', name, text.strip()))
    try:
        if not must(run('tmux', 'list-clients', '-t', '=' + name)): go_to(name, os.path.realpath(p['path']))
    except Refused as e: out += f'; tab not opened: {e}'   # the text has been sent
    return out


def details(b):
    # Sonnet explains a prompt from the project's files, with read-only tools.
    p = project(b.get('project'))
    t = prompt(p, b.get('id'))
    key = (p['name'], t['id'], t['text'])
    if key not in EXPLAINED:
        r = run('claude', '-p', '--model', 'sonnet', '--strict-mcp-config', '--setting-sources', 'project,local', '--allowedTools', 'Read', 'Grep', 'Glob',
                '--disallowedTools', 'Bash', 'Edit', 'Write', 'NotebookEdit', 'WebFetch', 'WebSearch', 'Agent', '--max-budget-usd', '0.50',
                '--no-session-persistence', '--output-format', 'json', ASK.format(name=p['name'], **t), timeout=180, cwd=p['path'])
        try: res = json.loads(r.stdout)
        except ValueError: res = {}
        check(r.returncode == 0 and not res.get('is_error') and res.get('result'), str(res.get('result') or r.stderr or r.stdout).strip() or 'claude failed')
        EXPLAINED[key] = res['result'].strip()
    return EXPLAINED[key]


ACTIONS = {'/open': open_project, '/attach': attach, '/close': close, '/chat': chat, '/notes': save_notes, '/prompts': change_prompts, '/send': send, '/details': details,
           '/add': add_project, '/remove': remove_project}


class Handler(http.server.BaseHTTPRequestHandler):
    def log_message(self, *a): pass

    def reply(self, code, body, ctype='application/json'):
        b = body if isinstance(body, bytes) else json.dumps(body).encode()
        self.send_response(code)
        for k, v in (('Content-Type', ctype + '; charset=utf-8'), ('Content-Length', str(len(b))), ('Cache-Control', 'no-store'), ('X-Frame-Options', 'DENY')):
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(b)

    def answer(self, work):
        try: self.reply(200, dict(ok=True, out=work()))
        except Refused as e: self.reply(200, dict(ok=False, error=str(e)))
        except Exception as e: self.reply(500, dict(ok=False, error=repr(e)))

    def do_GET(self):
        if self.headers.get('Host') not in HOSTS: return self.reply(403, dict(ok=False, error='forbidden'))
        if self.path == '/': return self.reply(200, (HERE / 'index.html').read_bytes(), 'text/html')
        if self.path == '/state': return self.answer(state)
        url = urllib.parse.urlsplit(self.path)
        name = dict(urllib.parse.parse_qsl(url.query)).get('project')
        if url.path == '/notes': return self.answer(lambda: read_notes(name))
        if url.path == '/prompts': return self.answer(lambda: show_prompts(project(name)))
        self.reply(404, dict(ok=False, error='not found'))

    def do_POST(self):
        # Another site's page cannot send the X-Hub header, so only the hub's own page can press the buttons.
        if self.headers.get('Host') not in HOSTS or self.headers.get('X-Hub') != '1': return self.reply(403, dict(ok=False, error='forbidden'))
        act = ACTIONS.get(self.path)
        if not act: return self.reply(404, dict(ok=False, error='not found'))
        def work():
            b = json.loads(self.rfile.read(int(self.headers.get('Content-Length') or 0)) or b'{}')
            if act is details: return act(b)   # takes half a minute and changes nothing
            with LOCK: return act(b)
        self.answer(work)


if __name__ == '__main__':
    try: projects()
    except Refused as e: print(f'Error: {e}', flush=True)   # the page shows it too
    print(f'AIPEX Desk: http://127.0.0.1:{PORT}  (Ctrl+C stops it; open sessions keep running)', flush=True)
    try: http.server.ThreadingHTTPServer(('127.0.0.1', PORT), Handler).serve_forever()
    except KeyboardInterrupt: pass

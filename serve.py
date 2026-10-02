#!/usr/bin/env python3
"""Static file server + API for EpiSpan (episode-first behavior coding).

    python3 serve.py [port] [video_root]     # default port 8000, media root ./media
    python3 serve.py --open                  # also open the landing page in a browser
    start_windows.bat / start_mac.command / start_linux.sh   # the same, by double-click

    /            file browser for the video root
    /coder       the coding UI

Environment variables (equivalent to the positionals, useful in scripts):
    VIDEO_ROOT=/path/to/videos    directory sources.csv paths resolve against
    PROJECT_DIR=/path/to/project  directory holding config.json + results/
                                  (default: the directory containing this file,
                                  so the single-project case needs no setup)
    ANNOTATOR=name                blind multi-coder channel (see CUSTOMIZATION §7)

The server binds 127.0.0.1 and writes ONLY inside <project>/results/. Media
is served read-only; HTTP Range support makes seeking instant on any size.
POST /api/export runs scripts/export_coding.py for the open project.
The full route table is in README.md §Architecture.
"""
import http.server, os, io, re, subprocess, sys, html, urllib.parse, json, csv, shutil as _sh
import datetime as _dt, errno, signal, socketserver, time

import align as align_mod
import dataset
import transcripts

VIDEO_EXT = ('.mp4', '.mov', '.webm', '.mkv', '.m4v', '.avi')

# ---- paths ----------------------------------------------------------------
# Everything about a study lives in a project directory: its config, codebook
# and results/. One server manages MANY projects: the landing page at /
# creates and opens them (they live under PROJECTS_ROOT), and _set_project()
# repoints the globals below. PROJECT_DIR env still pins a single project the
# old way; VIDEO_ROOT env (or the positional root) pins footage globally,
# otherwise each project resolves its own (config "video_root" -> its own
# media/ -> the template's media/).
_HERE = os.path.dirname(os.path.abspath(__file__))
CODER_HTML = os.path.join(_HERE, 'coder.html')
HOME_HTML = os.path.join(_HERE, 'home.html')
CODER_STATIC = os.path.join(_HERE, 'static')
PROJECTS_ROOT = os.path.abspath(os.environ.get('PROJECTS_ROOT')
                                or os.path.join(_HERE, 'projects'))
_VIDEO_PIN = os.environ.get('VIDEO_ROOT') or None
CODER_MAX_BODY = 64 * 1024 * 1024
CODER_KEEP_BACKUPS = 50
CODER_SHRINK_OK = 2        # coded items a save may drop before it is refused

# ---- multi-coder channels --------------------------------------------------
# ANNOTATOR=blue python3 serve.py 8001  ->  this server reads and writes
# results/annotations__blue.json + ui_settings__blue.json while sharing the
# episodes, sources and codebook with every other coder: blind double-coding
# with no extra machinery. Compare any two files afterwards with
# scripts/irr_report.py. Requires a v2 project (checked at startup).
ANNOTATOR = (os.environ.get('ANNOTATOR') or '').strip()
if ANNOTATOR and not re.fullmatch(r'[A-Za-z0-9_-]{1,32}', ANNOTATOR):
    raise SystemExit('ANNOTATOR must be 1-32 letters/digits/_/- (it names files)')

# ---- current project (mutable globals, always via _set_project) ------------
PROJECT_DIR = VIDEO_ROOT = CODER_CONFIG = CODER_OUT = CODER_QUEUE = None
CODER_CODEBOOK = CODER_ANNOTATIONS = CODER_SETTINGS = CODER_SOURCES = None
CODER_EPISODES = CODER_SYNC = CODER_V1DIR = CODER_PEAKS = None
CODER_BACKUPS = CODER_ENTITIES = None
CURRENT_PROJECT_ID = 'default'


def _set_project(pdir, pid=None):
    """Point every per-project path at `pdir`. The one write point for the
    globals above; single-user local tool, so a plain global switch is fine."""
    global PROJECT_DIR, VIDEO_ROOT, CODER_CONFIG, CODER_OUT, CODER_QUEUE, \
        CODER_CODEBOOK, CODER_ANNOTATIONS, CODER_SETTINGS, CODER_SOURCES, \
        CODER_EPISODES, CODER_SYNC, CODER_V1DIR, CODER_PEAKS, CODER_BACKUPS, \
        CODER_ENTITIES, CURRENT_PROJECT_ID
    PROJECT_DIR = os.path.abspath(pdir)
    CODER_CONFIG = os.path.join(PROJECT_DIR, 'config.json')
    CODER_OUT = os.path.join(PROJECT_DIR, 'results')
    CODER_QUEUE = os.path.join(CODER_OUT, 'queue.csv')
    CODER_CODEBOOK = os.path.join(CODER_OUT, 'codebook.json')
    ann = f'annotations__{ANNOTATOR}.json' if ANNOTATOR else 'annotations.json'
    st = f'ui_settings__{ANNOTATOR}.json' if ANNOTATOR else 'ui_settings.json'
    CODER_ANNOTATIONS = os.path.join(CODER_OUT, ann)
    CODER_SETTINGS = os.path.join(CODER_OUT, st)
    CODER_SOURCES = os.path.join(CODER_OUT, 'sources.csv')
    CODER_EPISODES = os.path.join(CODER_OUT, 'episodes.json')
    CODER_SYNC = os.path.join(CODER_OUT, 'sync')
    CODER_V1DIR = os.path.join(CODER_OUT, 'v1')
    CODER_PEAKS = os.path.join(CODER_OUT, 'peaks')
    CODER_BACKUPS = os.path.join(CODER_OUT, 'backups')
    CODER_ENTITIES = os.path.join(CODER_OUT, 'entities.json')
    CURRENT_PROJECT_ID = pid or ('default' if PROJECT_DIR == _HERE
                                 else os.path.basename(PROJECT_DIR))
    if _VIDEO_PIN:
        VIDEO_ROOT = _VIDEO_PIN
    else:
        vr = _coder_config().get('video_root')
        if vr:
            VIDEO_ROOT = vr if os.path.isabs(vr) else os.path.join(PROJECT_DIR, vr)
        elif os.path.isdir(os.path.join(PROJECT_DIR, 'media')):
            VIDEO_ROOT = os.path.join(PROJECT_DIR, 'media')
        else:
            VIDEO_ROOT = os.path.join(_HERE, 'media')

# Queue columns coerced to float so the page never parses strings. Extra
# numeric columns of your own go in config.json under "float_columns".
_CODER_FLOATS = ('duration', 'auto_start', 'auto_end', 'coverage',
                 'alt_duration', 'alt_coverage', 'alt_start', 'alt_end')


def _coder_config():
    cfg = _coder_json(CODER_CONFIG, {})
    return cfg if isinstance(cfg, dict) else {}


def _coder_queue():
    floats = tuple(_CODER_FLOATS) + tuple(_coder_config().get('float_columns') or ())
    rows = []
    with open(CODER_QUEUE, newline='') as f:
        for r in csv.DictReader(f):
            for c in floats:
                if c in r:
                    r[c] = float(r[c]) if r.get(c) not in (None, '') else None
            rows.append(r)
    return rows


def _coder_json(path, default):
    if not os.path.exists(path):
        return default
    try:
        with open(path) as f:
            return json.load(f)
    except (ValueError, OSError):
        return default


# ---- episode model ---------------------------------------------------------
# Precedence: when sources.csv or episodes.json exists, this is a v2 project
# (whichever of the two is missing is synthesized). Otherwise the v1 queue +
# annotations are converted in memory via dataset.v1_to_v2, so a v1 project
# opens in the v2 tool without a migration step.
def _coder_is_v2():
    return os.path.exists(CODER_SOURCES) or os.path.exists(CODER_EPISODES)


def _coder_dataset_name():
    return _coder_config().get('project') or os.path.basename(PROJECT_DIR)


def _export_command():
    """The terminal command that exports the project this server is on --
    shown in the help panel, the export dialog and the tutorial, because a
    bare export_coding.py exports the default project, not the open one."""
    cmd = 'python3 scripts/export_coding.py'
    if PROJECT_DIR == _HERE:
        return cmd
    if os.path.dirname(PROJECT_DIR) == PROJECTS_ROOT:
        return f'{cmd} --project {os.path.basename(PROJECT_DIR)}'
    return f'PROJECT_DIR="{PROJECT_DIR}" {cmd}'


def _coder_project():
    """(sources, episodes_doc) for the current project state."""
    extra = tuple(_coder_config().get('float_columns') or ())
    if _coder_is_v2():
        sources = dataset.load_sources(CODER_SOURCES, extra)
        eps = dataset.load_json(CODER_EPISODES, None)
        if eps is None:
            raw = _coder_json(CODER_ANNOTATIONS, {})
            eps = dataset.wrap_sources_as_episodes(
                sources, _coder_dataset_name(),
                record_ids=(raw.get('episodes') or {}).keys())
        return sources, eps
    queue = _coder_queue() if os.path.exists(CODER_QUEUE) else []
    ann1 = _coder_json(CODER_ANNOTATIONS, {'version': 1, 'items': {}})
    if ann1.get('version', 1) >= 2 or 'episodes' in ann1:
        ann1 = {'version': 1, 'items': {}}     # v2 annotations, v1 files gone: odd, but don't crash
    sources, eps, _ = dataset.v1_to_v2(queue, ann1, _coder_dataset_name())
    return sources, eps


def _coder_ann_v2():
    """The annotations document in v2 shape, whatever is on disk.

    A v1 file is converted in memory with the SAME v1_to_v2 call that
    synthesizes the episodes, so episode ids always agree. The file itself is
    only rewritten when the client saves (and the v1 original is archived)."""
    raw = _coder_json(CODER_ANNOTATIONS, {'version': 1, 'items': {}})
    if 'episodes' in raw:
        return raw
    if _coder_is_v2():
        sources, eps = _coder_project()
        queue = dataset.episodes_to_queue(eps, sources)
    else:
        queue = _coder_queue() if os.path.exists(CODER_QUEUE) else []
    _, _, ann2 = dataset.v1_to_v2(queue, raw, _coder_dataset_name())
    return ann2


def _coder_archive_v1(*paths):
    """Move v1 originals aside before the first v2 write that supersedes them."""
    for p in paths:
        if os.path.exists(p):
            os.makedirs(CODER_V1DIR, exist_ok=True)
            dst = os.path.join(CODER_V1DIR, os.path.basename(p))
            if not os.path.exists(dst):
                _sh.move(p, dst)
                print(f"  archived {os.path.basename(p)} -> results/v1/", file=sys.stderr)


def _ann_records(doc):
    """The record map of an annotations doc, v1 or v2 shape."""
    if 'episodes' in doc:
        return doc.get('episodes') or {}
    return doc.get('items') or {}


def _ann_is_empty(doc, r):
    return dataset.is_empty_record_v2(r) if 'episodes' in doc else _coder_is_empty(r)


def _coder_write(path, doc):
    """tmp + rename, so an interrupted write can never truncate a day of coding."""
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + '.tmp'
    with open(tmp, 'w') as f:
        json.dump(doc, f, indent=1)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)


def coder_snapshot(tag=''):
    """Copy the current annotations aside. Called once per server start, and
    again before any write that would shrink them (see _coder_guard_shrink)."""
    if not os.path.exists(CODER_ANNOTATIONS):
        return None
    os.makedirs(CODER_BACKUPS, exist_ok=True)
    stamp = _dt.datetime.now().strftime('%Y%m%d_%H%M%S')
    chan = f'__{ANNOTATOR}' if ANNOTATOR else ''
    dst = os.path.join(CODER_BACKUPS, f'annotations_{stamp}{tag}{chan}.json')
    _sh.copy2(CODER_ANNOTATIONS, dst)
    for prefix in ('annotations_', 'codebook_'):     # cap each family separately
        fam = sorted(n for n in os.listdir(CODER_BACKUPS) if n.startswith(prefix))
        for name in fam[:-CODER_KEEP_BACKUPS]:
            os.remove(os.path.join(CODER_BACKUPS, name))
    return dst


def _coder_is_empty(r):
    """A record holding no work: seeded merely by opening the clip. Mirrors
    isEmptyRecord() in static/coder_ui.js -- the two must agree, or the shrink
    guard would reject the client's routine pruning of these. An actor roster
    auto-seeded from the transcript (all source == "transcript", no interest
    marks, no active actor) is part of that merely-opened state."""
    if not isinstance(r, dict) or r.get('status') != 'new' or r.get('flagged') or r.get('note'):
        return False
    if r.get('active_actor'):
        return False
    for a in r.get('actors') or []:
        if a.get('source') != 'transcript' or a.get('interest'):
            return False
    for it in r.get('interactions') or []:
        if it.get('spans') or it.get('events') or it.get('note'):
            return False
        if it.get('start_edited') or it.get('end_edited') or it.get('end_post') is not None:
            return False
        for t in (it.get('tags') or {}).values():
            if t and (t.get('edited') or t.get('value')):
                return False
    return True


def coder_real_items(doc):
    """Records carrying actual coding, ignoring empty placeholders.
    Shape-aware: works on v1 ({items}) and v2 ({episodes}) documents."""
    return {k: r for k, r in _ann_records(doc).items() if not _ann_is_empty(doc, r)}


def _coder_guard_shrink(doc):
    """Reject a write that would drop items. Returns an error string, or None.

    Nothing in the UI ever removes an item, so a save carrying fewer of them
    means the page is working from a stale or empty picture -- typically a tab
    that booted while annotations.json was missing, then autosaved its blank
    state over the real file. That turns a momentary problem into a permanent
    one, so the write is refused (and a snapshot kept anyway). Reloading the tab
    against a healthy server fixes it; the client surfaces the refusal.
    """
    try:
        # Compared on records holding real work, so the client dropping empty
        # placeholders is never mistaken for losing coding.
        old = coder_real_items(_coder_json(CODER_ANNOTATIONS, {}))
        new = coder_real_items(doc)
        if len(new) >= len(old):
            return None
        # A small decrease is ordinary: undo can return a just-started record to
        # its empty seeded state, which the client then prunes. Snapshot it and
        # let it through. Only a collapse -- a stale or freshly-booted page
        # about to overwrite real work -- is worth blocking, since refusing
        # costs the coder their unsaved edits.
        if len(old) - len(new) <= CODER_SHRINK_OK:
            coder_snapshot('_shrink')
            return None
        dst = coder_snapshot('_preshrink')
        msg = (f'refusing to shrink annotations {len(old)} -> {len(new)} coded items. '
               f'This page looks stale; reload it. Backup: {dst}')
        print('  !! ' + msg, file=sys.stderr)
        return msg
    except Exception as e:                      # a broken guard must not block saving
        print(f"  (shrink guard skipped: {e})", file=sys.stderr)
        return None


# ---- project management (the landing page's backend) -----------------------
_set_project(os.environ.get('PROJECT_DIR') or _HERE)


def _slugify(name):
    slug = re.sub(r'[^A-Za-z0-9_-]+', '-', (name or '')).strip('-').lower()
    return slug[:64] if re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_-]*', slug or '') else None


def _project_entries():
    """[{id, name, path, episodes, coded, current}] — the default project
    (this directory) plus every directory under PROJECTS_ROOT."""
    dirs = [('default', _HERE)]
    if os.path.isdir(PROJECTS_ROOT):
        for name in sorted(os.listdir(PROJECTS_ROOT)):
            p = os.path.join(PROJECTS_ROOT, name)
            if os.path.isdir(p) and (os.path.exists(os.path.join(p, 'config.json'))
                                     or os.path.isdir(os.path.join(p, 'results'))):
                dirs.append((name, p))
    out = []
    for pid, p in dirs:
        cfg = _coder_json(os.path.join(p, 'config.json'), {})
        eps = _coder_json(os.path.join(p, 'results', 'episodes.json'), None)
        if eps:
            n_eps = len([e for e in eps.get('episodes') or [] if not e.get('deleted')])
        else:
            n_eps = len([s for s in dataset.load_sources(
                os.path.join(p, 'results', 'sources.csv'))
                if (s.get('type') or 'video') == 'video'])
        ann = _coder_json(os.path.join(p, 'results', 'annotations.json'), {})
        coded = len(coder_real_items(ann)) if ann else 0
        out.append({'id': pid, 'name': cfg.get('title') or cfg.get('project') or pid,
                    'path': p, 'episodes': n_eps, 'coded': coded,
                    'tutorial': pid.startswith('tutorial-'),
                    'current': os.path.abspath(p) == PROJECT_DIR})
    return out


def _resolve_project(pid):
    if pid == 'default':
        return _HERE
    if not _slugify(pid) or _slugify(pid) != pid.lower():
        return None
    p = os.path.join(PROJECTS_ROOT, pid)
    return p if os.path.isdir(p) else None


def _create_project(doc):
    """(project_dir, id) or raises ValueError with a user-facing reason.
    doc: {name, config?: {}, codebook?: {}, template: "sample"|"empty"}."""
    slug = _slugify(doc.get('name'))
    if not slug:
        raise ValueError('give the project a name (letters, digits, - or _)')
    if slug in ('default', 'results', 'media'):
        raise ValueError(f'"{slug}" is reserved — pick another name')
    pdir = os.path.join(PROJECTS_ROOT, slug)
    if os.path.exists(pdir):
        raise ValueError(f'a project called "{slug}" already exists')
    template = doc.get('template') or 'sample'

    cfg = _coder_json(os.path.join(_HERE, 'config.json'), {})
    if template != 'sample':
        (cfg.get('alignment') or {}).pop('event_log', None)  # sample-data rule
    up = doc.get('config')
    if up is not None:
        if not isinstance(up, dict):
            raise ValueError('the uploaded config must be a JSON object')
        cfg.update(up)
    # the slug namespaces localStorage etc. — only an explicit upload overrides
    cfg['project'] = (up or {}).get('project') or slug
    if not up or 'title' not in up:
        cfg['title'] = doc.get('name') or slug
    codebook = doc.get('codebook')
    if codebook is not None:
        bad = dataset.validate_hierarchy(codebook)
        if bad:
            raise ValueError(f'invalid codebook: {bad}')
    elif template == 'sample':
        codebook = _coder_json(os.path.join(_HERE, 'examples',
                                            'codebook.example.json'),
                               {'groups': []})
    else:
        codebook = {'groups': []}

    os.makedirs(os.path.join(pdir, 'results', 'peaks'))
    with open(os.path.join(pdir, 'config.json'), 'w') as f:
        json.dump(cfg, f, indent=1)
    _coder_write(os.path.join(pdir, 'results', 'codebook.json'), codebook)
    _coder_write(os.path.join(pdir, 'results', 'annotations.json'),
                 {'version': 2, 'episodes': {}})
    if template == 'sample':
        _sh.copy2(os.path.join(_HERE, 'results', 'sources.csv'),
                  os.path.join(pdir, 'results', 'sources.csv'))
        for name in os.listdir(os.path.join(_HERE, 'results', 'peaks')):
            if name.endswith('.json'):
                _sh.copy2(os.path.join(_HERE, 'results', 'peaks', name),
                          os.path.join(pdir, 'results', 'peaks', name))
    else:
        dataset.write_sources(os.path.join(pdir, 'results', 'sources.csv'), [])
    return pdir, slug


def _create_tutorial_project():
    """A fresh seeded tutorial project under PROJECTS_ROOT (same content as
    scripts/tutorial.py's sandbox, but visible on the landing page)."""
    sys.path.insert(0, os.path.join(_HERE, 'scripts'))
    import tutorial
    pid = 'tutorial-' + _dt.datetime.now().strftime('%Y%m%d-%H%M%S')
    pdir = os.path.join(PROJECTS_ROOT, pid)
    os.makedirs(pdir)
    tutorial.build_sandbox(pdir, _HERE)
    tutorial.seed_episodes(pdir, _HERE)
    return pdir, pid


class Handler(http.server.SimpleHTTPRequestHandler):

    # media resolves against the CURRENT project's video root, not the one
    # the process started with
    def translate_path(self, path):
        self.directory = VIDEO_ROOT
        return super().translate_path(path)

    # py3.8 puts the message in the HTTP status line, which is latin-1 only:
    # an em dash in an error string would crash the handler thread and leave
    # the client hanging with no response at all
    #
    # API callers put the reason in front of the user (a toast, the landing
    # page's error line), so /api/ errors answer with the bare message as
    # plain text. The stock HTML error page opens with a DOCTYPE and <head>,
    # which is all a toast's first 120 characters ever showed.
    def send_error(self, code, message=None, explain=None):
        path = getattr(self, 'path', '').split('?', 1)[0]
        if message and path.startswith('/api/'):
            body = message.encode('utf-8')
            self.send_response(code)
            self.send_header('Content-Type', 'text/plain; charset=utf-8')
            self.send_header('Content-Length', str(len(body)))
            self.send_header('Cache-Control', 'no-store')
            self.send_header('Connection', 'close')
            self.end_headers()
            if self.command != 'HEAD':
                self.wfile.write(body)
            return
        if message:
            message = message.encode('ascii', 'replace').decode()
        super().send_error(code, message, explain)

    # ---- coder routes (everything else falls through to file serving) ----
    def _json(self, obj, code=200):
        body = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header('Content-Type', 'application/json')
        self.send_header('Content-Length', str(len(body)))
        self.send_header('Cache-Control', 'no-store')
        self.end_headers()
        self.wfile.write(body)

    def _source_row(self, source_id):
        try:
            for s in _coder_project()[0]:
                if s.get('source_id') == source_id:
                    return s
        except OSError:
            pass
        return None

    def _send_html(self, full):
        with open(full, 'rb') as f:
            body = f.read()
        self.send_response(200)
        self.send_header('Content-Type', 'text/html; charset=utf-8')
        self.send_header('Content-Length', str(len(body)))
        self.send_header('Cache-Control', 'no-store')
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        path = self.path.split('?', 1)[0]
        # the landing page: open / create / tutorial (media files still serve
        # by name; the old directory listing remains for subdirectories)
        if path in ('/', '/home', '/home.html') and os.path.exists(HOME_HTML):
            return self._send_html(HOME_HTML)
        if path == '/api/projects':
            return self._json({'current': CURRENT_PROJECT_ID,
                               'projects': _project_entries()})
        # The coder's own JS lives beside serve.py, NOT under the video root,
        # so it must be routed before the fallthrough file serving.
        if path.startswith('/static/'):
            name = os.path.basename(urllib.parse.unquote(path[len('/static/'):]))
            full = os.path.join(CODER_STATIC, name)
            if not name or not os.path.isfile(full):
                return self.send_error(404, 'no such static file')
            with open(full, 'rb') as f:
                body = f.read()
            self.send_response(200)
            self.send_header('Content-Type', 'text/javascript; charset=utf-8')
            self.send_header('Content-Length', str(len(body)))
            self.send_header('Cache-Control', 'no-store')
            self.end_headers()
            self.wfile.write(body)
            return
        if path.startswith('/api/transcript/'):
            source_id = urllib.parse.unquote(path[len('/api/transcript/'):])
            s = self._source_row(source_id)
            # a video source links its transcript sidecar; a transcript source IS one
            rel = (s or {}).get('transcript_rel') or ''
            if s and not rel and (s.get('type') or '') == 'transcript':
                rel = s.get('path') or ''
            if not s or not rel:
                return self.send_error(404, 'no transcript linked for this source')
            root = os.path.realpath(VIDEO_ROOT)
            full = os.path.realpath(os.path.join(root, rel))
            if not full.startswith(root + os.sep) and full != root:
                return self.send_error(403, 'transcript path escapes the video root')
            if not os.path.isfile(full):
                return self.send_error(404, f'transcript file missing: {rel}')
            try:
                doc = transcripts.parse_transcript(full)
            except Exception as e:
                return self.send_error(500, f'could not parse transcript: {e}')
            doc['version'] = 2
            doc['source_id'] = source_id
            doc['item_id'] = source_id      # legacy alias, dropped with the shim
            return self._json(doc)
        if path.startswith('/api/peaks/'):
            item_id = urllib.parse.unquote(path[len('/api/peaks/'):])
            if not item_id or any(c in item_id for c in ('/', '\\', '..')):
                return self.send_error(400, 'bad item id')
            full = os.path.join(CODER_PEAKS, item_id + '.json')
            doc = _coder_json(full, None)
            if doc is None:
                return self.send_error(404, 'no precomputed peaks - run scripts/build_peaks.py')
            return self._json(doc)
        if path in ('/coder', '/coder/', '/coder.html'):
            if not os.path.exists(CODER_HTML):
                return self.send_error(404, 'coder.html not found beside serve.py')
            if not (_coder_is_v2() or os.path.exists(CODER_QUEUE)):
                return self.send_error(503, 'no results/sources.csv - run '
                                            'scripts/build_sources.py (see README)')
            try:
                with open(CODER_HTML, 'rb') as f:
                    body = f.read()
            except OSError:
                return self.send_error(404, 'coder.html unreadable')
            self.send_response(200)
            self.send_header('Content-Type', 'text/html; charset=utf-8')
            self.send_header('Content-Length', str(len(body)))
            self.send_header('Cache-Control', 'no-store')
            self.end_headers()
            self.wfile.write(body)
            return
        if path == '/api/state':
            if not (_coder_is_v2() or os.path.exists(CODER_QUEUE)):
                return self.send_error(503, 'no sources - run scripts/build_sources.py')
            sources, episodes = _coder_project()
            codebook = _coder_json(CODER_CODEBOOK, {'groups': []})
            cfg = _coder_config()
            # the client namespaces its localStorage fallback per channel, so
            # two coders on one browser can never adopt each other's cache
            cfg['annotations_channel'] = ANNOTATOR
            cfg['project_id'] = CURRENT_PROJECT_ID
            cfg['export_command'] = _export_command()
            return self._json({
                'schema': 2,
                'sources': sources,
                'episodes': episodes,
                'codebook': codebook,
                'codebook_hash': dataset.codebook_hash(codebook),
                'annotations': _coder_ann_v2(),
                'entities': _coder_json(CODER_ENTITIES,
                                        {'version': 1, 'entities': [], 'candidates': []}),
                'config': cfg,
                'settings': _coder_json(CODER_SETTINGS, {}),
            })
        return super().do_GET()

    def _export(self):
        """POST /api/export: run scripts/export_coding.py for the project and
        annotator channel this server is on. The CSVs go into the project's
        results/ -- the server never writes anywhere else; a custom folder is
        the script's --out, run by hand."""
        r = subprocess.run(
            [sys.executable, os.path.join(_HERE, 'scripts', 'export_coding.py'),
             '--annotations', CODER_ANNOTATIONS, '--out', CODER_OUT,
             '--video-root', VIDEO_ROOT],
            env=dict(os.environ, PROJECT_DIR=PROJECT_DIR),
            capture_output=True, text=True)
        if r.returncode != 0:
            return self.send_error(500, 'export failed: '
                                   + (r.stderr or r.stdout).strip()[-300:])
        names = ('spans.csv', 'events.csv', 'episode_summary.csv', 'utterances.csv')
        return self._json({
            'ok': True, 'folder': CODER_OUT,
            'files': [n for n in names if os.path.exists(os.path.join(CODER_OUT, n))],
            'log': r.stdout.strip().splitlines(),
            'command': _export_command()})

    def _backup_aside(self, path, family):
        """Copy `path` into results/backups/ under its family prefix."""
        try:
            if os.path.exists(path):
                os.makedirs(CODER_BACKUPS, exist_ok=True)
                stamp = _dt.datetime.now().strftime('%Y%m%d_%H%M%S')
                _sh.copy2(path, os.path.join(
                    CODER_BACKUPS, f'{family}_{stamp}{os.path.splitext(path)[1]}'))
        except OSError:
            pass

    def _align(self, doc):
        """POST /api/align {a, b, max_lag?, force?} -> {lag, confidence, ...}
        lag: b_local = a_local + lag; so offset_b = offset_a + lag."""
        a, b = doc.get('a'), doc.get('b')
        for sid in (a, b):
            if not sid or any(c in str(sid) for c in ('/', '\\', '..')):
                return self.send_error(400, 'bad source id')
        cache = os.path.join(CODER_SYNC, f'{a}__{b}.json')
        if not doc.get('force'):
            hit = _coder_json(cache, None)
            if hit:
                hit['cached'] = True
                return self._json(hit)
        pa = _coder_json(os.path.join(CODER_PEAKS, a + '.json'), None)
        pb = _coder_json(os.path.join(CODER_PEAKS, b + '.json'), None)
        if not pa or not pb or not pa.get('peaks') or not pb.get('peaks'):
            return self.send_error(409, 'peaks missing for one of the sources - '
                                        'run scripts/build_peaks.py first')
        cfg = (_coder_config().get('alignment') or {})
        max_lag = float(doc.get('max_lag') or cfg.get('max_lag_s') or 600)
        res = align_mod.best_lag(pa['peaks'], pb['peaks'],
                                 pa.get('pps') or 50, max_lag_s=max_lag)
        if res is None:
            return self.send_error(422, 'no usable correlation between these sources')
        lag, conf, overlap = res
        out = {'version': 1, 'a': a, 'b': b, 'lag': lag, 'confidence': conf,
               'overlap_s': overlap, 'method': 'auto',
               'low_confidence': conf < float(cfg.get('confidence_min') or 2.0),
               'computed': _dt.datetime.now().isoformat(timespec='seconds'),
               'cached': False}
        try:
            os.makedirs(CODER_SYNC, exist_ok=True)
            _coder_write(cache, out)
        except OSError:
            pass
        return self._json(out)

    def do_POST(self):
        path0 = self.path.split('?', 1)[0]
        if path0 in ('/api/projects', '/api/project/open', '/api/tutorial'):
            n = int(self.headers.get('Content-Length') or 0)
            doc = {}
            if n:
                if n > CODER_MAX_BODY:
                    return self.send_error(400, 'bad Content-Length')
                try:
                    doc = json.loads(self.rfile.read(n))
                except ValueError as e:
                    return self.send_error(400, f'bad JSON: {e}')
            if not isinstance(doc, dict):
                doc = {}
            if path0 == '/api/projects':
                # a media folder makes this an own-data project: force the
                # empty template, point video_root at it, scan it after create
                media = (doc.get('media_root') or '').strip()
                if media:
                    media = os.path.abspath(os.path.expanduser(media))
                    if not os.path.isdir(media):
                        return self.send_error(400, f'media folder not found: {media}')
                    doc = dict(doc, template='empty')
                    cfg_up = dict(doc.get('config') or {})
                    cfg_up.setdefault('video_root', media)
                    doc['config'] = cfg_up
                try:
                    pdir, pid = _create_project(doc)
                except ValueError as e:
                    return self.send_error(400, str(e))
                if media:
                    r = subprocess.run(
                        [sys.executable,
                         os.path.join(_HERE, 'scripts', 'build_sources.py'),
                         media, '--force'],
                        env=dict(os.environ, PROJECT_DIR=pdir),
                        capture_output=True, text=True)
                    if r.returncode != 0:
                        _sh.rmtree(pdir, ignore_errors=True)
                        return self.send_error(400, 'media scan failed: '
                                               + (r.stderr or r.stdout).strip()[-300:])
                    if r.stdout.strip():
                        print('  ' + r.stdout.strip().splitlines()[-1],
                              file=sys.stderr)
                _set_project(pdir, pid)
                return self._json({'ok': True, 'id': pid, 'redirect': '/coder'})
            if path0 == '/api/project/open':
                pid = str(doc.get('id') or '')
                p = _resolve_project(pid)
                if not p:
                    return self.send_error(404, f'no such project: {pid}')
                _set_project(p, pid)
                coder_snapshot()          # same safety net as server startup
                return self._json({'ok': True, 'id': pid, 'redirect': '/coder'})
            try:
                pdir, pid = _create_tutorial_project()
            except Exception as e:
                return self.send_error(500, f'tutorial setup failed: {e}')
            _set_project(pdir, pid)
            return self._json({'ok': True, 'id': pid, 'redirect': '/coder?tour=1'})
        if path0 == '/api/align':
            n = int(self.headers.get('Content-Length') or 0)
            if n <= 0 or n > CODER_MAX_BODY:
                return self.send_error(400, 'bad Content-Length')
            try:
                doc = json.loads(self.rfile.read(n))
            except ValueError as e:
                return self.send_error(400, f'bad JSON: {e}')
            return self._align(doc)
        if path0 == '/api/export':
            self.rfile.read(min(int(self.headers.get('Content-Length') or 0),
                                CODER_MAX_BODY))
            want = self.headers.get('X-EpiSpan-Project')
            if want and want != CURRENT_PROJECT_ID:
                return self.send_error(409,
                    f'this page belongs to project "{want}" but the server is '
                    f'now on "{CURRENT_PROJECT_ID}" - reload the page')
            return self._export()
        targets = {'/api/annotations': CODER_ANNOTATIONS,
                   '/api/codebook': CODER_CODEBOOK,
                   '/api/settings': CODER_SETTINGS,
                   '/api/episodes': CODER_EPISODES,
                   '/api/sources': CODER_SOURCES,
                   '/api/entities': CODER_ENTITIES}
        path = self.path.split('?', 1)[0]
        if path not in targets:
            return self.send_error(404, 'no such endpoint')
        # a page booted against another project must not write into this one
        want = self.headers.get('X-EpiSpan-Project')
        if want and want != CURRENT_PROJECT_ID:
            return self.send_error(409,
                f'this page belongs to project "{want}" but the server is now '
                f'on "{CURRENT_PROJECT_ID}" — reload the page')
        n = int(self.headers.get('Content-Length') or 0)
        if n <= 0 or n > CODER_MAX_BODY:
            return self.send_error(400, 'bad Content-Length')
        try:
            doc = json.loads(self.rfile.read(n))
        except ValueError as e:
            return self.send_error(400, f'bad JSON: {e}')
        if not isinstance(doc, dict):
            return self.send_error(400, 'expected a JSON object')

        if path == '/api/annotations':
            refuse = _coder_guard_shrink(doc)
            if refuse:
                return self.send_error(409, refuse)
            # First v2 save over a v1 project: the flip is TRANSACTIONAL.
            # Materialize sources.csv + episodes.json from the pre-save v1
            # state (episode bounds live in episodes.json, so saving v2
            # annotations alone would strand them), then archive the v1
            # originals. After this the project is coherently v2.
            if 'episodes' in doc and not _coder_is_v2():
                old = _coder_json(CODER_ANNOTATIONS, {})
                if 'items' in old or os.path.exists(CODER_QUEUE):
                    sources, eps = _coder_project()      # computed FROM v1 files
                    dataset.write_sources(CODER_SOURCES, sources)
                    _coder_write(CODER_EPISODES, eps)
                    _coder_archive_v1(CODER_ANNOTATIONS, CODER_QUEUE)

        if path == '/api/entities':
            if not isinstance(doc.get('entities'), list) \
               or not isinstance(doc.get('candidates'), list):
                return self.send_error(400, 'expected {"entities": [...], "candidates": [...]}')
            self._backup_aside(CODER_ENTITIES, 'entities')

        if path == '/api/codebook':
            bad = dataset.validate_hierarchy(doc)
            if bad:
                return self.send_error(400, f'invalid codebook: {bad}')
            # Key remapping makes codebook writes routine; keep a copy aside so
            # a bad write is never the only version.
            self._backup_aside(CODER_CODEBOOK, 'codebook')

        if path == '/api/episodes':
            sources, old_eps = _coder_project()
            bad = dataset.validate_episodes(doc, sources)
            if bad:
                return self.send_error(400, f'invalid episodes: {bad}')
            # Cross-file guard: an episodes save must never orphan real coding.
            ann = _coder_json(CODER_ANNOTATIONS, {})
            coded = set(coder_real_items(ann))
            gone = coded - dataset.real_episode_ids(doc)
            # v1-shaped annotations key by item; derived episode ids may carry
            # the __intN suffix — treat an id as covered if any episode id
            # starts with it.
            still = dataset.real_episode_ids(doc)
            gone = {g for g in gone
                    if not any(e == g or e.startswith(g + '__int') for e in still)}
            if gone:
                return self.send_error(409,
                    'refusing: these episodes hold coding but are missing from '
                    'the save: ' + ', '.join(sorted(gone)[:6])
                    + '. Tombstone ("deleted": true) instead of removing.')
            self._backup_aside(CODER_EPISODES, 'episodes')
            # Materializing v2 for the first time: persist sources too, and
            # retire the v1 queue.
            if not os.path.exists(CODER_SOURCES):
                dataset.write_sources(CODER_SOURCES, sources)
                _coder_archive_v1(CODER_QUEUE)

        if path == '/api/sources':
            rows = doc.get('rows')
            if not isinstance(rows, list) or not all(isinstance(r, dict) for r in rows):
                return self.send_error(400, 'expected {"rows": [...]}')
            _, eps = _coder_project()
            kept = {r.get('source_id') for r in rows}
            referenced = {m.get('source_id')
                          for ep in eps.get('episodes') or [] if not ep.get('deleted')
                          for m in ep.get('sources') or []}
            missing = referenced - kept
            if missing:
                return self.send_error(409, 'refusing: sources still referenced by '
                                       'episodes: ' + ', '.join(sorted(missing)[:6]))
            self._backup_aside(CODER_SOURCES, 'sources')
            try:
                dataset.write_sources(CODER_SOURCES, rows)
                _coder_archive_v1(CODER_QUEUE)
            except OSError as e:
                return self.send_error(500, f'write failed: {e}')
            return self._json({'ok': True})

        try:
            _coder_write(targets[path], doc)
        except OSError as e:
            return self.send_error(500, f'write failed: {e}')
        self._json({'ok': True})

    # ---- click-navigable directory listing ----
    def list_directory(self, path):
        try:
            names = os.listdir(path)
        except OSError:
            self.send_error(404, "No permission to list directory")
            return None
        names.sort(key=lambda a: (not os.path.isdir(os.path.join(path, a)), a.lower()))
        disp = urllib.parse.unquote(self.path)
        out = ['<!DOCTYPE html><html><head><meta charset="utf-8">',
               '<meta name="viewport" content="width=device-width,initial-scale=1">',
               f'<title>{html.escape(disp)}</title><style>',
               'body{background:#111;color:#ddd;font:15px/1.7 system-ui,sans-serif;margin:0}',
               '#w{max-width:900px;margin:0 auto;padding:16px}',
               'a{color:#8ab4f8;text-decoration:none}a:hover{text-decoration:underline}',
               '.d{color:#e6c07b}',
               'ul{padding:0}li{list-style:none;padding:4px 0;border-bottom:1px solid #222}',
               '.tag{color:#666;font-size:12px;margin-left:8px}h3{word-break:break-all}',
               '</style></head><body><div id="w">',
               f'<h3>{html.escape(disp)}</h3><ul>']
        if disp != '/':
            parent = disp.rstrip('/').rsplit('/', 1)[0] + '/'
            out.append(f'<li><a class="d" href="{html.escape(parent)}">&#8593; ..</a></li>')
        for name in names:
            full = os.path.join(path, name)
            if os.path.isdir(full):
                link = urllib.parse.quote(name) + '/'
                out.append(f'<li><a class="d" href="{link}">&#128193; {html.escape(name)}/</a></li>')
            else:
                link = urllib.parse.quote(name)
                out.append(f'<li><a href="{link}">{html.escape(name)}</a></li>')
        out.append('</ul></div></body></html>')
        data = '\n'.join(out).encode('utf-8', 'surrogateescape')
        self.send_response(200)
        self.send_header('Content-Type', 'text/html; charset=utf-8')
        self.send_header('Content-Length', str(len(data)))
        self.end_headers()
        return io.BytesIO(data)

    # ---- HTTP Range support (partial content for seeking) ----
    def send_head(self):
        rng = self.headers.get('Range')
        if not rng:
            return super().send_head()
        path = self.translate_path(self.path)
        if os.path.isdir(path):
            return super().send_head()
        try:
            f = open(path, 'rb')
        except OSError:
            self.send_error(404, "File not found")
            return None
        st = os.fstat(f.fileno())
        size = st.st_size
        m = re.match(r'bytes=(\d*)-(\d*)\s*$', rng)
        if not m:
            f.close()
            return super().send_head()
        s, e = m.group(1), m.group(2)
        if s == '':                       # suffix range: bytes=-N (last N bytes)
            length = min(int(e), size)
            start = size - length
            end = size - 1
        else:
            start = int(s)
            end = int(e) if e else size - 1
            end = min(end, size - 1)
        if start > end or start >= size:
            self.send_response(416)
            self.send_header('Content-Range', f'bytes */{size}')
            self.end_headers()
            f.close()
            return None
        length = end - start + 1
        self.send_response(206)
        self.send_header('Content-Type', self.guess_type(path))
        self.send_header('Accept-Ranges', 'bytes')
        self.send_header('Content-Range', f'bytes {start}-{end}/{size}')
        self.send_header('Content-Length', str(length))
        self.send_header('Last-Modified', self.date_time_string(st.st_mtime))
        self.end_headers()
        f.seek(start)
        return _Limited(f, length)

    def end_headers(self):
        # advertise range support on normal responses too
        if not getattr(self, '_ar_sent', False):
            self.send_header('Accept-Ranges', 'bytes')
            self._ar_sent = True
        super().end_headers()

    def handle_one_request(self):
        self._ar_sent = False
        super().handle_one_request()

    def copyfile(self, source, outputfile):
        # Browsers abort Range/streaming connections constantly (seeking,
        # "enough buffered", probe requests). That closes the socket mid-write,
        # which is harmless — swallow it instead of dumping a traceback.
        try:
            super().copyfile(source, outputfile)
        except (BrokenPipeError, ConnectionResetError):
            pass


class _Limited:
    """A read()-only wrapper that yields at most `length` bytes then EOF."""
    def __init__(self, f, length):
        self.f, self.remaining = f, length
    def read(self, n=-1):
        if self.remaining <= 0:
            return b''
        if n < 0 or n > self.remaining:
            n = self.remaining
        data = self.f.read(n)
        self.remaining -= len(data)
        return data
    def close(self):
        self.f.close()


def port_holder(port):
    """(pid, cmdline) of whatever is listening on `port`, or None.

    An SSH session timing out usually leaves the previous serve.py alive, so a
    restart hits EADDRINUSE. Identify the squatter instead of dumping a
    traceback. Linux-only and dependency-free (returns None elsewhere): find
    the listening socket's inode in /proc/net/tcp*, then the process holding
    that socket as an fd.
    """
    want = set()
    for proto in ('tcp', 'tcp6'):
        try:
            with open('/proc/net/' + proto) as f:
                next(f)
                for line in f:
                    p = line.split()
                    if p[3] == '0A' and int(p[1].rsplit(':', 1)[1], 16) == port:
                        want.add('socket:[%s]' % p[9])
        except (OSError, StopIteration, IndexError, ValueError):
            pass
    if not want:
        return None
    for pid in os.listdir('/proc'):
        if not pid.isdigit():
            continue
        try:
            for fd in os.listdir('/proc/%s/fd' % pid):
                if os.readlink('/proc/%s/fd/%s' % (pid, fd)) in want:
                    with open('/proc/%s/cmdline' % pid, 'rb') as f:
                        cmd = f.read().replace(b'\0', b' ').decode('utf-8', 'replace').strip()
                    return int(pid), cmd
        except OSError:
            continue          # process exited, or not ours to inspect
    return None


class _Server(http.server.ThreadingHTTPServer):
    # On Windows SO_REUSEADDR lets a second process bind a port that is
    # already being served, so launching twice would silently give two
    # servers on one port; without it the second bind fails as it does
    # elsewhere and bind() below can explain.
    allow_reuse_address = os.name != 'nt'

    # HTTPServer.server_bind resolves the bound address to a hostname, which
    # can stall for many seconds on Windows (reverse lookup of 127.0.0.1);
    # nothing here uses that name, so bind without the lookup.
    def server_bind(self):
        socketserver.TCPServer.server_bind(self)
        self.server_name, self.server_port = self.server_address[:2]


def bind(port, handler, replace=False):
    """Bind, or explain who is in the way. With `replace`, evict a previous
    serve.py (and only a serve.py -- never some unrelated service)."""
    try:
        return _Server(('127.0.0.1', port), handler)
    except OSError as e:
        # 10048/10013: winsock's "address in use" / "held exclusively"
        if e.errno != errno.EADDRINUSE and \
                getattr(e, 'winerror', None) not in (10048, 10013):
            raise
    who = port_holder(port)
    if not who:
        raise SystemExit(f"port {port} is in use, but the owner could not be identified.\n"
                         f"  try another port:  python3 serve.py {port + 1}")
    pid, cmd = who
    mine = 'serve.py' in cmd
    if not (replace and mine):
        print(f"port {port} is already in use by pid {pid}:", file=sys.stderr)
        print(f"  {cmd}", file=sys.stderr)
        if mine:
            raise SystemExit(
                "\nThat is an older serve.py -- most likely orphaned when an SSH session\n"
                "dropped. Take over the port with:\n"
                f"    python3 serve.py --replace{'' if port == 8000 else ' ' + str(port)}\n"
                f"or kill it yourself:  kill {pid}")
        raise SystemExit(f"\nNot a serve.py, so leaving it alone. Use another port:\n"
                         f"    python3 serve.py {port + 1}")

    print(f"replacing orphaned serve.py (pid {pid})")
    os.kill(pid, signal.SIGTERM)
    for _ in range(40):                        # up to ~4s for a clean exit
        time.sleep(0.1)
        try:
            os.kill(pid, 0)
        except OSError:
            break
    else:
        os.kill(pid, signal.SIGKILL)
        time.sleep(0.3)
    return _Server(('127.0.0.1', port), handler)


if __name__ == '__main__':
    import functools
    args = [a for a in sys.argv[1:] if a not in ('--replace', '--open')]
    replace = '--replace' in sys.argv[1:]
    open_browser = '--open' in sys.argv[1:]
    port = int(args[0]) if args else 8000
    root = args[1] if len(args) > 1 else VIDEO_ROOT
    if not os.path.isdir(root):
        raise SystemExit(
            f"video root does not exist: {root}\n"
            f"  point it at your footage:  VIDEO_ROOT=/path/to/videos python3 serve.py\n"
            f"  or positionally:           python3 serve.py {port} /path/to/videos\n"
            f"  sources.csv paths are resolved relative to this directory.")
    if len(args) > 1:          # an explicit root pins footage across projects
        _VIDEO_PIN = os.path.abspath(root)
    VIDEO_ROOT = os.path.abspath(root)
    if ANNOTATOR and not _coder_is_v2():
        raise SystemExit(
            "ANNOTATOR channels need a v2 project (shared episodes to code "
            "against).\n  Open the project once without ANNOTATOR and save, or "
            "run scripts/migrate_v1.py, then retry.")
    handler = functools.partial(Handler, directory=root)
    srv = bind(port, handler, replace)
    print(f"EpiSpan on http://localhost:{port}  (Ctrl-C to stop)")
    print(f"  home / projects: http://localhost:{port}/")
    print(f"project: {PROJECT_DIR}"
          + (f"   annotator channel: {ANNOTATOR} "
             f"(-> {os.path.basename(CODER_ANNOTATIONS)})" if ANNOTATOR else ""))
    if _coder_is_v2() or os.path.exists(CODER_QUEUE):
        coder_snapshot()
        _ann = _coder_json(CODER_ANNOTATIONS, {'items': {}})
        _real = coder_real_items(_ann)
        _done = sum(1 for r in _real.values() if r.get('status') == 'done')
        _srcs, _eps = _coder_project()
        _n_eps = len([e for e in _eps.get('episodes') or [] if not e.get('deleted')])
        print(f"  coder at http://localhost:{port}/coder  "
              f"({len(_srcs)} sources, {_n_eps} episodes, "
              f"{len(_real)} coded, {_done} done)")
    else:
        print(f"  no {CODER_SOURCES} yet - run scripts/build_sources.py first")
    if open_browser:           # the port is already listening, so this can't race
        import threading, webbrowser
        _url = f"http://localhost:{port}/"

        def _open():
            try:
                ok = webbrowser.open(_url)
            except Exception:
                ok = False
            if not ok:
                print(f"\nCould not open a browser automatically.\n"
                      f"  Open one yourself and go to:  {_url}", flush=True)
        print(f"\nOpening {_url} in your browser. If no page appears, type that\n"
              f"address into the browser yourself. Keep this window open while "
              f"you work.", flush=True)
        threading.Timer(0.5, _open).start()
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass

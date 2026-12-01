"""record/confirmed.json: what a person confirmed from each document they added and what they said in the guided flow (its `answers`),
and how a build puts both on top of the hand-made record.

The hand-made record files are never edited. Every build starts from them and applies these entries again, one by one in the order they
were added: by `seq`, which every entry gets when it is added (documents from before there was one come first, in the file's order).
Each document was compared with the vault as the entries added before it had left it, so this order replays what the person saw. An
answers entry is written by reported.py. Each change a document's entry takes is checked against the row as it is now:
- the row already says what the document says: nothing is done;
- the row is as it was when the document was reviewed (the proposal's on_file snapshot): the change is applied;
- anything else, a hand edit since or a row that is gone: the row is left as it is and the pair is listed in confirmed_conflicts.

  load(rec_dir)               the file, or an empty one when there is none
  next_seq(data), last_seq(data)   the seq for a new entry, and the highest there is (0 for none)
  entries(data)               ('document' | 'answer', entry) for every entry, in the order they were added
  save(rec_dir, data)         written whole or not at all
  locked(rec_dir)             with it held, load, change and save: one writer at a time, whichever command or copy of the app it is
  taken(entry)                the proposals taken, with edited fields over the read ones and settle attached
  apply_record(con, data)     treatments, conditions, surgeries, orders, an event per document, the documents list (build stage record)
  device_facts(con)           the Apple Health profile's facts, for those nobody stated (build stage record, last)
  apply_vitals(con, data)     vital_signs (build stage kept)
  apply_docfacts(con, data)   doc_meta and doc_facts (build stage docfacts)
"""
import os, json, fcntl, tempfile, contextlib, unicodedata, importlib.util, collections
from datetime import date, timedelta

_p = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'names.py')
_s = importlib.util.spec_from_file_location('names', _p)
names = importlib.util.module_from_spec(_s)
_s.loader.exec_module(names)
_p = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'reported.py')
_s = importlib.util.spec_from_file_location('reported', _p)
reported = importlib.util.module_from_spec(_s)
_s.loader.exec_module(reported)

FILE = 'confirmed.json'
KIND = {'clinical note': 'Clinical note', 'prescription': 'Prescription', 'imaging report': 'Imaging report', 'procedure report': 'Procedure report'}   # else Other
CATEGORY = {'clinical note': 'visit', 'prescription': 'visit', 'imaging report': 'study', 'procedure report': 'study'}   # else document
STATE = {'active': 'active', 'past': 'past', 'being looked into': 'watch'}   # a condition's status as the record's state (Profile's three groups)
PAST = ('past', 'resolved')   # a condition in the past: the record's word, and the one older vaults used
FACT = {'condition': 'diagnosis'}   # the doc_facts type, where it isn't the proposal's kind
VITALS = ('systolic', 'diastolic', 'pulse', 'temp_c', 'weight_kg', 'height_cm')


def _empty(): return {'schema': 1, 'documents': [], 'answers': [], 'cleared_orders': []}


def last_seq(data):
    """The highest seq among the documents and the answers, or 0 when no entry has one."""
    return max((e.get('seq') or 0 for k in ('documents', 'answers') for e in data.get(k) or []), default=0)


def next_seq(data): return last_seq(data) + 1


def entries(data):
    """Every entry as ('document' | 'answer', entry), in the order they were added: by seq; an entry without one (a document added
    before entries had one) comes before every entry with one, in the file's order."""
    both = [('document', e) for e in data.get('documents') or []] + [('answer', e) for e in data.get('answers') or []]
    return [x for _, x in sorted(enumerate(both), key=lambda x: (x[1][1].get('seq') is not None, x[1][1].get('seq') or 0, x[0]))]


def load(rec_dir):
    p = os.path.join(rec_dir, FILE)
    if not os.path.exists(p): return _empty()
    with open(p, encoding='utf-8') as f: return {**_empty(), **json.load(f)}


def save(rec_dir, data):
    """A temporary file beside it, then renamed over it: loaders/adding.py's write, repeated so that pipeline/ needs nothing from loaders/."""
    p = os.path.join(rec_dir, FILE)
    fd, t = tempfile.mkstemp(dir=rec_dir, prefix='.' + FILE + '.')
    try:
        with os.fdopen(fd, 'w', encoding='utf-8') as f: f.write(json.dumps(data, ensure_ascii=False, indent=1))
        os.chmod(t, os.stat(p).st_mode & 0o777 if os.path.exists(p) else 0o644)
        os.replace(t, p)
    except BaseException:
        if os.path.exists(t): os.remove(t)
        raise


@contextlib.contextmanager
def locked(rec_dir):
    """Held around load, change and save, so that two writers (two copies of the app, or the app and a command run by hand) can't each
    load the file, add their entry and write over the other's. The lock is on the record folder itself: no file is left behind."""
    os.makedirs(rec_dir, exist_ok=True)
    fd = os.open(rec_dir, os.O_RDONLY)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        yield
    finally:
        os.close(fd)   # which lets the lock go


def taken(entry):
    choice = {c.get('n'): c for c in entry.get('choices') or []}
    out = []
    for p in entry.get('proposals') or []:
        c = choice.get(p.get('n'))
        if c and c.get('take'):
            out.append({**p, 'fields': {**(p.get('fields') or {}), **(c.get('fields') or {})}, 'settle': c.get('settle')})
    return out


def _in_order(data):
    return list(data.get('documents') or [])   # as they were added


def _changes_something(p):
    """False for a proposal taken that asks for nothing: it matches, it was settled as on file (whatever it says: the app keeps the settle of
    a line an edit made disagree, and the edit may be undone since), or it disagrees and wasn't settled as the document says."""
    return p.get('compare') != 'matches' and p.get('settle') != 'on_file' and not (p.get('compare') == 'disagrees' and p.get('settle') != 'document')


def _file(e): return unicodedata.normalize('NFC', e.get('file') or '')
def _day(s): return (s or '')[:10] or None
def _dose(s): return ''.join((s or '').lower().replace('μ', 'µ').replace('mcg', 'µg').split()) or None
def _until(end): return f'until {end}' if end else 'ongoing'


def _day_before(d):
    try: return (date.fromisoformat(d[:10]) - timedelta(days=1)).isoformat()
    except (TypeError, ValueError): return d


class _Doc:
    """One document's entry being applied: its file, date and details, and where its conflicts are listed."""
    def __init__(self, con, e):
        self.con, self.file, self.doc = con, _file(e), e.get('doc') or {}
        self.date = _day(self.doc.get('date'))

    def clash(self, kind, topic, on_file, document):
        self.con.execute('INSERT INTO confirmed_conflicts VALUES (?,?,?,?,?)', (kind, topic, on_file, document, self.file))


# ---------------------------------------------------------------- medications
def _courses(con, key):
    rows = con.execute("SELECT rowid, name, substr(start,1,10), substr(end,1,10), dose FROM treatments WHERE kind='span' ORDER BY start").fetchall()
    return [r for r in rows if names.med_key(r[1]) == key]


def _medication(D, p):
    con, x, snap, verdict = D.con, p['fields'], p.get('on_file') or {}, p.get('compare')
    key = names.med_key(x.get('name'))
    nm = names.display('medication', key, x.get('name'))
    full = f"{nm} {x['dose']}" if x.get('dose') else nm
    start, stop = _day(x.get('start')) or D.date, _day(x.get('stop'))
    courses = _courses(con, key)

    def course(end):
        con.execute('INSERT INTO treatments VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)',
                    (full, names.grp(key), 'span', start, end, 0, 0, 0, 'doc', None, x.get('dose'), x.get('how_often'), D.file))

    def until_next():   # a new course runs until the day before the next course of the same medicine on file, if there is one
        later = [c[2] for c in courses if c[2] and c[2] > start]
        return stop or (_day_before(min(later)) if later else None)

    # the course the review compared with, when it was running at the document's start: the only one a change ends or gives a stop
    s_start, s_end = _day(snap.get('start')), _day(snap.get('end'))
    running = verdict != 'new' and (s_start or '') <= start and (not s_end or s_end >= start)
    if verdict == 'new' or verdict != 'upgrades' and not running:
        # a course of its own: one not on file, a restart after a course that ended, or one before a course that starts later. A course
        # on file that isn't running at its start is never changed
        same = [c for c in courses if c[2] == start]
        if same:
            if not _dose(same[0][4]) or not _dose(x.get('dose')) or _dose(same[0][4]) == _dose(x.get('dose')): return
            return D.clash('medication', same[0][1], same[0][4], x.get('dose'))
        on = [c for c in courses if (c[2] or '') <= start and (not c[3] or c[3] >= start)]
        if on:
            c = on[-1]
            return D.clash('medication', nm, c[1] + (f' from {c[2]}' if c[2] else ', start not known') + (f' until {c[3]}' if c[3] else ''), f'{full} from {start}')
        return course(until_next())

    row = next((c for c in courses if c[1] == snap.get('name') and c[2] == _day(snap.get('start'))), None)
    if verdict == 'upgrades':
        if row is None: return D.clash('medication', snap.get('name') or nm, 'nothing', x.get('dose'))
        if _dose(row[4]) == _dose(x.get('dose')): return
        if _dose(row[4]) != _dose(snap.get('dose')): return D.clash('medication', row[1], row[4], x.get('dose'))
        con.execute('UPDATE treatments SET dose=coalesce(dose,?), how_often=coalesce(how_often,?), source_file=coalesce(source_file,?) WHERE rowid=?',
                    (x.get('dose'), x.get('how_often'), D.file, row[0]))
        return

    # changes, or disagrees settled as the document says, of the course running at the document's start: it ends the day before and a
    # new one starts, unless only a stop was given (then that is its end)
    new_dose = _dose(x.get('dose')) and _dose(snap.get('dose')) and _dose(x.get('dose')) != _dose(snap.get('dose'))
    only_end = bool(stop) and not new_dose
    want = stop if only_end else _day_before(start)
    if row is None: return D.clash('medication', snap.get('name') or nm, 'nothing', _until(want))
    if new_dose and row[2] == start:
        # a course from the same day is the document's own: its dose (with its name, how often and stop) as the document says
        if _dose(row[4]) == _dose(x.get('dose')) and (not stop or row[3] == stop): return
        if _dose(row[4]) != _dose(snap.get('dose')) or row[3] != s_end: return D.clash('medication', row[1], row[4], x.get('dose'))
        con.execute('UPDATE treatments SET name=?, dose=?, how_often=coalesce(?,how_often), end=coalesce(?,end), source_file=coalesce(source_file,?) WHERE rowid=?',
                    (full, x.get('dose'), x.get('how_often'), stop, D.file, row[0]))
        return
    if want and row[2] and want < row[2]: return D.clash('medication', row[1], f'from {row[2]}', f'{full} from {start}')
    there = only_end or any(c[2] == start for c in courses if c[0] != row[0])
    if row[3] == want and there: return
    if row[3] not in (s_end, want): return D.clash('medication', row[1], _until(row[3]), _until(want))
    if row[3] != want: con.execute('UPDATE treatments SET end=? WHERE rowid=?', (want, row[0]))
    if not there: course(until_next())


# ---------------------------------------------------------------- conditions and procedures
def _condition(D, p):
    con, x, snap, verdict = D.con, p['fields'], p.get('on_file') or {}, p.get('compare')
    state = STATE.get(x.get('status'), 'active')
    if verdict == 'new':
        key = names.condition_key(x.get('name'))
        same = [r for r in con.execute('SELECT name, state, basis, rowid FROM conditions').fetchall() if names.condition_key(r[0]) == key]
        if same and same[0][2] == 'reported':
            # the person said it and the review didn't see that yet (it was added meanwhile, or the vault was still being rebuilt): the
            # document documents it, as an upgrade would
            con.execute("UPDATE conditions SET basis='documented', reported=0, source_file=coalesce(source_file,?) WHERE rowid=?", (D.file, same[0][3]))
            return
        if same: return None if same[0][1] == state else D.clash('condition', same[0][0], same[0][1], state)
        # the catalogue's name when it knows the condition, else the document's; the document's own words are kept among the terms that
        # link the condition to the events and documents that name it
        nm = names.display('condition', key, x.get('name'))
        terms = [nm] + [t for t in [x.get('name')] if t and t != nm]
        # since as the review gave it: the document's date when the reader gave none, and none when the one it gave isn't in the quote
        con.execute('INSERT INTO conditions VALUES (?,?,?,?,?,?,?,?,?)', (nm, x.get('since'), None, 0, state, 'documented',
                    json.dumps(terms, ensure_ascii=False), '[]', D.file))
        return
    row = con.execute('SELECT rowid, name, state, basis FROM conditions WHERE name=?', (snap.get('name'),)).fetchone()
    if verdict == 'upgrades':
        if row is None: return D.clash('condition', snap.get('name'), 'nothing', 'documented')
        if row[3] == 'documented': return
        if row[3] != snap.get('basis'): return D.clash('condition', row[1], row[3], 'documented')
        con.execute("UPDATE conditions SET basis='documented', reported=0, source_file=coalesce(source_file,?) WHERE rowid=?", (D.file, row[0]))
        return
    # changes, or disagrees settled as the document says. A document that calls a condition active documents it: one the person
    # reported is then documented, as an upgrade makes it
    if row is None: return D.clash('condition', snap.get('name'), 'nothing', state)
    if row[2] == state: return
    if row[2] != snap.get('state'): return D.clash('condition', row[1], row[2], state)
    came_back = snap.get('state') in PAST and state == 'active'
    con.execute("UPDATE conditions SET state=?, status=CASE WHEN ? THEN ? ELSE status END, basis=CASE WHEN ? AND basis='reported' THEN 'documented' ELSE basis END, "
                "reported=CASE WHEN ? THEN 0 ELSE reported END, source_file=coalesce(source_file,?) WHERE rowid=?",
                (state, came_back, f'Came back {D.date}', state == 'active', state == 'active', D.file, row[0]))


def _procedure(D, p):
    """A procedure keeps its own date, or none: never the document's (the review gave a procedure report's procedure the document's date)."""
    con, x, snap, verdict = D.con, p['fields'], p.get('on_file') or {}, p.get('compare')
    when = x.get('date')
    if verdict == 'new':
        key = names.procedure_key(x.get('name'))
        same = [r for r in con.execute('SELECT name, date FROM surgeries').fetchall() if names.procedure_key(r[0]) == key]
        if same: return None if not when or same[0][1] == when else D.clash('procedure', same[0][0], same[0][1] or 'no date', when)
        con.execute('INSERT INTO surgeries VALUES (?,?,?,?,?,?,?,?,?)', (names.display('procedure', key, x.get('name')), when, None, None, x.get('by'),
                    x.get('where'), 'documented', D.doc.get('title') or D.file, D.file))
        return
    if verdict not in ('upgrades', 'disagrees') or not when: return
    row = con.execute('SELECT rowid, name, date FROM surgeries WHERE name=?', (snap.get('name'),)).fetchone()
    if row is None: return D.clash('procedure', snap.get('name'), 'nothing', when)
    if row[2] == when: return
    if row[2] != snap.get('date'): return D.clash('procedure', row[1], row[2] or 'no date', when)
    # the document's date replaces a note about how precise the old one was
    con.execute('UPDATE surgeries SET date=?, date_note=NULL, source_file=coalesce(source_file,?) WHERE rowid=?', (when, D.file, row[0]))


# ---------------------------------------------------------------- orders
def _order(D, p):
    x = p['fields']
    D.con.execute("INSERT INTO orders VALUES (?,?,?,?,'open',NULL,NULL)", (x.get('test'), x.get('by'), x.get('date') or D.date, D.file))


def _register_orders(con):
    """An open order is registered by the earliest lab result, study or procedure for the same test dated after it."""
    open_ = con.execute("SELECT rowid, test, date FROM orders WHERE state='open'").fetchall()
    if not open_: return
    labs = collections.defaultdict(list)
    for k, t, es, d in con.execute('SELECT std_key, std_test, test_es, date FROM results WHERE date IS NOT NULL'): labs[(k, t, es)].append(_day(d))
    studies = collections.defaultdict(list)
    for n, t, d in con.execute('SELECT name, type, date FROM studies WHERE date IS NOT NULL'): studies[(n, t)].append(_day(d))
    procedures = collections.defaultdict(list)
    for n, d in con.execute('SELECT name, date FROM surgeries WHERE date IS NOT NULL'): procedures[n].append(_day(d))
    for rowid, test, when in open_:
        after = lambda ds: [d for d in ds if d and d > (_day(when) or '')]
        found = [(min(after(ds)), 'lab') for ks, ds in labs.items() if after(ds) and names.test_matches(test, *ks)]
        # a study by its name or kind, or by the two together as the studies catalogue names it ('Thyroid' 'Ultrasound' is 'thyroid ultrasound')
        found += [(min(after(ds)), 'study') for (n, t), ds in studies.items() if after(ds)
                  and names.test_matches(test, n, t, *([f'{n} {t}', f'{t} {n}'] if n and t else []))]
        found += [(min(after(ds)), 'procedure') for n, ds in procedures.items() if after(ds) and names.test_matches(test, n)]
        if found:
            on, by = min(found)
            con.execute("UPDATE orders SET state='registered', registered_by=?, registered_on=? WHERE rowid=?", (by, on, rowid))


# ---------------------------------------------------------------- the build stages
def _document(con, e):
    D = _Doc(con, e)
    took = taken(e)
    for p in took:
        if not _changes_something(p): continue
        fn = {'medication': _medication, 'condition': _condition, 'procedure': _procedure, 'order': _order}.get(p.get('kind'))
        if fn: fn(D, p)
    says = [p['says'] for p in took if _changes_something(p) and p.get('says')]
    kind = D.doc.get('kind')
    con.execute('INSERT INTO events VALUES (?,?,?,?,?,?)', (D.doc.get('date'), CATEGORY.get(kind, 'document'), D.doc.get('title') or D.file,
                'Added to the record: ' + '; '.join(says) if says else None, D.file, 0))
    con.execute('UPDATE documents SET kind=?, date=?, title=coalesce(?, title) WHERE file=?', (KIND.get(kind, 'Other'), D.doc.get('date'), D.doc.get('title'), D.file))


def apply_record(con, data):
    said = reported.Replay(con)     # what the person said in the guided flow, written as it is replayed
    for what, e in entries(data):
        if what == 'document': _document(con, e)
        else: said.apply(e)
    reported.derive_events(con, said.flow)
    _register_orders(con)
    for c in data.get('cleared_orders') or []:
        con.execute("UPDATE orders SET state='cleared' WHERE test=? AND date=?", (c.get('test'), c.get('date')))


def device_facts(con): reported.device_facts(con)


def apply_vitals(con, data):
    for e in _in_order(data):
        D = _Doc(con, e)
        for p in taken(e):
            if p.get('kind') != 'vital' or not _changes_something(p): continue
            x = p['fields']; t = x.get('time') or D.date
            have = {k: x.get(k) for k in VITALS if x.get(k) is not None}
            if not have: continue
            if con.execute('SELECT 1 FROM vital_signs WHERE substr(time,1,10)=? AND ' + ' AND '.join(f'{k}=?' for k in have), (_day(t), *have.values())).fetchone():
                continue   # already on file, as the document says
            con.execute(f'INSERT INTO vital_signs (time, {", ".join(VITALS)}, source, source_file) VALUES (?,{",".join("?" * len(VITALS))},?,?)',
                        (t, *(x.get(k) for k in VITALS), 'document', D.file))


def apply_docfacts(con, data):
    """Every line a document was read for, taken or not: its proposals and the findings, recommendations and notes kept with it. A
    proposal the person left out is marked so in its fields (left_out: true): it was read, and is no fact of the record."""
    for e in _in_order(data):
        D = _Doc(con, e)
        took = {p.get('n'): p for p in taken(e)}
        lines = [took.get(p.get('n')) or {**p, 'fields': {**(p.get('fields') or {}), 'left_out': True}} for p in e.get('proposals') or []] + list(e.get('kept') or [])
        kind = D.doc.get('kind') if D.doc.get('kind') in KIND else 'other'   # the reader's own word, as the hand extracts write it
        con.execute('INSERT OR REPLACE INTO doc_meta VALUES (?,?,?,?,?,?,?,?,?,?,?)', (D.file, kind, D.doc.get('date'), D.doc.get('issuer'), D.doc.get('author'),
                    D.doc.get('title'), None, None, 1 if e.get('text_source') == 'ocr' else 0, FILE, len(lines)))
        for p in lines:
            x = p.get('fields') or {}; ok = p.get('found', True) is not False
            con.execute('INSERT INTO doc_facts (file,doc_kind,date,type,text,fields,raw,raw_in,verified) VALUES (?,?,?,?,?,?,?,?,?)',
                        (D.file, kind, x.get('date') or D.doc.get('date'), FACT.get(p.get('kind'), p.get('kind')), p.get('says') or x.get('text'),
                         json.dumps(x, ensure_ascii=False), p.get('quote'), 'document text' if ok else None, 1 if ok else 0))

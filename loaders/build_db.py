#!/usr/bin/env python3
"""Build health.sqlite from a person's original files, in the folder that the record's sources.json names.

Usage:  python3 -I build_db.py [stage ...]
        python3 -I build_db.py load [apple] [cpap] [fit]    only the stages that read a person's exports, then every time's universal form
        python3 -I build_db.py record                       only the stages that read the record and the files worked out in pipeline/
Stages: apple cpap fit record docfacts chats archive sources fts   (default: all, in that order)
A build runs in those two parts with the summary scripts between them (loaders/intake.py does this): the summaries in pipeline/ are
worked out from what the first part put in the vault, and the record stages read the summaries.
        cpap_earlier   merges older copies of the CPAP daily summary and settings; runs with cpap, or on its own
        apple_earlier  loads records only an earlier Apple Health export has; runs with apple, or on its own

Every stage drops and recreates only its own tables, so one source can be
reloaded on its own. Originals are only read, never changed.
Left out on purpose: ID documents, bank/utility/payment documents and amounts,
account numbers, and the CT viewer link file in any .meta folder.
"""
import os, re, sys, json, glob, zlib, struct, sqlite3, unicodedata, datetime as dt, collections, xml.etree.ElementTree as ET

HD = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))   # this repository: the code, and the lab catalogue
# the person's folder: their record, the files worked out from their originals, previews and the vault. VAULT_HOME names it; without it,
# it is this repository's folder, as for the first vault
ME = os.path.abspath(os.environ.get('VAULT_HOME') or HD)
REC = os.environ.get('VAULT_RECORD') or os.path.join(ME, 'record')
SRC = json.load(open(os.path.join(REC, 'sources.json'), encoding='utf-8'))   # where this person's originals are, and their home time zone
HOME = os.path.expanduser(SRC['originals'])
in_originals = lambda k: os.path.join(HOME, SRC[k]) if SRC.get(k) else None   # None: this person has no such source
# VAULT_LOADING: the copy of the vault a load works on (loaders/intake.py sets it, and nothing else may). It is not VAULT_DB, which Bitácora's
# server uses for the vault it shows: a builder started from there for another person's folder must never write to that vault
DB = os.environ.get('VAULT_LOADING') or os.path.join(ME, 'health.sqlite')
PIPE = os.path.join(ME, 'pipeline')   # files worked out from the originals
sys.path.insert(0, os.path.join(HD, 'pipeline')); import originals   # the Apple export from its folder or its archive
import importlib.util   # pipeline/read/quotes.py: the one squash every quote is checked with, loaded by its path
_qs = importlib.util.spec_from_file_location('quotes', os.path.join(HD, 'pipeline', 'read', 'quotes.py')); quotes = importlib.util.module_from_spec(_qs); _qs.loader.exec_module(quotes)
# pipeline/read/confirmed.py: what a person confirmed from the documents they added (record/confirmed.json), applied on top of the hand-made record
_cs = importlib.util.spec_from_file_location('confirmed', os.path.join(HD, 'pipeline', 'read', 'confirmed.py')); confirmed = importlib.util.module_from_spec(_cs); _cs.loader.exec_module(confirmed)
AH = in_originals('apple_health')
AH_ZIP = in_originals('apple_health_zip')   # the archived export; route files can be read straight from it
AH_EARLIER = in_originals('apple_health_earlier')   # records an earlier export held and the latest one no longer does, as small export-format files
CPAP = in_originals('cpap')
FIT_ZIP = in_originals('google_fit_zip')   # the Fit folder of a Google Takeout; read straight from the archive, never unpacked
def work(*path, empty):   # a file the pipeline worked out; one that isn't there gives its empty form, since not everyone has every source
    p = os.path.join(PIPE, *path); return json.load(open(p, encoding='utf-8')) if os.path.exists(p) else empty
HOME_TZ = SRC['home_time_zone']   # the home time zone: local clock times are in it, and sources that keep clock time only (CPAP, photos) are read with it
IMPORTED = in_originals('personal_database_import')   # the checked copy of what the personal database prepared
CPAP_EARLIER = in_originals('cpap_earlier')   # older copies of the card's daily summary file, named STR-<date copied>.edf
LOAD, RECORD = ['apple', 'cpap', 'fit', 'scans'], ['record', 'docfacts', 'kept', 'imported', 'archive', 'sources', 'fts']
# one part of a build, or (None) the stages named, or all of them. 'record' alone is the second part; followed by other stages it is the stage of that name
PART = 'load' if sys.argv[1:2] == ['load'] else 'record' if sys.argv[1:] == ['record'] else None
STAGES = (sys.argv[2:] or LOAD) if PART == 'load' else RECORD if PART == 'record' else (sys.argv[1:] or LOAD + RECORD)

con = sqlite3.connect(DB)
con.execute('PRAGMA journal_mode=WAL'); con.execute('PRAGMA synchronous=OFF')
def log(*a): print(dt.datetime.now().strftime('%H:%M:%S'), *a, flush=True)
def drop(*names):
    for n in names:
        r = con.execute('SELECT type FROM sqlite_master WHERE name=?', (n,)).fetchone()
        if r: con.execute(f'DROP {r[0].upper()} {n}')
def meta(k, v): con.execute('INSERT OR REPLACE INTO _about VALUES (?,?)', (k, str(v)))
def is_table(t): return con.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (t,)).fetchone() is not None
def cols_of(t): return [r[1] for r in con.execute(f'PRAGMA table_info("{t}")')]
# one table of facts about the person. The record writes its own (profile.json); Apple Health writes the characteristics set on the phone,
# under keys that start with 'apple_health.'. Each stage replaces only its own rows
FACTS = 'CREATE TABLE IF NOT EXISTS profile_facts (key TEXT PRIMARY KEY, value TEXT, basis TEXT, source TEXT, source_file TEXT, as_of TEXT, note TEXT, label TEXT, section TEXT)'
APPLE_FACT = 'apple_health.'
# one table of appointments. source says which list a row came from: 'record' (calendar, email, messages, maps), 'doctoralia' (the booking
# site's own list and its emails) or 'sessions' (therapy session dates kept from chats). Columns after source belong to some lists only
APPOINTMENTS = '''CREATE TABLE IF NOT EXISTS appointments (date TEXT, time TEXT, start TEXT, who TEXT, kind TEXT, place TEXT, status TEXT, basis TEXT, source TEXT,
    import_id TEXT, specialty TEXT, online INTEGER, service TEXT, mail_status TEXT, site_list TEXT, emails INTEGER, in_record TEXT)'''
con.execute('CREATE TABLE IF NOT EXISTS _about (key TEXT PRIMARY KEY, value TEXT)')

# ---------------------------------------------------------------- Apple Health
def strip(t):
    for p in ('HKQuantityTypeIdentifier', 'HKCategoryTypeIdentifier', 'HKCorrelationTypeIdentifier', 'HKDataType', 'HKWorkoutActivityType', 'HKCategoryValue'):
        if t and t.startswith(p): return t[len(p):]
    return t
def ts(s):
    """'2024-06-21 15:32:40 -0600' -> ('2024-06-21 15:32:40', '-0600', unix seconds)"""
    if not s: return None, None, None
    d = dt.datetime.strptime(s, '%Y-%m-%d %H:%M:%S %z')
    return s[:19], s[20:], int(d.timestamp())
DEV = re.compile(r'name:([^,>]+).*?(?:hardware:([^,>]+))?')
def device(s):
    if not s: return None
    n = re.search(r'name:([^,>]+)', s); h = re.search(r'hardware:([^,>]+)', s)
    return ' '.join(x.group(1).strip() for x in (n, h) if x)

APPLE_TABLES = ('records', 'record_meta', 'hrv_beats', 'correlations', 'workouts', 'workout_stats', 'workout_events', 'workout_meta', 'workout_zones', 'activity_summaries', 'ecg', 'route_points')
EARLIER = '''CREATE TABLE IF NOT EXISTS records_earlier (id INTEGER PRIMARY KEY, type TEXT, source TEXT, source_version TEXT, device TEXT, unit TEXT,
      value REAL, value_text TEXT, start TEXT, end TEXT, tz TEXT, start_utc INTEGER, end_utc INTEGER, created TEXT, meta TEXT, file TEXT, last_export TEXT, load_id INTEGER, was_id INTEGER)'''
def earlier_table():
    """records_earlier: records the vault once showed and the latest export no longer holds. last_export is the date of the export that last held
    one; load_id the load that moved it here and was_id the id it had in records then (they tie its beat-to-beat rows to it); file names the
    export-format file it was read from, for the ones kept by hand before the vault kept them itself."""
    con.execute(EARLIER)
    for c, typ in (('last_export', 'TEXT'), ('load_id', 'INTEGER'), ('was_id', 'INTEGER')):
        if c not in cols_of('records_earlier'): con.execute(f'ALTER TABLE records_earlier ADD COLUMN {c} {typ}')
    con.execute('CREATE TABLE IF NOT EXISTS records_earlier_beats (earlier_id INTEGER, time TEXT, bpm REAL)')
    con.execute('CREATE INDEX IF NOT EXISTS ix_rec_earlier ON records_earlier(type, start)')
    con.execute('CREATE INDEX IF NOT EXISTS ix_rec_earlier_ident ON records_earlier(type, start_utc, end_utc)')
    con.execute('CREATE INDEX IF NOT EXISTS ix_rec_earlier_beats ON records_earlier_beats(earlier_id)')

SAME_RECORD = 'n.type=o.type AND n.start_utc IS o.start_utc AND n.end_utc IS o.end_utc AND n.source IS o.source AND n.value IS o.value AND n.value_text IS o.value_text'
def set_aside(names):
    """Tables as the vault holds them step aside (as <name>_old) while a given export is loaded, so that what only they hold can be kept."""
    con.execute('PRAGMA legacy_alter_table=ON')   # a rename must not go looking through the views that name these tables
    for t in names:
        if not is_table(t): continue
        drop(t + '_old')
        for (ix,) in con.execute("SELECT name FROM sqlite_master WHERE type='index' AND tbl_name=? AND sql IS NOT NULL", (t,)).fetchall(): con.execute(f'DROP INDEX "{ix}"')
        con.execute(f'ALTER TABLE "{t}" RENAME TO "{t}_old"')
    con.execute('PRAGMA legacy_alter_table=OFF')

def carry(t, where='1', params=(), fresh_id=False, set_=None):
    """Copy rows of <t>_old into <t>. Columns the old table gained after it was loaded (the universal times) are added to the new one, so a row
    keeps what was worked out for it. fresh_id leaves the id to be given anew; set_ replaces a column's value."""
    have = cols_of(t)
    for cid, name, typ, *_ in con.execute(f'PRAGMA table_info("{t}_old")').fetchall():
        if name not in have: con.execute(f'ALTER TABLE "{t}" ADD COLUMN "{name}" {typ}')
    names = [c for c in cols_of(t + '_old') if not (fresh_id and c == 'id')]
    values = [('?' if set_ and c in set_ else f'"{c}"') for c in names]
    extra = tuple(set_[c] for c in names if set_ and c in set_)
    cur = con.execute(f'INSERT INTO "{t}" ({", ".join(chr(34) + c + chr(34) for c in names)}) SELECT {", ".join(values)} FROM "{t}_old" WHERE {where}', extra + tuple(params))
    return cur.lastrowid, cur.rowcount

def keep_from_earlier_export(load, last_export):
    """After a new export is in: what the vault held and the export does not. Records move to records_earlier with their metadata and beats
    (the averages Apple puts in place of dense samples are already in records, so keeping both there would count those minutes twice).
    Workouts, correlations, ECGs, routes and activity summaries stay where they are, since nothing takes their place."""
    con.execute('CREATE INDEX ix_rec_ident ON records(type, start_utc, end_utc)')
    if is_table('records_old'):
        con.execute('CREATE INDEX ix_rec_ident_old ON records_old(type, start_utc, end_utc)')
        for t in ('record_meta_old', 'hrv_beats_old'):   # set_aside dropped their indexes with the tables' names; each kept record looks its rows up here
            if is_table(t): con.execute(f'CREATE INDEX ix_{t}_rec ON {t}(record_id)')
        con.execute('CREATE INDEX IF NOT EXISTS ix_rec_earlier_was ON records_earlier(load_id, was_id)')
        meta_of = "(SELECT CASE WHEN count(*) THEN json_group_object(m.key, m.value) END FROM record_meta_old m WHERE m.record_id=o.id)" if is_table('record_meta_old') else 'NULL'
        n = con.execute(f'''INSERT INTO records_earlier (type,source,source_version,device,unit,value,value_text,start,end,tz,start_utc,end_utc,created,meta,last_export,load_id,was_id)
            SELECT o.type,o.source,o.source_version,o.device,o.unit,o.value,o.value_text,o.start,o.end,o.tz,o.start_utc,o.end_utc,o.created,{meta_of},?,?,o.id
            FROM records_old o WHERE NOT EXISTS (SELECT 1 FROM records n WHERE {SAME_RECORD})''', (last_export, load)).rowcount
        if is_table('hrv_beats_old'):
            con.execute('INSERT INTO records_earlier_beats SELECT e.id, b.time, b.bpm FROM hrv_beats_old b JOIN records_earlier e ON e.was_id=b.record_id AND e.load_id=?', (load,))
        log('apple:', n, 'records the vault held are not in this export; kept in records_earlier')
        if is_table('workouts_old'):
            nid = (con.execute('SELECT max(id) FROM workouts').fetchone()[0] or 0)
            gone = con.execute('''SELECT o.id FROM workouts_old o WHERE NOT EXISTS
                (SELECT 1 FROM workouts n WHERE n.activity IS o.activity AND n.start_utc IS o.start_utc AND n.duration_min IS o.duration_min) ORDER BY o.id''').fetchall()
            for (old,) in gone:
                nid += 1; carry('workouts', 'id=?', (old,), set_={'id': nid})
                for t in ('workout_stats', 'workout_events', 'workout_meta', 'workout_zones'):
                    if is_table(t + '_old'): carry(t, 'workout_id=?', (old,), set_={'workout_id': nid})
            if gone: log('apple:', len(gone), 'workouts the vault held are not in this export; kept')
        kept = {}
        if is_table('correlations_old'):
            nid = (con.execute('SELECT max(id) FROM correlations').fetchone()[0] or 0)
            for (old,) in con.execute('SELECT o.id FROM correlations_old o WHERE NOT EXISTS (SELECT 1 FROM correlations n WHERE n.type IS o.type AND n.start_utc IS o.start_utc) ORDER BY o.id').fetchall():
                nid += 1; carry('correlations', 'id=?', (old,), set_={'id': nid})
        for t, key in (('ecg', 'file'), ('route_points', 'route_file'), ('activity_summaries', 'date')):
            if is_table(t + '_old'): kept[t] = carry(t, f'"{key}" NOT IN (SELECT "{key}" FROM "{t}" WHERE "{key}" IS NOT NULL)', fresh_id=(t == 'ecg'))[1]
        if any(kept.values()): log('apple: kept from the vault,', ', '.join(f'{n} rows of {t}' for t, n in kept.items() if n))
        for t in APPLE_TABLES: drop(t + '_old')
    # a record kept earlier that this export holds again is back in records
    back = con.execute(f'SELECT o.id FROM records_earlier o WHERE EXISTS (SELECT 1 FROM records n WHERE {SAME_RECORD})').fetchall()
    con.executemany('DELETE FROM records_earlier_beats WHERE earlier_id=?', back); con.executemany('DELETE FROM records_earlier WHERE id=?', back)
    con.execute('DROP INDEX ix_rec_ident')

def load_apple():
    """The Apple Health export given to this build, loaded whole: every export holds the whole history. What the vault held and the export does
    not is kept (keep_from_earlier_export), so no earlier export is needed."""
    for path in given('VAULT_GIVEN_APPLE'): load_export(path)   # oldest first

def load_export(path):
    load_tables(); earlier_table()
    X = originals.Given(path, 'export.xml')
    if os.path.isfile(path): sha, size = sha_file(path), os.path.getsize(path)
    else:
        import hashlib
        with X.open('export.xml', binary=True) as f: b = f.read()
        sha, size = hashlib.sha256(b).hexdigest(), len(b); del b
    latest = con.execute("SELECT sha256 FROM loads WHERE kind='apple' ORDER BY id DESC LIMIT 1").fetchone()
    if latest and latest[0] == sha and is_table('records'): log('apple: this export is the one the vault already holds; nothing to do'); return
    before = con.execute("SELECT value FROM _about WHERE key='apple_export_date'").fetchone() or con.execute("SELECT substr(value,1,10) FROM _about WHERE key='built'").fetchone()
    with X.open('export.xml', binary=True) as f: made = re.search(rb'<ExportDate value="(\d{4}-\d{2}-\d{2})', f.read(200_000))
    if made and before and before[0] and is_table('records') and made.group(1).decode() < before[0] and con.execute('SELECT 1 FROM records LIMIT 1').fetchone():
        # an older export would put the vault back in time; loaders/intake.py says so to the person before it gets here
        log(f'apple: this export was made on {made.group(1).decode()}, before the one the vault holds ({before[0]}); left out'); return
    had = is_table('records'); known = (con.execute('SELECT max(start_utc) FROM records').fetchone()[0] if had else None)
    set_aside(APPLE_TABLES); drop('daily_quantity', 'blood_pressure', 'sleep_stages')
    load = new_load('apple', os.path.basename(os.path.normpath(path)), size, sha); export_date = None
    con.executescript('''
    CREATE TABLE records (id INTEGER PRIMARY KEY, type TEXT, source TEXT, source_version TEXT, device TEXT, unit TEXT,
      value REAL, value_text TEXT, start TEXT, end TEXT, tz TEXT, start_utc INTEGER, end_utc INTEGER, created TEXT, corr_id INTEGER);
    CREATE TABLE record_meta (record_id INTEGER, key TEXT, value TEXT);
    CREATE TABLE hrv_beats (record_id INTEGER, time TEXT, bpm REAL);
    CREATE TABLE correlations (id INTEGER PRIMARY KEY, type TEXT, source TEXT, start TEXT, end TEXT, tz TEXT, start_utc INTEGER);
    CREATE TABLE workouts (id INTEGER PRIMARY KEY, activity TEXT, source TEXT, device TEXT, duration_min REAL, start TEXT, end TEXT, tz TEXT, start_utc INTEGER, route_file TEXT);
    CREATE TABLE workout_stats (workout_id INTEGER, type TEXT, unit TEXT, sum REAL, average REAL, minimum REAL, maximum REAL);
    CREATE TABLE workout_events (workout_id INTEGER, type TEXT, start TEXT, duration_min REAL);
    CREATE TABLE workout_meta (workout_id INTEGER, key TEXT, value TEXT);
    CREATE TABLE workout_zones (workout_id INTEGER, zone_type TEXT, zone_source TEXT, unit TEXT, zone_index INTEGER, minimum REAL, maximum REAL, duration_min REAL);
    CREATE TABLE activity_summaries (date TEXT PRIMARY KEY, energy REAL, energy_goal REAL, move_min REAL, move_min_goal REAL, exercise_min REAL, exercise_goal REAL, stand_hours REAL, stand_goal REAL);
    ''')
    if is_table('me'): con.execute('DROP TABLE me')
    con.execute(FACTS); con.execute('DELETE FROM profile_facts WHERE key LIKE ?', (APPLE_FACT + '%',))
    rec_rows, meta_rows, beat_rows = [], [], []
    rid = 0; corr = None; wk = None; cur = None; n_corr = 0; n_wk = 0
    def flush():
        con.executemany('INSERT INTO records VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)', rec_rows); rec_rows.clear()
        con.executemany('INSERT INTO record_meta VALUES (?,?,?)', meta_rows); meta_rows.clear()
        con.executemany('INSERT INTO hrv_beats VALUES (?,?,?)', beat_rows); beat_rows.clear()
    stack = []; root = None; zg = None; zi = 0
    for ev, el in ET.iterparse(X.open('export.xml', binary=True), events=('start', 'end')):
        tag = el.tag
        if root is None: root = el
        if ev == 'start':
            stack.append(tag)
            a = el.attrib
            if tag == 'Record':
                rid += 1; cur = rid
                s, tz, su = ts(a.get('startDate')); e, _, eu = ts(a.get('endDate'))
                v = a.get('value'); vn = None
                try: vn = float(v)
                except (TypeError, ValueError): pass
                rec_rows.append((rid, strip(a.get('type')), a.get('sourceName'), a.get('sourceVersion'), device(a.get('device')), a.get('unit'),
                                 vn, None if vn is not None else strip(v), s, e, tz, su, eu, (a.get('creationDate') or '')[:19] or None, corr))
            elif tag == 'Correlation':
                n_corr += 1; corr = n_corr; s, tz, su = ts(a.get('startDate')); e, _, _ = ts(a.get('endDate'))
                con.execute('INSERT INTO correlations VALUES (?,?,?,?,?,?,?)', (corr, strip(a.get('type')), a.get('sourceName'), s, e, tz, su))
            elif tag == 'Workout':
                n_wk += 1; wk = n_wk; s, tz, su = ts(a.get('startDate')); e, _, _ = ts(a.get('endDate'))
                d = a.get('duration'); d = float(d) if d else None
                if d is not None and a.get('durationUnit') == 's': d /= 60
                con.execute('INSERT INTO workouts VALUES (?,?,?,?,?,?,?,?,?,?)', (wk, strip(a.get('workoutActivityType')), a.get('sourceName'), device(a.get('device')), d, s, e, tz, su, None))
            elif tag == 'MetadataEntry':
                parent = stack[-2] if len(stack) > 1 else None
                if parent == 'Record' and cur: meta_rows.append((cur, a.get('key'), a.get('value')))
                elif parent == 'Workout' and wk: con.execute('INSERT INTO workout_meta VALUES (?,?,?)', (wk, a.get('key'), a.get('value')))
            elif tag == 'InstantaneousBeatsPerMinute' and cur:
                try: beat_rows.append((cur, a.get('time'), float(a.get('bpm'))))
                except (TypeError, ValueError): pass
            elif tag == 'WorkoutStatistics' and wk:
                f = lambda k: float(a[k]) if a.get(k) else None
                con.execute('INSERT INTO workout_stats VALUES (?,?,?,?,?,?,?)', (wk, strip(a.get('type')), a.get('unit'), f('sum'), f('average'), f('minimum'), f('maximum')))
            elif tag == 'WorkoutEvent' and wk:
                d = a.get('duration'); d = float(d) if d else None
                if d is not None and a.get('durationUnit') == 's': d /= 60
                con.execute('INSERT INTO workout_events VALUES (?,?,?,?)', (wk, (a.get('type') or '').replace('HKWorkoutEventType', ''), (a.get('date') or '')[:19], d))
            elif tag == 'WorkoutZoneGroup' and wk:
                zg = (strip(a.get('type')), a.get('source'), a.get('unit')); zi = 0
            elif tag == 'WorkoutZone' and wk and zg:
                zi += 1; f = lambda k: float(a[k]) if a.get(k) else None
                d = f('duration'); d = d / 60 if d is not None and a.get('durationUnit') == 's' else d
                con.execute('INSERT INTO workout_zones VALUES (?,?,?,?,?,?,?,?)', (wk, zg[0], zg[1], zg[2], zi, f('minimum'), f('maximum'), d))
            elif tag == 'FileReference' and wk and 'WorkoutRoute' in stack:
                con.execute('UPDATE workouts SET route_file=? WHERE id=?', (os.path.basename(a.get('path', '')), wk))
            elif tag == 'ActivitySummary':
                f = lambda k: float(a[k]) if a.get(k) else None
                con.execute('INSERT OR REPLACE INTO activity_summaries VALUES (?,?,?,?,?,?,?,?,?)', (a.get('dateComponents'), f('activeEnergyBurned'), f('activeEnergyBurnedGoal'), f('appleMoveTime'), f('appleMoveTimeGoal'), f('appleExerciseTime'), f('appleExerciseTimeGoal'), f('appleStandHours'), f('appleStandHoursGoal')))
            elif tag == 'ExportDate': export_date = (a.get('value') or '')[:10] or None
            elif tag == 'Me':
                for k, v in a.items():
                    k = k.replace('HKCharacteristicTypeIdentifier', '')
                    con.execute('INSERT OR REPLACE INTO profile_facts (key, value, basis, source, label, section) VALUES (?,?,?,?,?,?)',
                                (APPLE_FACT + k, strip(v.replace('HKBiologicalSex', '').replace('HKBloodType', '').replace('HKFitzpatrickSkinType', '')), 'device', 'Apple Health profile', k, 'apple_health'))
        else:
            stack.pop()
            if tag == 'Record': cur = None
            elif tag == 'Correlation': corr = None
            elif tag == 'Workout': wk = None
            if len(stack) == 1: root.clear()   # free each finished top-level element
            if len(rec_rows) >= 50000: flush(); log('records', rid)
    flush()
    log('records done', rid, 'correlations', n_corr, 'workouts', n_wk)
    # ECG
    con.execute('CREATE TABLE ecg (id INTEGER PRIMARY KEY, file TEXT, recorded TEXT, classification TEXT, symptoms TEXT, software TEXT, device TEXT, sample_rate_hz REAL, lead TEXT, unit TEXT, n_samples INTEGER, samples BLOB)')
    ecgs = X.names('electrocardiograms/*.csv')   # none for someone who never recorded one
    for i, p in enumerate(ecgs, 1):
        m = {}; vals = []
        for line in X.open(p, encoding='utf-8-sig'):
            line = line.strip()
            if not line: continue
            parts = [x.strip().strip('"') for x in line.split(',', 1)]
            try: vals.append(float(parts[0])); continue
            except ValueError: pass
            if len(parts) == 2: m[parts[0]] = parts[1]
        rate = re.match(r'([\d.]+)', m.get('Sample Rate', '') or '')
        con.execute('INSERT INTO ecg VALUES (?,?,?,?,?,?,?,?,?,?,?,?)', (i, os.path.basename(p), m.get('Recorded Date'), m.get('Classification'), m.get('Symptoms'), m.get('Software Version'), m.get('Device'),
                    float(rate.group(1)) if rate else None, m.get('Lead'), m.get('Unit'), len(vals), zlib.compress(struct.pack('<%df' % len(vals), *vals))))
    log('ecg', len(ecgs))
    load_apple_routes(X)
    con.executescript('''
    CREATE INDEX ix_rec_type_start ON records(type, start);
    CREATE INDEX ix_meta_rec ON record_meta(record_id);
    CREATE INDEX ix_beats_rec ON hrv_beats(record_id);
    CREATE VIEW daily_quantity AS
      SELECT type, substr(start,1,10) AS day, unit, count(*) AS n, sum(value) AS total, avg(value) AS mean, min(value) AS min, max(value) AS max
      FROM records WHERE value IS NOT NULL AND corr_id IS NULL GROUP BY type, day, unit;
    ''')
    con.execute(VIEW_BLOOD_PRESSURE); con.execute(VIEW_SLEEP_STAGES)   # defined with the universal-time stage, below
    meta('apple_records', rid); meta('apple_export_date', export_date or dt.date.today().isoformat())
    new = f'''FROM records n WHERE NOT EXISTS (SELECT 1 FROM records_old o WHERE {SAME_RECORD})''' if had else 'FROM records n'
    keep_index = had and con.execute('CREATE INDEX ix_rec_ident_old0 ON records_old(type, start_utc, end_utc)')
    first, last, added = con.execute(f'SELECT min(substr(n.start,1,10)), max(substr(n.start,1,10)), count(*) {new}').fetchone()
    if had: con.execute('DROP INDEX ix_rec_ident_old0')
    keep_from_earlier_export(load, before[0] if before else None)
    end_load(load, first, last, added or 1)   # an export that only takes records away is still a load
    load_apple_earlier()

def load_apple_routes(X):
    """GPS routes of workouts: every point of every route file, with every field a point has. v_acc is the altitude's accuracy in metres;
    -1 means the watch had no altitude for that point, and its ele is then 0. Read from the export given to this build."""
    drop('route_points')
    con.execute('CREATE TABLE route_points (route_file TEXT, time TEXT, lat REAL, lon REAL, ele REAL, speed REAL, course REAL, h_acc REAL, v_acc REAL)')
    files = ((os.path.basename(n), X.open(n).read()) for n in X.names('workout-routes/*.gpx'))   # none for an export where no workout recorded a route
    g = lambda t, s: (lambda m: float(m.group(1)) if m else None)(re.search(r'<%s>([-\d.]+)</%s>' % (t, t), s))
    n = k = 0; other = collections.Counter()
    for name, txt in files:
        rows = []; k += 1
        for m in re.finditer(r'<trkpt ([^>]*)>(.*?)</trkpt>', txt, re.S):
            at = dict(re.findall(r'(\w+)="([^"]*)"', m.group(1))); body = m.group(2)
            other.update(set(re.findall(r'<(\w+)>', body)) - {'ele', 'time', 'extensions', 'speed', 'course', 'hAcc', 'vAcc'}); other.update(set(at) - {'lat', 'lon'})
            tm = re.search(r'<time>([^<]+)</time>', body)
            rows.append((name, tm.group(1) if tm else None, float(at['lat']), float(at['lon']), g('ele', body), g('speed', body), g('course', body), g('hAcc', body), g('vAcc', body)))
        con.executemany('INSERT INTO route_points VALUES (?,?,?,?,?,?,?,?,?)', rows); n += len(rows)
    con.execute('CREATE INDEX ix_route ON route_points(route_file, time)')
    log('route points', n, 'in', k, 'files' + (f'; fields not loaded: {dict(other)}' if other else ''))

def load_apple_earlier():
    """Records only an earlier export held, kept by hand as small export-format files before the vault kept such records itself
    (sources.json's apple_health_earlier). A file already in records_earlier is not read again, and nothing here is ever dropped."""
    earlier_table()
    for p in sorted(glob.glob(os.path.join(AH_EARLIER, '*.xml'))) if AH_EARLIER else []:   # most people have no earlier export
        if con.execute('SELECT 1 FROM records_earlier WHERE file=? LIMIT 1', (os.path.basename(p),)).fetchone(): continue
        rows = []
        for el in ET.parse(p).getroot().iter('Record'):
            a = el.attrib; s, tz, su = ts(a.get('startDate')); e, _, eu = ts(a.get('endDate'))
            v = a.get('value'); vn = None
            try: vn = float(v)
            except (TypeError, ValueError): pass
            m = {x.get('key'): x.get('value') for x in el.iter('MetadataEntry')}
            rows.append((strip(a.get('type')), a.get('sourceName'), a.get('sourceVersion'), device(a.get('device')), a.get('unit'), vn, None if vn is not None else strip(v),
                         s, e, tz, su, eu, (a.get('creationDate') or '')[:19] or None, json.dumps(m, ensure_ascii=False) if m else None, os.path.basename(p)))
        con.executemany('INSERT INTO records_earlier (type,source,source_version,device,unit,value,value_text,start,end,tz,start_utc,end_utc,created,meta,file) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)', rows)
        log('apple earlier', os.path.basename(p), len(rows), 'records')

# ---------------------------------------------------------------- CPAP (ResMed SD card)
def edf_head(b):
    h = b[:256]; ns = int(h[252:256]); nrec = int(h[236:244]); drec = float(h[244:252]); start = h[168:184].decode()
    def f(o, w, n): return [b[o + i * w:o + (i + 1) * w].decode('latin1').strip() for i in range(n)]
    o = 256; lab = f(o, 16, ns); o += 96 * ns; dim = f(o, 8, ns); o += 8 * ns
    pmin = [float(x) for x in f(o, 8, ns)]; o += 8 * ns; pmax = [float(x) for x in f(o, 8, ns)]; o += 8 * ns
    dmin = [float(x) for x in f(o, 8, ns)]; o += 8 * ns; dmax = [float(x) for x in f(o, 8, ns)]; o += 8 * ns
    o += 80 * ns; spr = [int(x) for x in f(o, 8, ns)]; o += 8 * ns; o += 32 * ns
    return dict(ns=ns, nrec=nrec, drec=drec, t=dt.datetime.strptime(start, '%d.%m.%y%H.%M.%S'), lab=lab, dim=dim, pmin=pmin, pmax=pmax, dmin=dmin, dmax=dmax, spr=spr, o=o)
def edf_digital(b, h):
    """Per signal: list of raw int16 samples, record by record."""
    out = [[] for _ in range(h['ns'])]; o = h['o']; rec = sum(h['spr']) * 2
    n = min(h['nrec'], (len(b) - o) // rec) if rec else 0
    for r in range(n):
        for i in range(h['ns']):
            c = h['spr'][i]; out[i].extend(struct.unpack_from('<%dh' % c, b, o)); o += 2 * c
    return out, n
def gain(h, i):
    g = (h['pmax'][i] - h['pmin'][i]) / (h['dmax'][i] - h['dmin'][i]) if h['dmax'][i] != h['dmin'][i] else 1.0
    return g, h['pmin'][i] - h['dmin'][i] * g
TAL = re.compile(r'\+(\d+(?:\.\d+)?)(?:\x15(\d+(?:\.\d+)?))?\x14([^\x14\x00]*)\x14')

def str_rows(path):
    """STR.edf: one record per day. Returns (date, signal, unit, idx, value) for every summary and setting signal."""
    b = open(path, 'rb').read(); h = edf_head(b); sig, nr = edf_digital(b, h); rows = []
    for i, l in enumerate(h['lab']):
        if l.startswith('Crc'): continue
        g, off = gain(h, i); c = h['spr'][i]
        for r in range(nr):
            date = (h['t'] + dt.timedelta(days=r)).strftime('%Y-%m-%d')
            for j in range(c):
                rows.append((date, l, h['dim'][i], j, sig[i][r * c + j] * g + off))
    return rows

# ---- what has been loaded. A person's exports are read once, when they are given; the vault then holds them and the originals are only a backup.
def load_tables():
    con.execute('CREATE TABLE IF NOT EXISTS loads (id INTEGER PRIMARY KEY, kind TEXT, name TEXT, bytes INTEGER, sha256 TEXT, loaded TEXT, first TEXT, last TEXT, added INTEGER)')
    con.execute('CREATE TABLE IF NOT EXISTS loaded_files (kind TEXT, path TEXT, bytes INTEGER, load_id INTEGER, PRIMARY KEY (kind, path))')
def seen(kind, path):
    """The size of a file of an export when it was loaded, or None for one never loaded."""
    r = con.execute('SELECT bytes FROM loaded_files WHERE kind=? AND path=?', (kind, path)).fetchone(); return r[0] if r else None
def new_load(kind, name, size, sha):
    """A load's row, written before its files so that they can name it; a load that adds nothing is forgotten again (see end_load)."""
    return con.execute('INSERT INTO loads (kind, name, bytes, sha256, loaded) VALUES (?,?,?,?,?)', (kind, name, size, sha, dt.datetime.now().isoformat(timespec='seconds'))).lastrowid
def end_load(load, first, last, added):
    if not added: con.execute('DELETE FROM loads WHERE id=?', (load,)); return
    con.execute('UPDATE loads SET first=?, last=?, added=? WHERE id=?', (first, last, added, load))
def backfill_loads():
    """A vault built before loads were recorded is given its load table from what it holds: one load for each export in it, dated when the
    vault was built, and the size of every session file of the CPAP card from the manifest of the zip of originals, when that is beside the
    record. With the sizes known, the next copy of the card is read only for what is new; without them, a file the vault already holds is
    read again in place of the one it has."""
    if con.execute('SELECT 1 FROM loads LIMIT 1').fetchone(): return
    about = dict(con.execute('SELECT key, value FROM _about')) if is_table('_about') else {}
    built = about.get('built'); span = lambda t, c: con.execute(f'SELECT min(substr("{c}",1,10)), max(substr("{c}",1,10)), count(*) FROM "{t}"').fetchone()
    def put(kind, name, first, last, n):
        return con.execute('INSERT INTO loads (kind, name, loaded, first, last, added) VALUES (?,?,?,?,?,?)', (kind, name, built, first, last, n)).lastrowid
    if is_table('records') and con.execute('SELECT 1 FROM records LIMIT 1').fetchone():
        name = os.path.basename(about.get('apple_export') or '') or None; put('apple', name, *span('records', 'start'))
        day = re.search(r'(\d{4}-\d{2}-\d{2})', name or '')
        if 'apple_export_date' not in about and day: meta('apple_export_date', day.group(1))
    if is_table('cpap_sessions') and con.execute('SELECT 1 FROM cpap_sessions LIMIT 1').fetchone():
        if 'file' in cols_of('cpap_str'):   # the latest copy of the daily summary takes the name every copy has now: STR-<its last day>.edf
            last = con.execute("SELECT max(date) FROM cpap_str WHERE file='STR.edf'").fetchone()[0]
            if last: con.execute("UPDATE cpap_str SET file=? WHERE file='STR.edf'", (f'STR-{last}.edf',))
        load = put('cpap', os.path.basename(about.get('cpap_card') or '') or None, *span('cpap_sessions', 'night'))
        mp = os.path.join(REC, 'originals-manifest.json')
        if os.path.exists(mp):
            files = [(e['path'][len('cpap/card/'):], e['bytes']) for e in json.load(open(mp, encoding='utf-8')).get('entries', [])
                     if e['path'].startswith('cpap/card/DATALOG/') and e['path'].endswith('.edf') and not e.get('as')]
            have = {r[0] for r in con.execute('SELECT file FROM cpap_sessions UNION SELECT session_file FROM cpap_events')}
            con.executemany('INSERT OR IGNORE INTO loaded_files VALUES (?,?,?,?)', [('cpap', rel, b, load) for rel, b in files if os.path.basename(rel) in have])
    if is_table('fit_samples') and con.execute('SELECT 1 FROM fit_samples LIMIT 1').fetchone():
        put('fit', os.path.basename(about.get('fit_export') or '') or None, *span('fit_samples', 'start'))
    log('loads: this vault was built before loads were recorded;', con.execute('SELECT count(*) FROM loads').fetchone()[0], 'written from what it holds,',
        con.execute('SELECT count(*) FROM loaded_files').fetchone()[0], 'card files with their size')

def given(key):
    """The files given to this build for one kind of export (VAULT_GIVEN_CPAP and the like, a JSON list set by loaders/intake.py), oldest
    first. One that is not there stops the build: skipping it would report it as read."""
    paths = json.loads(os.environ.get(key) or '[]')
    for p in paths:
        if not os.path.exists(p): raise SystemExit(f'{key}: {p} is not there')
    return paths
def sha_file(path):
    import hashlib
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        for b in iter(lambda: f.read(1 << 20), b''): h.update(b)
    return h.hexdigest()

# ---- the CPAP card. Every copy of the card adds what the vault lacks: session files by their name and size, the daily summary day by day,
# settings files by their content. Nothing of an earlier copy needs to be on disk.
PLDCOLS = ['MaskPress', 'Press', 'EprPress', 'Leak', 'RespRate', 'TidVol', 'MinVent', 'Snore', 'FlowLim']
STR_NAME = re.compile(r'STR-(\d{4}-\d{2}-\d{2})\.edf$')
def cpap_tables():
    con.executescript(f"""
    CREATE TABLE IF NOT EXISTS cpap_sessions (id INTEGER PRIMARY KEY, night TEXT, file TEXT, kind TEXT, start TEXT, duration_s REAL);
    CREATE TABLE IF NOT EXISTS cpap_pld (session_id INTEGER, t REAL, time TEXT, {', '.join(c + ' REAL' for c in PLDCOLS)});
    CREATE TABLE IF NOT EXISTS cpap_waveforms (session_id INTEGER, signal TEXT, unit TEXT, start TEXT, rate_hz REAL, n INTEGER, gain REAL, offset REAL, data BLOB);
    CREATE TABLE IF NOT EXISTS cpap_events (night TEXT, session_file TEXT, time TEXT, onset_s REAL, duration_s REAL, type TEXT);
    CREATE TABLE IF NOT EXISTS cpap_str (date TEXT, signal TEXT, unit TEXT, idx INTEGER, value REAL, file TEXT);
    CREATE TABLE IF NOT EXISTS cpap_files (path TEXT PRIMARY KEY, kind TEXT, bytes INTEGER, text TEXT, data BLOB);
    CREATE INDEX IF NOT EXISTS ix_pld ON cpap_pld(session_id, t);
    CREATE INDEX IF NOT EXISTS ix_cev ON cpap_events(night, type);
    CREATE INDEX IF NOT EXISTS ix_str ON cpap_str(date, signal);
    CREATE INDEX IF NOT EXISTS ix_csess_file ON cpap_sessions(file);
    CREATE INDEX IF NOT EXISTS ix_cwave ON cpap_waveforms(session_id);
    CREATE INDEX IF NOT EXISTS ix_cev_file ON cpap_events(session_file);
    DROP VIEW IF EXISTS cpap_nights;
    CREATE VIEW cpap_nights AS
      SELECT s.night, round(sum(s.duration_s)/60.0) AS mask_minutes, count(*) AS sessions,
        (SELECT count(*) FROM cpap_events e WHERE e.night=s.night AND e.type='Central Apnea') AS central,
        (SELECT count(*) FROM cpap_events e WHERE e.night=s.night AND e.type='Obstructive Apnea') AS obstructive,
        (SELECT count(*) FROM cpap_events e WHERE e.night=s.night AND e.type='Hypopnea') AS hypopnea,
        (SELECT count(*) FROM cpap_events e WHERE e.night=s.night AND e.type='Apnea') AS apnea_unclassified
      FROM cpap_sessions s WHERE s.kind='PLD' GROUP BY s.night;
    """)
    if 'file' not in cols_of('cpap_str'):   # a vault from before copies of the summary were told apart
        con.execute('ALTER TABLE cpap_str ADD COLUMN file TEXT'); con.execute("UPDATE cpap_str SET file='STR.edf'")

def copy_last(file):
    """The last day a copy of the daily summary reached: its name says so (STR-<day>.edf), and for a vault built before copies were named
    by their last day, the rows it gave do."""
    m = STR_NAME.search(file or '')
    return m.group(1) if m else (con.execute('SELECT max(date) FROM cpap_str WHERE file=?', (file,)).fetchone()[0] or '')

def add_summary(path):
    """One copy of STR.edf, day by day. A day the vault lacks is added; a day it has is replaced when this copy is the later one, since a
    copy's last day was still in progress when the card was read. For the same reason a copy that is not the latest never adds its own last day.
    Returns (the name the copy is known by, the days added or replaced)."""
    rows = str_rows(path); last = max(r[0] for r in rows); name = f'STR-{last}.edf'
    have = dict(con.execute('SELECT date, file FROM cpap_str GROUP BY date'))
    lasts = {f: copy_last(f) for f in set(have.values())}; newest = max(lasts.values(), default='')
    take = set()
    for day in {r[0] for r in rows}:
        if day not in have: ok = not (day == last and last < newest)
        else: ok = last > lasts[have[day]]
        if ok: take.add(day)
    if take:
        con.executemany('DELETE FROM cpap_str WHERE date=?', [(d,) for d in take if d in have])
        con.executemany('INSERT INTO cpap_str (date, signal, unit, idx, value, file) VALUES (?,?,?,?,?,?)', [r + (name,) for r in rows if r[0] in take])
    for f, l in lasts.items():   # a copy this one is later than: the last day it gave was still in progress, and it is no longer the latest word
        if l < last: con.execute('DELETE FROM cpap_str WHERE file=? AND date=?', (f, l))
    log('cpap summary', os.path.basename(path), 'to', last, '-', len(take), 'days added or replaced')
    return name, sorted(take)

def add_file(rel, b, copy_day, newest_day):
    """A settings or identification file, by its content. One that differs from the vault's takes its place when this copy is the later one, and
    the one it replaces is kept under cpap-earlier/SETTINGS-<last day of the copy it came from>/; from an older copy it goes straight there."""
    try: txt = b.decode('ascii')
    except UnicodeDecodeError: txt = None
    kind = 'identification' if 'Identification' in rel else 'log' if rel.endswith('.log') else 'checksum' if rel.endswith('.crc') else 'settings'
    row = (kind, len(b), txt, None if txt is not None else b)
    old = con.execute('SELECT kind, bytes, text, data FROM cpap_files WHERE path=?', (rel,)).fetchone()
    if old == row: return 0
    aside = lambda day: f'cpap-earlier/SETTINGS-{day}/{os.path.basename(rel)}'
    if old and copy_day < newest_day:   # an older copy's version of a file the vault has from a newer one
        return con.execute('INSERT OR IGNORE INTO cpap_files VALUES (?,?,?,?,?)', (aside(copy_day), *row)).rowcount
    if old: con.execute('INSERT OR REPLACE INTO cpap_files VALUES (?,?,?,?,?)', (aside(newest_day), *old))
    con.execute('INSERT OR REPLACE INTO cpap_files VALUES (?,?,?,?,?)', (rel, *row)); return 1

def drop_session_file(name):
    for (i,) in con.execute('SELECT id FROM cpap_sessions WHERE file=?', (name,)).fetchall():
        con.execute('DELETE FROM cpap_pld WHERE session_id=?', (i,)); con.execute('DELETE FROM cpap_waveforms WHERE session_id=?', (i,))
    con.execute('DELETE FROM cpap_sessions WHERE file=?', (name,)); con.execute('DELETE FROM cpap_events WHERE session_file=?', (name,))

def add_session_file(p, night, sid):
    """One file of a night: events (EVE, CSL), the detail every 2 seconds (PLD), or raw samples (BRP flow and pressure, SAD oximetry).
    Returns the next free session id. A file whose header cannot be read stops the load by name."""
    kind = p[-7:-4]; b = open(p, 'rb').read(); name = os.path.basename(p)
    try: h = edf_head(b)
    except (ValueError, IndexError, UnicodeDecodeError) as e: raise SystemExit(f'cpap: {name} cannot be read as a session file ({e}). Nothing was loaded from this card.')
    if kind == 'EVE' or kind == 'CSL':
        txt = b[h['o']:].decode('latin1')
        rows = [(night, name, (h['t'] + dt.timedelta(seconds=float(m.group(1)))).strftime('%Y-%m-%d %H:%M:%S'), float(m.group(1)), float(m.group(2) or 0), m.group(3).strip())
                for m in TAL.finditer(txt) if m.group(3).strip()]
        con.executemany('INSERT INTO cpap_events (night, session_file, time, onset_s, duration_s, type) VALUES (?,?,?,?,?,?)', rows); return sid
    dur = h['nrec'] * h['drec']
    con.execute('INSERT INTO cpap_sessions (id, night, file, kind, start, duration_s) VALUES (?,?,?,?,?,?)', (sid, night, name, kind, h['t'].strftime('%Y-%m-%d %H:%M:%S'), dur))
    sig, nr = edf_digital(b, h)
    if kind == 'PLD':
        labs = [l.split('.')[0] for l in h['lab']]; spr = h['spr']; rate = spr[0] / h['drec'] if spr[0] else 0.5
        idx = {c: labs.index(c) for c in PLDCOLS if c in labs}
        n = min(len(sig[i]) for i in idx.values()) if idx else 0
        gs = {c: gain(h, i) for c, i in idx.items()}
        rows = []
        for j in range(n):
            t = j / rate
            rows.append((sid, t, (h['t'] + dt.timedelta(seconds=t)).strftime('%Y-%m-%d %H:%M:%S'), *[(sig[idx[c]][j] * gs[c][0] + gs[c][1]) if c in idx else None for c in PLDCOLS]))
        con.executemany(f'INSERT INTO cpap_pld (session_id, t, time, {", ".join(PLDCOLS)}) VALUES ({",".join("?" * (3 + len(PLDCOLS)))})', rows)
    else:  # BRP flow/pressure at 25 Hz, SAD oximetry at 1 Hz: stored as compressed raw samples
        for i, l in enumerate(h['lab']):
            if l.startswith('Crc') or not sig[i]: continue
            if kind == 'SAD' and max(sig[i]) * gain(h, i)[0] + gain(h, i)[1] <= 0: continue   # no oximeter attached: all samples invalid
            g, off = gain(h, i)
            con.execute('INSERT INTO cpap_waveforms (session_id, signal, unit, start, rate_hz, n, gain, offset, data) VALUES (?,?,?,?,?,?,?,?,?)',
                        (sid, l.split('.')[0], h['dim'][i], h['t'].strftime('%Y-%m-%d %H:%M:%S'), h['spr'][i] / h['drec'], len(sig[i]), g, off,
                         zlib.compress(struct.pack('<%dh' % len(sig[i]), *sig[i]), 6)))
    return sid + 1

def add_card(card):
    """One copy of the card. Session files the vault has under the same name and size are skipped; a file that has grown since (the card was
    copied while its session was still being written) is loaded again in place of the shorter one."""
    summary = os.path.join(card, 'STR.edf'); size = sum(os.path.getsize(os.path.join(r, f)) for r, _, fs in os.walk(card) for f in fs)
    load = new_load('cpap', os.path.basename(os.path.normpath(card)), size, sha_file(summary))
    newest = max((copy_last(r[0]) for r in con.execute('SELECT DISTINCT file FROM cpap_str').fetchall()), default='')   # before this copy
    sid = (con.execute('SELECT max(id) FROM cpap_sessions').fetchone()[0] or 0) + 1; nights = set(); added = 0
    root = os.path.join(card, 'DATALOG')
    held = {r[0] for r in con.execute('SELECT file FROM cpap_sessions UNION SELECT session_file FROM cpap_events')}   # session files the vault has rows from
    for k, day in enumerate(sorted(d for d in os.listdir(root) if os.path.isdir(os.path.join(root, d))) if os.path.isdir(root) else []):
        night = f'{day[:4]}-{day[4:6]}-{day[6:]}'
        for p in sorted(glob.glob(os.path.join(root, day, '*.edf'))):
            rel = f'DATALOG/{day}/{os.path.basename(p)}'; b = os.path.getsize(p); had = seen('cpap', rel)
            if had is not None and b <= had: continue   # the same file, or a shorter one from a copy made while its session was still being written
            if had is not None: drop_session_file(os.path.basename(p)); log('cpap', rel, 'has grown from', had, 'to', b, 'bytes: loaded again')
            elif os.path.basename(p) in held: drop_session_file(os.path.basename(p))   # in the vault from before sizes were kept: read again in its place
            sid = add_session_file(p, night, sid)
            con.execute('INSERT OR REPLACE INTO loaded_files VALUES (?,?,?,?)', ('cpap', rel, b, load)); nights.add(night); added += 1
        if k % 50 == 0: log('cpap', night)
    name, days = add_summary(summary); added += len(days)
    for p in sorted(glob.glob(os.path.join(card, '*.tgt')) + glob.glob(os.path.join(card, 'SETTINGS', '*'))):   # device identity, settings history and logs: small files kept whole
        added += add_file(os.path.relpath(p, card), open(p, 'rb').read(), copy_last(name), newest)
    span = sorted(nights) or days
    end_load(load, span[0] if span else None, span[-1] if span else None, added)
    log('cpap card', card, '-', len(nights), 'nights with new files,', len(days), 'days of summary')

def add_summary_copies(folder):
    """Copies of the daily summary kept from earlier readings of a card (STR*.edf), with the settings files kept beside them (SETTINGS-<date>/)."""
    for p in sorted(glob.glob(os.path.join(folder, 'STR*.edf'))):
        load = new_load('cpap_earlier', os.path.basename(p), os.path.getsize(p), sha_file(p)); name, days = add_summary(p)
        end_load(load, days[0] if days else None, days[-1] if days else None, len(days))
    for p in sorted(glob.glob(os.path.join(folder, 'SETTINGS-*', '*'))):
        b = open(p, 'rb').read(); rel = 'cpap-earlier/' + '/'.join(p.split(os.sep)[-2:])
        try: txt = b.decode('ascii')
        except UnicodeDecodeError: txt = None
        kind = 'log' if rel.endswith('.log') else 'checksum' if rel.endswith('.crc') else 'settings'
        con.execute('INSERT OR IGNORE INTO cpap_files VALUES (?,?,?,?,?)', (rel, kind, len(b), txt, None if txt is not None else b))

def load_cpap():
    load_tables(); cpap_tables()
    for card in given('VAULT_GIVEN_CPAP'): add_card(card)
    for folder in given('VAULT_GIVEN_CPAP_EARLIER'): add_summary_copies(folder)

# ---- scans. A folder of DICOM files given to intake is kept in the person's originals (the files are read again for previews and the 3D
# viewer); its files' headers are listed in dicom_files, adding to what the vault lists and never taking away
DICOM_COLS = '(path TEXT PRIMARY KEY, study TEXT, series TEXT, series_number TEXT, instance INTEGER, date TEXT, modality TEXT, body_part TEXT, rows INTEGER, cols INTEGER, pixel_spacing TEXT, slice_thickness TEXT, frames TEXT, transfer_syntax TEXT)'
SKIP_FILES = ('.json', '.txt', '.html', '.exe', '.dll', '.ini', '.xml', '.pdf', '.jpg', '.png', '.zip', '.msi')
def add_scan_folder(top):
    """Every DICOM file under a folder, listed by its path inside the person's folder. Returns (files added, first date, last date)."""
    sys.path.insert(0, os.path.join(HD, 'pipeline', 'img')); import dcmscan
    added = 0; dates = []
    for root, dirs, files in os.walk(top):
        dirs[:] = sorted(x for x in dirs if not x.startswith('.'))   # never enter .meta (viewer link)
        for f in sorted(files):
            if f.startswith('.') or f.lower().endswith(SKIP_FILES): continue
            p = os.path.join(root, f)
            try: r = dcmscan.parse(p)
            except Exception: continue
            if not r.get('mod') and not r.get('rows'): continue
            try: inst = int(r.get('inst') or 0)
            except ValueError: inst = None
            cur = con.execute('INSERT OR IGNORE INTO dicom_files VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)', (os.path.relpath(p, ME), r.get('study'), r.get('series'), r.get('snum'), inst, r.get('date'), r.get('mod'),
                              r.get('body'), r.get('rows'), r.get('cols'), r.get('ps'), r.get('thick'), str(r.get('frames') or ''), r.get('ts')))
            added += cur.rowcount
            if cur.rowcount and r.get('date'): dates.append(r['date'])
    d = lambda x: f'{x[:4]}-{x[4:6]}-{x[6:8]}' if x else None
    return added, d(min(dates) if dates else None), d(max(dates) if dates else None)

def load_scans():
    load_tables(); had = is_table('dicom_files')
    con.execute('CREATE TABLE IF NOT EXISTS dicom_files ' + DICOM_COLS)
    folders = given('VAULT_GIVEN_SCANS')
    if not had:   # a vault from before scans were loaded this way: the scan folders its record names, read once
        folders = [os.path.join(HOME, t) for t in SRC.get('scan_folders', []) + [x for x, _ in originals.scan_folders()]] + folders
    for top in folders:
        if not os.path.isdir(top): continue
        load = new_load('scans', os.path.basename(os.path.normpath(top)), None, None)
        n, first, last = add_scan_folder(top); end_load(load, first, last, n)
        log('scans', os.path.basename(os.path.normpath(top)), n, 'files added')
    con.execute('CREATE INDEX IF NOT EXISTS ix_dicom_date ON dicom_files(date, series_number)')

def load_cpap_earlier():   # the stage on its own: copies of the daily summary given without a card
    load_tables(); cpap_tables()
    for folder in given('VAULT_GIVEN_CPAP_EARLIER'): add_summary_copies(folder)

# ---------------------------------------------------------------- records built by the dashboard pipeline
def load_record():
    # what the person wrote, as the vault holds it: a note whose file has gone to the zip of originals is kept (see notes, below)
    held_notes = dict(con.execute('SELECT file, text FROM notes').fetchall()) if is_table('notes') else {}
    drop('results', 'lab_reports', 'timeline', 'labs', 'events', 'conditions', 'treatments', 'treatment_effects', 'symptoms', 'reported_lists', 'followups', 'to_confirm', 'profile', 'studies', 'serology', 'catecholamines', 'documents', 'notes',
         'imaging_studies', 'imaging_series', 'imaging_extras', 'dental', 'vault_notes', 'care_team', 'profile_devices', 'surgeries',
         'import_items', 'purchases', 'own_words', 'record_conflicts', 'record_corrections', 'orders', 'confirmed_conflicts')
    C = json.load(open(os.path.join(PIPE, 'core_built.json')))
    # facts about the person that no data source holds on its own (edited by hand in profile.json)
    con.execute(FACTS); con.execute('DELETE FROM profile_facts WHERE key NOT LIKE ?', (APPLE_FACT + '%',))
    con.execute('CREATE TABLE care_team (name TEXT, role TEXT, organization INTEGER, note TEXT, match TEXT, basis TEXT, source TEXT)')
    con.execute('CREATE TABLE profile_devices (name TEXT, detail TEXT, basis TEXT, source TEXT)')
    con.execute('CREATE TABLE surgeries (name TEXT, date TEXT, date_note TEXT, detail TEXT, by TEXT, "where" TEXT, basis TEXT, source TEXT, source_file TEXT)')
    pf = os.path.join(ME, 'profile.json')
    if os.path.exists(pf):
        P = json.load(open(pf, encoding='utf-8'))
        con.executemany('INSERT INTO profile_facts VALUES (?,?,?,?,?,?,?,?,?)', [(f['key'], f.get('value'), f.get('basis'), f.get('source'), f.get('source_file'), f.get('as_of'), f.get('note'), f.get('label'), f.get('section')) for f in P.get('facts', [])])
        con.executemany('INSERT INTO care_team VALUES (?,?,?,?,?,?,?)', [(c['name'], c.get('role'), 1 if c.get('organization') else 0, c.get('note'), json.dumps(c.get('match') or [], ensure_ascii=False), c.get('basis'), c.get('source')) for c in P.get('care_team', [])])
        con.executemany('INSERT INTO profile_devices VALUES (?,?,?,?)', [(d['name'], d.get('detail'), d.get('basis'), d.get('source')) for d in P.get('devices', [])])
        con.executemany('INSERT INTO surgeries VALUES (?,?,?,?,?,?,?,?,?)', [(x['name'], x.get('date'), x.get('date_note'), x.get('detail'), x.get('by'), x.get('where'), x.get('basis'), x.get('source'), x.get('source_file')) for x in P.get('surgeries', [])])
    # what was deliberately left out of the record
    # what the reported history says set beside what documents and devices show, topic by topic; kind is conflict, partial, filled (a gap the records fill) or missing (absent from the history)
    con.execute('DROP TABLE IF EXISTS history_check')
    con.execute('CREATE TABLE history_check (position INTEGER, topic TEXT, history TEXT, record TEXT, kind TEXT)')
    con.executemany('INSERT INTO history_check VALUES (?,?,?,?,?)', [(i, r['topic'], r['hist'], r['rec'], r['kind']) for i, r in enumerate(C.get('reconcile', []))])
    con.execute('CREATE TABLE vault_notes (kind TEXT, text TEXT)')
    con.executemany('INSERT INTO vault_notes VALUES (?,?)', [('excluded', x) for x in C['sources'].get('excluded', [])])
    # scan studies and their preview images (previews are JPEG copies; the DICOM originals stay in their folders). A scan study is a row of
    # studies (below) with its image columns filled; its series and extras point at it by image_id
    con.execute('CREATE TABLE imaging_series (study TEXT, idx INTEGER, dir TEXT, name TEXT, what TEXT, plane TEXT, n INTEGER, orig INTEGER, thick REAL)')
    con.execute('CREATE TABLE imaging_extras (study TEXT, kind TEXT, path TEXT, title TEXT, note TEXT)')
    for st in C['img']['studies']:
        for i, se in enumerate(st['series']):
            con.execute('INSERT INTO imaging_series VALUES (?,?,?,?,?,?,?,?,?)', (st['id'], i, se['dir'], se['name'], se.get('what'), se.get('plane'), se['n'], se.get('orig'), se.get('thick')))
    # pictures that belong with the scans and are not a series of slices: a view rebuilt from one, or a loose image. The record lists them
    # (what the person confirmed: record/confirmed.json's `scans` pictures, which build2.py passes on)
    con.executemany('INSERT INTO imaging_extras VALUES (?,?,?,?,?)', [(x.get('study'), x['what'], x['path'], x['title'], x.get('note')) for x in C['img'].get('pictures', [])])
    meta('imaging_previews', os.path.join(ME, 'previews', 'imaging'))
    dn = C.get('dental') or {}
    con.execute('CREATE TABLE dental (tooth TEXT, finding TEXT, treatment TEXT, kind TEXT, source_file TEXT, source_title TEXT)')
    con.executemany('INSERT INTO dental VALUES (?,?,?,?,?,?)', [(k, v['dx'], v['tx'], v['kind'], dn.get('file'), f"{dn.get('dentist', '')} quote, {dn.get('date', 'undated').lower()}") for k, v in (dn.get('teeth') or {}).items()])
    con.executescript('''
    CREATE TABLE events (date TEXT, category TEXT, title TEXT, text TEXT, source_file TEXT, reported INTEGER);
    CREATE TABLE conditions (name TEXT, since TEXT, status TEXT, reported INTEGER, state TEXT, basis TEXT, match TEXT, metrics TEXT, source_file TEXT);
    CREATE TABLE treatments (name TEXT, grp TEXT, kind TEXT, start TEXT, end TEXT, start_unknown INTEGER, start_approx INTEGER, end_approx INTEGER, basis TEXT, note TEXT,
      dose TEXT, how_often TEXT, source_file TEXT);
    CREATE TABLE treatment_effects (treatment TEXT, treatment_order INTEGER, area TEXT, area_order INTEGER, effect TEXT, note TEXT);
    CREATE TABLE symptoms (area TEXT, area_order INTEGER, item TEXT, item_order INTEGER, context TEXT, note TEXT);
    CREATE TABLE reported_lists (kind TEXT, position INTEGER, text TEXT);
    CREATE TABLE followups (level TEXT, title TEXT, found TEXT, gap TEXT, ask TEXT, date TEXT, source_file TEXT, reported INTEGER, about TEXT, as_of TEXT);
    CREATE TABLE studies (date TEXT, type TEXT, name TEXT, result TEXT, source_file TEXT, state TEXT,
      image_id TEXT, image_title TEXT, modality TEXT, report_file TEXT, summary TEXT, has_report INTEGER, rot_dir TEXT, rot_n INTEGER, rot_label TEXT);
    CREATE TABLE orders (test TEXT, by TEXT, date TEXT, source_file TEXT, state TEXT, registered_by TEXT, registered_on TEXT);
    CREATE TABLE confirmed_conflicts (kind TEXT, topic TEXT, on_file TEXT, document TEXT, source_file TEXT);
    ''')
    # ---- every result in one table: numeric labs, word results, hand-read panels, email-only results
    con.execute("""CREATE TABLE results (id INTEGER PRIMARY KEY, date TEXT, panel TEXT, test TEXT, test_es TEXT, test_key TEXT, kind TEXT,
        value_num REAL, value_text TEXT, unit TEXT, ref TEXT, ref_low REAL, ref_high REAL, flag TEXT, specimen TEXT, method TEXT,
        source TEXT, source_file TEXT, source_note TEXT, copies TEXT, raw TEXT, verified INTEGER,
        std_key TEXT, std_panel TEXT, std_test TEXT, std_rank INTEGER, std_value TEXT)""")
    texts = {}
    for sub in ('txt', 'txt2', 'ocr'):   # a scanned report has only recognised text
        for f in glob.glob(os.path.join(PIPE, sub, '*.txt')): texts.setdefault(os.path.basename(f)[:-4], open(f, errors='replace').read())
    def ok(f, raw): return 1 if (f and raw and raw in texts.get(f, '')) else 0
    R = []
    for a in C['labs']:
        for p in a['pts']:
            v = p.get('v'); lo, hi = p.get('lo'), p.get('hi')
            flag = None if v is None else 'high' if hi is not None and v > hi else 'low' if lo is not None and v < lo else None
            calc = bool(a.get('calc') or p.get('calc'))
            R.append((p['d'], a.get('group'), a['name'], a.get('es'), a['key'], 'calculated' if calc else 'numeric', v, None, a.get('unit'),
                      None if lo is None and hi is None else f"{lo if lo is not None else ''} - {hi if hi is not None else ''}".strip(' -'), lo, hi, flag, None, None,
                      'calculated' if calc else 'document', p.get('src'), a.get('how') if calc else None, None, p.get('raw'), 1 if calc else ok(p.get('src'), p.get('raw'))))
    for q in work('labs', 'qualitative.json', empty=[]):
        R.append((q['date'], q.get('section'), q['test'], q['test'], None, 'qualitative' if q.get('value_text') else 'numeric', q.get('value_num'), q.get('value_text'), q.get('unit'), q.get('ref'), None, None,
                  q.get('flag'), q.get('specimen'), q.get('method'), 'document', q['file'], None, json.dumps(q.get('copies') or []), q['raw'], ok(q['file'], q['raw'])))
    for q in work('labs', 'manual_results.json', empty={}).get('results', []):
        src = q.get('source', 'document')
        R.append((q['date'], q.get('panel'), q['test'], q.get('test_es'), q.get('test_key'), 'qualitative' if q.get('value_text') and q.get('value_num') is None else 'numeric', q.get('value_num'), q.get('value_text'),
                  q.get('unit'), q.get('ref'), q.get('ref_low'), q.get('ref_high'), q.get('flag'), q.get('specimen'), q.get('method'), src, q.get('file'), q.get('source_note') or q.get('note'),
                  json.dumps(q.get('copies') or []), q.get('raw'), ok(q.get('file'), q.get('raw')) if src == 'document' else None))
    con.executemany('INSERT INTO results (date,panel,test,test_es,test_key,kind,value_num,value_text,unit,ref,ref_low,ref_high,flag,specimen,method,source,source_file,source_note,copies,raw,verified) VALUES (' + ','.join('?' * 21) + ')', R)
    catalogue_results()
    con.execute("""CREATE TABLE lab_reports AS
        SELECT date, coalesce(source_file, source_note) AS report, source AS source_kind, count(*) AS results,
               sum(flag IN ('high','low','abnormal','positive')) AS flagged, group_concat(DISTINCT panel) AS panels
        FROM results WHERE kind <> 'calculated' GROUP BY date, coalesce(source_file, source_note) ORDER BY date""")
    con.executemany('INSERT INTO events VALUES (?,?,?,?,?,?)', [(e['d'], e['cat'], e['title'], e.get('text'), e.get('file'), 1 if e.get('reported') else 0) for e in C['timeline']])
    con.execute("""CREATE VIEW timeline AS
        SELECT date, category, title, text, source_file AS source, reported FROM events
        UNION ALL SELECT date, 'lab', 'Lab results: ' || coalesce(panels,'tests'), results || ' results, ' || coalesce(flagged,0) || ' flagged', report, 0 FROM lab_reports
        ORDER BY date""")
    # conditions: from the editable profile when it lists them, otherwise from the older build data
    PC = json.load(open(os.path.join(ME, 'profile.json'), encoding='utf-8')).get('conditions') if os.path.exists(os.path.join(ME, 'profile.json')) else None
    if PC:
        con.executemany('INSERT INTO conditions VALUES (?,?,?,?,?,?,?,?,?)', [(c['name'], c.get('since'), c.get('status'), 1 if c.get('basis') == 'reported' else 0, c.get('state', 'active'), c.get('basis'),
                                                                          json.dumps(c.get('match') or [], ensure_ascii=False), json.dumps(c.get('metrics') or []), None) for c in PC])
    else:
        con.executemany('INSERT INTO conditions VALUES (?,?,?,?,?,?,?,?,?)', [(c['name'], c.get('since'), c.get('status'), 1 if c.get('reported') else 0, 'active', 'reported' if c.get('reported') else 'documented', '[]', '[]', None) for c in C['conditions']])
    T = C['tx']
    # dose, how_often and source_file are filled only by confirmed entries (record/confirmed.json); hand-made courses keep their doses in their names
    for s in T['spans']: con.execute('INSERT INTO treatments VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)', (s['name'], s['grp'], 'span', s['a'], s.get('b'), int(bool(s.get('aOpen'))), int(bool(s.get('aApprox'))), int(bool(s.get('bApprox'))), s.get('src'), s.get('note'), None, None, None))
    for s in T['points']: con.execute('INSERT INTO treatments VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)', (s['name'], s['grp'], 'point', s['d'], None, 0, 0, 0, s.get('src'), None, None, None, None))
    for s in T.get('undated', []): con.execute('INSERT INTO treatments VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)', (s['name'], None, 'undated', None, None, 1, 0, 0, 'reported', s.get('note'), None, None, None))
    EFFECT = {'+': 'better', '-': 'worse', '~': 'mixed', '?': 'unclear', '0': 'none'}
    for i, row in enumerate(T.get('matrix', [])):
        for area, (sign, note) in row['cells'].items():
            con.execute('INSERT INTO treatment_effects VALUES (?,?,?,?,?,?)', (row['name'], i, area, T['cols'].index(area), EFFECT.get(sign, 'unclear'), note))
    # what the person reports: symptoms by area, and plain lists (goals, tests wanted, ideas being explored, things discussed but not confirmed as taken, open unknowns)
    for i, g in enumerate(T.get('symptoms', [])):
        for j, item in enumerate(g.get('items', [])):
            con.execute('INSERT INTO symptoms VALUES (?,?,?,?,?,?)', (g['area'], i, item, j, g.get('why'), g.get('note')))
    for key, kind in (('goals', 'goal'), ('wanted', 'test_wanted'), ('hypotheses', 'idea'), ('discussed', 'discussed'), ('unknowns', 'unknown')):
        con.executemany('INSERT INTO reported_lists VALUES (?,?,?)', [(kind, i, x) for i, x in enumerate(T.get(key, []))])
    con.executemany('INSERT INTO followups VALUES (?,?,?,?,?,?,?,?,?,?)', [(f['level'], f['title'], f.get('found'), f.get('gap'), f.get('ask'), f.get('date'), f.get('file'), 1 if f.get('reported') else 0, json.dumps(f['about']) if f.get('about') else None, f.get('as_of')) for f in C['followup']])
    con.executemany('INSERT INTO studies (date, type, name, result, source_file, state) VALUES (?,?,?,?,?,?)', [(s.get('d'), s.get('type'), s.get('name'), s.get('result'), s.get('file'), s.get('state')) for s in C['studies']])
    attach_scans(C['img']['studies'])
    # documents with full extracted text (the list already leaves out ID, bank and payment files)
    con.execute('CREATE TABLE documents (file TEXT PRIMARY KEY, kind TEXT, date TEXT, title TEXT, pages INTEGER, duplicates INTEGER, text TEXT, text_source TEXT)')
    for d in work('docs_list.json', empty=[]):
        txt = ''
        for sub in ('txt', 'txt2'):
            p = os.path.join(PIPE, sub, d['f'] + '.txt')
            if os.path.exists(p): txt = open(p, errors='replace').read(); break
        src = 'embedded text'
        if len(re.sub(r'--- page \d+ ---|\s', '', txt)) < 40:   # scanned pages: use the page text recognised on this Mac
            p = os.path.join(PIPE, 'ocr', d['f'] + '.txt')
            if os.path.exists(p): txt = open(p, errors='replace').read(); src = 'recognised from page images'
        if d['k'] == 'Invoice': txt = ''; src = 'withheld (amounts and tax IDs)'
        elif d.get('w'): txt = ''; src = f"withheld ({d['w']})"   # insurer letters that are mostly amounts, and policy pages
        con.execute('INSERT OR REPLACE INTO documents VALUES (?,?,?,?,?,?,?,?)', (unicodedata.normalize('NFC', d['f']), d['k'], d.get('d'), d['t'], d.get('p'), d.get('dup'), txt, src))
    con.execute('CREATE TABLE notes (file TEXT PRIMARY KEY, text TEXT)')
    for f in SRC.get('notes', []):   # what the person wrote or said about their own history
        p = os.path.join(HOME, f)
        if os.path.exists(p): con.execute('INSERT INTO notes VALUES (?,?)', (f, open(p, encoding='utf-8').read()))
        elif f in held_notes: con.execute('INSERT INTO notes VALUES (?,?)', (f, held_notes[f]))   # the file is not on disk any more: the vault's copy stays
    # ---- what came from the personal database on 12 Nov 2026 (record/readings/personal-database-2026-11-12.py): every item with what was done with it, and the
    # small lists that have no other home. The events, treatments, documents, results and readings among them are already in the tables above.
    I = C.get('imported') or {}; J = lambda x: json.dumps(x, ensure_ascii=False) if x not in (None, [], {}) else None
    con.execute('CREATE TABLE import_items (id TEXT PRIMARY KEY, category TEXT, date TEXT, title TEXT, context TEXT, certainty TEXT, approved TEXT, status TEXT, placed TEXT, note TEXT, facts TEXT, other TEXT, files TEXT, source TEXT)')
    con.executemany('INSERT INTO import_items VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)', [(x['id'], x['category'], x['date'], x['title'], x.get('context'), x.get('certainty'), x.get('approved'), x['status'], x['where'], x.get('note'),
                    J(x.get('facts')), J(x.get('other')), J(x.get('files')), I.get('source')) for x in I.get('items', [])])
    # a visit, booking, enquiry or lookup known from a calendar, an email, a message or a map search; status says how sure it is. Doctoralia's own list is in doctoralia_appointments
    con.execute(APPOINTMENTS); con.execute("DELETE FROM appointments WHERE source='record'")
    con.executemany("INSERT INTO appointments (date, time, start, who, kind, place, status, basis, source, import_id) VALUES (?,?,?,?,?,?,?,?,'record',?)",
                    [(x['date'], x.get('time'), f"{x['date']} {x['time']}:00" if x.get('time') else None, x['who'], x['kind'], x.get('place'), x['status'], x['basis'], x.get('item')) for x in I.get('appointments', [])])
    # what was bought, from an invoice or an order email. A purchase is evidence of buying, not of taking; no amounts
    con.execute('CREATE TABLE purchases (date TEXT, item TEXT, quantity TEXT, seller TEXT, basis TEXT, source_file TEXT, note TEXT, import_id TEXT)')
    con.executemany('INSERT INTO purchases VALUES (?,?,?,?,?,?,?,?)', [(x['date'], x['item'], x.get('quantity'), x['seller'], x['basis'], x.get('file'), x.get('note'), x.get('import_id')) for x in I.get('purchases', [])])
    # what the person wrote at the time (tweets, a message) and what they declared on a form; never a finding
    con.execute('CREATE TABLE own_words (date TEXT, period TEXT, text TEXT, source TEXT, import_id TEXT)')
    con.executemany('INSERT INTO own_words VALUES (?,?,?,?,?)', [(x['date'], x.get('when'), x['text'], x['source'], x.get('item')) for x in I.get('own_words', [])])
    # where an imported item disagrees with the record: both are kept, and left_as says how
    con.execute('CREATE TABLE record_conflicts (position INTEGER, topic TEXT, record TEXT, imported TEXT, left_as TEXT, import_id TEXT, settled TEXT)')   # settled: what has since decided it, when something has
    con.executemany('INSERT INTO record_conflicts VALUES (?,?,?,?,?,?,?)', [(i, x['topic'], x['record'], x['imported'], x['left'], x.get('item'), x.get('settled')) for i, x in enumerate(I.get('conflicts', []))])
    con.execute('CREATE TABLE record_corrections (topic TEXT, was TEXT, now TEXT, basis TEXT, import_id TEXT)')
    con.executemany('INSERT INTO record_corrections VALUES (?,?,?,?,?)', [(x['topic'], x['was'], x['now'], x['basis'], x.get('item')) for x in I.get('corrected', [])])
    # ---- what the person confirmed from the documents they added, on top of all the above: courses, conditions, surgeries, orders (open until a
    # later result or study registers them), an event per document and its kind, date and title. A hand edit that disagrees is kept, and the
    # pair listed in confirmed_conflicts
    said = confirmed.load(REC)   # read once: what is applied and how far it is said to go are the same file
    confirmed.apply_record(con, said)
    meta('confirmed_seq', confirmed.last_seq(said))   # how far into confirmed.json this build got: the guided flow waits for its own answers
    confirmed.device_facts(con)   # last, so that what the person stated wins: date of birth, sex and blood type from the Apple Health profile
    con.execute('CREATE INDEX ix_results ON results(test_key, date)'); con.execute('CREATE INDEX ix_events ON events(date)')
    log('record done', con.execute('SELECT count(*) FROM results').fetchone()[0], 'results')

CATALOGUE = os.path.join(HD, 'catalogue', 'labs.json')
def catalogue_results():
    """Give each result the catalogue's standard key, test and panel: by its key when it has one, or else by the name its report printed, matched
    without regard to case. A panel with printed_under takes a printed name only from results a report printed under one of those headings,
    for a name that means another test elsewhere. std_rank orders panels and the tests in them as the catalogue lists them. The catalogue's
    panels are kept in lab_panels, with the ones the app draws as tables of their own ('show')."""
    drop('lab_panels', 'lab_tests'); con.execute('CREATE TABLE lab_panels (name TEXT PRIMARY KEY, rank INTEGER, show TEXT, tests INTEGER)')
    con.execute('CREATE TABLE lab_tests (key TEXT PRIMARY KEY, panel TEXT, name TEXT, read INTEGER, inputs TEXT)')
    if not os.path.exists(CATALOGUE): return
    K = json.load(open(CATALOGUE, encoding='utf-8')); words = {k.lower(): v for k, v in K.get('values', {}).items()}
    by_key, by_name = {}, {}
    for i, panel in enumerate(K.get('panels', [])):
        under = {x.lower() for x in panel.get('printed_under', [])} or None
        con.execute('INSERT INTO lab_panels VALUES (?,?,?,?)', (panel['name'], i, panel.get('show'), len(panel['tests'])))
        for j, t in enumerate(panel['tests']):
            entry = (t['key'], t['name'], panel['name'], i * 1000 + j)
            con.execute('INSERT INTO lab_tests VALUES (?,?,?,?,?)', (t['key'], panel['name'], t['name'], 0 if t.get('read') is False else 1, json.dumps(t['inputs']) if t.get('inputs') else None))
            by_key[t['key']] = entry
            for n in [t['name'], *t.get('printed', [])]: by_name.setdefault(n.strip().lower(), []).append((entry, under))
    out, missed = [], []
    for rid, key, test, printed_panel in con.execute('SELECT id, test_key, test, panel FROM results').fetchall():
        e = by_key.get(key) if key else None
        if e is None and test:
            cands = by_name.get(test.strip().lower(), [])
            e = ([c for c, u in cands if u and (printed_panel or '').strip().lower() in u] or [c for c, u in cands if not u] or [None])[0]
        if e: out.append((*e, rid))
        else: missed.append(test)
    con.executemany('UPDATE results SET std_key=?, std_test=?, std_panel=?, std_rank=? WHERE id=?', out)
    # one wording for a result in words (lowered here: SQLite's lower() leaves accented capitals as they are)
    con.executemany('UPDATE results SET std_value=? WHERE id=?', [(words.get(v.strip().lower(), v), rid) for rid, v in
                    con.execute('SELECT id, value_text FROM results WHERE std_test IS NOT NULL AND value_text IS NOT NULL').fetchall()])
    log('catalogue', len(out), 'results matched to a standard test;', len(missed), 'not in the catalogue' + (': ' + ', '.join(sorted(set(missed))[:12]) if missed else ''))

SCAN_TYPE = {'CBCT': 'Cone-beam CT'}   # how a scan's modality is written in the list of studies, where the two differ
def attach_scans(scans):
    """Fill the image columns of the study each scan belongs to: same day and same kind. A scan with no study listed gets a row of its own."""
    for st in scans:
        r = st.get('rot') or {}; kind = SCAN_TYPE.get(st['mod'], st['mod'])
        rows = [x[0] for x in con.execute('SELECT rowid FROM studies WHERE date=? AND type=? AND image_id IS NULL ORDER BY rowid', (st['d'], kind))]
        vals = (st['id'], st['title'], st['mod'], st.get('file'), st.get('summary'), 1 if st.get('report') else 0, r.get('dir'), r.get('n'), r.get('label'))
        if rows:
            con.execute('UPDATE studies SET image_id=?, image_title=?, modality=?, report_file=?, summary=?, has_report=?, rot_dir=?, rot_n=?, rot_label=? WHERE rowid=?', vals + (rows[0],))
        else:
            log('scan', st['id'], 'has no study listed on', st['d'], '- added as its own row')
            con.execute('INSERT INTO studies (date, type, name, image_id, image_title, modality, report_file, summary, has_report, rot_dir, rot_n, rot_label) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)',
                        (st['d'], kind, st['title']) + vals)

# ---------------------------------------------------------------- what was kept from the WhatsApp chats
def load_kept():
    """The chats themselves are not stored: on 11 Nov 2026 they were read against the record one last time and removed. What stays is small and
    was saved as files in pipeline/kept: the contacts of clinicians (name, role, phone), the dates of therapy sessions, the readings taken from
    photos, and the description of the one image that did not come from a chat. Running this stage also drops the old chat tables."""
    drop('shared_contacts', 'messages', 'voice_notes', 'therapy_payments', 'images', 'vital_signs', 'contacts', 'therapy_sessions')
    kept = lambda name: work('kept', name, empty=[])
    # card: the contact card as it was shared (its own label, organisation and title), as JSON; the other columns are the cleaned-up reading of it
    con.execute('CREATE TABLE contacts (name TEXT, role TEXT, phones TEXT, emails TEXT, organization TEXT, title TEXT, links TEXT, care_team TEXT, shared_by TEXT, shared_on TEXT, basis TEXT, card TEXT)')
    for x in kept('contacts.json'):
        con.execute('INSERT INTO contacts VALUES (?,?,?,?,?,?,?,?,?,?,?,?)', (x['name'], x.get('role'), '; '.join(x.get('phones') or []) or None, '; '.join(x.get('emails') or []) or None, x.get('organization'),
                    x.get('title'), '; '.join(x.get('links') or []) or None, x.get('care_team'), x.get('shared_by'), x.get('shared_on'), x.get('basis'), json.dumps(x['card'], ensure_ascii=False) if x.get('card') else None))
    # the dates of therapy sessions, kept from the chats with the clinician: appointments that took place
    con.execute(APPOINTMENTS); con.execute("DELETE FROM appointments WHERE source='sessions'")
    con.executemany("INSERT INTO appointments (date, who, kind, status, basis, source) VALUES (?,?,'therapy session','took place','a session date kept from the chats','sessions')",
                    [(x['date'], x['clinician']) for x in kept('sessions.json')])
    con.execute('CREATE TABLE images (file TEXT PRIMARY KEY, origin TEXT, sent TEXT, kind TEXT, title TEXT, fields TEXT, note TEXT, text TEXT)')
    for r in kept('images.json'):
        con.execute('INSERT INTO images VALUES (?,?,?,?,?,?,?,?)', (r['file'], r['origin'], r['sent'], r['kind'], r['title'], json.dumps(r['fields'], ensure_ascii=False), r.get('note'), r.get('text')))
    con.execute('CREATE TABLE vital_signs (time TEXT, systolic REAL, diastolic REAL, pulse REAL, resp_rate REAL, temp_c REAL, weight_kg REAL, height_cm REAL, source TEXT, source_file TEXT, note TEXT)')
    for v in kept('vitals.json'):
        con.execute('INSERT INTO vital_signs VALUES (?,?,?,?,?,?,?,?,?,?,?)', (v['time'], v.get('systolic'), v.get('diastolic'), v.get('pulse'), v.get('resp_rate'), v.get('temp_c'), v.get('weight_kg'), v.get('height_cm'), v.get('source'), v.get('source_file'), v.get('note')))
    confirmed.apply_vitals(con, confirmed.load(REC))   # readings from the documents the person added (source 'document')
    log('kept', con.execute('SELECT count(*) FROM contacts').fetchone()[0], 'contacts,', con.execute("SELECT count(*) FROM appointments WHERE source='sessions'").fetchone()[0], 'session dates')

# ---------------------------------------------------------------- data sets prepared in the personal database (12 Nov 2026)
def load_imported():
    """Loads the data files of the import folder whole, one table per file. Counts and times only: no search text beyond the few example
    searches each worry episode carries, no content of any activity, and no amounts (listed prices are dropped and amounts quoted inside an
    insurer's note are masked). The folder's four 'indirect' files (rides, food orders, bank notices, transfers) were not copied and are not loaded."""
    import csv
    drop('worry_daily', 'worry_monthly', 'worry_episodes', 'worry_themes', 'worry_illnesses', 'worry_medicine_searches', 'worry_medicines',
         'online_moments', 'online_nights', 'online_monthly', 'online_hourly', 'online_vs_measured', 'insurance_claims', 'insurance_claim_lines')
    P = lambda *a: os.path.join(IMPORTED, *a)
    def table(name, path, types, rename=None, extra=''):
        """One CSV into one table: types maps a column to INTEGER or REAL (the rest are TEXT); an empty cell is NULL."""
        with open(path, encoding='utf-8', newline='') as f:
            r = csv.reader(f); head = next(r); cols = [(rename or {}).get(h, h) for h in head]
            con.execute(f'CREATE TABLE {name} (' + ', '.join(f'"{c}" {types.get(c, "TEXT")}' for c in cols) + extra + ')')
            conv = [int if types.get(c) == 'INTEGER' else float if types.get(c) == 'REAL' else str for c in cols]
            con.executemany(f'INSERT INTO {name} VALUES (' + ','.join('?' * (len(cols) + extra.count(',')))+ ')',
                            ([None if v == '' else k(v) for k, v in zip(conv, row)] + [None] * extra.count(',') for row in r))
    N_ = 'INTEGER'; R_ = 'REAL'
    # ---- Doctoralia: every appointment, from the site and from its emails
    D = json.load(open(P('doctoralia', 'doctoralia_appointments.json'), encoding='utf-8'))
    if is_table('doctoralia_appointments'): con.execute('DROP TABLE doctoralia_appointments')
    drop('doctoralia_appointments'); con.execute(APPOINTMENTS); con.execute("DELETE FROM appointments WHERE source='doctoralia'")
    for a in D['appointments']:
        con.execute("INSERT INTO appointments (date, time, start, who, specialty, place, online, service, status, basis, mail_status, site_list, emails, in_record, source) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,'doctoralia')",
                    (a['date'], a.get('time'), f"{a['date']} {a['time']}:00" if a.get('time') else None, a['doctor'], a.get('specialty'), a.get('place'),
                    1 if a.get('online') else 0, a.get('service'), a['status'], a.get('basis'), a.get('mail_status'), ', '.join(sorted({x.get('list') for x in a.get('site') or [] if x.get('list')})) or None,
                    len(a.get('mail_ids') or []), '; '.join(a.get('health') or []) or None))
    meta('doctoralia_limits', D.get('site_limits'))
    # ---- health-worry measures from searches (counts; see the folder's mental-health/README.md)
    table('worry_daily', P('mental-health', 'worry_daily.csv'), dict(all_searches=N_, health_searches=N_, naming_serious_illness=N_, health_searches_at_night=N_))
    table('worry_monthly', P('mental-health', 'worry_monthly.csv'), dict(all_searches=N_, health_searches=N_, health_share=R_, naming_serious_illness=N_, health_searches_at_night=N_))
    table('worry_episodes', P('mental-health', 'worry_episodes.csv'), dict(days=N_, health_searches=N_, peak_day_searches=N_), rename={'end': 'last', 'health_database_within_a_week': 'record_within_a_week'})
    table('worry_themes', P('mental-health', 'themes_by_month.csv'), dict(searches=N_))
    table('worry_illnesses', P('mental-health', 'illnesses_named_by_month.csv'), dict(searches=N_))
    table('worry_medicine_searches', P('mental-health', 'medicine_searches_by_month.csv'), dict(searches=N_))
    table('worry_medicines', P('mental-health', 'medicines.csv'), dict(searches=N_, months_with_searches=N_), rename={'health_database_treatment': 'record_treatment'})
    # ---- online activity: when something was done on a device, never what (see sleep-activity/README.md)
    con.execute('CREATE TABLE online_moments (time TEXT, day TEXT, time_utc INTEGER, source TEXT, product TEXT, kind TEXT, strength TEXT)')
    with open(P('sleep-activity', 'moments.csv'), encoding='utf-8', newline='') as f:
        r = csv.DictReader(f)
        con.executemany('INSERT INTO online_moments VALUES (?,?,?,?,?,?,?)', ((x['local_time'], x['local_date'], int(dt.datetime.fromisoformat(x['ts_utc'].replace('Z', '+00:00')).timestamp()),
                        x['source'], x['product'] or None, x['kind'] or None, x['strength']) for x in r))
    con.execute('CREATE INDEX ix_online_day ON online_moments(day)')
    table('online_nights', P('sleep-activity', 'nights.csv'), dict(quiet_minutes=N_, before=N_, after=N_, videos_inside=N_))
    table('online_monthly', P('sleep-activity', 'monthly.csv'), dict(nights=N_, good_nights=N_, median_quiet_hours=R_, spread_last_active_hours=R_, share_last_after_2am=R_, share_quiet_under_6h=R_, events_per_day=R_))
    table('online_hourly', P('sleep-activity', 'hourly.csv'), dict(hour=N_, strong=N_, weak=N_))
    table('online_vs_measured', P('sleep-activity', 'measured.csv'), dict(asleep_minutes=N_, onset_minus_last_active=N_, first_active_minus_wake=N_))
    # ---- what was claimed from the insurer: folios, what was sent, what was asked for, and each settlement line. No amounts
    mask = lambda t: re.sub(r'\$ ?[\d,]+(?:\.\d+)?|(?<=copago de )[\d,]+(?:\.\d+)?', '[amount]', t) if t else t
    CL = json.load(open(P('insurance', 'claims.json'), encoding='utf-8'))
    con.execute('CREATE TABLE insurance_claims (folio TEXT PRIMARY KEY, kind TEXT, received TEXT, issued TEXT, diagnosis TEXT, condition_start TEXT, claim_number TEXT, hospital TEXT, procedure TEXT, treating_doctor TEXT, not_authorised TEXT, submissions TEXT, information_requests TEXT, lines INTEGER)')
    for c in CL['claims']:
        subs = [dict(submitted=x.get('submitted'), documents=[dict(filed_as=y.get('filed_as'), name=y.get('name')) for y in x.get('documents', [])]) for x in c.get('submissions', [])]
        reqs = [dict(date=x.get('date'), reason=mask(x.get('reason'))) for x in c.get('information_requests', [])]
        tx = lambda v: v if v is None or isinstance(v, str) else json.dumps(v, ensure_ascii=False)
        con.execute('INSERT INTO insurance_claims VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)', (c['folio'], c.get('kind'), c.get('received'), c.get('issued'), c.get('diagnosis'), c.get('condition_start_on_insurer_record'), c.get('claim_number'),
                    c.get('hospital'), mask(tx(c.get('procedure') or c.get('authorised_for'))), tx(c.get('treating_doctor')), mask(tx(c.get('not_authorised'))), json.dumps(subs, ensure_ascii=False) if subs else None,
                    json.dumps(reqs, ensure_ascii=False) if reqs else None, len(c.get('lines') or [])))
    con.execute('CREATE TABLE insurance_claim_lines (folio TEXT, received TEXT, issued TEXT, diagnosis TEXT, invoice_ending TEXT, insurer_category TEXT, outcome TEXT, insurer_note TEXT, invoice_date TEXT, invoice_title TEXT, invoice_file TEXT)')
    with open(P('insurance', 'claim_lines.csv'), encoding='utf-8', newline='') as f:
        con.executemany('INSERT INTO insurance_claim_lines VALUES (?,?,?,?,?,?,?,?,?,?,?)', ((x['folio'], x['received'] or None, x['issued'] or None, x['diagnosis'] or None, x['invoice_ending'] or None, x['insurer_category'] or None, x['outcome'] or None,
                        mask(x['insurer_note']) or None, x['health_invoice_date'] or None, x['health_invoice_title'] or None, x['health_invoice_file'] or None) for x in csv.DictReader(f)))
    meta('imported_folder', IMPORTED)
    log('imported', 'doctoralia appointments', con.execute("SELECT count(*) FROM appointments WHERE source='doctoralia'").fetchone()[0])
    log('imported', ', '.join(f"{t} {con.execute(f'SELECT count(*) FROM {t}').fetchone()[0]}" for t in ('worry_daily', 'worry_episodes', 'online_moments', 'online_nights', 'insurance_claims', 'insurance_claim_lines')))

# ---------------------------------------------------------------- archive of originals
# the collection a member of the zip of originals belongs to, by where it lies, for members listed without one (loaders/archive.py names it for what it adds)
PLACES = [('cpap/card/', 'cpap-card'), ('cpap/earlier/', 'cpap-earlier'), ('apple_health_export_', 'apple-health'), ('apple-health/', 'apple-health-earlier'), ('google-fit/', 'google-fit'),
          ('imaging/', 'imaging'), ('documents/', 'documents'), ('paper-photos/', 'paper-photos'), ('personal-database-import', 'personal-database-import'), ('notes/', 'patient-reported')]
def load_archive():
    drop('archive_files', 'archives')
    one_zip = os.path.join(REC, 'originals-manifest.json')   # the manifest of the single zip of originals, copied beside the record (loaders/archive.py)
    mp = os.path.join(HOME, 'archive', 'manifest.json'); man = json.load(open(mp)) if os.path.exists(mp) and not os.path.exists(one_zip) else {'collections': {}}   # nothing archived yet
    con.execute('CREATE TABLE archives (collection TEXT PRIMARY KEY, what TEXT, archive TEXT, files INTEGER, bytes INTEGER, archive_bytes INTEGER, created TEXT, verified TEXT)')
    con.execute('CREATE TABLE archive_files (collection TEXT, path TEXT, bytes INTEGER, sha256 TEXT, modified TEXT)')
    for name, c in man['collections'].items():
        con.execute('INSERT INTO archives VALUES (?,?,?,?,?,?,?,?)', (name, c['what'], c['archive'], c['files'], c['bytes'], c['archive_bytes'], c.get('created') or man['created'], man.get('verified')))
        con.executemany('INSERT INTO archive_files VALUES (?,?,?,?,?)', [(name, e['path'], e['bytes'], e['sha256'], e['modified']) for e in c['entries']])
    if os.path.exists(one_zip):   # every collection is in the one zip; a member kept from before collections were named is listed under 'other'
        man = json.load(open(one_zip, encoding='utf-8')); zp = os.path.expanduser(SRC.get('originals_zip') or ''); by = collections.defaultdict(list)
        for e in man.get('entries', []): by[e.get('collection') or next((c for pre, c in PLACES if (e.get('as') or e['path']).startswith(pre)), 'other')].append(e)
        for name, es in sorted(by.items()):
            what = (man.get('collections') or {}).get(name); what = what.get('what') if isinstance(what, dict) else what
            con.execute('INSERT INTO archives VALUES (?,?,?,?,?,?,?,?)', (name, what or 'Other original files', os.path.basename(zp) or None, len(es), sum(e['bytes'] for e in es),
                        os.path.getsize(zp) if zp and os.path.exists(zp) else None, man.get('created'), man.get('verified')))
            con.executemany('INSERT INTO archive_files VALUES (?,?,?,?,?)', [(name, e['path'], e['bytes'], e['sha256'], e.get('modified')) for e in es])
    con.execute('CREATE INDEX ix_arch ON archive_files(path)')
    log('archive', con.execute('SELECT count(*) FROM archive_files').fetchone()[0], 'files')

# ---------------------------------------------------------------- facts read out of each document, every one checked against its source
def load_docfacts():
    import unicodedata
    N = lambda s: unicodedata.normalize('NFC', s or '')
    drop('doc_purchases', 'doc_claims', 'doc_vitals', 'doc_recommendations', 'doc_procedures', 'doc_medications', 'doc_findings', 'doc_diagnoses', 'doc_timeline', 'doc_facts', 'doc_meta')
    text = collections.defaultdict(str)          # every text we hold for a file: embedded, rendered, recognised
    for sub in ('txt', 'txt2', 'ocr'):
        for p in glob.glob(os.path.join(PIPE, sub, '*.txt')):
            text[N(os.path.basename(p)[:-4])] += '\n' + open(p, errors='replace').read()
    forms = collections.defaultdict(str)         # values typed into fillable PDF fields
    cur = None
    ff = os.path.join(PIPE, 'forms', 'fields.txt')
    for line in (open(ff, errors='replace') if os.path.exists(ff) else ()):
        m = re.match(r'##### (.+?) fields=\d+', line)
        if m: cur = N(m.group(1)); continue
        if cur and '=' in line: forms[cur] += ' ' + line.split('=', 1)[1]
    con.execute('CREATE TABLE doc_meta (file TEXT PRIMARY KEY, kind TEXT, date TEXT, issuer TEXT, author TEXT, title TEXT, claim TEXT, copy_of TEXT, recognised INTEGER, extract TEXT, facts INTEGER)')
    con.execute('CREATE TABLE doc_facts (id INTEGER PRIMARY KEY, file TEXT, doc_kind TEXT, date TEXT, type TEXT, text TEXT, fields TEXT, raw TEXT, raw_in TEXT, verified INTEGER)')
    nf = nv = 0
    for ex in sorted(glob.glob(os.path.join(PIPE, 'extract', 'docs', '*.json'))):
        for d in json.load(open(ex, encoding='utf-8')):
            f = N(d['file']); names = [f] + [N(c) for c in d.get('copies', [])]
            src = quotes.squash(' '.join(text[n] for n in names)); fsrc = quotes.squash(' '.join(forms[n] for n in names))
            con.execute('INSERT OR REPLACE INTO doc_meta VALUES (?,?,?,?,?,?,?,?,?,?,?)', (f, d['kind'], d.get('date'), d.get('issuer'), d.get('author'), d.get('title'), d.get('claim'), None, 1 if d.get('ocr') else 0, os.path.basename(ex), len(d['facts'])))
            for c in d.get('copies', []):
                con.execute('INSERT OR REPLACE INTO doc_meta VALUES (?,?,?,?,?,?,?,?,?,?,?)', (N(c), d['kind'], d.get('date'), d.get('issuer'), d.get('author'), d.get('title'), d.get('claim'), f, 0, os.path.basename(ex), 0))
            for x in d['facts']:
                raw = x.get('raw') or ''; q = quotes.squash(raw)
                where = 'document text' if q and q in src else 'form field' if q and q in fsrc else None
                con.execute('INSERT INTO doc_facts (file,doc_kind,date,type,text,fields,raw,raw_in,verified) VALUES (?,?,?,?,?,?,?,?,?)',
                            (f, d['kind'], x.get('date') or d.get('date'), x['type'], x['text'], json.dumps(x.get('fields') or {}, ensure_ascii=False), raw, where, 1 if where else 0))
                nf += 1; nv += 1 if where else 0
    # documents read into the record (record/confirmed.json): every line read, taken or not, its quote already found in the document's text.
    # The totals are counted again so that they include them
    confirmed.apply_docfacts(con, confirmed.load(REC))
    nf, nv = con.execute('SELECT count(*), coalesce(sum(verified), 0) FROM doc_facts').fetchone()
    # documents with no hand extract: say where their content lives instead
    RC = {N(k): N(v) for k, v in work('labs', 'report_copies.json', empty={}).get('copies', {}).items()}
    lab = set()
    for sf, cp in con.execute('SELECT DISTINCT source_file, copies FROM results WHERE source_file IS NOT NULL'):
        lab.add(N(sf)); lab.update(N(c) for c in json.loads(cp or '[]'))
    for f, k, d, t in con.execute('SELECT file, kind, date, title FROM documents').fetchall():
        if con.execute('SELECT 1 FROM doc_meta WHERE file=?', (N(f),)).fetchone(): continue
        orig = RC.get(N(f))
        con.execute('INSERT INTO doc_meta VALUES (?,?,?,?,?,?,?,?,?,?,?)', (N(f), k, d, None, None, t, None, orig, 0, 'results table' if N(f) in lab or orig in lab else None, 0))
    con.execute("CREATE VIEW doc_timeline AS SELECT date, kind, title, issuer, author, claim, facts, file FROM doc_meta WHERE copy_of IS NULL AND date IS NOT NULL ORDER BY date")
    for v, t in [('doc_diagnoses', "'diagnosis','impression'"), ('doc_findings', "'finding','measurement'"), ('doc_medications', "'medication'"), ('doc_procedures', "'procedure'"),
                 ('doc_recommendations', "'recommendation'"), ('doc_vitals', "'vital'"), ('doc_claims', "'claim'"), ('doc_purchases', "'purchase'")]:
        con.execute(f"CREATE VIEW {v} AS SELECT f.date, f.type, f.text, f.fields, m.title AS document, m.issuer, m.author, f.verified, f.file FROM doc_facts f JOIN doc_meta m USING (file) WHERE f.type IN ({t}) ORDER BY f.date")
    con.execute('CREATE INDEX ix_dfacts ON doc_facts(file, type)')
    meta('doc_facts', nf); meta('doc_facts_verified', nv)
    log('docfacts', nf, 'facts,', nv, 'verified;', con.execute('SELECT count(*) FROM doc_meta').fetchone()[0], 'documents described')

# ---------------------------------------------------------------- data sources: one record per origin, derived from what was loaded
def load_sources():
    drop('source_parts', 'sources')
    con.execute('CREATE TABLE sources (id TEXT PRIMARY KEY, kind TEXT, name TEXT, detail TEXT, first TEXT, last TEXT, items INTEGER, unit TEXT, archive TEXT, feeds TEXT)')
    con.execute('CREATE TABLE source_parts (source_id TEXT, name TEXT, detail TEXT, first TEXT, last TEXT, items INTEGER, unit TEXT)')
    has = lambda t: con.execute("SELECT 1 FROM sqlite_master WHERE name=?", (t,)).fetchone() is not None
    one = lambda sql, *a: con.execute(sql, a).fetchone()
    S = lambda *r: con.execute('INSERT INTO sources VALUES (?,?,?,?,?,?,?,?,?,?)', r)
    P = lambda *r: con.execute('INSERT INTO source_parts VALUES (?,?,?,?,?,?,?)', r)
    d10 = lambda x: (x or '')[:10] or None
    if has('records'):
        n, a, b = one('SELECT count(*), min(start), max(start) FROM records')
        m = re.search(r'(\d{4}-\d{2}-\d{2})', (one("SELECT value FROM _about WHERE key='apple_export_date'") or [''])[0] or '')
        S('apple-health', 'Device export', 'Apple Health', ('Exported ' + dt.date.fromisoformat(m.group(1)).strftime('%-d %b %Y')) if m else None, d10(a), d10(b), n, 'records', 'apple-health', 'apple:,sleep:')
        fam = collections.defaultdict(lambda: [0, None, None, set()])
        for dev, src, k, x, y in con.execute("SELECT device, source, count(*), min(start), max(start) FROM records GROUP BY device, source").fetchall():
            if dev:
                mm = re.match(r'^(Apple Watch|iPhone|iPad|AirPods(?: Pro| Max)?)\s*(.*)$', dev)
                name, model = (mm.group(1), mm.group(2)) if mm else (dev, '')
                if model: model = model.replace(name.split(' ')[-1], '').strip() or model
                kind = 'device'
            elif re.search(r"[’']s ", src or ''):
                continue
            else:
                name, model, kind = ('Entered by hand' if src == 'Health' else src), '', 'app'
            f = fam[(name, kind)]; f[0] += k; f[1] = min(f[1] or x, x); f[2] = max(f[2] or y, y)
            if model: f[3].add(model)
        for (name, kind), (k, x, y, models) in sorted(fam.items(), key=lambda kv: -kv[1][0]):
            if k < 20: continue
            P('apple-health', name, ('Device' if kind == 'device' else 'App') + (f" · models {', '.join(sorted(models))}" if models else ''), d10(x), d10(y), k, 'records')
    if has('records') and has('records_earlier'):
        k, x, y = one('SELECT count(*), min(start), max(start) FROM records_earlier')
        if k: P('apple-health', 'Readings only an earlier export has', None, d10(x), d10(y), k, 'records')
    if has('fit_samples'):
        n, a, b = one("SELECT count(*), min(start), max(start) FROM fit_samples WHERE stream='raw'")
        if n:
            S('google-fit', 'Device export', 'Google Fit', 'Readings as each app or device recorded them', d10(a), d10(b), n, 'readings', 'google-fit', 'fit:')
            for origin, k, x, y in con.execute("SELECT origin, count(*), min(start), max(start) FROM fit_samples WHERE stream='raw' GROUP BY origin ORDER BY 2 DESC").fetchall():
                if k >= 20: P('google-fit', FIT_APPS.get(origin, origin or 'Unnamed app'), 'App', d10(x), d10(y), k, 'readings')
            k, x, y = one('SELECT count(*), min(start), max(start) FROM fit_sessions')
            if k: P('google-fit', 'Workouts and sleep sessions', None, d10(x), d10(y), k, 'sessions')
            k, x, y = one('SELECT count(*), min(time), max(time) FROM fit_track_points')
            if k: P('google-fit', 'Activity tracks', None, d10(x), d10(y), k, 'points')
            k, x, y = one("SELECT count(*), min(time), max(time) FROM fit_location") if has('fit_location') else (0, None, None)
            if k: P('google-fit', 'Location readings', None, d10(x), d10(y), k, 'readings')
    if has('cpap_sessions'):
        n, a, b = one('SELECT count(DISTINCT night), min(night), max(night) FROM cpap_sessions')
        ident = one("SELECT text FROM cpap_files WHERE kind='identification'") if has('cpap_files') else None
        model = (re.search(r'#PNA\s+(\S+)', ident[0] or '').group(1).replace('_', ' ') if ident and ident[0] and re.search(r'#PNA\s+(\S+)', ident[0]) else 'CPAP')
        S('cpap', 'Device memory card', f'ResMed {model}' if model != 'CPAP' else 'CPAP machine', None, a, b, n, 'nights', 'cpap-card', 'cpap:')
        ev = one('SELECT count(*) FROM cpap_events')[0] if has('cpap_events') else 0
        ss = one("SELECT count(*) FROM cpap_sessions")[0]
        P('cpap', 'Mask sessions', None, a, b, ss, 'sessions')
        if ev: P('cpap', 'Breathing events', None, a, b, ev, 'events')
        if has('cpap_str'):
            k, x, y = one('SELECT count(DISTINCT date), min(date), max(date) FROM cpap_str')
            if k: P('cpap', 'Daily summaries', None, x, y, k, 'days')
    if has('doc_meta'):
        groups = [('lab-reports', 'Lab reports', lambda k: 'lab' in k, 'lab:'),
                  ('medical-documents', 'Medical documents', lambda k: not re.search(r'lab|invoice|insur|quote', k), ''),
                  ('insurance-billing', 'Insurance and invoices', lambda k: re.search(r'invoice|insur|quote', k), '')]
        rows = [((k or "").lower(), d) for k, d in con.execute("SELECT kind, date FROM doc_meta WHERE copy_of IS NULL").fetchall()]
        for gid, gname, test, feeds in groups:
            sel = [(k, d) for k, d in rows if test((k or '').lower())]
            if not sel: continue
            ds = sorted(d for _, d in sel if d)
            detail = None
            if gid == 'lab-reports' and has('results'):
                nres = one("SELECT count(*) FROM results WHERE source='document'")[0]
                detail = f'{nres} results read from them'
            S(gid, 'Documents', gname, detail, ds[0] if ds else None, ds[-1] if ds else None, len(sel), 'documents', 'documents', feeds)
            kinds = collections.Counter(k for k, _ in sel)
            if len(kinds) > 1:
                for k, c in kinds.most_common():
                    kd = sorted(d for kk, d in sel if kk == k and d)
                    P(gid, k[0].upper() + k[1:], None, kd[0] if kd else None, kd[-1] if kd else None, c, 'documents')
    if has('results'):
        n, a, b = one("SELECT count(*), min(date), max(date) FROM results WHERE source='email'")
        if n: S('email', 'Email', 'Results by email', None, a, b, n, 'results', None, '')
    if has('dicom_files'):
        titles = {r[0]: r[1] for r in con.execute('SELECT date, image_title FROM studies WHERE image_id IS NOT NULL ORDER BY rowid')} if has('studies') and 'image_id' in cols_of('studies') else {}
        # one source per study and day: the same kind of study on another day is another source
        reports = {}
        if has('doc_meta'):
            for d, t in con.execute("SELECT date, title FROM doc_meta WHERE kind='imaging report' AND copy_of IS NULL AND date IS NOT NULL AND title IS NOT NULL"): reports.setdefault(d, set()).add(t)
        # the archive that holds a study, found by the content of one of its files: archived paths are where files were when archived
        held = {r[0]: r[1] for r in con.execute('SELECT sha256, collection FROM archive_files')} if has('archive_files') else {}
        import hashlib
        def holder(sample):
            try: return held.get(hashlib.sha256(open(os.path.join(ME, sample), 'rb').read()).hexdigest(), 'imaging')
            except OSError: return 'imaging'
        for study, a, n, nser, sample in con.execute("SELECT coalesce(study,''), date, count(*), count(DISTINCT coalesce(series_number, series)), min(path) FROM dicom_files GROUP BY upper(coalesce(study,'')), date ORDER BY date").fetchall():   # one study can spell its own name in two ways
            iso = f'{a[:4]}-{a[4:6]}-{a[6:8]}' if a and len(a) == 8 else None
            only = next(iter(reports[iso])) if len(reports.get(iso, ())) == 1 else None   # the report written that day names the study, when there is exactly one
            name = titles.get(iso) or only or study.title() or 'Scan study'
            sid = 'scan:' + (iso or study)
            while one('SELECT 1 FROM sources WHERE id=?', sid): sid += '+'   # two different studies on one day each keep their own row
            S(sid, 'Scan (DICOM)', name, f'{nser} series', iso, iso, n, 'images', holder(sample), '')
    arch = 'personal-database-import'
    if has('appointments') and one("SELECT count(*) FROM appointments WHERE source='doctoralia'")[0]:
        n, a, b = one("SELECT count(*), min(date), max(date) FROM appointments WHERE source='doctoralia'")
        S('doctoralia', 'Booking site', 'Doctoralia appointments', 'The site\'s own list and the emails it sent', a, b, n, 'appointments', arch, '')
        for st, k, x, y in con.execute("SELECT status, count(*), min(date), max(date) FROM appointments WHERE source='doctoralia' GROUP BY status ORDER BY 2 DESC").fetchall(): P('doctoralia', st[0].upper() + st[1:], None, x, y, k, 'appointments')
    if has('appointments'):
        n, a, b = one("SELECT count(*), min(date), max(date) FROM appointments WHERE source='record'")
        if n:
            S('appointments', 'Calendar, email and maps', 'Other appointments and contacts', 'Each with how sure it is', a, b, n, 'entries', None, '')
            for st, k, x, y in con.execute("SELECT status, count(*), min(date), max(date) FROM appointments WHERE source='record' GROUP BY status ORDER BY 2 DESC").fetchall(): P('appointments', st[0].upper() + st[1:], None, x, y, k, 'entries')
    if has('worry_daily'):
        n, a, b = one('SELECT count(*), min(date), max(date) FROM worry_daily')
        S('searches', 'Search history (counts only)', 'Health searches', 'A measure of worry, not of symptoms', a, b, n, 'days', arch, '')
        k, x, y = one('SELECT count(*), min(start), max(last) FROM worry_episodes'); P('searches', 'Runs of heavy health searching', None, x, y, k, 'episodes')
        k = one('SELECT count(*) FROM worry_medicines')[0]; P('searches', 'Medicines searched for', None, None, None, k, 'medicines')
    if has('online_moments'):
        n, a, b = one('SELECT count(*), min(day), max(day) FROM online_moments')
        S('online-activity', 'Device activity (times only)', 'Online activity times', 'Bounds on when you were awake, not a measurement of sleep', a, b, n, 'moments', arch, '')
        for src, k, x, y in con.execute('SELECT source, count(*), min(day), max(day) FROM online_moments GROUP BY source ORDER BY 2 DESC').fetchall(): P('online-activity', {'google': 'Google', 'x': 'X (Twitter)', 'mail': 'Mail sent'}.get(src, src), None, x, y, k, 'moments')
        k, x, y = one('SELECT count(*), min(night), max(night) FROM online_nights'); P('online-activity', 'Nights worked out from them', None, x, y, k, 'nights')
    if has('insurance_claims'):
        n, a, b = one('SELECT count(*), min(coalesce(received, issued)), max(coalesce(issued, received)) FROM insurance_claims')
        S('insurance-claims', 'Insurer letters', 'Insurance claims', 'What was claimed and how each line was settled; no amounts', a, b, n, 'claim folios', arch, '')
        k = one('SELECT count(*) FROM insurance_claim_lines')[0]; P('insurance-claims', 'Settlement lines', None, a, b, k, 'lines')
    if has('own_words'):
        n, a, b = one('SELECT count(*), min(date), max(date) FROM own_words')
        if n:
            S('own-words', 'Your own words', 'Tweets, messages and a form', None, a, b, n, 'entries', None, '')
            for src, k, x, y in con.execute('SELECT source, count(*), min(date), max(date) FROM own_words GROUP BY source ORDER BY 2 DESC').fetchall(): P('own-words', src[0].upper() + src[1:], None, x, y, k, 'entries')
    if has('purchases'):
        n, a, b = one('SELECT count(*), min(date), max(date) FROM purchases')
        if n: S('purchases', 'Invoices and order emails', 'Medicine and equipment purchases', 'What was bought; no amounts', a, b, n, 'lines', None, '')
    if has('notes'):
        k = one('SELECT count(*) FROM notes')[0]
        if k:
            S('notes', 'Your notes', 'Your notes', None, None, None, k, 'files', None, '')
            for (f,) in con.execute('SELECT file FROM notes ORDER BY file').fetchall(): P('notes', f.split('/')[-1], None, None, None, None, None)
    log('sources', con.execute('SELECT count(*) FROM sources').fetchone()[0], 'sources')

# ---------------------------------------------------------------- full-text search across everything written
def load_fts():
    drop('search')
    con.execute("CREATE VIRTUAL TABLE search USING fts5(source, ref, date, title, body, tokenize='unicode61 remove_diacritics 2')")
    con.execute("INSERT INTO search SELECT 'document', file, date, title, text FROM documents")
    con.execute("INSERT INTO search SELECT 'note', file, NULL, file, text FROM notes")
    con.execute("INSERT INTO search SELECT 'image', file, sent, title, coalesce(title,'')||' '||coalesce(fields,'')||' '||coalesce(note,'')||' '||coalesce(text,'') FROM images")
    con.execute("INSERT INTO search SELECT 'result', coalesce(source_file, source_note), date, test, coalesce(panel,'')||' '||coalesce(test_es,'')||' '||coalesce(value_text,'')||' '||coalesce(value_num,'')||' '||coalesce(unit,'') FROM results")
    con.execute("INSERT INTO search SELECT 'event', category, date, title, coalesce(text,'') FROM events")
    con.execute("INSERT INTO search SELECT 'document fact', f.file, f.date, m.title, f.type||': '||f.text||' '||coalesce(f.fields,'') FROM doc_facts f JOIN doc_meta m USING (file)")
    con.execute("INSERT INTO search SELECT 'follow-up', level, date, title, coalesce(found,'')||' '||coalesce(gap,'')||' '||coalesce(ask,'') FROM followups")
    has = lambda t: con.execute("SELECT 1 FROM sqlite_master WHERE name=?", (t,)).fetchone() is not None
    if has('own_words'): con.execute("INSERT INTO search SELECT 'your words', source, date, period, text FROM own_words")
    if has('appointments'): con.execute("""INSERT INTO search SELECT 'appointment', status, date, who, CASE WHEN source='doctoralia'
        THEN coalesce(specialty,'')||' '||coalesce(service,'')||' '||coalesce(place,'') ELSE coalesce(kind,'')||' '||coalesce(place,'')||' '||coalesce(basis,'') END FROM appointments""")
    if has('purchases'): con.execute("INSERT INTO search SELECT 'purchase', seller, date, item, coalesce(quantity,'')||' '||coalesce(note,'') FROM purchases")
    if has('import_items'): con.execute("INSERT INTO search SELECT 'imported item', id, date, title, coalesce(context,'')||' '||coalesce(facts,'')||' '||coalesce(other,'') FROM import_items")
    if has('record_conflicts'): con.execute("INSERT INTO search SELECT 'conflict', import_id, NULL, topic, record||' '||imported||' '||left_as FROM record_conflicts")
    log('search rows', con.execute('SELECT count(*) FROM search').fetchone()[0])

# ---------------------------------------------------------------- Google Fit (the Fit folder of a Google Takeout)
FIT_APPS = {'com.xiaomi.hm.health': 'Zepp Life (Xiaomi band)', 'com.sec.android.app.shealth': 'Samsung Health', 'com.huawei.health': 'Huawei Health',
            'com.google.android.apps.fitness': 'Google Fit app', 'com.google.android.gms': 'Phone sensors and Google Fit', 'com.google.android.fit': 'Google Fit',
            'menloseweight.loseweightappformen.weightlossformen': 'Home workout app'}

def load_fit():
    for path in given('VAULT_GIVEN_FIT'): load_takeout(path)

def load_takeout(path):
    """Google Fit, as exported, with nothing left out: sessions, the track and laps of each activity, every reading (location included),
    and Google's own daily and 15-minute summaries with all their columns.
    Fit keeps each app's original readings (stream 'raw') and its own merged or computed copies (stream 'derived'), so the same reading
    can appear under several sources: never add up rows across sources, pick one source per measure (DATABASE.md says which). fit_sources names every data source, and from_source_id says which source a merged
    reading was copied from. Times are kept three ways: local clock time, Unix seconds (_utc) and the exact nanoseconds Fit stored (_ns)."""
    import zipfile, csv, io
    from zoneinfo import ZoneInfo
    load_tables(); sha = sha_file(path)
    latest = con.execute("SELECT sha256 FROM loads WHERE kind='fit' ORDER BY id DESC LIMIT 1").fetchone()
    if latest and latest[0] == sha and is_table('fit_samples'): log('fit: this Takeout is the one the vault already holds; nothing to do'); return
    had = is_table('fit_samples')
    drop('fit_heart_rate', 'fit_sleep_segments', 'fit_location'); set_aside(FIT_TABLES)   # what only the vault holds is put back below (keep_fit)
    load = new_load('fit', os.path.basename(path), os.path.getsize(path), sha)
    con.executescript('''
    CREATE TABLE fit_sessions (id INTEGER PRIMARY KEY, activity TEXT, start TEXT, end TEXT, tz TEXT, start_utc INTEGER, end_utc INTEGER, minutes REAL,
      steps REAL, distance_m REAL, calories REAL, heart_points REAL, app TEXT, file TEXT, raw TEXT, start_ns INTEGER, end_ns INTEGER);
    CREATE TABLE fit_track_laps (id INTEGER PRIMARY KEY, session_id INTEGER, file TEXT, activity TEXT, activity_id TEXT, start TEXT, tz TEXT, start_utc INTEGER, start_ns INTEGER,
      total_s REAL, distance_m REAL, calories REAL, avg_hr REAL, max_hr REAL, intensity TEXT, trigger TEXT, points INTEGER);
    CREATE TABLE fit_track_points (session_id INTEGER, time TEXT, time_utc INTEGER, lat REAL, lon REAL, ele REAL, distance_m REAL, heart_rate REAL, activity TEXT, file TEXT,
      lap_id INTEGER, time_ns INTEGER, more TEXT);
    CREATE TABLE fit_sources (id INTEGER PRIMARY KEY, name TEXT UNIQUE, stream TEXT, data_type TEXT, origin TEXT, detail TEXT, files INTEGER, readings INTEGER);
    CREATE TABLE fit_samples (data_type TEXT, stream TEXT, origin TEXT, source_id INTEGER, from_source_id INTEGER, start TEXT, end TEXT, tz TEXT, start_utc INTEGER, end_utc INTEGER,
      v1 REAL, v2 REAL, v3 REAL, v4 REAL, text TEXT, start_ns INTEGER, end_ns INTEGER, modified_ms INTEGER, raw_ns INTEGER);
    CREATE TABLE fit_daily (day TEXT, metric TEXT, value REAL, PRIMARY KEY (day, metric));
    CREATE TABLE fit_intervals (start TEXT, end TEXT, tz TEXT, start_utc INTEGER, metric TEXT, value REAL, end_utc INTEGER);
    ''')
    zone, U = ZoneInfo(HOME_TZ), dt.timezone.utc
    def loc(sec):
        if sec is None: return None, None
        d = dt.datetime.fromtimestamp(sec, zone); return d.strftime('%Y-%m-%d %H:%M:%S'), d.strftime('%z')
    def unix(s):
        if not s: return None
        try: d = dt.datetime.fromisoformat(re.sub(r'\.\d+', '', str(s).strip()).replace('Z', '+00:00'))
        except ValueError: return None
        return int((d if d.tzinfo else d.replace(tzinfo=U)).timestamp())
    def nanos(s):   # an ISO time with any fraction of a second, as exact nanoseconds since 1970 UTC
        sec = unix(s)
        if sec is None: return None
        frac = re.search(r'T\d{2}:\d{2}:\d{2}\.(\d+)', str(s))
        return sec * 10**9 + (int(frac.group(1)[:9].ljust(9, '0')) if frac else 0)
    def num(v):
        try: return float(v)
        except (TypeError, ValueError): return None
    z = zipfile.ZipFile(path)
    names = sorted(i.filename for i in z.infolist() if not i.is_dir())
    under = lambda folder, ext: [n for n in names if f'/Fit/{folder}/' in n and n.endswith(ext)]
    table = lambda n: list(csv.DictReader(io.StringIO(z.read(n).decode('utf-8-sig'))))

    # Google's own summaries: one file of daily totals, and one file per day in 15-minute blocks. Every column is kept.
    for n in under('Daily activity metrics', '.csv'):
        day = os.path.basename(n)[:-4]
        if not re.fullmatch(r'\d{4}-\d{2}-\d{2}', day):
            for r in table(n):
                d = r.pop('Date', None)
                if d: con.executemany('INSERT OR REPLACE INTO fit_daily VALUES (?,?,?)', [(d, k, num(v)) for k, v in r.items() if num(v) is not None])
            continue
        rows = []
        for r in table(n):
            a, b = unix(f"{day}T{r.pop('Start time', '')}"), unix(f"{day}T{r.pop('End time', '')}")
            if a is None: continue
            if b is not None and b <= a: b += 86400   # the last block of a day ends at midnight
            (sa, tz), (sb, _) = loc(a), loc(b)
            rows += [(sa, sb, tz, a, k, num(v), b) for k, v in r.items() if num(v) is not None]
        con.executemany('INSERT INTO fit_intervals VALUES (?,?,?,?,?,?,?)', rows)
    log('fit summaries', con.execute('SELECT count(*) FROM fit_daily').fetchone()[0], 'daily values,', con.execute('SELECT count(*) FROM fit_intervals').fetchone()[0], 'block values')

    # sessions: workouts and sleep, as Fit lists them; raw holds the whole entry
    stamp = re.compile(r'(\d{4}-\d{2}-\d{2}T\d{2}_\d{2}_\d{2}(?:\.\d+)?[+-]\d{2}_\d{2})')
    by_stamp = {}
    for n in under('All Sessions', '.json'):
        d = json.loads(z.read(n))
        agg = {a.get('metricName'): a.get('floatValue', a.get('intValue')) for a in d.get('aggregate') or []}
        a, b = unix(d.get('startTime')), unix(d.get('endTime')); (sa, tz), (sb, _) = loc(a), loc(b)
        app = (d.get('application') or {}).get('packageName') if isinstance(d.get('application'), dict) else None
        cur = con.execute('INSERT INTO fit_sessions (activity,start,end,tz,start_utc,end_utc,minutes,steps,distance_m,calories,heart_points,app,file,raw,start_ns,end_ns) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)',
            (d.get('fitnessActivity'), sa, sb, tz, a, b, round((b - a) / 60, 2) if a is not None and b is not None else None, agg.get('com.google.step_count.delta'), agg.get('com.google.distance.delta'),
             agg.get('com.google.calories.expended'), agg.get('com.google.heart_minutes.summary'), app, os.path.basename(n), json.dumps(d, ensure_ascii=False), nanos(d.get('startTime')), nanos(d.get('endTime'))))
        m = stamp.match(os.path.basename(n))
        if m: by_stamp[m.group(1)] = cur.lastrowid
    log('fit sessions', len(by_stamp))

    # the recorded track of each activity (TCX). A file can hold several activities, each with laps; a lap has its own totals and its points:
    # time, position, altitude, distance and heart rate.
    field = lambda block, tag: (re.search(r'<%s>\s*([^<]+?)\s*</%s>' % (tag, tag), block) or [None, None])[1]
    inner = lambda block, tag: (re.search(r'<%s>\s*<Value>([^<]+)</Value>' % tag, block) or [None, None])[1]
    every = lambda block, tag: re.findall(r'<%s>\s*([^<]+?)\s*</%s>' % (tag, tag), block)
    k = laps = 0; authors = set()
    for n in under('Activities', '.tcx'):
        doc = z.read(n).decode('utf-8', 'replace'); base = os.path.basename(n)
        m = stamp.match(base); sid = by_stamp.get(m.group(1)) if m else None
        au = re.search(r'<Author.*?</Author>', doc, re.S)
        if au: authors.add(re.sub(r'\s+', ' ', au.group(0)))
        for act in doc.split('<Activity ')[1:]:
            act = act.split('</Activity>')[0]
            sport = (re.match(r'Sport="([^"]*)"', act) or [None, None])[1]; act_id = field(act.split('<Lap', 1)[0], 'Id')
            for lap in act.split('<Lap ')[1:]:
                lap = lap.split('</Lap>')[0]
                st = nanos((re.match(r'StartTime="([^"]*)"', lap) or [None, None])[1]); ssec = st // 10**9 if st is not None else None
                own = re.sub(r'<Track>.*?</Track>', '', lap, flags=re.S)   # the lap's own totals, without its points
                blocks = [b.split('</Trackpoint>')[0] for b in lap.split('<Trackpoint>')[1:]]
                cur = con.execute('INSERT INTO fit_track_laps (session_id,file,activity,activity_id,start,tz,start_utc,start_ns,total_s,distance_m,calories,avg_hr,max_hr,intensity,trigger,points) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)',
                    (sid, base, sport, act_id, loc(ssec)[0], loc(ssec)[1], ssec, st, num(field(own, 'TotalTimeSeconds')), num(field(own, 'DistanceMeters')), num(field(own, 'Calories')),
                     num(inner(own, 'AverageHeartRateBpm')), num(inner(own, 'MaximumHeartRateBpm')), field(own, 'Intensity'), field(own, 'TriggerMethod'), len(blocks)))
                laps += 1; rows = []
                for block in blocks:
                    ns = nanos(field(block, 'Time'))
                    if ns is None: raise SystemExit(f'fit: a track point without a time in {base}')
                    when = ns // 10**9
                    # a few points hold a second position, altitude or heart rate; the columns take the first and `more` keeps the rest
                    more = {name: [num(x) for x in vals[1:]] for name, vals in (('lat', every(block, 'LatitudeDegrees')), ('lon', every(block, 'LongitudeDegrees')), ('ele', every(block, 'AltitudeMeters')),
                            ('distance_m', every(block, 'DistanceMeters')), ('heart_rate', re.findall(r'<HeartRateBpm>\s*<Value>([^<]+)</Value>', block)), ('time', every(block, 'Time'))) if len(vals) > 1}
                    rows.append((sid, loc(when)[0], when, num(field(block, 'LatitudeDegrees')), num(field(block, 'LongitudeDegrees')), num(field(block, 'AltitudeMeters')),
                                 num(field(block, 'DistanceMeters')), num(inner(block, 'HeartRateBpm')), sport, base, cur.lastrowid, ns, json.dumps(more) if more else None))
                con.executemany('INSERT INTO fit_track_points VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)', rows); k += len(rows)
    con.commit(); log('fit track points', k, 'in', laps, 'laps')
    meta('fit_track_author', ' | '.join(sorted(authors)))   # the software named in every track file

    # every reading, by data type and by the app or device it came from
    sources = {}
    def source(name):
        if not name: return None
        if name not in sources:
            p = name.split(':')
            sources[name] = con.execute('INSERT INTO fit_sources (name,stream,data_type,origin,detail,files,readings) VALUES (?,?,?,?,?,0,0)',
                (name, p[0], p[1].replace('com.google.', '', 1) if len(p) > 1 else None, p[2] if len(p) > 2 else None, ':'.join(p[3:]) or None)).lastrowid
        return sources[name]
    KNOWN = {'fitValue', 'originDataSourceId', 'endTimeNanos', 'dataTypeName', 'startTimeNanos', 'modifiedTimeMillis', 'rawTimestampNanos'}
    k = odd = 0
    for n in under('All Data', '.json'):
        d = json.loads(z.read(n)); src = d.get('Data Source') or ''; parts = src.split(':'); sid = source(src)
        con.execute('UPDATE fit_sources SET files = files + 1 WHERE id=?', (sid,))
        stream, origin = parts[0] if parts else None, parts[2] if len(parts) > 2 else None
        rows = []
        for p in d.get('Data Points') or []:
            if not p.get('startTimeNanos'): raise SystemExit(f'fit: a reading without a start time in {os.path.basename(n)}')
            vals, plain = [], not (set(p) - KNOWN)
            for fv in p.get('fitValue') or []:
                v = fv.get('value') or {}
                if set(fv) - {'value'} or len(v) != 1 or not (set(v) <= {'fpVal', 'intVal'}): plain = False
                vals.append(num(v.get('fpVal', v.get('intVal'))))
            if len(vals) > 4: plain = False
            if not plain: odd += 1   # anything the columns cannot hold is kept whole, as exported
            vals += [None] * 4
            a_ns = int(p['startTimeNanos']); b_ns = int(p['endTimeNanos']) if p.get('endTimeNanos') else None
            a, b = a_ns // 10**9, b_ns // 10**9 if b_ns is not None else None
            (sa, tz), (sb, _) = loc(a), loc(b)
            rows.append(((p.get('dataTypeName') or '').replace('com.google.', '', 1), stream, origin, sid, source(p.get('originDataSourceId')), sa, sb, tz, a, b,
                         vals[0], vals[1], vals[2], vals[3], None if plain else json.dumps(p, ensure_ascii=False), a_ns, b_ns,
                         int(p['modifiedTimeMillis']) if p.get('modifiedTimeMillis') not in (None, '') else None, int(p['rawTimestampNanos']) if p.get('rawTimestampNanos') not in (None, '') else None))
        con.executemany('INSERT INTO fit_samples VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)', rows); k += len(rows)
        del d, rows; con.commit()
    con.executemany('UPDATE fit_sources SET readings=? WHERE id=?', [(c, i) for i, c in con.execute('SELECT source_id, count(*) FROM fit_samples GROUP BY source_id').fetchall()])
    log('fit readings', k, 'from', len(sources), 'sources;', odd, 'kept whole in text')
    con.executescript('''
    CREATE INDEX ix_fit_samples ON fit_samples(data_type, start);
    CREATE INDEX ix_fit_track ON fit_track_points(session_id, time);
    CREATE INDEX ix_fit_sessions ON fit_sessions(start);
    CREATE INDEX ix_fit_intervals ON fit_intervals(metric, start);
    CREATE VIEW fit_heart_rate AS SELECT start, tz, start_utc, v1 AS bpm, origin, start_ns FROM fit_samples WHERE data_type='heart_rate.bpm' AND stream='raw';
    CREATE VIEW fit_sleep_segments AS SELECT start, end, tz, start_utc, end_utc, (end_utc - start_utc) / 60.0 AS minutes,
        CASE CAST(v1 AS INTEGER) WHEN 1 THEN 'Awake' WHEN 2 THEN 'Asleep' WHEN 3 THEN 'Out of bed' WHEN 4 THEN 'Light' WHEN 5 THEN 'Deep' WHEN 6 THEN 'REM' END AS stage, origin
      FROM fit_samples WHERE data_type='sleep.segment' AND stream='raw';
    CREATE VIEW fit_location AS SELECT min(start) AS time, tz, start_utc, start_ns, v1 AS lat, v2 AS lon, v3 AS accuracy_m, v4 AS ele
      FROM fit_samples WHERE data_type='location.sample' GROUP BY start_ns, v1, v2, v3, v4;
    ''')
    first, last, added = keep_fit() if had else (*con.execute('SELECT min(substr(start,1,10)), max(substr(start,1,10)) FROM fit_samples').fetchone(),
                                                 con.execute('SELECT (SELECT count(*) FROM fit_samples) + (SELECT count(*) FROM fit_sessions) + (SELECT count(*) FROM fit_daily)').fetchone()[0])
    end_load(load, first, last, added or 1)

FIT_TABLES = ('fit_sessions', 'fit_track_laps', 'fit_track_points', 'fit_sources', 'fit_samples', 'fit_daily', 'fit_intervals')
def keep_fit():
    """After a Takeout is in: every row the vault held and the Takeout does not is put back, since Fit's tables have no place to keep such
    rows apart. Sessions, laps and sources get new ids, and the rows that name them follow. Returns (first day, last day, rows) of what the
    Takeout added to the vault."""
    old_id = lambda t, key: dict(con.execute(f'SELECT id, "{key}" FROM "{t}_old"').fetchall())
    # sources by their name
    names = dict(con.execute('SELECT name, id FROM fit_sources').fetchall()); nid = max(names.values(), default=0); src = {}
    for i, name in sorted(old_id('fit_sources', 'name').items()):
        if name not in names: nid += 1; names[name] = nid; carry('fit_sources', 'id=?', (i,), set_={'id': nid})
        src[i] = names[name]
    con.execute('CREATE TEMP TABLE IF NOT EXISTS fit_src (old INTEGER PRIMARY KEY, new INTEGER)'); con.execute('DELETE FROM fit_src'); con.executemany('INSERT INTO fit_src VALUES (?,?)', src.items())
    # readings: the same data type, source, instant and values is the same reading
    con.execute('CREATE INDEX ix_fit_ident ON fit_samples(data_type, start_ns)'); con.execute('CREATE INDEX ix_fit_ident_old ON fit_samples_old(data_type, start_ns)')
    same = ('n.data_type IS o.data_type AND n.start_ns IS o.start_ns AND n.end_ns IS o.end_ns AND n.v1 IS o.v1 AND n.v2 IS o.v2 AND n.v3 IS o.v3 AND n.v4 IS o.v4 AND n.text IS o.text'
            ' AND n.source_id IS {}')
    new = con.execute(f'''SELECT min(substr(n.start,1,10)), max(substr(n.start,1,10)), count(*) FROM fit_samples n WHERE NOT EXISTS
        (SELECT 1 FROM fit_samples_old o WHERE {same.format('(SELECT new FROM fit_src WHERE old=o.source_id)')})''').fetchone()
    have = cols_of('fit_samples')
    for cid, name, typ, *_ in con.execute('PRAGMA table_info(fit_samples_old)').fetchall():
        if name not in have: con.execute(f'ALTER TABLE fit_samples ADD COLUMN "{name}" {typ}')
    cols = cols_of('fit_samples_old'); mapped = lambda c: f'(SELECT new FROM fit_src WHERE old=o."{c}")' if c in ('source_id', 'from_source_id') else f'o."{c}"'
    kept = con.execute(f'''INSERT INTO fit_samples ({", ".join(f'"{c}"' for c in cols)}) SELECT {", ".join(mapped(c) for c in cols)} FROM fit_samples_old o WHERE NOT EXISTS
        (SELECT 1 FROM fit_samples n WHERE {same.format('(SELECT new FROM fit_src WHERE old=o.source_id)')})''').rowcount
    con.execute('DROP INDEX ix_fit_ident')
    con.executemany('UPDATE fit_sources SET readings=? WHERE id=?', [(c, i) for i, c in con.execute('SELECT source_id, count(*) FROM fit_samples GROUP BY source_id').fetchall()])
    # sessions and the tracks recorded for them, by the file each came from
    files = dict(con.execute('SELECT file, id FROM fit_sessions').fetchall()); nid = max(files.values(), default=0); ses = {}; n_ses = 0
    added_sessions = con.execute('SELECT count(*) FROM fit_sessions WHERE file NOT IN (SELECT file FROM fit_sessions_old WHERE file IS NOT NULL)').fetchone()[0]
    for i, file in sorted(old_id('fit_sessions', 'file').items()):
        if file not in files: nid += 1; files[file] = nid; n_ses += 1; carry('fit_sessions', 'id=?', (i,), set_={'id': nid})
        ses[i] = files[file]
    lap_files = {r[0] for r in con.execute('SELECT DISTINCT file FROM fit_track_laps')}; nid = con.execute('SELECT max(id) FROM fit_track_laps').fetchone()[0] or 0
    for i, file, session in con.execute('SELECT id, file, session_id FROM fit_track_laps_old ORDER BY id').fetchall():
        if file in lap_files: continue
        nid += 1; carry('fit_track_laps', 'id=?', (i,), set_={'id': nid, 'session_id': ses.get(session)})
        carry('fit_track_points', 'lap_id=?', (i,), set_={'lap_id': nid, 'session_id': ses.get(session)})
    # Google's own summaries: a day's total and a block's value as the latest Takeout gives them, and the ones only the vault had
    days = con.execute('''SELECT min(n.day), max(n.day), count(*) FROM fit_daily n WHERE NOT EXISTS (SELECT 1 FROM fit_daily_old o WHERE o.day=n.day AND o.metric=n.metric AND o.value IS n.value)''').fetchone()
    carry('fit_daily', 'NOT EXISTS (SELECT 1 FROM fit_daily n WHERE n.day=fit_daily_old.day AND n.metric=fit_daily_old.metric)')
    carry('fit_intervals', 'NOT EXISTS (SELECT 1 FROM fit_intervals n WHERE n.start_utc IS fit_intervals_old.start_utc AND n.metric IS fit_intervals_old.metric)')
    for t in FIT_TABLES: drop(t + '_old')
    log('fit: kept from the vault', kept, 'readings and', n_ses, 'sessions the Takeout no longer holds')
    spans = [x for x in (new[0], new[1], days[0], days[1]) if x]
    return (min(spans) if spans else None, max(spans) if spans else None, new[2] + added_sessions + days[2])

# ---------------------------------------------------------------- universal time
VIEW_BLOOD_PRESSURE = '''CREATE VIEW blood_pressure AS
      SELECT c.id, c.start, max(CASE WHEN r.type='BloodPressureSystolic' THEN r.value END) AS systolic,
             max(CASE WHEN r.type='BloodPressureDiastolic' THEN r.value END) AS diastolic, c.source, c.start_utc
      FROM correlations c JOIN records r ON r.corr_id=c.id WHERE c.type='BloodPressure' GROUP BY c.id'''
VIEW_SLEEP_STAGES = '''CREATE VIEW sleep_stages AS
      SELECT id, source, replace(value_text,'SleepAnalysis','') AS stage, start, end, (end_utc-start_utc)/60.0 AS minutes, start_utc, end_utc FROM records WHERE type='SleepAnalysis' '''

def load_times():
    """Universal time for every table that has a time of day: a *_utc column in Unix seconds (seconds since 1970-01-01 UTC) beside the local clock time.
    Where the source states the instant (Apple gives the offset, Google Fit and GPS routes store UTC) the value is exact. Where the source only has a
    clock time (the CPAP machine, photos) it is taken to be the home time zone; time_basis says which is which, table by table.
    Tables that only have a date (labs, documents, events, treatments) have no time of day to convert and stay as dates.
    Runs after every build and only fills what is empty, so it is safe to run again."""
    from zoneinfo import ZoneInfo
    zone = ZoneInfo(HOME_TZ)
    def home(s):   # a local clock time in the home zone
        try: return int(dt.datetime.fromisoformat(str(s).strip().replace(' ', 'T')[:19]).replace(tzinfo=zone).timestamp()) if s and len(str(s)) >= 16 else None
        except ValueError: return None
    def offset(tz):   # '-0600' -> seconds east of UTC
        m = re.match(r'([+-])(\d{2}):?(\d{2})$', (tz or '').strip())
        return (1 if m.group(1) == '+' else -1) * (int(m.group(2)) * 3600 + int(m.group(3)) * 60) if m else None
    def stated(s, tz=None):   # a local clock time with its offset, either in the text itself or beside it
        s = str(s or '').strip(); m = re.match(r'(\d{4}-\d{2}-\d{2}[ T]\d{2}:\d{2}:\d{2})\s*([+-]\d{2}:?\d{2})?$', s)
        off = offset(m.group(2) or tz) if m else None
        return int(dt.datetime.fromisoformat(m.group(1).replace(' ', 'T')).replace(tzinfo=dt.timezone.utc).timestamp()) - off if off is not None else None
    def clock(s):   # '1:31:07.66 p.m.' -> seconds since midnight
        m = re.match(r'(\d{1,2}):(\d{2}):(\d{2}(?:\.\d+)?)\s*([ap])', str(s or '').replace(' ', ' ').replace('\xa0', ' '))
        return (int(m.group(1)) % 12 + (12 if m.group(4) == 'p' else 0)) * 3600 + int(m.group(2)) * 60 + float(m.group(3)) if m else None
    con.create_function('home_utc', 1, home, deterministic=True); con.create_function('stated_utc', 2, stated, deterministic=True)
    con.create_function('clock_s', 1, clock, deterministic=True); con.create_function('tz_offset', 1, offset, deterministic=True)
    is_table = lambda t: con.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (t,)).fetchone() is not None
    cols = lambda t: [r[1] for r in con.execute(f'PRAGMA table_info("{t}")')]
    basis = []
    def fill(t, col, expr, how, note, typ='INTEGER'):
        if not is_table(t) or col not in cols(t): return
        u = col + '_utc'
        if u not in cols(t): con.execute(f'ALTER TABLE "{t}" ADD COLUMN "{u}" {typ}')
        con.execute(f'UPDATE "{t}" SET "{u}" = {expr} WHERE "{u}" IS NULL AND "{col}" IS NOT NULL')
        left = con.execute(f'SELECT count(*) FROM "{t}" WHERE "{u}" IS NULL AND "{col}" IS NOT NULL').fetchone()[0]
        if left: log('times:', left, 'rows of', t, 'have a', col, 'that could not be read')
        basis.append((t, col, u, how, note))
    def have(t, col, u, how, note):
        if is_table(t) and u in cols(t): basis.append((t, col, u, how, note))

    EXACT, ASSUMED = 'stated by the source', 'clock time, taken as ' + HOME_TZ
    apple = 'Apple Health writes each time with its offset from UTC'
    for t in ('records', 'records_earlier'):
        have(t, 'start', 'start_utc', EXACT, apple); have(t, 'end', 'end_utc', EXACT, apple)
        fill(t, 'created', 'stated_utc(created, tz)', EXACT, apple)
    have('correlations', 'start', 'start_utc', EXACT, apple); fill('correlations', 'end', 'stated_utc("end", tz)', EXACT, apple)
    have('workouts', 'start', 'start_utc', EXACT, apple); fill('workouts', 'end', 'stated_utc("end", tz)', EXACT, apple)
    fill('workout_events', 'start', 'stated_utc(start, (SELECT w.tz FROM workouts w WHERE w.id = workout_events.workout_id))', EXACT, apple + '; the offset is the workout\'s')
    fill('ecg', 'recorded', 'stated_utc(recorded, NULL)', EXACT, apple)
    fill('route_points', 'time', "CAST(strftime('%s', time) AS INTEGER)", EXACT, 'GPS routes are stored in UTC')
    # each beat is a clock time within its record: the record's own day, or the next one when the record runs past midnight
    fill('hrv_beats', 'time', '''(SELECT r.start_utc - (CAST(strftime('%s', r.start) AS INTEGER) % 86400) + clock_s(hrv_beats.time)
          + CASE WHEN clock_s(hrv_beats.time) < (CAST(strftime('%s', r.start) AS INTEGER) % 86400) - 60 THEN 86400 ELSE 0 END FROM records r WHERE r.id = hrv_beats.record_id)''',
         EXACT, apple + '; a beat has a clock time, placed on its record\'s day. Kept to the hundredth of a second', 'REAL')
    cpap = 'the machine keeps clock time only, with no time zone'
    for t, col in (('cpap_sessions', 'start'), ('cpap_events', 'time'), ('cpap_pld', 'time'), ('cpap_waveforms', 'start')): fill(t, col, f'home_utc("{col}")', ASSUMED, cpap)
    fill('images', 'sent', 'home_utc("sent")', ASSUMED, 'a photo or screenshot carries clock time only')
    fit = 'Google Fit stores UTC; the local time beside it is ' + HOME_TZ
    for t, pairs in (('fit_sessions', (('start', 'start_utc'), ('end', 'end_utc'))), ('fit_samples', (('start', 'start_utc'), ('end', 'end_utc'))), ('fit_track_laps', (('start', 'start_utc'),)),
                     ('fit_track_points', (('time', 'time_utc'),)), ('fit_intervals', (('start', 'start_utc'), ('end', 'end_utc')))):
        for col, u in pairs: have(t, col, u, EXACT, fit)

    have('online_moments', 'time', 'time_utc', EXACT, 'the personal database stores each moment in UTC; the local time beside it is ' + HOME_TZ)
    derived = 'worked out in the personal database from ' + HOME_TZ + ' clock times'
    for t, colnames in (('online_nights', ('last_active', 'first_active', 'last_video_inside')), ('online_vs_measured', ('asleep_from', 'asleep_to', 'last_active', 'first_active'))):
        for col in colnames: fill(t, col, f'home_utc("{col}")', ASSUMED, derived)
    fill('appointments', 'start', 'home_utc("start")', ASSUMED, 'an appointment has a clock time only')

    # Trips. Apple Health writes every local time in the zone of the phone that made the export, so a trip shows on the home clock.
    # Some records also carry the zone the device was really in (HKTimeZone). Where those name another zone, the local clock times
    # inside that stretch are rewritten in it, so a day and an hour mean the clock where you were. Universal times never change, so
    # this is safe to run again: each run first puts the last run's stretches back on the home clock.
    def local_at(u, z):   # Unix seconds -> 'YYYY-MM-DD HH:MM:SS' on the clock of zone z
        return None if u is None else dt.datetime.fromtimestamp(int(u), ZoneInfo(z)).strftime('%Y-%m-%d %H:%M:%S')
    def off_at(u, z):     # Unix seconds -> the offset of zone z at that instant, as '-0500'
        return None if u is None else dt.datetime.fromtimestamp(int(u), ZoneInfo(z)).strftime('%z')
    con.create_function('local_at', 2, local_at, deterministic=True); con.create_function('off_at', 2, off_at, deterministic=True)
    # the local columns a stretch rewrites: table, (local column, its universal time) pairs, and the offset column that follows the first pair
    MOVABLE = [(t, (('start', 'start_utc'), ('end', 'end_utc'), ('created', 'created_utc')), 'tz') for t in ('records', 'records_earlier')] + [
        (t, (('start', 'start_utc'), ('end', 'end_utc')), 'tz') for t in ('correlations', 'workouts', 'fit_sessions', 'fit_samples', 'fit_intervals')] + [
        ('workout_events', (('start', 'start_utc'),), None), ('fit_track_laps', (('start', 'start_utc'),), 'tz'),
        ('fit_track_points', (('time', 'time_utc'),), None), ('online_moments', (('time', 'time_utc'),), None)]
    def relocate(a, b, z, by='interval'):
        """Rewrite local times on the clock of zone z for instants in [a, b). by='interval': a row's end moves with its start, so the two are
        always on one clock and its length stays right (a night that ends after a stretch begins stays on the clock it started on); other
        times, such as when a record was saved, are moments of their own and move with their own instant. by='own' moves every time with its
        own instant, and by='start' every time in a row that starts in [a, b): putting both back on the home clock undoes any earlier build."""
        n = 0
        for t, pairs, tzcol in MOVABLE:
            if not is_table(t): continue
            have_cols = cols(t)
            for i, (col, u) in enumerate(pairs):
                if col not in have_cols or u not in have_cols: continue
                k = pairs[0][1] if (by == 'start' or by == 'interval' and col == 'end') and pairs[0][1] in have_cols else u   # the instant that decides whether this time moves
                cur = con.execute(f'UPDATE "{t}" SET "{col}" = local_at("{u}", ?) WHERE "{k}" >= ? AND "{k}" < ?', (z, a, b))
                if i == 0:   # count each row once, and give it the offset of its first time
                    n += cur.rowcount
                    if tzcol in have_cols: con.execute(f'UPDATE "{t}" SET "{tzcol}" = off_at("{u}", ?) WHERE "{u}" >= ? AND "{u}" < ?', (z, a, b))
            if t == 'online_moments' and 'day' in have_cols:
                con.execute('UPDATE online_moments SET day = substr(time, 1, 10) WHERE time_utc >= ? AND time_utc < ?', (a, b))
        if is_table('ecg') and 'recorded_utc' in cols('ecg'):   # the ECG keeps its offset inside the text
            con.execute("UPDATE ecg SET recorded = local_at(recorded_utc, ?) || ' ' || off_at(recorded_utc, ?) WHERE recorded_utc >= ? AND recorded_utc < ?", (z, z, a, b))
        return n

    if is_table('time_zones'):   # put the last run's stretches back on the home clock before working them out again
        for a, b in con.execute('SELECT from_utc, to_utc FROM time_zones').fetchall(): relocate(a, b, HOME_TZ, by='own'); relocate(a, b, HOME_TZ, by='start')
    drop('time_zones')
    con.execute('''CREATE TABLE time_zones (zone TEXT, from_utc INTEGER, to_utc INTEGER, from_local TEXT, to_local TEXT, rows_moved INTEGER, evidence TEXT)''')
    TRUST = 12 * 3600   # a home tag within 12 hours of a tag from elsewhere is not trusted: the iPhone's sleep schedule keeps the zone it was set in
    tags = [] if not (is_table('record_meta') and is_table('records')) else con.execute('''SELECT r.start_utc, r.end_utc, m.value, r.source
        FROM record_meta m JOIN records r ON r.id = m.record_id WHERE m.key = 'HKTimeZone' AND r.start_utc IS NOT NULL AND r.end_utc IS NOT NULL
        ORDER BY r.start_utc''').fetchall()
    away = [t for t in tags if t[2] != HOME_TZ]
    import bisect
    starts = [t[0] for t in away]
    def near_away(s, e):
        i = bisect.bisect_left(starts, s - TRUST - 2 * 86400)
        while i < len(away) and away[i][0] <= e + TRUST:
            if away[i][1] >= s - TRUST: return True
            i += 1
        return False
    home = [(s, e) for s, e, z, _ in tags if z == HOME_TZ and not near_away(s, e)]   # sorted by start
    home_starts, home_end_by = [s for s, _ in home], []
    for _, e in home: home_end_by.append(max(e, home_end_by[-1]) if home_end_by else e)   # latest end among home tags so far
    runs = []
    for s, e, z, src in away:   # a run of tags from one other zone, broken by a trusted home tag or a change of zone
        r = runs[-1] if runs else None
        broken = r is None or r['zone'] != z or bisect.bisect_left(home_starts, s) > bisect.bisect_right(home_starts, r['last_start'])
        if broken: runs.append({'zone': z, 'first': s, 'last_start': s, 'to': e, 'n': 0, 'sources': collections.Counter()}); r = runs[-1]
        r['last_start'] = s; r['to'] = max(r['to'], e); r['n'] += 1; r['sources'][src] += 1
    BACK = 36 * 3600   # two stretches in one zone closer than this are one trip: a home tag between them is stale, not a trip home
    for r in runs[:]:
        p = runs[runs.index(r) - 1] if runs.index(r) else None
        if p and p['zone'] == r['zone'] and r['first'] - p['to'] < BACK:
            p['to'] = max(p['to'], r['to']); p['last_start'] = r['last_start']; p['n'] += r['n']; p['sources'].update(r['sources']); runs.remove(r)
    moved = 0
    for r in runs:   # a stretch runs from waking after the last night on the old clock to waking after the last night on the new one
        i = bisect.bisect_left(home_starts, r['first'])
        a = min(home_end_by[i - 1], r['first']) if i else r['first']
        n = relocate(a, r['to'], r['zone']); moved += n
        con.execute('INSERT INTO time_zones VALUES (?,?,?,?,?,?,?)', (r['zone'], a, r['to'], local_at(a, r['zone']), local_at(r['to'], r['zone']), n,
            f"{r['n']} records tagged {r['zone']} by " + ', '.join(f'{k} ({v})' for k, v in r['sources'].most_common())
            + '; starts when the last record tagged with the home zone ends, and ends when the last record tagged with this zone ends'))
    if runs: log('times:', len(runs), 'stretches away from', HOME_TZ, '-', moved, 'rows on their local clock')
    trip = '; inside a stretch listed in time_zones, the local time is the clock where you were'
    basis = [(t, c, u, how, note + trip) if any(t == m[0] for m in MOVABLE + [('ecg',)]) else (t, c, u, how, note) for t, c, u, how, note in basis]

    drop('time_basis')
    con.execute('CREATE TABLE time_basis (table_name TEXT, local_column TEXT, utc_column TEXT, basis TEXT, note TEXT)')
    con.executemany('INSERT INTO time_basis VALUES (?,?,?,?,?)', basis)
    if is_table('records') and is_table('correlations'):
        drop('blood_pressure', 'sleep_stages'); con.execute(VIEW_BLOOD_PRESSURE); con.execute(VIEW_SLEEP_STAGES)
    con.commit(); log('times', len(basis), 'time columns have a universal time')

def merge_duplicates():
    """Tables from before the merge, left by a stage that did not run this time: their rows move into the merged tables."""
    if is_table('me'):
        con.execute(FACTS)
        for k, v in con.execute('SELECT key, value FROM me').fetchall():
            con.execute('INSERT OR REPLACE INTO profile_facts (key, value, basis, source, label, section) VALUES (?,?,?,?,?,?)', (APPLE_FACT + k, v, 'device', 'Apple Health profile', k, 'apple_health'))
        con.execute('DROP TABLE me'); log('merged', 'me into profile_facts')
    if is_table('appointments') and 'source' not in cols_of('appointments'):
        con.execute('ALTER TABLE appointments RENAME TO appointments_before_merge'); con.execute(APPOINTMENTS)
        keep = [c for c in cols_of('appointments_before_merge') if c in ('date', 'time', 'start', 'who', 'kind', 'place', 'status', 'basis', 'import_id', 'start_utc')]
        if 'start_utc' in keep: con.execute('ALTER TABLE appointments ADD COLUMN start_utc INTEGER')
        con.execute(f"INSERT INTO appointments ({', '.join(keep)}, source) SELECT {', '.join(keep)}, 'record' FROM appointments_before_merge")
        con.execute('DROP TABLE appointments_before_merge'); log('merged', 'appointments gained a source column')
    if is_table('therapy_sessions') and is_table('appointments'):
        con.execute("DELETE FROM appointments WHERE source='sessions'")
        con.execute("INSERT INTO appointments (date, who, kind, status, basis, source) SELECT date, clinician, 'therapy session', 'took place', 'a session date kept from the chats', 'sessions' FROM therapy_sessions")
        con.execute('DROP TABLE therapy_sessions'); log('merged', 'therapy_sessions into appointments')
    for t in ('serology', 'catecholamines'):   # panels kept as tables of their own; their results are in results, with a standard panel
        if is_table(t) and is_table('results') and 'std_panel' in cols_of('results'): con.execute(f'DROP TABLE {t}'); log('merged', t, 'is read from results')
    if is_table('doctoralia_appointments'):
        con.execute(APPOINTMENTS)
        old = cols_of('doctoralia_appointments'); keep = [c for c in old if c not in ('doctor',)]
        if 'start_utc' in old and 'start_utc' not in cols_of('appointments'): con.execute('ALTER TABLE appointments ADD COLUMN start_utc INTEGER')
        con.execute("DELETE FROM appointments WHERE source='doctoralia'")
        con.execute(f"INSERT INTO appointments (who, {', '.join(keep)}, source) SELECT doctor, {', '.join(keep)}, 'doctoralia' FROM doctoralia_appointments")
        con.execute('DROP TABLE doctoralia_appointments'); log('merged', 'doctoralia_appointments into appointments')

def old_names():
    """The names readers knew before the merge, as views over the merged tables. A name that is still a table (its stage has not run since) is left alone."""
    def view(name, sql, needs):
        if is_table(name) or not all(is_table(t) for t in needs): return
        drop(name); con.execute(f'CREATE VIEW {name} AS {sql}')
    if is_table('labs') and is_table('results'): con.execute('DROP TABLE labs')
    view('labs', """SELECT test_key, test, test_es, panel AS grp, unit, date, value_num AS value, raw, ref_low, ref_high, source_file,
        kind = 'calculated' AS calculated, CASE WHEN kind = 'calculated' THEN source_note END AS how FROM results WHERE test_key IS NOT NULL AND value_num IS NOT NULL""", ['results'])
    if is_table('profile') and is_table('profile_facts'): con.execute('DROP TABLE profile')
    view('profile', "SELECT coalesce(label, key) AS detail, value, basis, source FROM profile_facts WHERE key NOT LIKE 'apple_health.%'", ['profile_facts'])
    view('me', "SELECT substr(key, 14) AS key, value FROM profile_facts WHERE key LIKE 'apple_health.%'", ['profile_facts'])
    if 'image_id' in (cols_of('studies') if is_table('studies') else []):
        if is_table('imaging_studies'): con.execute('DROP TABLE imaging_studies')
        view('imaging_studies', 'SELECT image_id AS id, image_title AS title, date, modality, report_file, summary, has_report, rot_dir, rot_n, rot_label FROM studies WHERE image_id IS NOT NULL', ['studies'])
    view('therapy_sessions', "SELECT who AS clinician, date FROM appointments WHERE source = 'sessions'", ['appointments'])
    utc = ', start_utc' if is_table('appointments') and 'start_utc' in cols_of('appointments') else ''
    view('doctoralia_appointments', f"""SELECT date, time, start, who AS doctor, specialty, place, online, service, status, basis, mail_status, site_list, emails, in_record{utc}
        FROM appointments WHERE source = 'doctoralia'""", ['appointments'])

MODULES = [   # tables that only some people will have, grouped as optional modules. A reader shows a module only when its tables are there
    ('teeth', 'Teeth', ['dental'], 'Findings and treatment per tooth, from a dentist\'s quote or chart.'),
    ('own_words', 'Your own words', ['own_words'], 'What the person wrote at the time (posts, a message) or declared on a form. Never a finding.'),
    ('health_searches', 'Health searches', ['worry_daily', 'worry_monthly', 'worry_episodes', 'worry_themes', 'worry_illnesses', 'worry_medicine_searches', 'worry_medicines'],
     'Counts of health searches from a search history: by day and month, runs of heavy searching, themes and illnesses named. No search text beyond a few examples per run.'),
    ('time_online', 'Time online', ['online_moments', 'online_nights', 'online_monthly', 'online_hourly', 'online_vs_measured'],
     'When the person was active online, from account activity: the last and first moments of each night, set beside measured sleep.'),
]
def name_modules():
    drop('modules'); con.execute('CREATE TABLE modules (name TEXT PRIMARY KEY, title TEXT, tables TEXT, about TEXT)')
    for name, title, tables, about in MODULES:
        held = [t for t in tables if is_table(t) and con.execute(f'SELECT 1 FROM "{t}" LIMIT 1').fetchone()]   # a module counts when it holds something
        if held: con.execute('INSERT INTO modules VALUES (?,?,?,?)', (name, title, ', '.join(held), about))

GIVEN_CPAP = (given('VAULT_GIVEN_CPAP') + given('VAULT_GIVEN_CPAP_EARLIER') or [None])[0]   # a card, or copies of its summary, given to this build
NEEDS = {'apple': (given('VAULT_GIVEN_APPLE') or [None])[-1], 'cpap': GIVEN_CPAP, 'fit': (given('VAULT_GIVEN_FIT') or [None])[-1], 'imported': IMPORTED}   # stages that read original files; their tables stay as they are when the originals are not here
meta('build_state', 'building'); con.commit()   # readers (the app) wait until this says done
load_tables(); backfill_loads(); con.commit()   # every vault says what was loaded into it, even when that is nothing
con.execute("DELETE FROM _about WHERE key IN ('apple_export', 'cpap_card', 'fit_export')")   # paths to exports, from when they were read from the person's folder
merge_duplicates(); con.commit()   # a vault built before the merge: its tables take the merged shape before any stage writes to them
for st_ in STAGES:
    if st_ in NEEDS and not (NEEDS[st_] and os.path.exists(NEEDS[st_])):
        log('skip', st_, '- nothing of it was given; keeping what the vault holds'); continue
    log('stage', st_); globals()['load_' + st_](); con.commit()
merge_duplicates(); con.commit()   # a vault built before the merge, or by a run that skipped a stage, gets the merged shape
if 'times' not in STAGES: log('stage', 'times'); load_times(); con.commit()   # every build ends by giving each time its universal form
old_names(); con.commit()   # the names the tables had before the merge, as views, for readers that still use them
name_modules(); con.commit()   # which optional modules this vault has
if PART == 'load':   # the first part of a build: the summaries and the record stages follow, and readers keep waiting
    con.execute('PRAGMA wal_checkpoint(TRUNCATE)'); con.close(); log('loaded', DB); sys.exit()
meta('built', dt.datetime.now().isoformat(timespec='seconds')); meta('build_state', 'done'); con.commit()
con.execute('PRAGMA wal_checkpoint(TRUNCATE)'); con.execute('VACUUM'); con.close()
log('done', DB, round(os.path.getsize(DB) / 1e6), 'MB')

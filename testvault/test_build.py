#!/usr/bin/env python3
"""Tests that build the test vaults and check what is in them. Nothing outside a temporary folder is read or written.

  python3 -I testvault/test_build.py

Two vaults: the made-up person from make.py, and a person with no data and no record. Bitácora's own tests open every screen on both.
"""
import os, sys, glob, json, time, shutil, signal, hashlib, sqlite3, zipfile, tempfile, subprocess, unittest, importlib.util

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import make   # noqa: E402
import card   # noqa: E402
import scans   # noqa: E402


def load(rel):
    """A pipeline file, loaded by its path under this repository (make.CODE), as the builders load their helpers."""
    path = os.path.join(make.CODE, rel)
    spec = importlib.util.spec_from_file_location(os.path.splitext(os.path.basename(path))[0], path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod

CATALOGUE = json.load(open(os.path.join(os.path.dirname(HERE), 'catalogue', 'labs.json'), encoding='utf-8'))


def tables(db):
    return [r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table' ORDER BY name")]


def fingerprint(path):
    """Every table's rows, hashed in a fixed order, and every view's definition."""
    db = sqlite3.connect(f'file:{path}?mode=ro', uri=True)
    out = {}
    for t in tables(db):
        h = hashlib.sha256()
        for row in sorted(repr(r) for r in db.execute(f'SELECT * FROM "{t}"')): h.update(row.encode())
        out[t] = h.hexdigest()
    out.update({f'view {n}': s for n, s in db.execute("SELECT name, sql FROM sqlite_master WHERE type='view'")})
    db.close()
    return out


def read_json(path):
    with open(path, encoding='utf-8') as f: return json.load(f)


def reference(script, card=None, apple=None, work=None):
    """What a summary script gave when it read the original files: the scripts kept in testvault/reference/, run on a card folder or an
    export zip. work: files other summaries wrote, which this one reads ({'ah/all.json': …})."""
    with tempfile.TemporaryDirectory() as t:
        src = dict(originals=t, home_time_zone=make.HOME_TZ)
        if card: src['cpap'] = card   # a full path: joined to the folder of originals it stays itself
        if apple: src.update(apple_health='apple_health_export', apple_health_zip=apple)
        make.write_json(os.path.join(t, 'record', 'sources.json'), src)
        for rel, value in (work or {}).items(): make.write_json(os.path.join(t, 'pipeline', rel), value)
        env = {k: v for k, v in os.environ.items() if k not in ('VAULT_RECORD', 'VAULT_DB')}
        subprocess.run([sys.executable, '-I', os.path.join(HERE, 'reference', script), os.path.join(t, 'out.json')], env={**env, 'VAULT_HOME': t}, cwd=t, check=True,
                       stdout=subprocess.DEVNULL)
        return read_json(os.path.join(t, 'out.json'))


def differences(a, b, at='', tol=1e-6):
    """Where two summaries differ, as a list of places: same shape, same text, numbers equal to rounding."""
    if isinstance(a, dict) and isinstance(b, dict):
        out = [f'{at}/{k}: only in one' for k in sorted(set(a) ^ set(b))]
        return out + [d for k in sorted(set(a) & set(b)) for d in differences(a[k], b[k], f'{at}/{k}', tol)]
    if isinstance(a, list) and isinstance(b, list):
        if len(a) != len(b): return [f'{at}: {len(a)} items against {len(b)}']
        return [d for i, (x, y) in enumerate(zip(a, b)) for d in differences(x, y, f'{at}[{i}]', tol)]
    if isinstance(a, (int, float)) and isinstance(b, (int, float)) and not isinstance(a, bool) and not isinstance(b, bool):
        return [] if abs(a - b) <= tol * max(1.0, abs(a), abs(b)) else [f'{at}: {a} against {b}']
    return [] if a == b else [f'{at}: {a!r} against {b!r}']


def add_ecg_and_route(export_zip, out_zip):
    """A copy of an export zip with an ECG recorded in Madrid and a workout route added, as an export holds them."""
    shutil.copy(export_zip, out_zip)
    r = __import__('random').Random(7)
    beats = [(800 if i % 400 == 0 else 0) + r.randint(-20, 20) for i in range(15360)]   # 30 s at 512 Hz, a beat every 400 samples
    ecg = ['Name,Elena Prueba Sanz', 'Recorded Date,2026-08-15 10:00:00 -0500', 'Classification,Sinus Rhythm', 'Software Version,11.0', 'Device,"Watch7,1"',
           'Sample Rate,512 hertz', 'Lead,Lead I', 'Unit,µV', ''] + [str(v) for v in beats]
    gpx = ['<?xml version="1.0" encoding="UTF-8"?>', '<gpx><trk><trkseg>'] + [
        f'<trkpt lon="{-74.05 + i * 0.0004:.6f}" lat="{4.65 + i * 0.0003:.6f}"><ele>2600</ele><time>2026-09-01T12:{i:02d}:00Z</time></trkpt>' for i in range(40)] + ['</trkseg></trk></gpx>']
    with zipfile.ZipFile(out_zip, 'a', zipfile.ZIP_DEFLATED) as z:
        z.writestr('apple_health_export/electrocardiograms/ecg_2026-08-15.csv', '\n'.join(ecg) + '\n')
        z.writestr('apple_health_export/workout-routes/route_2026-09-01_7.00am.gpx', '\n'.join(gpx) + '\n')
    return out_zip


def later_export(export_zip, out_zip, before='2026-07-01'):
    """The export the same person would hand over some days later, as Apple writes one: heart-rate samples from before a date are replaced by
    one average an hour, one heart-rate-variability reading has lost its place, the first workout is gone, three new days of steps are there,
    and the zip has no ECG and no route. Returns what changed, for the tests to count."""
    import re as _re, collections as _c
    with zipfile.ZipFile(export_zip) as z: text = z.read('apple_health_export/export.xml').decode('utf-8')
    hr = _re.compile(r'  <Record type="HKQuantityTypeIdentifierHeartRate"([^>]*?) startDate="([^"]+)"([^>]*?) value="([^"]+)">\n   <MetadataEntry[^>]*/>\n  </Record>\n')
    hours = _c.OrderedDict(); dense = 0
    for m in hr.finditer(text):
        if m.group(2) < before: hours.setdefault(m.group(2)[:13], []).append(float(m.group(4))); dense += 1
    done = set()
    def thin(m):
        if m.group(2) >= before: return m.group(0)
        h = m.group(2)[:13]
        if h in done: return ''
        done.add(h); at = f'{h}:00:00 -0500'
        return (f'  <Record type="HKQuantityTypeIdentifierHeartRate" sourceName="Apple Watch de Elena" sourceVersion="11.0" unit="count/min" creationDate="{at}" startDate="{at}" '
                f'endDate="{h}:59:59 -0500" value="{sum(hours[h]) / len(hours[h]):.2f}"/>\n')
    text = hr.sub(thin, text)
    beats = _re.search(r'  <Record type="HKQuantityTypeIdentifierHeartRateVariabilitySDNN"[^>]*>\n   <HeartRateVariabilityMetadataList>.*?  </Record>\n', text, _re.S)
    if beats: text = text.replace(beats.group(0), '', 1)
    workout = _re.search(r'  <Workout .*?  </Workout>\n', text, _re.S); text = text.replace(workout.group(0), '', 1)
    new = [f'  <Record type="HKQuantityTypeIdentifierStepCount" sourceName="iPhone de Elena" sourceVersion="26.0" unit="count" creationDate="2026-11-0{d} {h:02d}:58:00 -0500" '
           f'startDate="2026-11-0{d} {h:02d}:02:00 -0500" endDate="2026-11-0{d} {h:02d}:58:00 -0500" value="{400 + 10 * h + d}"/>' for d in (1, 2, 3) for h in range(8, 20)]
    text = text.replace('</HealthData>', '\n'.join(new) + '\n</HealthData>').replace('<ExportDate value="2026-11-01', '<ExportDate value="2026-11-05')
    with zipfile.ZipFile(out_zip, 'w', zipfile.ZIP_DEFLATED) as z: z.writestr('apple_health_export/export.xml', text)
    return dict(dense=dense, hours=len(hours), new=len(new), beats=2 if beats else 0)


def with_beats(export_zip):
    """Gives the export's first heart-rate-variability reading its beat-to-beat list, as the watch records one."""
    with zipfile.ZipFile(export_zip) as z: members = {n: z.read(n) for n in z.namelist()}
    text = members['apple_health_export/export.xml'].decode('utf-8'); import re as _re
    m = _re.search(r'(  <Record type="HKQuantityTypeIdentifierHeartRateVariabilitySDNN"[^>]*)/>\n', text)
    text = text.replace(m.group(0), m.group(1) + '>\n   <HeartRateVariabilityMetadataList>\n    <InstantaneousBeatsPerMinute bpm="61" time="3:10:01.00 a.m."/>\n'
                        '    <InstantaneousBeatsPerMinute bpm="64" time="3:10:02.00 a.m."/>\n   </HeartRateVariabilityMetadataList>\n  </Record>\n', 1)
    members['apple_health_export/export.xml'] = text.encode('utf-8')
    with zipfile.ZipFile(export_zip, 'w', zipfile.ZIP_DEFLATED) as z:
        for n, b in members.items(): z.writestr(n, b)
    return export_zip


class Vaults(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory(prefix='vault-test-')
        os.environ['QUIET'] = '1'
        cls.path = make.make(os.path.join(cls.tmp.name, 'made-up'))
        cls.empty_path = make.make(os.path.join(cls.tmp.name, 'empty'), empty=True)
        cls.db = sqlite3.connect(f'file:{cls.path}?mode=ro', uri=True)
        cls.empty = sqlite3.connect(f'file:{cls.empty_path}?mode=ro', uri=True)

    @classmethod
    def tearDownClass(cls):
        cls.db.close(); cls.empty.close(); cls.tmp.cleanup()

    def one(self, sql, db=None):
        return (db or self.db).execute(sql).fetchone()[0]

    # ---- the made-up person
    def test_apple_health_is_loaded(self):
        for kind in ('HeartRate', 'RestingHeartRate', 'HeartRateVariabilitySDNN', 'StepCount', 'SleepAnalysis', 'BodyMass', 'OxygenSaturation'):
            self.assertGreater(self.one(f"SELECT count(*) FROM records WHERE type = '{kind}'"), 0, kind)
        self.assertEqual(self.one('SELECT count(*) FROM workouts'), 75)
        self.assertEqual(self.one('SELECT count(*) FROM blood_pressure'), 26)
        self.assertGreater(self.one('SELECT count(*) FROM sleep_stages'), 0)
        self.assertEqual(self.one("SELECT value FROM profile_facts WHERE key = 'apple_health.BiologicalSex'"), 'Female')

    def test_every_time_has_a_universal_time(self):
        self.assertEqual(self.one('SELECT count(*) FROM records WHERE start_utc IS NULL'), 0)

    def test_the_trip_is_found_and_put_on_its_clock(self):
        rows = self.db.execute('SELECT zone, from_local, to_local, rows_moved FROM time_zones').fetchall()
        self.assertEqual(len(rows), 1, rows)
        zone, start, end, moved = rows[0]
        self.assertEqual(zone, 'Europe/Madrid')
        self.assertTrue('2026-08-09' <= start[:10] <= '2026-08-10' and end[:10] == '2026-08-20', (start, end))
        self.assertGreater(moved, 1000)
        # a night in Madrid shows its own clock: asleep after midnight there, not in the early evening at home
        self.assertEqual(self.one("SELECT DISTINCT tz FROM records WHERE type = 'SleepAnalysis' AND start LIKE '2026-08-15 01:%'"), '+0200')

    def test_a_row_is_on_one_clock(self):
        # a night that ends after the trip's stretch begins keeps its start and end on the same clock, so its length is right
        self.assertEqual(self.one('''SELECT count(*) FROM records WHERE start_utc IS NOT NULL AND end_utc IS NOT NULL
            AND abs((julianday(end) - julianday(start)) * 86400 - (end_utc - start_utc)) > 60'''), 0)

    def test_every_lab_result_is_catalogued_and_quoted(self):
        self.assertEqual(self.one('SELECT count(*) FROM results'), sum(len(t) for _, _, panels in make.REPORTS for _, t in panels))
        self.assertEqual(self.one('SELECT count(*) FROM results WHERE std_key IS NULL'), 0,
                         self.db.execute('SELECT DISTINCT panel, test FROM results WHERE std_key IS NULL').fetchall())
        self.assertEqual(self.one('SELECT count(*) FROM results WHERE verified = 1'), self.one('SELECT count(*) FROM results'))
        # a urine test is told from a blood test of the same printed name by the report's heading
        self.assertEqual(self.one("SELECT std_key FROM results WHERE test = 'GLUCOSA'"), 'urine_glucose')
        self.assertEqual(self.one("SELECT DISTINCT std_key FROM results WHERE test = 'Glucosa'"), 'glucose')
        self.assertEqual(self.one("SELECT std_value FROM results WHERE test = 'VDRL'"), 'Non-reactive')
        self.assertEqual(self.one("SELECT flag FROM results WHERE test = 'Hierro' AND date = '2026-05-12'"), 'low')

    def test_lab_panels_follow_the_catalogue(self):
        self.assertEqual([r[0] for r in self.db.execute('SELECT name FROM lab_panels ORDER BY rank')], [p['name'] for p in CATALOGUE['panels']])

    def test_old_names_still_answer(self):
        for view in ('labs', 'profile', 'me', 'imaging_studies', 'doctoralia_appointments', 'therapy_sessions'):
            self.assertIsNotNone(self.one(f'SELECT count(*) FROM "{view}"'), view)

    def test_the_record_is_loaded(self):
        self.assertEqual(self.one("SELECT value FROM profile_facts WHERE key = 'name'"), 'Elena Prueba Sanz')
        self.assertEqual(self.one('SELECT count(*) FROM treatments'), 5)
        self.assertEqual(self.one('SELECT count(*) FROM conditions'), 2)
        self.assertEqual(self.one('SELECT count(*) FROM followups'), 2)
        self.assertEqual(self.one('SELECT count(*) FROM documents'), 5)
        self.assertEqual(self.one("SELECT count(*) FROM events WHERE source_file IS NULL"), 2)   # events with no document are kept
        self.assertEqual(self.one("SELECT type FROM studies"), 'Ultrasound')

    def test_the_record_quotes_live_numbers(self):
        # the scripts in pipeline/ read her export from sources.json, and the record's text fills in numbers worked out from it
        text = self.one("SELECT text FROM events WHERE title = 'A cold'")
        self.assertNotIn('{', text)
        self.assertRegex(text, r'was \d+ on the third day, against \d+ on average in August; she logged 75 workouts')

    def test_the_record_quotes_blood_oxygen_from_her_export(self):
        # pipeline/spo2/agg.py works the blood oxygen summary out from her export on every build, so the record's text can quote it
        person = os.path.dirname(self.path)
        with zipfile.ZipFile(os.path.join(person, 'originals', 'apple-health-2026-11-01.zip')) as z:
            days = sorted(line.split('startDate="')[1][:10] for line in z.read('apple_health_export/export.xml').decode().splitlines() if 'IdentifierOxygenSaturation' in line)
        self.assertEqual(len(days), 4 * 183)   # four readings on each night she slept
        with open(os.path.join(person, 'pipeline', 'core.json'), encoding='utf-8') as fh: rows = dict(json.load(fh)['sources']['included'])
        self.assertRegex(rows['Watch blood oxygen'], f'^{len(days)} readings from {days[0]} to {days[-1]}, with a median of 9\\d% asleep$')
        # every reading falls in a night's sleep as her watch recorded it, the trip's nights included
        with open(os.path.join(person, 'pipeline', 'spo2', 'agg.json'), encoding='utf-8') as fh: agg = json.load(fh)
        self.assertEqual((agg['n'], agg['nSleep'], agg['nAwake'], agg['nights'], agg['perNight']), (732, 732, 0, 183, 4))

    def test_a_build_stops_on_a_blood_oxygen_summary_from_another_export(self):
        # a build by hand that reads a new export with ah/all.py and skips spo2/agg.py would quote the earlier export's readings
        person = os.path.dirname(self.path); code = os.path.join(os.path.dirname(person), 'code'); p = os.path.join(person, 'pipeline', 'spo2', 'agg.json')
        with open(p, encoding='utf-8') as fh: kept = fh.read()
        env = {k: v for k, v in os.environ.items() if k not in ('VAULT_RECORD', 'VAULT_DB')}
        try:
            make.write_json(p, dict(json.loads(kept), n=700, last='2026-10-23'))
            r = subprocess.run([sys.executable, '-I', os.path.join(code, 'pipeline', 'build2.py')], cwd=person, env={**env, 'VAULT_HOME': person}, capture_output=True, text=True)
        finally:
            make.write(p, kept)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn('Run pipeline/spo2/agg.py', r.stderr)
        self.assertIn('2026-10-23', r.stderr)

    def test_the_export_is_kept_as_given(self):
        person = os.path.dirname(self.path); home = os.path.join(person, 'originals')
        self.assertEqual(os.listdir(home), ['apple-health-2026-11-01.zip'])   # named by its export date, never unpacked
        with open(os.path.join(person, 'record', 'sources.json')) as fh: src = json.load(fh)
        self.assertEqual(src['home_time_zone'], 'America/Bogota')   # the zone her watch named most
        self.assertNotIn('apple_health_zip', src)   # the vault holds the export; the record names no path to it

    def test_the_export_reads_the_same_from_a_folder(self):
        """An export given as the unpacked folder gives the vault the same Apple tables, and the same daily summary, as the zip did."""
        person = os.path.dirname(self.path); base = os.path.dirname(person)
        with tempfile.TemporaryDirectory(dir=base) as other:
            with zipfile.ZipFile(os.path.join(base, 'given', 'export.zip')) as z: z.extractall(os.path.join(other, 'unpacked'))
            twin = os.path.join(base, os.path.basename(other) + '-person'); os.makedirs(twin); self.addCleanup(shutil.rmtree, twin, True)
            make.run(twin, 'loaders/intake.py', twin, os.path.join(other, 'unpacked', 'apple_health_export'), '--quiet')
            apple = ('records', 'record_meta', 'correlations', 'workouts', 'workout_stats', 'activity_summaries')
            a, b = fingerprint(os.path.join(twin, 'health.sqlite')), fingerprint(self.path)
            self.assertEqual({t: a[t] for t in apple}, {t: b[t] for t in apple})
            self.assertEqual(read_json(os.path.join(twin, 'pipeline', 'ah', 'all.json')), read_json(os.path.join(person, 'pipeline', 'ah', 'all.json')))

    def test_intake_tells_exports_apart(self):
        sys.path.insert(0, os.path.join(os.path.dirname(HERE), 'loaders')); import intake
        with tempfile.TemporaryDirectory() as t:
            def zipped(name, files):
                p = os.path.join(t, name)
                with zipfile.ZipFile(p, 'w') as z:
                    for f in files: z.writestr(f, 'x')
                return p
            self.assertEqual(intake.recognise(zipped('export.zip', ['apple_health_export/export.xml', 'apple_health_export/export_cda.xml'])), ('apple', 'apple_health_export'))
            self.assertEqual(intake.recognise(zipped('card.zip', ['SD/STR.edf', 'SD/DATALOG/20260101/a_PLD.edf'])), ('cpap', 'SD'))
            self.assertEqual(intake.recognise(zipped('takeout.zip', ['Takeout/Fit/Daily activity metrics/2026-01-01.csv'])), ('fit', ''))
            self.assertEqual(intake.recognise(zipped('photos.zip', ['IMG_0001.jpg'])), (None, None))
            os.makedirs(os.path.join(t, 'card', 'DATALOG')); open(os.path.join(t, 'card', 'STR.edf'), 'w').close()
            self.assertEqual(intake.recognise(os.path.join(t, 'card')), ('cpap', ''))

    def test_intake_check_and_json_answers(self):
        script = os.path.join(os.path.dirname(HERE), 'loaders', 'intake.py')
        with tempfile.TemporaryDirectory() as t:
            def zipped(name, files):
                p = os.path.join(t, name)
                with zipfile.ZipFile(p, 'w') as z:
                    for f, body in files.items(): z.writestr(f, body)
                return p
            apple = zipped('export.zip', {'apple_health_export/export.xml': '<HealthData><ExportDate value="2026-10-05 08:00:00 -0500"/></HealthData>'})
            card = zipped('card.zip', {'STR.edf': 'x', 'DATALOG/20260101/a_PLD.edf': 'x'})
            open(os.path.join(t, 'notes.txt'), 'w').close()
            got = json.loads(subprocess.run([sys.executable, '-I', script, '--check', apple, card, os.path.join(t, 'notes.txt'), os.path.join(t, 'gone.zip')],
                                            capture_output=True, text=True, check=True).stdout)
            self.assertEqual(got, [dict(file='export.zip', kind='apple', label='Apple Health export of 2026-10-05'),
                                   dict(file='card.zip', kind='cpap', label='CPAP card'),
                                   dict(file='notes.txt', kind=None, reason='not an Apple Health export, a CPAP card, a Google Takeout or a folder of scans (DICOM)'),
                                   dict(file='gone.zip', kind=None, reason='not found')])
            # a card alone names no time zone: the JSON answer says what is needed, and nothing is built
            env = {k: v for k, v in os.environ.items() if k not in ('VAULT_RECORD', 'VAULT_DB', 'VAULT_HOME')}
            r = subprocess.run([sys.executable, '-I', script, os.path.join(t, 'person'), card, '--json'], capture_output=True, text=True, env=env)
            self.assertEqual(r.returncode, 2)
            self.assertEqual(json.loads(r.stdout)['needs'], 'tz')
            self.assertFalse(os.path.exists(os.path.join(t, 'person', 'health.sqlite')))

    def test_intake_tells_cards_from_earlier_summary_copies(self):
        sys.path.insert(0, os.path.join(os.path.dirname(HERE), 'loaders')); import intake
        def edf(first, n):   # an EDF header as the card writes it: start date dd.mm.yy, one record a day
            h = bytearray(b' ' * 256); h[168:176] = first.encode(); h[236:244] = str(n).ljust(8).encode(); return bytes(h)
        with tempfile.TemporaryDirectory() as t:
            def zipped(name, files):
                p = os.path.join(t, name)
                with zipfile.ZipFile(p, 'w') as z:
                    for f, body in files.items(): z.writestr(f, body)
                return p
            old = zipped('old.zip', {'SD/STR.edf': edf('01.03.25', 366), 'SD/DATALOG/20250301/a.edf': 'x'})   # nights to 2026-03-01
            new = zipped('new.zip', {'STR.edf': edf('01.09.25', 366), 'DATALOG/20260101/a.edf': 'x'})         # nights to 2026-09-01
            kept = zipped('kept.zip', {'cpap-earlier/STR-2025-12-01.edf': edf('01.12.24', 366), 'cpap-earlier/SETTINGS-2025-12-01/RGL.tgt': 'r'})
            self.assertEqual(intake.describe(new)['label'], 'CPAP card, nights to 2026-09-01')
            self.assertEqual(intake.describe(kept), dict(file='kept.zip', kind='cpap_earlier', label='Earlier CPAP summaries (1 copy), nights 2024-12-01 to 2025-12-01'))
            # what intake does with them (each card's files, oldest first, and the copies filling the days no card holds) is in IntakeAppend

    def test_nothing_is_written_beside_the_code(self):
        code = os.path.join(os.path.dirname(os.path.dirname(self.path)), 'code')
        written = [os.path.relpath(os.path.join(r, f), code) for r, _, fs in os.walk(code) for f in fs
                   if not f.endswith(('.py', '.js', '.swift')) and '__pycache__' not in r and not r.endswith('catalogue')]
        self.assertEqual(written, [])

    def test_no_optional_module_without_its_data(self):
        self.assertEqual(self.one('SELECT count(*) FROM modules'), 0)

    def test_a_second_build_changes_nothing(self):
        before = fingerprint(self.path)
        make.run(os.path.dirname(self.path), 'loaders/build_db.py')
        after = fingerprint(self.path)
        changed = sorted(k for k in before.keys() | after.keys() if before.get(k) != after.get(k) and k != '_about')
        self.assertEqual(changed, [])

    # ---- a person with nothing
    def test_lab_tests_follow_the_catalogue(self):
        with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'catalogue', 'labs.json'), encoding='utf-8') as fh:
            n = sum(len(p['tests']) for p in json.load(fh)['panels'])
        self.assertEqual(self.one('SELECT count(*) FROM lab_tests'), n)
        ins = lambda k: self.one(f"SELECT inputs FROM lab_tests WHERE key='{k}'")
        self.assertEqual(json.loads(ins('homa')), ['insulin', 'glucose'])
        self.assertEqual(json.loads(ins('iron_sat')), ['fe', 'tibc'])
        self.assertIsNone(ins('ldl'))
        self.assertEqual(self.one("SELECT read FROM lab_tests WHERE key='band'"), 0)
        self.assertEqual(self.one("SELECT read FROM lab_tests WHERE key='hdl'"), 1)

    def test_followups_carry_about_and_as_of(self):
        about, as_of = self.db.execute("SELECT about, as_of FROM followups WHERE title='Repeat TSH and free T4'").fetchone()
        self.assertEqual(json.loads(about), ['lab:tsh', 'lab:ft4'])
        self.assertEqual(as_of, '2026-10-20')
        self.assertEqual(self.db.execute("SELECT about, as_of FROM followups WHERE title='Thyroid nodule, 4 mm'").fetchone(), (None, None))

    def test_a_record_edit_removes_a_note(self):
        self.assertEqual(self.one('SELECT count(*) FROM followups'), 2)
        self.assertEqual(self.one("SELECT count(*) FROM followups WHERE title='An old lab note'"), 0)

    def test_an_empty_vault_builds_with_nothing_in_it(self):
        full = [t for t in tables(self.empty) if t not in ('_about', 'lab_panels', 'lab_tests', 'time_basis', 'sources') and not t.startswith('search_')   # the search index's own tables
                and self.one(f'SELECT count(*) FROM "{t}"', self.empty)]
        self.assertEqual(full, [])
        self.assertEqual(self.one('SELECT count(*) FROM modules', self.empty), 0)
        # with no sources, the scripts in pipeline/ wrote their empty files
        pipe = os.path.join(os.path.dirname(self.empty_path), 'pipeline')
        for f, empty in (('ah/all.json', {}), ('ah/ecg.json', []), ('ah/routes.json', []), ('cpap/str.json', []), ('cpap/nights2.json', {}), ('spo2/agg.json', {}), ('img/scans.json', [])):
            with open(os.path.join(pipe, f), encoding='utf-8') as fh: self.assertEqual(json.load(fh), empty, f)


class Card(unittest.TestCase):
    """testvault/card.py: the made-up CPAP card is one the pipeline reads as it reads a real card."""
    NIGHTS = ['2026-09-0%d' % d for d in range(1, 6)]

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory(prefix='vault-test-'); os.environ['QUIET'] = '1'
        cls.card = os.path.join(cls.tmp.name, 'card'); card.write(cls.card, cls.NIGHTS)
        cls.path = make.make(os.path.join(cls.tmp.name, 'p'), new=True, extra=[cls.card])
        cls.db = sqlite3.connect(f'file:{cls.path}?mode=ro', uri=True)

    @classmethod
    def tearDownClass(cls):
        cls.db.close(); cls.tmp.cleanup()

    def test_card_is_recognised(self):
        intake = load('loaders/intake.py')
        self.assertEqual(intake.recognise(self.card), ('cpap', ''))
        self.assertEqual(intake.card_nights(self.card, '')[1], self.NIGHTS[-1])

    def test_card_loads_with_todays_loader(self):
        one = lambda q: self.db.execute(q).fetchone()[0]
        self.assertEqual(one('SELECT count(DISTINCT night) FROM cpap_sessions'), len(self.NIGHTS))
        self.assertGreaterEqual(one("SELECT count(*) FROM cpap_events WHERE type='Obstructive Apnea'"), len(self.NIGHTS))
        self.assertEqual(one("SELECT count(*) FROM cpap_waveforms WHERE signal='Flow'"), len(self.NIGHTS))
        self.assertEqual(one("SELECT count(DISTINCT date) FROM cpap_str WHERE signal='Duration' AND value>0"), len(self.NIGHTS))
        with open(os.path.join(os.path.dirname(self.path), 'pipeline', 'cpap', 'nights2.json')) as f: nights = json.load(f)
        self.assertEqual(sorted(nights), self.NIGHTS)
        self.assertTrue(all(20 <= n['mins'] <= 40 and n['O'] >= 1 and n['p50'] > 4 for n in nights.values()))

    def test_a_night_is_the_same_in_every_copy(self):
        a, _ = card.night_files('2026-09-03'); b, _ = card.night_files('2026-09-03')
        self.assertEqual(a, b)
        short, _ = card.night_files('2026-09-03', short=True)
        self.assertLess(len(short['20260903_230000_PLD.edf']), len(a['20260903_230000_PLD.edf']))


class SummariesFromVault(unittest.TestCase):
    """The summaries in pipeline/ are worked out from the vault, and equal what the same scripts gave when they read the original files."""
    NIGHTS = ['2026-09-%02d' % d for d in range(10, 17)]

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory(prefix='vault-test-'); os.environ['QUIET'] = '1'
        cls.card = os.path.join(cls.tmp.name, 'card'); card.write(cls.card, cls.NIGHTS)
        cls.person = os.path.dirname(make.make(os.path.join(cls.tmp.name, 'p'), extra=[cls.card]))
        cls.plain = os.path.dirname(make.make(os.path.join(cls.tmp.name, 'plain'), new=True))   # no CPAP card
        # a person from the same export with an ECG and a workout route added, as an export holds them, and the same card
        cls.export = add_ecg_and_route(os.path.join(cls.tmp.name, 'p', 'given', 'export.zip'), os.path.join(cls.tmp.name, 'export-rich.zip'))
        cls.rich = os.path.join(cls.tmp.name, 'p', 'rich'); os.makedirs(cls.rich); make.run(cls.rich, 'loaders/intake.py', cls.rich, cls.export, cls.card, '--quiet')
        cls.cardonly = os.path.join(cls.tmp.name, 'p', 'cardonly'); os.makedirs(cls.cardonly); make.run(cls.cardonly, 'loaders/intake.py', cls.cardonly, cls.card, '--tz', make.HOME_TZ, '--quiet')
        for person in (cls.person, cls.rich, cls.cardonly): shutil.rmtree(os.path.join(person, 'originals'))   # from here on, nothing original is on disk
        cls.ref = {}

    def reference(self, name):
        """A reference summary of the richer export and the card, worked out once."""
        if name not in self.ref:
            if name == 'spo2_agg.py': work = {'ah/all.json': self.reference('ah_all.py'), 'cpap/nights2.json': self.reference('cpap_full.py')}
            else: work = None
            self.ref[name] = reference(name, card=self.card, apple=self.export, work=work)
        return self.ref[name]

    @classmethod
    def tearDownClass(cls): cls.tmp.cleanup()

    def summary(self, script, rel, person=None):
        person = person or self.person
        make.run(person, script)
        return read_json(os.path.join(person, 'pipeline', rel))

    def test_str_from_vault(self):
        want = [{k: v for k, v in day.items() if not k.startswith('Crc')} for day in reference('cpap_str.py', card=self.card)]
        got = self.summary('pipeline/cpap/str.py', 'cpap/str.json')
        self.assertEqual(len(got), len(want)); self.assertEqual(differences(got, want), [])

    def test_nights_from_vault(self):
        want = reference('cpap_full.py', card=self.card)
        got = self.summary('pipeline/cpap/full.py', 'cpap/nights2.json')
        self.assertEqual(sorted(got), self.NIGHTS); self.assertEqual(differences(got, want), [])

    def test_all_from_vault(self):
        want = self.reference('ah_all.py')
        got = self.summary('pipeline/ah/all.py', 'ah/all.json', self.rich)
        self.assertGreater(len(got['daily']['steps']), 150); self.assertGreater(len(got['bed']), 150); self.assertTrue(got['workouts'] and got['rings'] and got['bp'])
        self.assertEqual(differences(got, want), [])   # she flies to Madrid in August: days and nights stay on the home clock, as the export wrote them

    def test_ecg_from_vault(self):
        want = self.reference('ah_ecg.py')
        got = self.summary('pipeline/ah/ecg.py', 'ah/ecg.json', self.rich)
        self.assertEqual([(e['t'], e['c']) for e in got], [('2026-08-15 10:00', 'Sinus Rhythm')])   # recorded in Madrid, told on the home clock
        self.assertTrue(got[0]['hr'] and len(got[0]['s']) == 1280)
        self.assertEqual(differences(got, want), [])

    def test_routes_from_vault(self):
        want = self.reference('ah_routes.py')
        got = self.summary('pipeline/ah/routes.py', 'ah/routes.json', self.rich)
        self.assertEqual([(x['d'], len(x['xy'])) for x in got], [('2026-09-01', 40)]); self.assertGreater(got[0]['km'], 1)
        self.assertEqual(differences(got, want), [])

    def test_oxygen_from_vault(self):
        want = self.reference('spo2_agg.py')
        make.run(self.rich, 'pipeline/ah/all.py'); make.run(self.rich, 'pipeline/cpap/full.py')
        got = self.summary('pipeline/spo2/agg.py', 'spo2/agg.json', self.rich)
        self.assertGreater(got['nSleep'], 100); self.assertTrue(any(label.startswith('Asleep, mask off') for label, _ in got['groups']), got['groups'])   # the card's nights are matched
        self.assertEqual(differences(got, want), [])

    def test_no_apple_writes_empty(self):
        for script, rel, empty in (('pipeline/ah/all.py', 'ah/all.json', {}), ('pipeline/ah/ecg.py', 'ah/ecg.json', []), ('pipeline/ah/routes.py', 'ah/routes.json', []),
                                   ('pipeline/spo2/agg.py', 'spo2/agg.json', {})):
            self.assertEqual(self.summary(script, rel, self.cardonly), empty, script)

    def test_record_numbers_unchanged(self):
        """The record built from the vault's summaries is the record built from the summaries that read the files."""
        got = read_json(os.path.join(self.person, 'pipeline', 'core_built.json'))
        twin = os.path.join(self.tmp.name, 'p', 'twin'); shutil.copytree(self.person, twin)
        plain = os.path.join(self.tmp.name, 'p', 'given', 'export.zip')
        ref = {'ah/all.json': reference('ah_all.py', apple=plain), 'ah/ecg.json': reference('ah_ecg.py', apple=plain), 'ah/routes.json': reference('ah_routes.py', apple=plain),
               'cpap/str.json': reference('cpap_str.py', card=self.card), 'cpap/nights2.json': reference('cpap_full.py', card=self.card)}
        ref['spo2/agg.json'] = reference('spo2_agg.py', apple=plain, work={k: ref[k] for k in ('ah/all.json', 'cpap/nights2.json')})
        for rel, value in ref.items(): make.write_json(os.path.join(twin, 'pipeline', rel), value)
        make.run(twin, 'pipeline/build2.py')
        self.assertEqual(differences(got, read_json(os.path.join(twin, 'pipeline', 'core_built.json'))), [])

    def test_no_cpap_writes_empty(self):
        self.assertEqual(self.summary('pipeline/cpap/str.py', 'cpap/str.json', self.plain), [])
        self.assertEqual(self.summary('pipeline/cpap/full.py', 'cpap/nights2.json', self.plain), {})


CPAP_TABLES = ('cpap_sessions', 'cpap_pld', 'cpap_waveforms', 'cpap_events', 'cpap_str', 'cpap_files')


class CpapAppend(unittest.TestCase):
    """A CPAP card copy adds to the vault what the vault lacks. After every load the given card and the person's originals are deleted,
    so nothing here can lean on an earlier original."""
    N = ['2026-09-%02d' % d for d in range(1, 14)]

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory(prefix='vault-test-'); os.environ['QUIET'] = '1'
        make.copy_code(os.path.join(cls.tmp.name, 'code')); cls.count = 0

    @classmethod
    def tearDownClass(cls): cls.tmp.cleanup()

    def person(self, *cards):
        """A person given these card copies one after another: each is (nights, options for card.write)."""
        type(self).count += 1; person = os.path.join(self.tmp.name, f'person{self.count}'); os.makedirs(person)
        for nights, options in cards: self.give(person, nights, **options)
        return person

    def give(self, person, nights, **options):
        folder = os.path.join(self.tmp.name, 'given-card'); card.write(folder, nights, **options)
        try: make.run(person, 'loaders/intake.py', person, folder, '--tz', make.HOME_TZ, '--quiet')
        finally:
            shutil.rmtree(folder); shutil.rmtree(os.path.join(person, 'originals'), ignore_errors=True)

    def db(self, person):
        con = sqlite3.connect(f'file:{os.path.join(person, "health.sqlite")}?mode=ro', uri=True); self.addCleanup(con.close); return con

    def cpap(self, person):
        """What the vault holds of the card, table by table, and the night summaries worked out from it."""
        fp = fingerprint(os.path.join(person, 'health.sqlite'))
        return {**{t: fp[t] for t in CPAP_TABLES}, 'nights2': read_json(os.path.join(person, 'pipeline', 'cpap', 'nights2.json')),
                'str': read_json(os.path.join(person, 'pipeline', 'cpap', 'str.json'))}

    def test_two_loads_equal_one(self):
        two = self.person((self.N[:10], {}), (self.N, {})); one = self.person((self.N, {}))
        self.assertEqual(self.cpap(two), self.cpap(one))
        loads = self.db(two).execute("SELECT kind, first, last, added FROM loads ORDER BY id").fetchall()
        self.assertEqual([(k, a, b) for k, a, b, n in loads], [('cpap', self.N[0], self.N[9]), ('cpap', self.N[10], self.N[12])])
        self.assertTrue(all(n > 0 for *_, n in loads))
        self.assertEqual(self.db(two).execute('SELECT count(DISTINCT night) FROM cpap_sessions').fetchone()[0], 13)

    def test_grown_file_is_reloaded(self):
        """A card copied while the last session was still being written: the next copy's longer file takes its place, and the night is counted once."""
        two = self.person((self.N[:10], dict(short_last=True)), (self.N, {})); one = self.person((self.N, {}))
        q = "SELECT count(*), sum(duration_s) FROM cpap_sessions WHERE night=? AND kind='PLD'"
        self.assertEqual(self.db(two).execute(q, (self.N[9],)).fetchone(), self.db(one).execute(q, (self.N[9],)).fetchone())
        for sql in ("SELECT count(*) FROM cpap_pld p JOIN cpap_sessions s ON s.id=p.session_id WHERE s.night='2026-09-10'", "SELECT count(*) FROM cpap_events WHERE night='2026-09-10'",
                    "SELECT count(*) FROM cpap_waveforms w JOIN cpap_sessions s ON s.id=w.session_id WHERE s.night='2026-09-10'", 'SELECT count(*) FROM cpap_pld', 'SELECT count(*) FROM cpap_events'):
            self.assertEqual(self.db(two).execute(sql).fetchone(), self.db(one).execute(sql).fetchone(), sql)
        self.assertEqual(self.cpap(two)['nights2'], self.cpap(one)['nights2'])

    def test_a_shorter_file_from_an_older_copy_is_left_out(self):
        """An older copy of the card, made while a session was still being written, given after the newer one: the vault keeps the whole session."""
        two = self.person((self.N, {}), (self.N[:10], dict(short_last=True))); one = self.person((self.N, {}))
        self.assertEqual(self.cpap(two), self.cpap(one))

    def test_a_card_in_a_folder_with_a_colon_in_its_name(self):
        """A folder Finder shows as "card 1/2" is "card 1:2" on disk: what was given reaches the loader whole."""
        person = os.path.join(self.tmp.name, 'person-colon'); os.makedirs(person); folder = os.path.join(self.tmp.name, 'card 1:2'); card.write(folder, self.N[:3])
        make.run(person, 'loaders/intake.py', person, folder, '--tz', make.HOME_TZ, '--quiet')
        self.assertEqual(self.db(person).execute('SELECT count(DISTINCT night) FROM cpap_sessions').fetchone()[0], 3)

    def test_older_card_after_newer(self):
        two = self.person((self.N, {}), (self.N[:10], {})); one = self.person((self.N, {}))
        self.assertEqual(self.cpap(two), self.cpap(one))
        self.assertEqual(self.db(two).execute('SELECT DISTINCT file FROM cpap_str').fetchall(), [(f'STR-{self.N[12]}.edf',)])
        self.assertEqual(self.db(two).execute("SELECT count(*) FROM loads").fetchone()[0], 1)   # the older card added nothing, so it left no load

    def test_same_card_twice(self):
        two = self.person((self.N[:5], {}), (self.N[:5], {})); one = self.person((self.N[:5], {}))
        self.assertEqual(self.cpap(two), self.cpap(one))
        self.assertEqual(self.db(two).execute("SELECT count(*) FROM loads").fetchone()[0], 1)

    def test_settings_change_keeps_the_old_file(self):
        p = self.person((self.N[:5], dict(settings='MaxPress=10\n')), (self.N[:8], dict(settings='MaxPress=14\n')))
        files = dict(self.db(p).execute("SELECT path, text FROM cpap_files WHERE path LIKE '%RGL.tgt'"))
        self.assertEqual(files, {'SETTINGS/RGL.tgt': 'MaxPress=14\n', f'cpap-earlier/SETTINGS-{self.N[4]}/RGL.tgt': 'MaxPress=10\n'})

    def test_older_summary_fills_days(self):
        """The machine keeps about 13 months of daily summaries: an older copy holds days the newest no longer does. Those days are added;
        the older copy's last day, still in progress when it was read, is not, and no day from the newer copy is replaced."""
        late = ['2026-11-%02d' % d for d in range(10, 15)]   # its summary starts on 11 October
        p = self.person((late, {}), (self.N[:3], dict(copied='2026-10-20')))
        files = dict(self.db(p).execute("SELECT file, min(date) || ' ' || max(date) FROM cpap_str GROUP BY file"))
        self.assertEqual(files, {'STR-2026-11-14.edf': '2026-10-11 2026-11-14', 'STR-2026-10-20.edf': '2026-08-02 2026-10-10'})
        self.assertEqual(self.db(p).execute('SELECT count(DISTINCT night) FROM cpap_sessions').fetchone()[0], 8)   # the older card's three nights came in too
        self.assertEqual(len(self.cpap(p)['str']), 35)   # the summary file lists the newest copy's days only, as the record reads settings by position


APPLE_TABLES = ('records', 'record_meta', 'hrv_beats', 'correlations', 'workouts', 'workout_stats', 'workout_events', 'workout_meta', 'workout_zones', 'activity_summaries', 'ecg', 'route_points')


class AppleAppend(unittest.TestCase):
    """A new Apple Health export is loaded whole, and what the vault had and the export no longer holds is kept. The earlier export is
    deleted before the next one is given."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory(prefix='vault-test-'); os.environ['QUIET'] = '1'
        t = cls.tmp.name; make.copy_code(os.path.join(t, 'code')); cls.count = 0
        xml = os.path.join(t, 'apple_health_export', 'export.xml'); make.apple_export(xml, __import__('random').Random(make.SEED))
        plain = os.path.join(t, 'plain.zip')
        with zipfile.ZipFile(plain, 'w', zipfile.ZIP_DEFLATED) as z: z.write(xml, 'apple_health_export/export.xml')
        cls.first = with_beats(add_ecg_and_route(plain, os.path.join(t, 'first.zip')))   # the export of 1 November
        cls.later = os.path.join(t, 'later.zip'); cls.changed = later_export(cls.first, cls.later)   # the export of 5 November
        # an export made after that one which holds less: what the first held, as a phone set up anew would give it on 9 November
        cls.smaller = os.path.join(t, 'smaller.zip')
        with zipfile.ZipFile(cls.first) as z, zipfile.ZipFile(cls.smaller, 'w', zipfile.ZIP_DEFLATED) as out:
            for n in z.namelist(): out.writestr(n, z.read(n).replace(b'<ExportDate value="2026-11-01', b'<ExportDate value="2026-11-09') if n.endswith('export.xml') else z.read(n))

    @classmethod
    def tearDownClass(cls): cls.tmp.cleanup()

    def person(self, *exports):
        type(self).count += 1; person = os.path.join(self.tmp.name, f'person{self.count}'); os.makedirs(person)
        for e in exports: self.give(person, e)
        return person

    def give(self, person, export):
        given = os.path.join(self.tmp.name, 'given.zip'); shutil.copy(export, given)
        try: make.run(person, 'loaders/intake.py', person, given, '--quiet')
        finally:
            os.remove(given); shutil.rmtree(os.path.join(person, 'originals'), ignore_errors=True)   # nothing of this export stays on disk

    def db(self, person):
        con = sqlite3.connect(f'file:{os.path.join(person, "health.sqlite")}?mode=ro', uri=True); self.addCleanup(con.close); return con

    def tables(self, person, names):
        fp = fingerprint(os.path.join(person, 'health.sqlite')); return {t: fp[t] for t in names}

    def test_thinned_samples_are_kept(self):
        two = self.person(self.first, self.later); one = self.person(self.later)
        same = ('records', 'record_meta', 'hrv_beats', 'correlations', 'activity_summaries')
        self.assertEqual(self.tables(two, same), self.tables(one, same))   # what the vault shows is the later export
        db = self.db(two)
        kept = db.execute("SELECT type, count(*), max(start), min(last_export), max(last_export) FROM records_earlier GROUP BY type ORDER BY type").fetchall()
        self.assertEqual([(k, n) for k, n, *_ in kept], [('HeartRate', self.changed['dense']), ('HeartRateVariabilitySDNN', 1)])
        self.assertLess(kept[0][2], '2026-07-01'); self.assertEqual(kept[0][3:], ('2026-11-01', '2026-11-01'))   # the date of the export that last held them
        self.assertEqual(db.execute("SELECT count(*) FROM records_earlier WHERE type='HeartRate' AND meta LIKE '%HKMetadataKeyHeartRateMotionContext%'").fetchone()[0], self.changed['dense'])
        self.assertEqual(db.execute('SELECT bpm FROM records_earlier_beats b JOIN records_earlier e ON e.id=b.earlier_id ORDER BY b.rowid').fetchall(), [(61.0,), (64.0,)])
        self.assertEqual(self.db(one).execute('SELECT count(*) FROM records_earlier').fetchone()[0], 0)   # a first export leaves nothing to keep
        loads = db.execute("SELECT kind, last FROM loads WHERE kind='apple' ORDER BY id").fetchall()
        self.assertEqual(loads, [('apple', '2026-10-31'), ('apple', '2026-11-03')])

    def test_dropped_workout_ecg_route_stay(self):
        two = self.db(self.person(self.first, self.later)); one = self.db(self.person(self.later))
        n = lambda db, t: db.execute(f'SELECT count(*) FROM {t}').fetchone()[0]
        self.assertEqual((n(two, 'workouts'), n(two, 'workout_stats'), n(two, 'workout_events'), n(two, 'workout_meta')),
                         (n(one, 'workouts') + 1, n(one, 'workout_stats') + 3, n(one, 'workout_events') + 1, n(one, 'workout_meta') + 1))
        first = two.execute('SELECT w.id, w.start_utc, (SELECT count(*) FROM workout_stats s WHERE s.workout_id=w.id) FROM workouts w ORDER BY start_utc LIMIT 1').fetchone()
        self.assertEqual(first[2], 3)   # the workout only the earlier export had still has its statistics
        self.assertNotIn(first[1], [r[0] for r in one.execute('SELECT start_utc FROM workouts')])
        self.assertEqual((n(two, 'ecg'), n(two, 'route_points')), (1, 40)); self.assertEqual((n(one, 'ecg'), n(one, 'route_points')), (0, 0))
        self.assertEqual(two.execute('SELECT recorded_utc FROM ecg').fetchone()[0], 1786806000)   # 15 Aug 2026 10:00 at home, 15:00 UTC

    def test_same_export_twice(self):
        person = self.person(self.first); before = fingerprint(os.path.join(person, 'health.sqlite'))
        self.give(person, self.first); after = fingerprint(os.path.join(person, 'health.sqlite'))
        self.assertEqual({k: v for k, v in after.items() if k != '_about'}, {k: v for k, v in before.items() if k != '_about'})
        self.assertEqual(self.db(person).execute("SELECT count(*) FROM loads WHERE kind='apple'").fetchone()[0], 1)

    def test_an_older_export_is_not_loaded_over_a_newer_one(self):
        """An export older than the one the vault holds, given by mistake, would put the vault back in time: it is left out, and intake says so."""
        person = self.person(self.later); before = fingerprint(os.path.join(person, 'health.sqlite'))
        given = os.path.join(self.tmp.name, 'old.zip'); shutil.copy(self.first, given)
        env = {k: v for k, v in os.environ.items() if k not in ('VAULT_RECORD', 'VAULT_DB', 'VAULT_HOME')}
        r = subprocess.run([sys.executable, '-I', os.path.join(self.tmp.name, 'code', 'loaders', 'intake.py'), person, given, '--json'], env=env, capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr[-1500:]); got = json.loads(r.stdout)
        self.assertEqual(got['added'], {}); self.assertEqual(len(got['left_out']), 1); self.assertIn('2026-11-01', got['left_out'][0]); self.assertIn('2026-11-05', got['left_out'][0])
        after = fingerprint(os.path.join(person, 'health.sqlite'))
        for t in APPLE_TABLES + ('records_earlier', 'loads'): self.assertEqual(after[t], before[t], t)

    def test_smaller_export(self):
        """A later export that holds less than the vault (a phone set up anew, or records deleted on it): the vault shows that export,
        and every record only the vault had is kept."""
        two = self.person(self.later, self.smaller); one = self.person(self.smaller)
        same = ('records', 'record_meta', 'hrv_beats', 'correlations')
        self.assertEqual(self.tables(two, same), self.tables(one, same))
        kept = dict(self.db(two).execute('SELECT type, count(*) FROM records_earlier GROUP BY type'))
        self.assertEqual(kept, {'HeartRate': self.changed['hours'], 'StepCount': self.changed['new']})
        self.assertEqual(set(self.db(two).execute('SELECT DISTINCT last_export FROM records_earlier').fetchall()), {('2026-11-05',)})

    def test_an_earlier_record_that_comes_back_leaves_the_earlier_table(self):
        person = self.person(self.first, self.later, self.smaller)
        self.assertEqual(dict(self.db(person).execute('SELECT type, count(*) FROM records_earlier GROUP BY type')), {'HeartRate': self.changed['hours'], 'StepCount': self.changed['new']})

    def test_no_reference_to_record_ids_outside_apple(self):
        """A new export gives its records new ids, so nothing outside the Apple tables may point at one."""
        path = make.make(os.path.join(self.tmp.name, 'full')); db = sqlite3.connect(f'file:{path}?mode=ro', uri=True); self.addCleanup(db.close)
        for t in tables(db):
            if t in APPLE_TABLES or t.startswith('records_earlier'): continue
            cols = {r[1] for r in db.execute(f'PRAGMA table_info("{t}")')}
            self.assertFalse(cols & {'record_id', 'workout_id', 'corr_id'}, t)


def takeout(path, days, sessions, beats, track=None):
    """A small made-up Google Takeout with Fit in it: daily step totals, sessions (name, start hour UTC on 1 March 2026), heart-rate readings
    (seconds after 1 March 2026 13:00 UTC, bpm), and optionally the recorded track of one session."""
    with zipfile.ZipFile(path, 'w', zipfile.ZIP_DEFLATED) as z:
        z.writestr('Takeout/Fit/Daily activity metrics/Daily activity metrics.csv', 'Date,Step count\n' + ''.join(f'{d},{n}\n' for d, n in days))
        for name, hour in sessions:
            z.writestr(f'Takeout/Fit/All Sessions/2026-03-01T{hour - 5:02d}_00_00-05_00_{name.upper()}.json', json.dumps(dict(
                fitnessActivity=name, startTime=f'2026-03-01T{hour:02d}:00:00Z', endTime=f'2026-03-01T{hour:02d}:30:00Z', aggregate=[dict(metricName='com.google.step_count.delta', intValue=3000)])))
        t0 = 1772370000
        z.writestr('Takeout/Fit/All Data/raw_com.google.heart_rate.bpm_watch.json', json.dumps({'Data Source': 'raw:com.google.heart_rate.bpm:com.app:watch', 'Data Points': [
            dict(fitValue=[dict(value=dict(fpVal=bpm))], dataTypeName='com.google.heart_rate.bpm', startTimeNanos=str((t0 + s) * 10**9), endTimeNanos=str((t0 + s) * 10**9),
                 modifiedTimeMillis=str((t0 + s) * 1000)) for s, bpm in beats]}))
        if track:
            name, hour = track
            point = lambda m: (f'<Trackpoint><Time>2026-03-01T{hour:02d}:{m:02d}:00Z</Time><Position><LatitudeDegrees>4.6{m}</LatitudeDegrees>'
                               f'<LongitudeDegrees>-74.0{m}</LongitudeDegrees></Position></Trackpoint>')
            z.writestr(f'Takeout/Fit/Activities/2026-03-01T{hour - 5:02d}_00_00-05_00_{name.upper()}.tcx',
                       f'<TrainingCenterDatabase><Activities><Activity Sport="Walking"><Id>2026-03-01T{hour:02d}:00:00Z</Id><Lap StartTime="2026-03-01T{hour:02d}:00:00Z">'
                       f'<TotalTimeSeconds>1800</TotalTimeSeconds><DistanceMeters>2000</DistanceMeters><Track>{point(0)}{point(10)}</Track></Lap></Activity></Activities></TrainingCenterDatabase>')
    return path


class FitAppend(unittest.TestCase):
    """A Google Takeout adds to the vault what it lacks and never takes anything away. The earlier Takeout is deleted before the next is given."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory(prefix='vault-test-'); os.environ['QUIET'] = '1'
        t = cls.tmp.name; make.copy_code(os.path.join(t, 'code')); cls.count = 0
        cls.first = takeout(os.path.join(t, 'first.zip'), [('2026-03-01', 4000), ('2026-03-02', 5000)], [('walking', 13)], [(0, 61), (60, 64)], track=('walking', 13))
        # later, Fit no longer lists the walk or the first reading; a run, a third reading and a third day are new, and a day's total was corrected
        cls.later = takeout(os.path.join(t, 'later.zip'), [('2026-03-01', 4000), ('2026-03-02', 5200), ('2026-03-03', 6000)], [('running', 20)], [(60, 64), (120, 70)])

    @classmethod
    def tearDownClass(cls): cls.tmp.cleanup()

    def person(self, *takeouts):
        type(self).count += 1; person = os.path.join(self.tmp.name, f'person{self.count}'); os.makedirs(person)
        for e in takeouts:
            given = os.path.join(self.tmp.name, 'takeout.zip'); shutil.copy(e, given)
            try: make.run(person, 'loaders/intake.py', person, given, '--tz', make.HOME_TZ, '--quiet')
            finally:
                os.remove(given); shutil.rmtree(os.path.join(person, 'originals'), ignore_errors=True)
        con = sqlite3.connect(f'file:{os.path.join(person, "health.sqlite")}?mode=ro', uri=True); self.addCleanup(con.close); return con

    def test_second_takeout_adds_only_new_rows(self):
        db = self.person(self.first, self.later)
        self.assertEqual(db.execute('SELECT v1 FROM fit_samples ORDER BY start_ns').fetchall(), [(61.0,), (64.0,), (70.0,)])
        self.assertEqual(db.execute('SELECT name, readings FROM fit_sources').fetchall(), [('raw:com.google.heart_rate.bpm:com.app:watch', 3)])
        self.assertEqual(db.execute('SELECT count(*) FROM fit_samples s JOIN fit_sources f ON f.id=s.source_id').fetchone()[0], 3)
        self.assertEqual(db.execute('SELECT activity FROM fit_sessions ORDER BY start_utc').fetchall(), [('walking',), ('running',)])
        self.assertEqual(db.execute('SELECT day, value FROM fit_daily ORDER BY day').fetchall(), [('2026-03-01', 4000.0), ('2026-03-02', 5200.0), ('2026-03-03', 6000.0)])
        # the walk's track is still tied to the walk, whatever id the walk has now
        tied = 'SELECT s.activity, l.points, count(*) FROM fit_track_points p JOIN fit_sessions s ON s.id=p.session_id JOIN fit_track_laps l ON l.id=p.lap_id WHERE l.session_id=s.id'
        self.assertEqual(db.execute(tied).fetchone(), ('walking', 2, 2))
        self.assertEqual(db.execute("SELECT count(*) FROM loads WHERE kind='fit'").fetchone()[0], 2)

    def test_same_takeout_twice(self):
        two = self.person(self.first, self.first); one = self.person(self.first)
        for t in ('fit_samples', 'fit_sessions', 'fit_track_laps', 'fit_track_points', 'fit_daily', 'fit_sources'):
            self.assertEqual(two.execute(f'SELECT count(*) FROM {t}').fetchone(), one.execute(f'SELECT count(*) FROM {t}').fetchone(), t)
        self.assertEqual(two.execute("SELECT count(*) FROM loads WHERE kind='fit'").fetchone()[0], 1)


class IntakeAppend(unittest.TestCase):
    """loaders/intake.py on a person who already has a vault: what is given is added, nothing original needs to be on disk, and a load that
    fails leaves the vault and the summaries exactly as they were."""
    N = ['2026-09-%02d' % d for d in range(1, 9)]

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory(prefix='vault-test-'); os.environ['QUIET'] = '1'
        cls.first = os.path.join(cls.tmp.name, 'card-first'); card.write(cls.first, cls.N[:5])
        cls.person = os.path.dirname(make.make(os.path.join(cls.tmp.name, 'p'), extra=[cls.first]))   # her export, her record, and a card

    @classmethod
    def tearDownClass(cls): cls.tmp.cleanup()

    def db(self, person=None):
        con = sqlite3.connect(f'file:{os.path.join(person or self.person, "health.sqlite")}?mode=ro', uri=True); self.addCleanup(con.close); return con

    def copy(self):
        """Her folder, copied, so that a test can add to it without changing it for the others."""
        to = os.path.join(self.tmp.name, 'p', f'copy{len(os.listdir(os.path.join(self.tmp.name, "p")))}'); shutil.copytree(self.person, to); return to

    def run_intake(self, person, *args):
        env = {k: v for k, v in os.environ.items() if k not in ('VAULT_RECORD', 'VAULT_DB', 'VAULT_HOME')}
        return subprocess.run([sys.executable, '-I', os.path.join(self.tmp.name, 'p', 'code', 'loaders', 'intake.py'), person, *args], env=env, capture_output=True, text=True)

    def test_a_first_intake_keeps_what_was_given_and_names_no_export_in_the_record(self):
        src = read_json(os.path.join(self.person, 'record', 'sources.json'))
        self.assertEqual(set(src) & {'apple_health', 'apple_health_zip', 'cpap', 'cpap_earlier', 'google_fit_zip'}, set())
        self.assertEqual(src['home_time_zone'], make.HOME_TZ)
        self.assertEqual(sorted(os.listdir(os.path.join(self.person, 'originals'))), ['apple-health-2026-11-01.zip', f'cpap-{self.N[4]}'])   # no single zip set: kept in her folder
        self.assertTrue(os.path.exists(os.path.join(self.first, 'STR.edf')))   # what was given is left where it was
        self.assertEqual(self.db().execute('SELECT kind, last FROM loads ORDER BY id').fetchall(), [('apple', '2026-10-31'), ('cpap', self.N[4])])
        self.assertEqual(self.db().execute("SELECT count(*) FROM _about WHERE key IN ('apple_export', 'cpap_card', 'fit_export')").fetchone()[0], 0)   # the vault names no path to an export

    def test_append_card_to_existing_vault(self):
        person = self.copy(); shutil.rmtree(os.path.join(person, 'originals'))   # nothing original is on disk
        before = fingerprint(os.path.join(person, 'health.sqlite')); record_before = read_json(os.path.join(person, 'pipeline', 'core_built.json'))
        later = os.path.join(self.tmp.name, 'card-later'); card.write(later, self.N)
        r = self.run_intake(person, later, '--json'); self.assertEqual(r.returncode, 0, r.stderr[-2000:])
        got = json.loads(r.stdout)
        self.assertEqual(got['added'], {'cpap': dict(first=self.N[5], last=self.N[7], rows=got['added']['cpap']['rows'])}); self.assertGreater(got['added']['cpap']['rows'], 0)
        after = fingerprint(os.path.join(person, 'health.sqlite'))
        self.assertEqual(self.db(person).execute('SELECT count(DISTINCT night) FROM cpap_sessions').fetchone()[0], 8)
        self.assertEqual(sorted(read_json(os.path.join(person, 'pipeline', 'cpap', 'nights2.json'))), self.N)
        self.assertNotEqual(read_json(os.path.join(person, 'pipeline', 'core_built.json')), record_before)   # the record was rebuilt on the new nights
        for t in APPLE_TABLES + ('results', 'conditions', 'treatments'): self.assertEqual(after[t], before[t], t)   # and nothing else moved
        self.assertEqual(self.db(person).execute("SELECT value FROM _about WHERE key='build_state'").fetchone()[0], 'done')
        self.assertFalse(os.path.exists(os.path.join(person, 'health.sqlite.loading')))

    def test_failed_load_changes_nothing(self):
        person = self.copy(); shutil.rmtree(os.path.join(person, 'originals'))
        def digest(p):
            with open(p, 'rb') as f: return hashlib.sha256(f.read()).hexdigest()
        kept = {rel: digest(os.path.join(person, rel)) for rel in ('health.sqlite', 'pipeline/cpap/nights2.json', 'pipeline/cpap/str.json', 'pipeline/core_built.json', 'pipeline/ah/all.json')}
        bad = os.path.join(self.tmp.name, 'card-bad'); card.write(bad, self.N, bad_header=f'{self.N[6].replace("-", "")}_230000_PLD.edf')
        r = self.run_intake(person, bad, '--json'); self.assertEqual(r.returncode, 1)
        error = json.loads(r.stdout)['error']
        self.assertIn(f'{self.N[6].replace("-", "")}_230000_PLD.edf', error)   # the answer names the file that could not be read
        self.assertEqual({rel: digest(os.path.join(person, rel)) for rel in kept}, kept)
        self.assertEqual([f for f in os.listdir(person) if 'loading' in f], [])

    def before_loads(self, person, wrote=None):
        """Make her vault look as one built before loads were recorded: no load tables, the card's summary under its plain name, the path
        of her export in _about, and (when wrote is given) the single zip's manifest beside the record, listing the card's files."""
        con = sqlite3.connect(os.path.join(person, 'health.sqlite'))
        con.executescript("DROP TABLE loads; DROP TABLE loaded_files; UPDATE cpap_str SET file='STR.edf'; DELETE FROM _about WHERE key='apple_export_date';"
                          "INSERT OR REPLACE INTO _about VALUES ('apple_export', '/somewhere/originals/apple-health-2026-11-01.zip');")
        con.commit(); con.close()
        if wrote: make.write_json(os.path.join(person, 'record', 'originals-manifest.json'), dict(collections={}, loads=[], entries=[
            dict(path='cpap/card/' + rel, bytes=n, sha256='0' * 64, modified='2026-09-05T08:00:00', collection='cpap-card') for rel, n in wrote['files'].items()]))

    def test_vault_built_before_loads_is_backfilled(self):
        for with_manifest in (True, False):
            person = self.copy(); shutil.rmtree(os.path.join(person, 'originals'))
            wrote = card.write(os.path.join(self.tmp.name, f'card-again{with_manifest}'), self.N[:5])
            self.before_loads(person, wrote if with_manifest else None)
            later = os.path.join(self.tmp.name, f'card-later{with_manifest}'); card.write(later, self.N)
            r = self.run_intake(person, later, '--json'); self.assertEqual(r.returncode, 0, r.stderr[-2000:])
            db = self.db(person)
            self.assertEqual(db.execute('SELECT kind, first, last FROM loads ORDER BY id').fetchall(),
                             [('apple', '2026-04-30', '2026-10-31'), ('cpap', self.N[0], self.N[4]), ('cpap', self.N[5] if with_manifest else self.N[0], self.N[7])], with_manifest)
            self.assertEqual(db.execute("SELECT value FROM _about WHERE key='apple_export_date'").fetchone(), ('2026-11-01',))
            self.assertEqual(sorted(json.loads(r.stdout)['added']), ['cpap'])   # what the vault already held is not reported as added
            fresh = os.path.join(self.tmp.name, 'p', f'fresh{with_manifest}'); os.makedirs(fresh)
            self.assertEqual(self.run_intake(fresh, later, '--tz', make.HOME_TZ, '--quiet').returncode, 0)
            a, b = fingerprint(os.path.join(person, 'health.sqlite')), fingerprint(os.path.join(fresh, 'health.sqlite'))
            # the nights she had are there once. Files read again without a manifest get new session ids, so their detail is compared without them
            for t in ('cpap_events', 'cpap_str', 'cpap_files') + (('cpap_pld',) if with_manifest else ()): self.assertEqual(a[t], b[t], (t, with_manifest))
            detail = 'SELECT s.file, p.t, p.MaskPress, p.Leak FROM cpap_pld p JOIN cpap_sessions s ON s.id=p.session_id ORDER BY 1, 2'
            self.assertEqual(db.execute(detail).fetchall(), self.db(fresh).execute(detail).fetchall())
            self.assertEqual(db.execute('SELECT count(*), count(DISTINCT file) FROM cpap_sessions').fetchone(), (16, 16))
            if with_manifest:   # with the sizes known, the nights she had were not read again
                self.assertEqual(db.execute("SELECT count(*) FROM loaded_files WHERE load_id=(SELECT max(id) FROM loads)").fetchone()[0], 3 * 4)

    def test_stages_named_after_record_run_only_those(self):
        """`build_db.py record` alone is the second part of a build; `build_db.py record sources fts` is three stages, as the loaders that
        rebuild after an add call it."""
        person = self.copy(); env = {k: v for k, v in os.environ.items() if k not in ('VAULT_RECORD', 'VAULT_DB')}
        run = lambda *a: subprocess.run([sys.executable, '-I', os.path.join(self.tmp.name, 'p', 'code', 'loaders', 'build_db.py'), *a], env={**env, 'VAULT_HOME': person},
                                        cwd=person, capture_output=True, text=True, check=True).stdout
        stages = lambda out: [l.split('stage ')[1] for l in out.splitlines() if ' stage ' in l]
        self.assertEqual(stages(run('record', 'sources', 'fts')), ['record', 'sources', 'fts', 'times'])
        self.assertEqual(stages(run('record')), ['record', 'docfacts', 'kept', 'archive', 'sources', 'fts', 'times'])   # (she has no imported files: that stage is skipped)

    def test_a_note_whose_file_is_gone_stays_in_the_vault(self):
        """What the person wrote is read from a file in their folder; once that file has gone to the zip of originals, a rebuild keeps the note."""
        person = self.copy(); env = {k: v for k, v in os.environ.items() if k not in ('VAULT_RECORD', 'VAULT_DB')}
        rebuild = lambda: subprocess.run([sys.executable, '-I', os.path.join(self.tmp.name, 'p', 'code', 'loaders', 'build_db.py'), 'record', 'sources', 'fts'], env={**env, 'VAULT_HOME': person},
                                         cwd=person, check=True, stdout=subprocess.DEVNULL)
        sp = os.path.join(person, 'record', 'sources.json'); src = read_json(sp); src.update(originals=os.path.join(person, 'originals'), notes=['notes/history.md', 'notes/never-there.md']); make.write_json(sp, src)
        make.write(os.path.join(person, 'originals', 'notes', 'history.md'), 'I had my tonsils out as a child.\n')
        rebuild(); notes = lambda: sqlite3.connect(os.path.join(person, 'health.sqlite')).execute('SELECT file, text FROM notes').fetchall()
        self.assertEqual(notes(), [('notes/history.md', 'I had my tonsils out as a child.\n')])
        shutil.rmtree(os.path.join(person, 'originals', 'notes'))
        rebuild(); self.assertEqual(notes(), [('notes/history.md', 'I had my tonsils out as a child.\n')])
        make.write(os.path.join(person, 'originals', 'notes', 'history.md'), 'Corrected.\n')   # given again, the file is the word on it
        rebuild(); self.assertEqual(notes(), [('notes/history.md', 'Corrected.\n')])

    def test_the_builder_writes_only_to_the_vault_of_the_folder_it_was_given(self):
        """Bitácora's server names the vault it shows in VAULT_DB, and the builder is started from there for other people's folders: it must
        write to the folder VAULT_HOME names and nowhere else. (On 2 December 2026 it took VAULT_DB as the vault to write, and a test's
        made-up record went into the first vault.)"""
        person = self.copy(); other = os.path.join(self.tmp.name, 'someone-else.sqlite'); shutil.copy(os.path.join(self.person, 'health.sqlite'), other)
        with open(other, 'rb') as f: before = hashlib.sha256(f.read()).hexdigest()
        env = {k: v for k, v in os.environ.items() if k not in ('VAULT_RECORD', 'VAULT_LOADING')}
        for args in (['loaders/build_db.py', 'record', 'sources', 'fts'], ['loaders/build_db.py', 'load'], ['pipeline/cpap/full.py']):
            subprocess.run([sys.executable, '-I', os.path.join(self.tmp.name, 'p', 'code', args[0]), *args[1:]], env={**env, 'VAULT_HOME': person, 'VAULT_DB': other}, cwd=person, check=True,
                           stdout=subprocess.DEVNULL)
        with open(other, 'rb') as f: self.assertEqual(hashlib.sha256(f.read()).hexdigest(), before)
        self.assertEqual([f for f in os.listdir(self.tmp.name) if f.startswith('someone-else.sqlite-')], [])   # not even opened for writing

    def test_one_run_at_a_time_for_a_person(self):
        """While something else is writing this person's record or vault, intake says so and changes nothing."""
        import fcntl
        person = self.copy(); later = os.path.join(self.tmp.name, 'card-busy'); card.write(later, self.N)
        with open(os.path.join(person, 'health.sqlite'), 'rb') as f: before = hashlib.sha256(f.read()).hexdigest()
        fd = os.open(os.path.join(person, 'record'), os.O_RDONLY); fcntl.flock(fd, fcntl.LOCK_EX)
        try: r = self.run_intake(person, later, '--json')
        finally: os.close(fd)
        self.assertEqual(r.returncode, 1); self.assertIn('already', json.loads(r.stdout)['error'])
        with open(os.path.join(person, 'health.sqlite'), 'rb') as f: self.assertEqual(hashlib.sha256(f.read()).hexdigest(), before)
        self.assertEqual(self.run_intake(person, later, '--json').returncode, 0)   # and once that is done, it runs

    def test_a_second_file_of_the_same_name_is_kept_beside_the_first(self):
        """With no single zip, what is given is kept in her folder: a later card with the same last night, or a second Takeout, does not lose its copy."""
        person = self.copy(); again = os.path.join(self.tmp.name, 'card-same-night'); card.write(again, self.N[:5], settings='MaxPress=12\n')
        self.assertEqual(self.run_intake(person, again, '--json').returncode, 0)
        kept = sorted(d for d in os.listdir(os.path.join(person, 'originals')) if d.startswith('cpap-'))
        self.assertEqual(kept, [f'cpap-{self.N[4]}', f'cpap-{self.N[4]}-2'])
        with open(os.path.join(person, 'originals', kept[1], 'SETTINGS', 'RGL.tgt')) as f: self.assertEqual(f.read(), 'MaxPress=12\n')
        self.assertEqual(self.run_intake(person, again, '--json').returncode, 0)   # the very same again adds no third copy
        self.assertEqual(sorted(d for d in os.listdir(os.path.join(person, 'originals')) if d.startswith('cpap-')), kept)

    def test_older_cards_and_summary_copies_given_together(self):
        """Several cards and a folder of earlier summary copies in one go: each card's files come in, oldest first, and the copies fill the days no card holds."""
        t = os.path.join(self.tmp.name, 'together'); os.makedirs(t)
        new = os.path.join(t, 'new'); card.write(new, ['2026-11-10', '2026-11-11'])                       # its summary starts 11 Oct
        old = os.path.join(t, 'old'); card.write(old, ['2026-09-01', '2026-09-02'], copied='2026-10-05')  # 2 Aug to 5 Oct
        old_zip = shutil.make_archive(os.path.join(t, 'old-card'), 'zip', old); shutil.rmtree(old)
        kept = os.path.join(t, 'kept.zip')
        with zipfile.ZipFile(kept, 'w') as z:
            z.writestr('cpap-earlier/STR-2026-07-20.edf', card.summary(['2026-07-01'], '2026-07-20')); z.writestr('cpap-earlier/SETTINGS-2026-07-20/RGL.tgt', 'MaxPress=9\n')
        person = os.path.join(self.tmp.name, 'p', 'together'); os.makedirs(person)
        r = self.run_intake(person, kept, new, old_zip, '--tz', make.HOME_TZ, '--json'); self.assertEqual(r.returncode, 0, r.stderr[-2000:])
        db = self.db(person)
        self.assertEqual(dict(db.execute("SELECT file, min(date) || ' ' || max(date) FROM cpap_str GROUP BY file")),
                         {'STR-2026-11-11.edf': '2026-10-11 2026-11-11', 'STR-2026-10-05.edf': '2026-08-02 2026-10-04', 'STR-2026-07-20.edf': '2026-06-01 2026-07-19'})
        self.assertEqual(db.execute('SELECT count(DISTINCT night) FROM cpap_sessions').fetchone()[0], 4)
        self.assertEqual(db.execute("SELECT text FROM cpap_files WHERE path='cpap-earlier/SETTINGS-2026-07-20/RGL.tgt'").fetchone(), ('MaxPress=9\n',))
        self.assertEqual(len(json.loads(r.stdout)['read']), 3)


class ScansFlow(unittest.TestCase):
    """A folder of scans (DICOM) given to intake becomes studies with their series and previews, worked out from the files' own headers;
    what the person confirmed about a study is put on top."""
    STUDIES = [dict(date='2026-06-02', modality='MR', body='HEAD', series=[dict(desc='AX T1 +C', n=6), dict(desc='SAG T2', n=4), dict(desc='SURVEY', n=2)]),
               dict(date='2026-07-01', modality='US', series=[dict(desc='', n=3)]),
               dict(date='2026-08-03', modality='CT', study='', series=[dict(desc='', n=5, dir='serie_0')])]

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory(prefix='vault-test-'); os.environ['QUIET'] = '1'
        make.copy_code(os.path.join(cls.tmp.name, 'code'))
        cls.given = os.path.join(cls.tmp.name, 'clinic-viewer'); scans.write(cls.given, cls.STUDIES)
        cls.person = os.path.join(cls.tmp.name, 'person'); os.makedirs(cls.person)
        make.run(cls.person, 'loaders/intake.py', cls.person, cls.given, '--tz', make.HOME_TZ, '--quiet')

    @classmethod
    def tearDownClass(cls): cls.tmp.cleanup()

    def db(self, person=None):
        con = sqlite3.connect(f'file:{os.path.join(person or self.person, "health.sqlite")}?mode=ro', uri=True); self.addCleanup(con.close); return con

    def test_series_names_are_read_from_the_headers(self):
        sys.path.insert(0, os.path.join(make.CODE, 'pipeline')); sys.path.insert(0, os.path.join(make.CODE, 'pipeline', 'img'))
        old = os.environ.get('VAULT_HOME'); os.environ['VAULT_HOME'] = self.person   # the module finds a person's folder when it is loaded
        try: name = load('pipeline/img/scans.py').series_name
        finally: os.environ.pop('VAULT_HOME') if old is None else os.environ.__setitem__('VAULT_HOME', old)
        self.assertEqual(name('AX T1 +C', 'Axial'), 'Axial T1 with contrast')
        self.assertEqual(name('COR STIR', 'Coronal'), 'Coronal STIR')
        self.assertEqual(name('SAG T2 FS', None), 'Sagittal T2 fat suppressed')
        self.assertEqual(name('ART', None), 'Arterial phase')
        self.assertEqual(name('SIMPLE', 'Axial'), 'Axial no contrast')
        self.assertEqual(name('T1 CON CONTRASTE', 'Axial'), 'Axial T1 with contrast')
        self.assertEqual(name('serie_0', 'Axial'), 'Axial Serie 0')
        self.assertEqual(name('', None), 'Images')

    def test_studies_are_recognised(self):
        got = self.db().execute('SELECT image_id, image_title, modality, has_report FROM studies WHERE image_id IS NOT NULL ORDER BY date').fetchall()
        self.assertEqual(got, [('mri-2026-06-02', 'Head MRI', 'MRI', 0), ('ultrasound-2026-07-01', 'Ultrasound', 'Ultrasound', 0), ('ct-2026-08-03', 'CT', 'CT', 0)])
        series = self.db().execute("SELECT name, plane, n, orig FROM imaging_series WHERE study='mri-2026-06-02' ORDER BY idx").fetchall()
        self.assertEqual(series, [('Axial T1 with contrast', 'Axial', 6, 6), ('Sagittal T2', 'Sagittal', 4, 4), ('Axial localizer', 'Axial', 2, 2)])
        self.assertEqual(self.db().execute("SELECT dir, name, n FROM imaging_series WHERE study='ultrasound-2026-07-01'").fetchall(), [('images', 'Images as taken', 3)])

    def test_every_series_has_its_previews(self):
        root = self.db().execute("SELECT value FROM _about WHERE key='imaging_previews'").fetchone()[0]
        for study, d, n in self.db().execute('SELECT study, dir, n FROM imaging_series').fetchall():
            self.assertEqual(len([f for f in os.listdir(os.path.join(root, study, d)) if f.endswith('.jpg')]), n, (study, d))

    def test_the_files_are_kept_and_listed(self):
        kept = os.path.join(self.person, 'originals', 'imaging', 'clinic-viewer')
        self.assertTrue(os.path.isdir(kept)); self.assertTrue(os.path.isdir(self.given))   # copied in; what was given is left where it was
        self.assertEqual(self.db().execute('SELECT count(*) FROM dicom_files').fetchone()[0], 6 + 4 + 2 + 3 + 5)
        self.assertEqual(self.db().execute("SELECT kind, name, first, last, added FROM loads WHERE kind='scans'").fetchall(), [('scans', 'clinic-viewer', '2026-06-02', '2026-08-03', 20)])

    def test_the_same_folder_twice_adds_nothing(self):
        person = os.path.join(self.tmp.name, 'twice'); shutil.copytree(self.person, person)
        before = fingerprint(os.path.join(person, 'health.sqlite'))
        make.run(person, 'loaders/intake.py', person, self.given, '--quiet')
        after = fingerprint(os.path.join(person, 'health.sqlite'))
        for t in ('dicom_files', 'loads', 'imaging_series', 'studies'): self.assertEqual(after[t], before[t], t)
        self.assertEqual(sorted(os.listdir(os.path.join(person, 'originals', 'imaging'))), ['clinic-viewer'])

    def test_what_the_person_confirmed_is_put_on_top(self):
        person = os.path.join(self.tmp.name, 'confirmed'); shutil.copytree(self.person, person)
        folder = 'originals/imaging/clinic-viewer'
        make.write_json(os.path.join(person, 'record', 'confirmed.json'), dict(schema=1, documents=[], answers=[], scans=[
            dict(seq=1, kind='study', folder=folder, date='2026-06-02', set=dict(title='Brain MRI', summary='Report: normal.', report=True, file='report.pdf', order=0)),
            dict(seq=2, kind='study', folder=folder, date='2026-08-03', set=dict(id='jaw', title='Dental cone-beam CT', mod='CBCT', series=[
                dict(dir='axial', name='Axial', what='Below the jaw to the top of the head', plane='Axial', n=5, orig=5, thick=0.3)])),
            dict(seq=3, kind='picture', study='jaw', what='panoramic', path='jaw/mip/panoramic.jpg', title='Panoramic view', note='Rebuilt from the CT.'),
            dict(seq=4, kind='picture', study=None, what='xray', path='xray/chest.jpg', title='Chest X-ray (screenshot)', note='Undated.')]))
        make.run(person, 'pipeline/img/scans.py'); make.run(person, 'pipeline/build2.py'); make.run(person, 'loaders/build_db.py', 'record', 'sources', 'fts')
        db = self.db(person)
        self.assertEqual(db.execute('SELECT image_id, image_title, modality, summary, report_file, has_report FROM studies WHERE image_id IS NOT NULL ORDER BY date').fetchall(),
                         [('mri-2026-06-02', 'Brain MRI', 'MRI', 'Report: normal.', 'report.pdf', 1), ('ultrasound-2026-07-01', 'Ultrasound', 'Ultrasound', None, None, 0),
                          ('jaw', 'Dental cone-beam CT', 'CBCT', None, None, 0)])
        self.assertEqual(db.execute("SELECT dir, name, what FROM imaging_series WHERE study='jaw'").fetchall(), [('axial', 'Axial', 'Below the jaw to the top of the head')])
        self.assertEqual(db.execute('SELECT study, kind, path, title, note FROM imaging_extras ORDER BY kind').fetchall(),
                         [('jaw', 'panoramic', 'jaw/mip/panoramic.jpg', 'Panoramic view', 'Rebuilt from the CT.'), (None, 'xray', 'xray/chest.jpg', 'Chest X-ray (screenshot)', 'Undated.')])
        self.assertFalse(os.path.exists(os.path.join(person, 'previews', 'imaging', 'jaw')))   # its own series name previews it brings; none are made for it

    def test_a_folder_of_scans_is_told_apart(self):
        intake = load('loaders/intake.py')
        self.assertEqual(intake.recognise(self.given), ('scans', ''))
        self.assertEqual(intake.describe(self.given), dict(file='clinic-viewer', kind='scans', label='Scans (DICOM)'))
        plain = os.path.join(self.tmp.name, 'plain'); os.makedirs(plain); make.write(os.path.join(plain, 'notes.txt'), 'hello')
        self.assertEqual(intake.recognise(plain), (None, None))


class BloodOxygen(unittest.TestCase):
    """pipeline/spo2/agg.py: every blood oxygen reading in the export, matched to watch sleep (ah/all.json) and CPAP mask time (cpap/nights2.json)."""

    def test_readings_are_matched_to_sleep_and_mask_time(self):
        import datetime as dt
        def reading(when, value, source='Apple Watch', kind='OxygenSaturation'):   # a row as the vault holds a record: its type, source, value and universal time
            return (kind, source, value, int(dt.datetime.fromisoformat(when + '-05:00').timestamp()))
        with tempfile.TemporaryDirectory() as t:
            make.write_json(os.path.join(t, 'record', 'sources.json'), dict(originals=os.path.join(t, 'originals'), home_time_zone=make.HOME_TZ))
            db = sqlite3.connect(os.path.join(t, 'health.sqlite'))
            db.execute('CREATE TABLE records (id INTEGER PRIMARY KEY, type TEXT, source TEXT, value REAL, value_text TEXT, start_utc INTEGER, end_utc INTEGER)')
            db.executemany('INSERT INTO records (type, source, value, start_utc) VALUES (?,?,?,?)', [
                reading('2026-01-04 02:30:00', 0.93),                    # asleep on a later night without the mask
                reading('2026-01-01 03:00:00', 0.97),                    # asleep, before the first night on CPAP
                reading('2026-01-02 15:00:00', 98, 'Pulse oximeter'),    # awake, from a source that writes 98 and not 0.98
                reading('2026-01-03 02:00:00', 0.95),                    # asleep, on the mask
                reading('2026-01-03 05:00:10', 0.86),                    # asleep with the mask off, on a night it was used
                reading('2026-01-03 02:00:00', 14, kind='RespiratoryRate')])
            db.commit(); db.close()
            make.write_json(os.path.join(t, 'pipeline', 'ah', 'all.json'), dict(bed={
                '2025-12-31': [['2025-12-31T23:30', '2026-01-01T06:30']],
                '2026-01-02': [['2026-01-02T23:00', '2026-01-03T03:00'], ['2026-01-03T03:40', '2026-01-03T06:00']],
                '2026-01-03': [['2026-01-03T23:15', '2026-01-04T06:10']]}))
            make.write_json(os.path.join(t, 'pipeline', 'cpap', 'nights2.json'), {'2026-01-02': dict(mins=180, s=[['2026-01-02T23:10', 180]], O=0, C=1, H=0, A=0)})
            env = {k: v for k, v in os.environ.items() if k not in ('VAULT_RECORD', 'VAULT_DB')}
            subprocess.run([sys.executable, '-I', os.path.join(make.CODE, 'pipeline', 'spo2', 'agg.py')], env={**env, 'VAULT_HOME': t}, cwd=t, check=True, stdout=subprocess.DEVNULL)
            with open(os.path.join(t, 'pipeline', 'spo2', 'agg.json'), encoding='utf-8') as fh: agg = json.load(fh)
        self.assertEqual((agg['n'], agg['nSleep'], agg['nAwake'], agg['spot']), (5, 4, 1, 5))
        self.assertEqual((agg['first'], agg['last']), ('2026-01-01', '2026-01-04'))
        self.assertEqual(agg['asleep'], dict(n=4, med=94.0, mean=92.8, lt90=25.0, lt88=25.0))
        self.assertEqual((agg['awake']['n'], agg['awake']['med']), (1, 98.0))
        self.assertEqual({label: g['n'] for label, g in agg['groups']}, {'Asleep, on the mask': 1, 'Asleep, mask off, on nights you used it': 1,
                         'Asleep, nights without the mask': 2, 'Asleep, before CPAP (Jan 2026)': 1, 'Awake': 1})
        self.assertEqual(agg['low'], [['2026-01-03T05:00', 86.0]])
        self.assertEqual((agg['nights'], agg['perNight']), (3, 1))
        self.assertEqual(agg['monthly'], [['2026-01', 94.0, None, None, 98.0, 25.0, 4, 1]])
        self.assertEqual([row for row in agg['hist'] if row[1] or row[2]], [[86, 25.0, 0.0], [93, 25.0, 0.0], [95, 25.0, 0.0], [97, 25.0, 0.0], [98, 0.0, 100.0]])


# a made-up report as a lab prints it: a "+" before tests in the lab's accreditation, a name that starts with another test's name, a test
# the catalogue lists only under a wording added for it, and one test the catalogue doesn't know
REPORT = '''LABORATORIO DE ANALISIS CLINICOS
Fecha Toma: 15/11/2026 08:10:00AM
QUIMICA CLINICA
+INSULINA EN SUERO 10.50 uU/mL 2.60 - 24.90
COLESTEROL HDL 41.0 mg/dL 40.0 - 60.0
COLESTEROL TOTAL 182.0 mg/dL 0.0 - 200.0
FERRITINA 80.00 ug/L 30.00 - 400.00
MIOGLOBINA 30.0 ng/mL 0.0 - 70.0
'''
# lines a reading by the first word alone gets wrong: a urine glucose, a dysmorphic red cell count, a glucose after another, titres that
# start like IgG and IgM, and a test the catalogue doesn't know whose "(CPK)" an old filter took for a postal code
SERUM_AND_URINE = '''EXAMEN GENERAL DE ORINA
GLUCOSA EN ORINA 50 mg/dL 0 - 15
ERITROCITOS DISMORFICOS 0 %
QUIMICA CLINICA
GLUCOSA EN AYUNO 90 mg/dL 70 - 99
GLUCOSA POSTPRANDIAL 120 mg/dL 70 - 140
CREATINFOSFOQUINASA (CPK) 120 U/L 0 - 190
INMUNOLOGIA
IgG ANTI TOXOPLASMA 5.2 UI/mL 0 - 1.6
IgM ANTI CITOMEGALOVIRUS 0.3 UI/mL 0 - 0.8
IgG 1050 mg/dL 700 - 1600
'''


class LabWordings(unittest.TestCase):
    """The extractor reads only the wordings in the catalogue, the longest first, and lists what looks like a result but matches none."""
    def test_wordings(self):
        with tempfile.TemporaryDirectory(prefix='lab-words-') as t:
            sp, rec = os.path.join(t, 'pipeline'), os.path.join(t, 'record')
            for d in ('txt', 'labs'): os.makedirs(os.path.join(sp, d))
            os.makedirs(rec)
            with open(os.path.join(sp, 'txt', 'r.pdf.txt'), 'w', encoding='utf-8') as f: f.write(REPORT)
            with open(os.path.join(rec, 'labs.json'), 'w') as f: json.dump(dict(reports=[dict(d='2026-11-15', file='r.pdf')]), f)
            subprocess.run([sys.executable, '-I', os.path.join(os.path.dirname(HERE), 'pipeline', 'labs', 'extract.py'), sp], check=True,
                           env=dict(os.environ, VAULT_RECORD=rec), stdout=subprocess.DEVNULL)
            with open(os.path.join(sp, 'labs', 'all.json'), encoding='utf-8') as f: res = json.load(f)['res']
            got = {k: v['2026-11-15']['v'] for k, v in res.items()}
            self.assertEqual(got, {'insulin': 10.5, 'hdl': 41.0, 'chol': 182.0, 'ferritin': 80.0})
            with open(os.path.join(sp, 'labs', 'unmatched.json'), encoding='utf-8') as f: unmatched = json.load(f)
            self.assertEqual([u['line'] for u in unmatched], ['MIOGLOBINA 30.0 ng/mL 0.0 - 70.0'])

    def show(self, reports):
        """extract.py --show --json on made-up report texts, {file: (date, text)}, read in that order; the last one is shown"""
        with tempfile.TemporaryDirectory(prefix='lab-words-') as t:
            sp, rec = os.path.join(t, 'pipeline'), os.path.join(t, 'record')
            for d in ('txt', 'labs'): os.makedirs(os.path.join(sp, d))
            os.makedirs(rec)
            for f, (d, text) in reports.items():
                with open(os.path.join(sp, 'txt', f + '.txt'), 'w', encoding='utf-8') as fh: fh.write(text)
            with open(os.path.join(rec, 'labs.json'), 'w') as f: json.dump(dict(reports=[dict(d=d, file=f) for f, (d, _) in reports.items()]), f)
            r = subprocess.run([sys.executable, '-I', os.path.join(os.path.dirname(HERE), 'pipeline', 'labs', 'extract.py'), sp, '--show', list(reports)[-1], '--json'],
                               check=True, env=dict(os.environ, VAULT_RECORD=rec), capture_output=True, text=True)
            with open(os.path.join(sp, 'labs', 'all.json'), encoding='utf-8') as f: res = json.load(f)['res']
            return json.loads(r.stdout)[list(reports)[-1]], res

    def test_a_lab_s_full_names_are_not_marked_loose(self):
        """Salud Digna prints "<test> en suero" and "séricas" where other labs print the bare name, and a unit before the value on its own
        line. Read under the full wording, none of these is worth a second look; a name with a word the catalogue doesn't know still is."""
        j, res = self.show({'r.pdf': ('2026-11-15', '\n'.join([
            '+ACIDO URICO EN SUERO 6.3 mg/dL 3.4 - 7.0', '+PROTEÍNAS TOTALES SÉRICAS 7.7 g/dL 6.4 - 8.3', '+ALBÚMINA EN SUERO 4.90 g/dL 3.97 - 4.94',
            '+CALCIO EN SUERO 10.0 mg/dL 8.6 - 10.0', '+FOSFORO EN SUERO 3.9 mg/dL 2.5 - 4.5', '+MAGNESIO EN SUERO 2.2 mg/dL 1.6 - 2.6',
            'Colesterol LDL directo 120 mg/dL 0 - 100', 'TESTOSTERONA LIBRE pg/mL', '19.8 12.3 - 46.6', 'GLUCOSA EN AYUNO 90 mg/dL 70 - 99',
            'COLESTEROL REMANENTE 20 mg/dL 0 - 30']) + '\n')})
        self.assertEqual({x['key']: x['loose'] for x in j['read']},
                         {'uric': False, 'tprot': False, 'alb': False, 'ca': False, 'phos': False, 'mg': False, 'ldl': False, 'ftesto': False,
                          'glucose': False, 'chol': True})
        self.assertEqual(res['ftesto']['2026-11-15']['v'], 19.8)

    def test_a_line_goes_to_the_test_it_names(self):
        """A urine test's wording, a test the catalogue doesn't know that starts like IgG, a test the old filter dropped for "cp", and a
        second line of a test already read: none is read as a blood test, and each is listed, as skipped or as not read."""
        j, res = self.show({'r.pdf': ('2026-11-15', SERUM_AND_URINE)})
        self.assertEqual({k: v['2026-11-15']['v'] for k, v in res.items()}, {'glucose': 90.0, 'igg': 1050.0})
        self.assertEqual([(x['key'], x['line'], x['loose']) for x in j['read']],
                         [('glucose', 'GLUCOSA EN AYUNO 90 mg/dL 70 - 99', False), ('igg', 'IgG 1050 mg/dL 700 - 1600', False)])
        self.assertEqual([(x['line'], x['key']) for x in j['skipped']],
                         [('GLUCOSA EN ORINA 50 mg/dL 0 - 15', 'urine_glucose'), ('ERITROCITOS DISMORFICOS 0 %', 'urine_dysmorphic_rbc'),
                          ('GLUCOSA POSTPRANDIAL 120 mg/dL 70 - 140', 'glucose')])
        self.assertIn('earlier line', j['skipped'][2]['reason'])
        self.assertEqual(j['unmatched'], ['CREATINFOSFOQUINASA (CPK) 120 U/L 0 - 190', 'IgG ANTI TOXOPLASMA 5.2 UI/mL 0 - 1.6',
                                          'IgM ANTI CITOMEGALOVIRUS 0.3 UI/mL 0 - 0.8'])

    def test_a_value_another_report_gave_that_day_is_listed(self):
        """The first value of a test on a date wins; a later report of the same date lists its own as skipped, with the report that gave it."""
        j, res = self.show({'a.pdf': ('2026-11-15', 'GLUCOSA 90 mg/dL 70 - 99\n'), 'b.pdf': ('2026-11-15', 'GLUCOSA 95 mg/dL 70 - 99\nFERRITINA 80.00 ug/L 30.00 - 400.00\n')})
        self.assertEqual((res['glucose']['2026-11-15']['v'], res['glucose']['2026-11-15']['src']), (90.0, 'a.pdf'))
        self.assertEqual([x['key'] for x in j['read']], ['ferritin'])
        s, = j['skipped']
        self.assertEqual((s['key'], s['file'], s['value'], s['line']), ('glucose', 'a.pdf', 95.0, 'GLUCOSA 95 mg/dL 70 - 99'))
        self.assertIn('a.pdf', s['reason'])


@unittest.skipUnless(shutil.which('swift') and shutil.which('cupsfilter'), 'needs macOS: swift reads the PDF, cupsfilter makes one')
class AddLabReport(unittest.TestCase):
    """loaders/add_lab_report.py shows what it would read and changes nothing, then adds the report and rebuilds, and refuses it twice."""
    def test_review_then_add(self):
        with tempfile.TemporaryDirectory(prefix='lab-add-') as t:
            os.environ['QUIET'] = '1'
            vault = make.make(os.path.join(t, 'made-up'))
            person, code = os.path.dirname(vault), os.path.join(t, 'made-up', 'code')
            txt, pdf = os.path.join(t, 'report.txt'), os.path.join(t, 'report.pdf')
            with open(txt, 'w', encoding='utf-8') as f: f.write('\n\n'.join(REPORT.splitlines()))   # blank lines keep cupsfilter's lines apart
            with open(pdf, 'wb') as f: subprocess.run(['cupsfilter', '-m', 'application/pdf', txt], stdout=f, stderr=subprocess.DEVNULL, check=True)
            add = lambda *a: subprocess.run([sys.executable, '-I', os.path.join(code, 'loaders', 'add_lab_report.py'), pdf, *a], capture_output=True,
                                            text=True, env=dict(os.environ, VAULT_HOME=person))
            before = fingerprint(vault)
            r = add()
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertIn('sample taken 2026-11-15', r.stdout); self.assertIn('NOT READ MIOGLOBINA', r.stdout)
            self.assertEqual(fingerprint(vault), before)
            r = add('--add')
            self.assertEqual(r.returncode, 0, r.stderr)
            db = sqlite3.connect(f'file:{vault}?mode=ro', uri=True)
            got = dict(db.execute("SELECT std_key, value_num FROM results WHERE source_file='report.pdf'").fetchall())
            self.assertEqual(got, {'insulin': 10.5, 'hdl': 41.0, 'chol': 182.0, 'ferritin': 80.0})
            self.assertEqual(db.execute("SELECT kind FROM documents WHERE file='report.pdf'").fetchone()[0], 'Lab report')
            db.close()
            self.assertNotEqual(add('--add').returncode, 0)

    def test_json_review_and_add(self):
        """--json prints one JSON object and nothing else, for the review, the add and a failure."""
        with tempfile.TemporaryDirectory(prefix='lab-add-') as t:
            os.environ['QUIET'] = '1'
            vault = make.make(os.path.join(t, 'made-up'))
            person, code = os.path.dirname(vault), os.path.join(t, 'made-up', 'code')
            def pdf_of(text, name):
                txt, pdf = os.path.join(t, name + '.txt'), os.path.join(t, name + '.pdf')
                with open(txt, 'w', encoding='utf-8') as f: f.write('\n\n'.join(text.splitlines()))
                with open(pdf, 'wb') as f: subprocess.run(['cupsfilter', '-m', 'application/pdf', txt], stdout=f, stderr=subprocess.DEVNULL, check=True)
                return pdf
            add = lambda pdf, *a: subprocess.run([sys.executable, '-I', os.path.join(code, 'loaders', 'add_lab_report.py'), pdf, '--json', *a],
                                                 capture_output=True, text=True, env=dict(os.environ, VAULT_HOME=person))
            pdf = pdf_of(REPORT, 'report')
            before = fingerprint(vault)
            r = add(pdf)
            self.assertEqual(r.returncode, 0, r.stderr)
            j = json.loads(r.stdout)
            self.assertEqual(sorted(x['key'] for x in j['read']), ['chol', 'ferritin', 'hdl', 'insulin'])
            self.assertEqual((j['name'], j['date'], j['known']), ('report.pdf', '2026-11-15', False))
            self.assertEqual(j['unmatched'], ['MIOGLOBINA 30.0 ng/mL 0.0 - 70.0'])
            self.assertIsInstance(j['pages'], int)
            lines = REPORT.splitlines()
            for x in j['read']: self.assertIn(x['line'], lines)
            hdl = next(x for x in j['read'] if x['key'] == 'hdl')
            self.assertEqual((hdl['value'], hdl['raw'], hdl['unit'], hdl['lo'], hdl['hi']), (41.0, '41.0', 'mg/dL', 40.0, 60.0))
            self.assertTrue(hdl['test'])
            self.assertEqual(fingerprint(vault), before)
            r = add(pdf, '--add')
            self.assertEqual(r.returncode, 0, r.stderr)
            j = json.loads(r.stdout)
            self.assertEqual(j['added'], 4); self.assertEqual(len(j['read']), 4)
            r = add(pdf_of(REPORT.replace('Fecha Toma: 15/11/2026 08:10:00AM\n', ''), 'nodate'))
            self.assertEqual(r.returncode, 1)
            self.assertEqual(json.loads(r.stdout)['needs'], 'date')
            r = add(pdf, '--add')
            self.assertEqual(r.returncode, 1)
            j = json.loads(r.stdout); self.assertIn('error', j); self.assertNotIn('needs', j)

    def person(self, t):
        """the made-up person in t, a way to make a PDF of a report's text, and the command run on one with --json"""
        os.environ['QUIET'] = '1'
        vault = make.make(os.path.join(t, 'made-up'))
        person, code = os.path.dirname(vault), os.path.join(t, 'made-up', 'code')
        def pdf_of(text, name):
            txt, pdf = os.path.join(t, name + '.txt'), os.path.join(t, name + '.pdf')
            with open(txt, 'w', encoding='utf-8') as f: f.write('\n\n'.join(text.splitlines()))
            with open(pdf, 'wb') as f: subprocess.run(['cupsfilter', '-m', 'application/pdf', txt], stdout=f, stderr=subprocess.DEVNULL, check=True)
            return pdf
        def add(pdf, *a):
            r = subprocess.run([sys.executable, '-I', os.path.join(code, 'loaders', 'add_lab_report.py'), pdf, '--json', *a], capture_output=True,
                               text=True, env=dict(os.environ, VAULT_HOME=person))
            return r.returncode, json.loads(r.stdout)
        return vault, person, code, pdf_of, add

    def test_a_failed_add_changes_nothing(self):
        """When a rebuild step fails, the record, the document list, the texts and the originals are as they were, the error carries the
        step's own message, and the add works once the step is fixed."""
        with tempfile.TemporaryDirectory(prefix='lab-add-') as t:
            vault, person, code, pdf_of, add = self.person(t)
            pdf = pdf_of(REPORT, 'report')
            def state():
                files = {}
                for top in ('record', 'originals', 'pipeline/txt'):
                    for root, _, names in os.walk(os.path.join(person, top)):
                        for n in names:
                            p = os.path.join(root, n)
                            with open(p, 'rb') as f: files[os.path.relpath(p, person)] = hashlib.sha256(f.read()).hexdigest()
                with open(os.path.join(person, 'pipeline', 'docs_unique.json'), 'rb') as f: files['docs'] = f.read()
                return files
            before, vault_before = state(), fingerprint(vault)
            b2 = os.path.join(code, 'pipeline', 'build2.py')
            with open(b2, encoding='utf-8') as f: good = f.read()
            with open(b2, 'w', encoding='utf-8') as f: f.write("import sys\nsys.exit('build2 broke on purpose')\n")
            rc, j = add(pdf, '--add')
            self.assertEqual(rc, 1)
            self.assertIn('build2.py failed', j['error']); self.assertIn('build2 broke on purpose', j['error'])
            self.assertEqual(state(), before)
            self.assertEqual(fingerprint(vault), vault_before)
            with open(b2, 'w', encoding='utf-8') as f: f.write(good)
            rc, j = add(pdf, '--add')
            self.assertEqual((rc, j.get('added')), (0, 4), j)

    def test_the_same_report_under_another_name_is_known(self):
        """A report already added, chosen again under another name, is reported as known, with the name it was added under, and refused."""
        with tempfile.TemporaryDirectory(prefix='lab-add-') as t:
            vault, person, code, pdf_of, add = self.person(t)
            pdf = pdf_of(REPORT, 'report')
            self.assertEqual(add(pdf, '--add')[0], 0)
            again = os.path.join(t, 'Química (1).pdf'); shutil.copy(pdf, again)
            rc, j = add(again)
            self.assertEqual((rc, j['known'], j['same_as']), (0, True, 'report.pdf'))
            rc, j = add(again, '--add')
            self.assertEqual(rc, 1); self.assertIn('report.pdf', j['error'])
            self.assertFalse(os.path.exists(os.path.join(person, 'originals', 'Química (1).pdf')))

    def test_values_another_report_gave_that_day_are_not_added(self):
        """A second report of the same date: the review says which of its values the vault keeps from the first, and the add reports them."""
        with tempfile.TemporaryDirectory(prefix='lab-add-') as t:
            vault, person, code, pdf_of, add = self.person(t)
            self.assertEqual(add(pdf_of(REPORT, 'report'), '--add')[0], 0)
            # a second ferritin line too: the vault has ferritin for that date already, and the review lists the report's first ferritin once
            second = pdf_of(REPORT.replace('COLESTEROL HDL 41.0', 'TRIGLICERIDOS 120.0').replace('FERRITINA 80.00', 'FERRITINA 95.00')
                            .replace('MIOGLOBINA', 'FERRITINA SERICA 99.00 ug/L 30.00 - 400.00\nMIOGLOBINA'), 'second')
            rc, j = add(second)
            self.assertEqual(rc, 0, j)
            self.assertEqual(sorted(x['key'] for x in j['read']), ['chol', 'ferritin', 'insulin', 'tg'])
            self.assertEqual(sorted(x['key'] for x in j['not_added']), ['chol', 'ferritin', 'insulin'])
            self.assertTrue(all('report.pdf' in x['reason'] for x in j['not_added']))
            self.assertEqual(next(x for x in j['read'] if x['key'] == 'ferritin')['value'], 95.0)
            self.assertIn('FERRITINA SERICA 99.00 ug/L 30.00 - 400.00', [x['line'] for x in j['skipped']])
            rc, j = add(second, '--add')
            self.assertEqual((rc, j['added']), (0, 1), j)
            self.assertEqual(sorted(x['key'] for x in j['not_added']), ['chol', 'ferritin', 'insulin'])
            db = sqlite3.connect(f'file:{vault}?mode=ro', uri=True)
            self.assertEqual(db.execute("SELECT value_num FROM results WHERE std_key='ferritin' AND source_file='report.pdf'").fetchone()[0], 80.0)
            db.close()


class Archive(unittest.TestCase):
    """loaders/archive.py on a collection whose archived originals were moved away: the archive is their only copy, so it keeps them, and
    the files that are new since are added to it; a second run adds nothing; everything verifies."""
    def test_new_files_join_an_archive_whose_originals_moved_away(self):
        with tempfile.TemporaryDirectory(prefix='archive-') as t:
            home, rec = os.path.join(t, 'originals'), os.path.join(t, 'record')
            os.makedirs(home); os.makedirs(rec)
            with open(os.path.join(rec, 'sources.json'), 'w') as f:
                json.dump(dict(originals=home, archive_collections=dict(documents=dict(what='Loose documents', loose_files=['.pdf']))), f)
            def put(name, text):
                with open(os.path.join(home, name), 'w') as f: f.write(text)
            def zipped():
                with open(zp, 'rb') as f: return f.read()
            put('a.pdf', 'first report'); put('b.pdf', 'second report')
            run = lambda *a: subprocess.run([sys.executable, '-I', os.path.join(os.path.dirname(HERE), 'loaders', 'archive.py'), *a], capture_output=True,
                                            text=True, env=dict(os.environ, VAULT_HOME=t, VAULT_RECORD=rec))
            zp = os.path.join(home, 'archive', 'documents.zip')
            self.assertIn('ALL VERIFIED', run().stdout)
            os.remove(os.path.join(home, 'a.pdf'))   # moved away after archiving: the archive is its only copy now
            put('c.pdf', 'a new report')
            r = run('documents')
            self.assertIn('ALL VERIFIED', r.stdout, r.stdout + r.stderr)
            with zipfile.ZipFile(zp) as z:
                self.assertEqual(sorted(z.namelist()), ['a.pdf', 'b.pdf', 'c.pdf'])
                self.assertEqual(z.read('a.pdf'), b'first report')
            with open(os.path.join(home, 'archive', 'manifest.json')) as f:
                self.assertEqual(sorted(e['path'] for e in json.load(f)['collections']['documents']['entries']), ['a.pdf', 'b.pdf', 'c.pdf'])
            before = zipped()
            self.assertIn('ALL VERIFIED', run('documents').stdout)
            self.assertEqual(zipped(), before)   # nothing new: the archive is left as it is


class SingleZip(unittest.TestCase):
    """loaders/archive.py when the record names one zip of originals (sources.json's originals_zip): every given file goes into it once, the
    zip's manifest is copied beside the record, and only then does a file given from inside the person's folder go to the Trash."""
    N = ['2026-09-%02d' % d for d in range(1, 7)]

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix='zip-test-'); self.addCleanup(self.tmp.cleanup); t = self.tmp.name
        self.person = os.path.join(t, 'person'); self.zip = os.path.join(t, 'cloud', 'originals.zip'); self.home = os.path.join(t, 'home')
        os.makedirs(os.path.join(self.home, '.Trash')); os.makedirs(os.path.dirname(self.zip))
        make.write_json(os.path.join(self.person, 'record', 'sources.json'), dict(originals=os.path.join(self.person, 'originals'), home_time_zone=make.HOME_TZ, originals_zip=self.zip))

    def run_archive(self, *args):
        env = {k: v for k, v in os.environ.items() if k not in ('VAULT_RECORD', 'VAULT_DB')}
        return subprocess.run([sys.executable, '-I', os.path.join(os.path.dirname(HERE), 'loaders', 'archive.py'), *args], capture_output=True, text=True,
                              env={**env, 'VAULT_HOME': self.person, 'HOME': self.home})

    def card(self, name, nights, inside=True, **options):
        folder = os.path.join(self.person if inside else self.tmp.name, 'incoming', name); return folder, card.write(folder, nights, **options)

    def members(self):
        with zipfile.ZipFile(self.zip) as z: return sorted(set(z.namelist()) - {'manifest.json'})

    def manifest(self):
        with zipfile.ZipFile(self.zip) as z: return json.loads(z.read('manifest.json'))

    def test_add_appends_and_verifies(self):
        folder, wrote = self.card('first', self.N[:3])
        r = self.run_archive('add', 'cpap', '1', self.N[2], folder); self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(self.members(), sorted('cpap/card/' + rel for rel in wrote['files']))
        man = self.manifest()
        self.assertEqual({e['path']: e['bytes'] for e in man['entries']}, {'cpap/card/' + rel: n for rel, n in wrote['files'].items()})
        self.assertTrue(all(e['load'] == 1 and e['collection'] == 'cpap-card' and len(e['sha256']) == 64 for e in man['entries']))
        self.assertEqual(man['loads'], [dict(id=1, kind='cpap', name='first', day=self.N[2], loaded=man['loads'][0]['loaded'])])
        self.assertEqual(read_json(os.path.join(self.person, 'record', 'originals-manifest.json')), man)   # the copy the vault is built from
        self.assertFalse(os.path.exists(folder)); self.assertEqual(len(os.listdir(os.path.join(self.home, '.Trash'))), 1)   # given from inside her folder: to the Trash, once verified
        self.assertIn('ALL VERIFIED', self.run_archive('verify').stdout)

    def test_same_file_twice_adds_nothing(self):
        folder, _ = self.card('first', self.N[:3]); self.run_archive('add', 'cpap', '1', self.N[2], folder); before = self.members(); size = os.path.getsize(self.zip)
        folder, _ = self.card('again', self.N[:3]); r = self.run_archive('add', 'cpap', '2', self.N[2], folder); self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(self.members(), before); self.assertEqual(os.path.getsize(self.zip), size)   # the zip was not touched
        self.assertEqual([l['id'] for l in self.manifest()['loads']], [1])

    def test_changed_file_gets_a_dated_path_and_each_load_can_be_put_back(self):
        one, first = self.card('first', self.N[:3], settings='MaxPress=10\n'); self.run_archive('add', 'cpap', '1', self.N[2], one)
        two, second = self.card('second', self.N, settings='MaxPress=14\n'); r = self.run_archive('add', 'cpap', '2', self.N[5], two); self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        names = self.members()
        self.assertIn(f'cpap/card/earlier/STR-{self.N[5]}.edf', names); self.assertIn(f'cpap/card/SETTINGS/earlier/RGL-{self.N[5]}.tgt', names)
        later = {e['path']: e for e in self.manifest()['entries']}[f'cpap/card/earlier/STR-{self.N[5]}.edf']
        self.assertEqual((later['as'], later['load']), ('cpap/card/STR.edf', 2))
        self.assertEqual(len(names), len(second['files']) + 2)   # every file once, and the two that changed twice
        for load, wrote in ((1, first), (2, second)):
            out = os.path.join(self.tmp.name, f'back{load}'); r = self.run_archive('restore', str(load), out); self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            got = {os.path.relpath(os.path.join(d, f), os.path.join(out, 'cpap', 'card')): os.path.getsize(os.path.join(d, f)) for d, _, fs in os.walk(out) for f in fs}
            self.assertEqual(got, wrote['files'], load)
        with open(os.path.join(self.tmp.name, 'back1', 'cpap', 'card', 'SETTINGS', 'RGL.tgt')) as f: self.assertEqual(f.read(), 'MaxPress=10\n')

    def test_a_file_given_from_elsewhere_is_left_alone(self):
        folder, _ = self.card('mounted', self.N[:2], inside=False)
        r = self.run_archive('add', 'cpap', '1', self.N[1], folder); self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertTrue(os.path.exists(os.path.join(folder, 'STR.edf'))); self.assertEqual(os.listdir(os.path.join(self.home, '.Trash')), [])

    def test_an_export_zip_is_unpacked_into_a_folder_named_by_its_date(self):
        given = os.path.join(self.person, 'incoming', 'export.zip'); os.makedirs(os.path.dirname(given))
        with zipfile.ZipFile(given, 'w') as z: z.writestr('apple_health_export/export.xml', '<HealthData/>'); z.writestr('apple_health_export/electrocardiograms/a.csv', '1\n')
        r = self.run_archive('add', 'apple', '1', '2026-11-01', given); self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(self.members(), ['apple_health_export_2026-11-01/electrocardiograms/a.csv', 'apple_health_export_2026-11-01/export.xml'])
        self.assertFalse(os.path.exists(given))

    def test_members_from_before_collections_were_named_are_listed_by_their_place(self):
        """The zip made by hand on 2 December 2026 names no collection for most of its members: where a member lies says which it belongs to."""
        entry = lambda path: dict(path=path, bytes=3, sha256='0' * 64, modified='2026-12-02T21:00:00')
        make.write_json(os.path.join(self.person, 'record', 'originals-manifest.json'), dict(created='2026-12-02T21:08:00', collections={}, loads=[], entries=[
            entry('cpap/card/STR.edf'), entry('cpap/card/DATALOG/20260901/a_PLD.edf'), entry('cpap/earlier/STR-2026-06-08.edf'), entry('imaging/study/1.dcm'),
            entry('apple_health_export_2026-11-29/export.xml'), entry('notes/history.md'), {**entry('documents/a.pdf'), 'collection': 'documents'}, entry('loose.txt')]))
        code = os.path.join(self.tmp.name, 'code'); make.copy_code(code); env = {k: v for k, v in os.environ.items() if k not in ('VAULT_RECORD', 'VAULT_DB')}
        subprocess.run([sys.executable, '-I', os.path.join(code, 'loaders', 'build_db.py'), 'archive'], env={**env, 'VAULT_HOME': self.person}, cwd=self.person, check=True, stdout=subprocess.DEVNULL)
        db = sqlite3.connect(f'file:{os.path.join(self.person, "health.sqlite")}?mode=ro', uri=True); self.addCleanup(db.close)
        self.assertEqual(dict(db.execute('SELECT collection, files FROM archives')), {'cpap-card': 2, 'cpap-earlier': 1, 'imaging': 1, 'apple-health': 1, 'patient-reported': 1, 'documents': 1, 'other': 1})

    def archive_module(self):
        """loaders/archive.py loaded for this person, to call add() with something made to go wrong."""
        old = {k: os.environ.get(k) for k in ('VAULT_HOME', 'VAULT_RECORD', 'HOME')}
        os.environ.update(VAULT_HOME=self.person, HOME=self.home); os.environ.pop('VAULT_RECORD', None)
        def back():
            for k, v in old.items(): os.environ.pop(k, None) if v is None else os.environ.__setitem__(k, v)
        self.addCleanup(back); return load('loaders/archive.py')

    def test_a_member_that_does_not_read_back_leaves_the_zip_as_it_was(self):
        """If what was written does not read back as given, the zip and its manifest stay as they were, the given file stays where it is, and
        giving it again writes and checks it again."""
        one, _ = self.card('first', self.N[:2]); self.run_archive('add', 'cpap', '1', self.N[1], one)
        with open(self.zip, 'rb') as f: before = hashlib.sha256(f.read()).hexdigest()
        two, wrote = self.card('second', self.N[:4]); A = self.archive_module(); real = A.read_back
        A.read_back = lambda z, e: 'not what was written'
        with self.assertRaises(SystemExit): A.add(two, 'cpap', 2, self.N[3])
        with open(self.zip, 'rb') as f: self.assertEqual(hashlib.sha256(f.read()).hexdigest(), before)
        self.assertTrue(os.path.exists(os.path.join(two, 'STR.edf'))); self.assertEqual([f for f in os.listdir(os.path.dirname(self.zip)) if f != 'originals.zip'], [])
        self.assertEqual([l['id'] for l in read_json(os.path.join(self.person, 'record', 'originals-manifest.json'))['loads']], [1])
        A.read_back = real; A.add(two, 'cpap', 2, self.N[3])
        self.assertIn(f'cpap/card/DATALOG/{self.N[3].replace("-", "")}/{self.N[3].replace("-", "")}_230000_PLD.edf', self.members())
        self.assertIn('ALL VERIFIED', self.run_archive('verify').stdout)

    def test_a_zip_that_is_not_there_is_not_started_anew(self):
        """The record's copy of the manifest says the zip holds files; with the zip out of reach (a cloud folder not mounted), nothing is written
        and the given file is left alone."""
        one, _ = self.card('first', self.N[:2]); self.run_archive('add', 'cpap', '1', self.N[1], one); os.rename(self.zip, self.zip + '.away')
        two, _ = self.card('second', self.N[:4]); r = self.run_archive('add', 'cpap', '2', self.N[3], two)
        self.assertNotEqual(r.returncode, 0); self.assertIn('originals.zip', r.stderr); self.assertFalse(os.path.exists(self.zip)); self.assertTrue(os.path.exists(two))

    def test_verify_reports_a_damaged_member(self):
        folder, _ = self.card('first', self.N[:2]); self.run_archive('add', 'cpap', '1', self.N[1], folder)
        with zipfile.ZipFile(self.zip) as z: files = {n: z.read(n) for n in z.namelist()}
        files['cpap/card/SETTINGS/RGL.tgt'] = b'tampered'
        with zipfile.ZipFile(self.zip, 'w') as z:
            for n, b in files.items(): z.writestr(n, b)
        r = self.run_archive('verify'); self.assertNotIn('ALL VERIFIED', r.stdout); self.assertIn('cpap/card/SETTINGS/RGL.tgt', r.stdout)

    def test_intake_puts_what_was_given_in_the_zip_and_the_vault_lists_it(self):
        code = os.path.join(self.tmp.name, 'code'); make.copy_code(code); folder, wrote = self.card('first', self.N[:3])
        env = {k: v for k, v in os.environ.items() if k not in ('VAULT_RECORD', 'VAULT_DB', 'VAULT_HOME')}
        r = subprocess.run([sys.executable, '-I', os.path.join(code, 'loaders', 'intake.py'), self.person, folder, '--json'], env={**env, 'HOME': self.home}, capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr[-2000:])
        self.assertEqual(self.members(), sorted('cpap/card/' + rel for rel in wrote['files']))
        self.assertFalse(os.path.exists(folder)); self.assertFalse(os.path.exists(os.path.join(self.person, 'originals', f'cpap-{self.N[2]}')))   # in the zip, not in her folder
        db = sqlite3.connect(f'file:{os.path.join(self.person, "health.sqlite")}?mode=ro', uri=True); self.addCleanup(db.close)
        self.assertEqual(db.execute('SELECT collection, archive, files FROM archives').fetchall(), [('cpap-card', 'originals.zip', len(wrote['files']))])
        self.assertEqual(db.execute('SELECT count(*) FROM archive_files').fetchone()[0], len(wrote['files']))
        self.assertEqual(self.manifest()['loads'][0]['id'], db.execute("SELECT id FROM loads WHERE kind='cpap'").fetchone()[0])


class Quotes(unittest.TestCase):
    def test_found_ignores_layout_and_accents(self):
        q = load('pipeline/read/quotes.py')
        # soft hyphen in "Apendicecto­mía"; the OCR separator ¦ between two phrases
        text = 'Levotiroxina 25\nµg en  ayunas ¦ cada 24 h. Apendicecto­mía'
        self.assertTrue(q.found('Levotiroxina 25 µg en ayunas cada 24 h', text))
        self.assertTrue(q.found('apendicectomía', text))
        self.assertTrue(q.found('Apendicectomía', text))   # decomposed accent
        self.assertTrue(q.found('apendicectomia', text))         # accent dropped by the reader
        self.assertFalse(q.found('Metformina 850 mg', text))
        self.assertFalse(q.found('   ', text))

    def test_dates_and_numbers_in_a_quote(self):
        """a date counts only when the quote writes it, in any usual form, day first; a number in any of its forms"""
        q = load('pipeline/read/quotes.py')
        for day, quote in [('2024-05-16', 'del 16/05/2024'), ('2024-05-16', '16-05-24'), ('2024-05-16', 'el 16 de mayo de 2024'), ('2024-05-16', '16-may-2024'),
                           ('2024-05-16', 'May 16, 2024'), ('2024-05-16', '2024-05-16'), ('2024-05-16', '05/16/2024'),   # month first only when it can't be day first
                           ('2024-07-06', '06- 07-24'), ('2024-05', 'mayo 2024'), ('2024-05', 'mayo de 2024'), ('2024-05', '05/2024'),
                           ('2024-05', 'el 16/05/2024'), ('2024', 'desde 2024'), ('2024-05-16', 'cita el 16 de mayo')]:   # (the year given: the document's)
            self.assertTrue(q.date_in(day, quote, 2024), (day, quote))
        for day, quote in [('2024-05-16', 'Rybelsus 3 mg, cita siguiente mes'),   # Task 13: the next visit read as a stop date
                           ('2024-06-07', '06/07/2024'), ('2024-05-16', 'mayo 2024'), ('2015-04-01', 'Colecistectomía en 2015'),
                           ('2024-05-16', 'TA 120/80, FC 16, 05 2024'), ('2024-05-16', 'cita el 16 de mayo')]:
            self.assertFalse(q.date_in(day, quote, 2023 if 'cita' in quote else 2024), (day, quote))
        self.assertEqual(q.numbers('TA 118/76. Peso 70,5 kg; T 36.7; 1,000 UI; Talla 1.80 m'), [118, 76, 70.5, 36.7, 1000, 1.8])
        self.assertTrue(q.number_in(70, 'Peso 70.0 kg')); self.assertTrue(q.number_in(36.7, 'Temp 36,7'))
        self.assertFalse(q.number_in(110, 'Peso 110.5')); self.assertFalse(q.number_in(None, 'Peso 110'))

    def test_build_db_uses_the_same_squash(self):
        with open(os.path.join(make.CODE, 'loaders', 'build_db.py'), encoding='utf-8') as f: src = f.read()
        self.assertIn('quotes.py', src)
        self.assertNotIn('def squash(s)', src)


class Names(unittest.TestCase):
    def test_record_and_document_names_meet(self):
        n = load('pipeline/read/names.py')
        self.assertEqual(n.med_key('Levothyroxine 25 µg'), n.med_key('Levotiroxina'))
        self.assertEqual(n.med_key('Ferrous sulfate 325 mg'), n.med_key('Sulfato ferroso 325 mg'))
        self.assertEqual(n.med_key('Vitamin D3 2,000 IU'), n.med_key('vitamina D3'))
        self.assertEqual(n.condition_key('HTA'), n.condition_key('Hipertensión arterial'))
        self.assertEqual(n.condition_key('Subclinical hypothyroidism'), n.condition_key('hipotiroidismo subclínico'))
        self.assertEqual(n.procedure_key('Appendectomy'), n.procedure_key('apendicectomía'))
        self.assertEqual(n.med_key('Medicamento raro 5 mg'), 'medicamento raro')
        self.assertEqual((n.grp(n.med_key('Levotiroxina')), n.grp('medicamento raro')), ('Thyroid', 'Other'))
        self.assertEqual(n.display('medication', n.med_key('sulfato ferroso'), 'sulfato ferroso'), 'Ferrous sulfate')
        self.assertTrue(n.test_matches('TSH y T4 libre', 'tsh'))
        self.assertTrue(n.test_matches('Holter de 24 hrs', 'holter'))
        self.assertFalse(n.test_matches('Holter de 24 hrs', 'tsh'))
        self.assertNotEqual(n.condition_key('Hipertensión pulmonar'), n.condition_key('HTA'))
        self.assertNotEqual(n.med_key('Escitalopram 10 mg'), n.med_key('Citalopram 20 mg'))
        self.assertFalse(n.test_matches('T4 libre', 'T4'))
        self.assertFalse(n.test_matches('Hemoglobina glicosada', 'Hemoglobina'))
        # brand, generic and Spanish names meet the record's (Carlos's own names, as Task 13 found them unlinked)
        same = lambda f, *xs: self.assertEqual({f(x) for x in xs}, {f(xs[0])}, xs)
        same(n.med_key, 'Semaglutide (up to 2.4 mg)', 'Ozempic', 'Rybelsus 3 mg', 'semaglutida 0.25 mg')
        same(n.med_key, 'PrEP: emtricitabine/tenofovir (Movitrem)', 'tenofovir/emtricitabina', 'Truvada', 'Descovy')
        same(n.med_key, 'Quetiapine 12.5–50 mg at night', 'quetiapina 25 mg'); same(n.med_key, 'Clonazepam as needed', 'Rivotril 2 mg', 'clonazepam')
        same(n.condition_key, 'Anxiety', 'Trastorno de ansiedad'); same(n.condition_key, 'Dyslipidemia', 'Dislipidemia')
        same(n.condition_key, 'Severe obstructive sleep apnea', 'apnea', 'apnea obstructiva del sueño', 'SAOS')
        same(n.condition_key, 'High blood pressure episodes', 'hipertensión arterial sistémica', 'HAS', 'HTA')
        same(n.condition_key, 'DM2', 'diabetes mellitus tipo 2'); same(n.procedure_key, 'Tonsillectomy', 'amigdalectomía')
        self.assertEqual([n.grp(n.med_key(x)) for x in ('Ozempic', 'Truvada', 'quetiapina', 'Rivotril')], ['Weight', 'Prevention', 'Psychiatric', 'Psychiatric'])
        self.assertNotEqual(n.med_key('Losartán 50 mg'), n.med_key('Losartan/hydrochlorothiazide 50/12.5 mg daily'))
        self.assertNotEqual(n.condition_key('DM2'), n.condition_key('Insulin resistance'))
        self.assertNotEqual(n.procedure_key('Artroscopia de hombro derecho'), n.procedure_key('Left shoulder arthroscopy'))


class Said(unittest.TestCase):
    S = load('pipeline/read/said.py')
    def test_dates_in_spanish_and_english(self):
        d = lambda s: self.S.date(s, '2026-11-26')
        self.assertEqual(d('desde 2022'), ('2022', False))
        self.assertEqual(d('en marzo de 2025'), ('2025-03', False))
        self.assertEqual(d('March 2025'), ('2025-03', False))
        self.assertEqual(d('el 12 de marzo de 2009'), ('2009-03-12', False))
        self.assertEqual(d('12/03/2009'), ('2009-03-12', False))
        self.assertEqual(d('2023-07'), ('2023-07', False))
        self.assertEqual(d('como en 2019'), ('2019', True))
        self.assertEqual(d('about 2019'), ('2019', True))
        self.assertEqual(d('mediados de 2023'), ('2023', True))
        self.assertEqual(d('mid-2023'), ('2023', True))
        self.assertEqual(d('hace dos años'), ('2024', True))
        self.assertEqual(d('3 years ago'), ('2023', True))
        self.assertEqual(d('el año pasado'), ('2025', True))
        self.assertEqual(d('hace un año'), ('2025', True)); self.assertEqual(d('a year ago'), ('2025', True))
        self.assertEqual(d('2019 más o menos'), ('2019', True))
        self.assertEqual(d('Tomo 2000 UI de vitamina D desde 2021'), ('2021', False))   # a dose is not a year
        self.assertEqual(d('lo dejé en 2020 y volví en 2023'), ('2020', False))          # only the first date
    def test_dates_among_other_numbers_and_counted_in_months(self):
        """the final review's minors: a dose before the date, a date the words deny, a date not yet come, months ago, and "un par de" for two"""
        d = lambda s: self.S.date(s, '2026-11-26')
        self.assertEqual(d('vitamina D 2000 desde 2021'), ('2021', False))
        self.assertEqual(d('no fue en 2019, fue en 2020'), ('2020', False))
        self.assertEqual((d('en 2031'), d('2026-12'), d('15/12/2026'), d('2026-11')), (None, None, None, ('2026-11', False)))
        self.assertEqual((d('hace 3 meses'), d('three months ago'), d('hace un mes')), (('2026-08', True), ('2026-08', True), ('2026-10', True)))
        self.assertEqual((d('hace un par de años'), d('a couple of years ago')), (('2024', True), ('2024', True)))
    def test_what_is_not_a_date(self):
        for s in ('en febrero', 'cuando me casé', '', 'dos veces al día', '1000 mg'):
            self.assertIsNone(self.S.date(s, '2026-11-26'), s)
    def test_dont_know(self):
        for s in ('no sé', 'No se', 'no me acuerdo', 'no recuerdo', 'ni idea', "I don't know", 'not sure', "don't remember"):
            self.assertTrue(self.S.dont_know(s), s)
        for s in ('no', 'ninguna', 'None known', 'sé que fue en 2020'):
            self.assertFalse(self.S.dont_know(s), s)
    def test_first_and_last_day(self):
        self.assertEqual((self.S.first_day('2022'), self.S.last_day('2022')), ('2022-01-01', '2022-12-31'))
        self.assertEqual((self.S.first_day('2024-02'), self.S.last_day('2024-02')), ('2024-02-01', '2024-02-29'))
        self.assertEqual(self.S.last_day('2025-03-14'), '2025-03-14')


class Answers(unittest.TestCase):
    A = load('pipeline/read/answers.py')
    T = 'metformina 850 dos veces al día desde 2022. Tomé escitalopram 10 casi todo 2025 y lo dejé en febrero.'
    def line(self, **raw): return self.A.line(raw, self.T, '2026-11-26')
    def test_a_line_keeps_only_what_its_quote_says(self):
        x = self.line(kind='medication', name='metformina', dose='850', howOften='dos veces al día', start='2022', quote='metformina 850 dos veces al día desde 2022')
        self.assertEqual((x['fields']['name'], x['fields']['start'], x['approx']), ('Metformin', '2022-01-01', ['start']))
        y = self.line(kind='medication', name='escitalopram', dose='10', start='2025', stop='2026-02', quote='escitalopram 10 casi todo 2025 y lo dejé en febrero')
        self.assertEqual((y['fields']['start'], y['fields']['stop']), ('2025-01-01', None))   # "febrero" gives no year
        self.assertIsNone(self.line(kind='medication', name='losartán', quote='losartán 50 mg'))   # not in the text
        self.assertIsNone(self.line(kind='fact', key='shoe_size', value='42', quote='metformina 850'))
        # a dose the quote doesn't write is dropped; the reader's own names for kinds and fields are read; a choice in Spanish is read
        z = self.line(kind='medication', name='metformina', dose='1000 mg', howOften='dos veces al día', still='sí', quote='metformina 850 dos veces al día')
        self.assertEqual((z['fields']['dose'], z['fields']['how_often'], z['fields']['still']), (None, 'dos veces al día', 'yes'))
        self.assertEqual(self.line(kind='careTeam', name='Tomé', role='x', quote='Tomé')['kind'], 'care_team')
        self.assertIsNone(self.line(kind='horoscope', name='x', quote='metformina'))    # not a kind
        self.assertIsNone(self.line(kind='medication', dose='850', quote='metformina 850'))   # nothing to call it
        # a symptom may name only its area: the flow then asks what is noticed there
        self.assertEqual(self.line(kind='symptom', area='día', quote='al día')['fields']['item'], None)
    def test_a_name_the_text_does_not_write_is_put_right_or_left_out(self):
        """Apple's model now and then writes a name the person didn't: "hipertiroidismo" for "hipotiroidismo" (seen in half the readings)"""
        t = 'Tengo hipotiroidismo desde 2021. Me operaron del apéndice en 2009. La levotiroxina me quitó el cansancio. Tomo omeprazol.'
        L = lambda **raw: self.A.line(raw, t, '2026-11-26')
        name = lambda **raw: (L(**raw) or {'fields': {}})['fields'].get('name')
        hypo = self.A.names.display('condition', self.A.names.condition_key('hipotiroidismo'), 'hipotiroidismo')
        self.assertEqual(name(kind='condition', name='hipertiroidismo', quote='Tengo hipotiroidismo desde 2021'), hypo)        # a letter or two off: the text's own word
        self.assertEqual(name(kind='procedure', name='operación del apéndice', quote='Me operaron del apéndice en 2009'), 'Operaron del apéndice')
        self.assertIsNone(L(kind='condition', name='diabetes', quote='Tengo hipotiroidismo desde 2021'))                           # nowhere in what she wrote
        self.assertIsNone(L(kind='condition', name='nivel de hierro bajo', quote='Tomo omeprazol'))
        self.assertEqual(name(kind='medication', name='Omeprazole', quote='Tomo omeprazol'), 'Omeprazole')                         # another of its catalogue names is written
        x = L(kind='effect', treatment='la levotiroxina', area='cansancio', effect='mejor', quote='La levotiroxina me quitó el cansancio')
        self.assertEqual((x['fields']['treatment'], x['fields']['effect'], self.A.key('effect', x['fields'])), ('Levothyroxine', 'better', 'levothyroxine|cansancio'))
        self.assertIsNone(L(kind='care_team', name='Dr. House', role='médico', quote='Tomo omeprazol'))
        # what the reader puts in a field the text gives nothing for ("no especificado") is not kept; an area is its own word for a part of life
        p = L(kind='procedure', name='apéndice', place='no especificado', by='No especificado', why='me operaron', quote='Me operaron del apéndice en 2009')
        self.assertEqual((p['fields']['where'], p['fields']['by'], p['fields']['why']), (None, None, 'me operaron'))
        y = L(kind='symptom', area='energía', item='cansancio', howLong='siempre', quote='me quitó el cansancio')
        self.assertEqual((y['fields']['area'], y['fields']['item'], y['fields']['how_long']), ('Energía', 'cansancio', None))
        # a choice in the reader's own words
        c = self.A.choice
        self.assertEqual([c('condition', 'basis', v) for v in ('un doctor diagnosticó', 'a doctor diagnosed it', 'es la sospecha propia', 'tuve')], ['diagnosed', 'diagnosed', 'suspected', None])
        self.assertEqual([c('condition', 'status', v) for v in ('activa', 'en el pasado', 'en estudio', 'x')], ['active', 'past', 'being looked into', None])
        self.assertEqual([c('medication', 'still', v) for v in ('sí', 'Yes.', 'no', 'ya no', 'a veces')], ['yes', 'yes', 'no', 'no', None])
    def test_what_the_words_contradict_is_not_taken(self):
        """final review, I3 and I4: a value the text denies, words from another sentence, and a dose taken for a year"""
        c = self.A.choice
        self.assertEqual([c('condition', 'status', v) for v in ('inactiva', 'no activa', 'ya no está activa')], [None, None, None])
        self.assertEqual([c('condition', 'basis', v) for v in ('no diagnosticado', 'undiagnosed', 'sin diagnóstico')], [None, None, None])
        self.assertEqual([c('effect', 'effect', v) for v in ('no mejoró', 'sin mejoría', 'not better', 'mejoró mucho')], [None, None, None, 'better'])
        t = 'Tomo metformina 850 dos veces al día, recetada por la Dra. Ruiz. También losartán 50. No tengo alergias que yo sepa. Tengo diabetes tipo 1. Tomo vitamina D 2000 desde 2021.'
        L = lambda **raw: self.A.line(raw, t, '2026-11-26')
        x = L(kind='medication', name='losartán', dose='50', howOften='dos veces al día', by='Dra. Ruiz', quote='También losartán 50')
        self.assertEqual((x['fields']['dose'], x['fields']['how_often'], x['fields']['by']), ('50', None, None))     # the other medicine's words
        self.assertIsNone(L(kind='fact', key='drug_allergies', value='Penicilina', quote='No tengo alergias que yo sepa'))
        self.assertIsNone(L(kind='condition', name='diabetes tipo 2', quote='Tengo diabetes tipo 1'))               # a number in a name is part of it
        self.assertEqual(L(kind='condition', name='diabetes tipo 1', quote='Tengo diabetes tipo 1')['fields']['name'][-6:], 'tipo 1')
        d = L(kind='medication', name='vitamina D', dose='2000', start='2021-01', quote='Tomo vitamina D 2000 desde 2021')
        self.assertEqual((d['fields']['start'], d['approx']), ('2021-01-01', ['start']))                             # the year the quote writes, not the dose
        e = self.A.line(dict(kind='medication', name='escitalopram', stop='2026-02', quote='escitalopram 10 casi todo 2025 y lo dejé en febrero'), self.T, '2026-11-26')
        self.assertEqual(e['fields']['stop'], None)                                                                 # never another date of the quote
    def test_a_change_of_dose_told_with_the_medicine(self):
        """final review, I3: the change is kept whether it comes in the same answer, in one proposal or two, or newest first"""
        med = lambda compare, **f: dict(kind='medication', fields=dict(name='Metformin', **f), approx=[], quote='q', compare=compare)
        E = lambda *answers: self.fold(*answers).entries[('medication', 'metformin')]
        one = E(self.answer(1, 'medicines', med('new', dose='1000', start='2022-01-01', changed='2025-03-01')))
        self.assertEqual((one['fields']['dose'], one['changes']), ('1000', [dict(date='2025-03-01', dose='1000', was=None)]))
        two = E(self.answer(1, 'medicines', med('new', dose='850', start='2022-01-01'), med('new', dose='1000', changed='2025-03-01')))
        self.assertEqual((two['fields']['dose'], two['changes']), ('1000', [dict(date='2025-03-01', dose='1000', was='850')]))
        back = E(self.answer(1, 'medicines', med('new', dose='1000', start='2022-01-01', changed='2025-03-01')), self.answer(2, 'medicines', med('changes', dose='850', changed='2023-06-01')))
        self.assertEqual((back['fields']['dose'], [c['date'] for c in back['changes']]), ('1000', ['2025-03-01', '2023-06-01']))   # the latest change is the dose now
    def test_a_date_counted_back_is_read_from_the_quote(self):
        t = 'Empecé hace dos años con levotiroxina. Me hicieron una apendicectomía en marzo de 2009.'
        x = self.A.line(dict(kind='medication', name='levotiroxina', start='2024-11', quote='Empecé hace dos años con levotiroxina'), t, '2026-11-26')
        self.assertEqual((x['fields']['start'], x['approx']), ('2024-01-01', ['start']))   # the month was the reader's own
        y = self.A.line(dict(kind='procedure', name='apendicectomía', date='2009-03', quote='Me hicieron una apendicectomía en marzo de 2009'), t, '2026-11-26')
        self.assertEqual((y['fields']['date'], y['approx']), ('2009-03', []))               # a procedure's date stays as given
    def test_same_medicine_in_other_words_is_one_entry(self):
        k = self.A.key
        self.assertEqual(k('medication', {'name': 'Glucophage'}), k('medication', {'name': 'metformina 850'}))
    def fold(self, *answers): return self.A.fold(dict(schema=1, documents=[], answers=list(answers), cleared_orders=[]))
    def answer(self, seq, section, *props, settle=None):
        return dict(seq=seq, kind='answer', section=section, said='2026-11-26', proposals=[dict(n=i, **p) for i, p in enumerate(props)],
                    choices=[dict(n=i, take=True, **({'settle': settle} if settle else {})) for i in range(len(props))])
    def test_fold_fills_closes_corrects_and_withdraws(self):
        med = dict(kind='medication', fields=dict(name='Metformin', dose='850'), approx=[], quote='q', compare='new')
        f = self.fold(self.answer(1, 'medicines', med),
                      dict(seq=2, kind='fill', section='medicines', entry=dict(kind='medication', key='metformin'), field='start', value='2022-01-01', approx=True, said='2026-11-26'),
                      dict(seq=3, kind='close', section='medicines', entry=dict(kind='medication', key='metformin'), field='by', how='unknown', said='2026-11-26'),
                      dict(seq=4, kind='correct', entry=dict(kind='medication', key='metformin'), fields=dict(dose='1000 mg'), said='2026-11-27'),
                      dict(seq=5, kind='done', section='medicines', said='2026-11-27'))
        e = f.entries[('medication', 'metformin')]
        self.assertEqual((e['fields']['dose'], e['fields']['start'], e['approx']), ('1000 mg', '2022-01-01', {'start'}))
        self.assertIn(('medication', 'metformin', 'by'), f.unknown); self.assertIn('medicines', f.done); self.assertIn('medicines', f.answered)
        g = self.fold(self.answer(1, 'medicines', med), dict(seq=2, kind='correct', entry=dict(kind='medication', key='metformin'), withdraw=True, said='2026-11-27'))
        self.assertNotIn(('medication', 'metformin'), g.entries)
    def test_fold_settles_changes_and_leaves_what_was_not_taken(self):
        med = lambda compare, **f: dict(kind='medication', fields=dict(name='Metformin', **f), approx=[], quote='q', compare=compare)
        first = self.answer(1, 'medicines', med('new', dose='850'))
        dose = lambda *more: self.fold(first, *more).entries[('medication', 'metformin')]['fields']['dose']
        self.assertEqual(dose(self.answer(2, 'medicines', med('disagrees', dose='1000'), settle='said')), '1000')
        self.assertEqual(dose(self.answer(2, 'medicines', med('disagrees', dose='1000'), settle='on_file')), '850')
        self.assertEqual(dose(self.answer(2, 'medicines', med('upgrades', dose='1000', how_often='cada 12 h'))), '850')   # only what was empty
        not_taken = self.answer(2, 'medicines', med('disagrees', dose='1000'), settle='said'); not_taken['choices'][0]['take'] = False
        self.assertEqual(dose(not_taken), '850')
        e = self.fold(first, self.answer(2, 'medicines', med('changes', dose='1000', changed='2025-03-01'))).entries[('medication', 'metformin')]
        self.assertEqual((e['fields']['dose'], e['changes']), ('1000', [dict(date='2025-03-01', dose='1000', was='850')]))
        # a fields edit made in the review is what is added, and entries come out in the order they were added, whatever the file's order
        edited = self.answer(3, 'medicines', med('new', dose='850')); edited['proposals'][0]['fields']['name'] = 'Escitalopram'; edited['choices'][0]['fields'] = dict(dose='10')
        f = self.fold(edited, first)
        self.assertEqual([(k[1], e['fields']['dose']) for k, e in f.entries.items()], [('metformin', '850'), ('escitalopram', '10')])
        # a paste answers no section's opening question; its entries go to their own sections
        paste = self.answer(4, 'paste', dict(kind='condition', fields=dict(name='Asma'), approx=[], quote='q', compare='new'),
                            dict(kind='event', fields=dict(title='Caída', date='2023'), approx=[], quote='q', compare='new'))
        p = self.fold(paste)
        self.assertEqual(([e['section'] for e in p.entries.values()], p.answered), (['conditions', 'about'], set()))
    def test_compare_with_the_flow_and_the_vault(self):
        with tempfile.TemporaryDirectory() as t:
            os.environ['QUIET'] = '1'; vault = make.make(os.path.join(t, 'p'))
            data = dict(schema=1, documents=[], cleared_orders=[], answers=[self.answer(1, 'medicines',
                        dict(kind='medication', fields=dict(name='Metformin', dose='850'), approx=[], quote='q', compare='new'))])
            L = self.A.Layer(vault, data)
            c = lambda kind, **f: self.A.compare(dict(kind=kind, fields=f, approx=[], quote='q'), L)['compare']
            self.assertEqual(c('medication', name='Metformina', how_often='cada 12 h'), 'upgrades')   # fills an empty field
            self.assertEqual(c('medication', name='Glucophage', dose='850'), 'matches')
            self.assertEqual(c('medication', name='Glucophage', dose='850 mg'), 'matches')            # the same dose with its unit
            self.assertEqual(c('medication', name='Metformin', dose='1000'), 'disagrees')
            self.assertEqual(c('medication', name='Metformin', dose='1000', changed='2025-03'), 'changes')
            self.assertEqual(c('medication', name='Levotiroxina', dose='25 µg'), 'upgrades')  # her hand-made course has its dose only in its name
            self.assertEqual(c('condition', name='Asma'), 'new')
            self.assertEqual(c('fact', key='blood_type', value='A+'), 'matches')   # her Apple Health profile says A+
            self.assertEqual(c('fact', key='blood_type', value='O+'), 'upgrades')  # yours wins over the device's
            self.assertEqual(L.device, dict(birth_date='1988-03-14', sex='Female', blood_type='A+', height_cm='165'))
            x = self.A.compare(dict(kind='medication', fields=dict(name='Metformina', how_often='cada 12 h'), approx=[], quote='q'), L)
            self.assertEqual((x['says'], x['on_file']['fields']['dose'], x['on_file']['from']['dose']), ('Metformin: adds how often (cada 12 h)', '850', 'said'))


class Reader(unittest.TestCase):
    def test_chunks_split_at_line_ends(self):
        r = load('pipeline/read/readers.py')
        text = '\n'.join(f'línea {i} ' + 'x' * 90 for i in range(100))   # about 10,000 characters
        parts = r.chunks(text)
        self.assertTrue(all(len(p) <= 3000 for p in parts)); self.assertGreaterEqual(len(parts), 4)
        self.assertEqual('\n'.join(parts), text)
        self.assertEqual([len(p) for p in r.chunks('y' * 7000)], [3000, 3000, 1000])
    def test_fixed_reader_answers_its_file(self):
        with tempfile.TemporaryDirectory() as t:
            p = os.path.join(t, 'r.json'); json.dump(dict(available=True, reason=None, chunks=[dict(ok=True, doc={}, proposals=[])]), open(p, 'w'))
            os.environ['VAULT_READER'] = f'fixed:{p}'
            try: self.assertEqual(load('pipeline/read/readers.py').read(['a', 'b'])['chunks'][0]['ok'], True)
            finally: del os.environ['VAULT_READER']
    def test_fixed_reader_answers_an_answer_too(self):
        with tempfile.TemporaryDirectory() as t:
            p = os.path.join(t, 'r.json'); json.dump(dict(available=True, reason=None, chunks=[dict(ok=True, proposals=[])]), open(p, 'w'))
            os.environ['VAULT_READER'] = f'fixed:{p}'
            try: self.assertEqual(load('pipeline/read/readers.py').read(['a'], answer=dict(section='Conditions', question='q', kinds=['condition']))['chunks'][0]['proposals'], [])
            finally: del os.environ['VAULT_READER']
    def test_goals_are_read_by_rules_not_by_the_model(self):
        """Apple's model refuses wishes and questions, or its guardrails stop it ("quiero bajar de peso"): a goals answer is read here,
        a sentence at a time"""
        r = load('pipeline/read/readers.py')
        text = ('Quiero dormir mejor y saber si tengo apnea del sueño. ¿Debería hacerme una polisomnografía? Me gustaría que me midieran la ferritina otra vez.\n'
                'Nadie me ha explicado por qué sigo cansada. Creo que es la tiroides. Bajar de peso antes de fin de año')
        got = r.read([text], answer=dict(id='goals', section='Goals', question='q', kinds=[]))    # no model is asked: no VAULT_READER needed
        self.assertEqual((got['available'], len(got['chunks']), got['chunks'][0]['ok']), (True, 1, True))
        self.assertEqual([(p['kind'], p['text'], p['quote']) for p in got['chunks'][0]['proposals']], [
            ('goal', 'Quiero dormir mejor y saber si tengo apnea del sueño', 'Quiero dormir mejor y saber si tengo apnea del sueño'),
            ('question', '¿Debería hacerme una polisomnografía?', '¿Debería hacerme una polisomnografía?'),
            ('testWanted', 'Me gustaría que me midieran la ferritina otra vez', 'Me gustaría que me midieran la ferritina otra vez'),
            ('unknown', 'Nadie me ha explicado por qué sigo cansada', 'Nadie me ha explicado por qué sigo cansada'),
            ('idea', 'Creo que es la tiroides', 'Creo que es la tiroides'),
            ('goal', 'Bajar de peso antes de fin de año', 'Bajar de peso antes de fin de año')])
        # in a pasted text only a sentence that says it is a wish or a question is one: the rest is for the other sections
        # (final review, I5: nor a question or a guess, which in a pasted conversation are as often the other side's)
        chat = 'Tomo metformina 850. Vivo en Bogotá. Quiero bajar de peso. Should I get a sleep study?\nChatGPT: ¿Desde cuándo tomas levotiroxina?\nYo: Creo que desde 2021\nChatGPT: I would like to know more. Maybe ask about your ferritin\nYo: Me gustaría que me midieran la ferritina. Nadie sabe por qué sigo cansada'
        self.assertEqual([(p['kind'], p['text']) for p in r.wishes(chat, marked=True)],
                         [('goal', 'Quiero bajar de peso'), ('testWanted', 'Me gustaría que me midieran la ferritina'), ('unknown', 'Nadie sabe por qué sigo cansada')])
        self.assertEqual(r.wishes('  \n ok', marked=False), [])   # nothing worth a line
    def test_the_swift_reader_still_builds(self):
        r = load('pipeline/read/readers.py')
        if shutil.which('swiftc') is None: self.skipTest('no swiftc')
        self.assertTrue(os.path.exists(r._binary()))   # compiles reader.swift, answer mode included
    def test_an_answer_goes_to_the_reader_with_its_section(self):
        """what the Swift reader gets on stdin for an answer, and for a document"""
        with tempfile.TemporaryDirectory() as t:
            r = load('pipeline/read/readers.py')
            r.BINARY = os.path.join(t, 'reader')
            with open(r.BINARY, 'w') as f:   # a reader that says it is available and keeps what it was sent
                f.write(f'#!/bin/sh\nif [ "$1" = "--check" ]; then echo \'{{"available": true, "reason": null}}\'; exit 0; fi\n'
                        f'cat > "{t}/stdin.json"\necho \'{{"available": true, "reason": null, "chunks": []}}\'\n')
            os.chmod(r.BINARY, 0o755); os.utime(r.BINARY, (os.path.getmtime(r.SOURCE) + 1,) * 2)
            answer = dict(section='Conditions', question='¿Qué tienes?', kinds=['condition', 'event'])
            r.read(['tengo asma'], answer=answer)
            self.assertEqual(json.load(open(os.path.join(t, 'stdin.json'), encoding='utf-8')), dict(chunks=['tengo asma'], answer=answer))
            r.read(['una nota'])
            self.assertEqual(json.load(open(os.path.join(t, 'stdin.json'), encoding='utf-8')), dict(chunks=['una nota']))
    def test_apple_reader_reports_whether_it_can_run(self):
        ok, reason = load('pipeline/read/readers.py').check()   # compiles the Swift reader
        self.assertIsInstance(ok, bool)
        if not ok: self.assertTrue(reason)
    def test_apple_reader_that_cannot_build_or_answer_says_why(self):
        with tempfile.TemporaryDirectory() as t:
            r = load('pipeline/read/readers.py')
            r.BINARY, r.SWIFTC = os.path.join(t, 'reader'), os.path.join(t, 'no-swiftc')   # no compiler: nothing can be built
            ok, reason = r.check()
            self.assertFalse(ok); self.assertIn('swiftc', reason)
            with self.assertRaises(SystemExit) as e: r.read(['a'])
            self.assertIn("Apple's on-device model isn't available on this Mac: ", str(e.exception.code))
            with open(r.BINARY, 'w') as f: f.write('#!/bin/sh\necho not json\n')   # a reader that answers garbage
            os.chmod(r.BINARY, 0o755); os.utime(r.BINARY, (os.path.getmtime(r.SOURCE) + 1,) * 2)
            ok, reason = r.check()
            self.assertFalse(ok); self.assertTrue(reason)
            with self.assertRaises(SystemExit): r.read(['a'])


class Compare(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.t = tempfile.TemporaryDirectory(prefix='compare-'); os.environ['QUIET'] = '1'
        cls.vault = make.make(os.path.join(cls.t.name, 'made-up'))
        cls.c = load('pipeline/read/compare.py'); cls.on = cls.c.OnFile(cls.vault)
        db = sqlite3.connect(f'file:{cls.vault}?mode=ro', uri=True)
        # The vault keeps Apple's type names without the HKQuantityTypeIdentifier prefix.
        cls.day, cls.kg = db.execute("SELECT substr(start,1,10), value FROM records WHERE type IN ('BodyMass', 'HKQuantityTypeIdentifierBodyMass') AND start < '2026-10-20' ORDER BY start DESC LIMIT 1").fetchone()
        db.close()
    @classmethod
    def tearDownClass(cls): cls.on.close(); cls.t.cleanup()
    def cmp(self, kind, d='2026-10-02', **f): return self.c.compare(dict(kind=kind, fields=f), d, self.on)
    def small(self, sql):
        path = os.path.join(self.t.name, f'small-{abs(hash(sql))}.sqlite')
        db = sqlite3.connect(path)
        db.executescript('''CREATE TABLE treatments (name, grp, kind, start, end, dose, how_often);
          CREATE TABLE conditions (name, since, status, reported, state, basis, match, metrics);
          CREATE TABLE surgeries (name, date);
          CREATE TABLE vital_signs (time, systolic, diastolic, pulse, resp_rate, temp_c, weight_kg, height_cm);
          CREATE TABLE records (id INTEGER PRIMARY KEY, type, unit, value, start);
          CREATE TABLE orders (test, date, state);''' + sql)
        db.commit(); db.close()
        on = self.c.OnFile(path); self.addCleanup(on.close)
        return lambda kind, d='2026-10-02', **f: self.c.compare(dict(kind=kind, fields=f), d, on)
    def taken(self, rows, f, d='2026-10-02', settle=None):
        """A medication line compared with a treatments table holding rows (name, start, end, dose, how_often), then taken and applied as a
        build applies it: (its verdict, what it says, the courses after, the conflicts listed)"""
        C = load('pipeline/read/confirmed.py')
        fd, path = tempfile.mkstemp(suffix='.sqlite', dir=self.t.name); os.close(fd)
        db = sqlite3.connect(path)
        db.executescript('''CREATE TABLE treatments (name, grp, kind, start, end, start_unknown, start_approx, end_approx, basis, note, dose, how_often, source_file);
          CREATE TABLE confirmed_conflicts (kind, topic, on_file, document, source_file);''')
        db.executemany("INSERT INTO treatments VALUES (?,'G','span',?,?,0,0,0,'reported',NULL,?,?,NULL)", rows); db.commit()
        with self.c.OnFile(path) as on: p = dict(self.c.compare(dict(n=0, kind='medication', fields=f, quote='q'), d, on), settle=settle)
        if C._changes_something(p): C._medication(C._Doc(db, dict(file='x.pdf', doc=dict(date=d))), p)
        out = (p['compare'], p['says'], db.execute('SELECT name, start, end, dose, how_often FROM treatments ORDER BY start').fetchall(),
               db.execute('SELECT kind, topic, on_file, document FROM confirmed_conflicts').fetchall())
        db.close()
        return out
    def test_a_medication_line_writes_what_it_says(self):
        """Every medication verdict says what a build writes for it, and a course on file that isn't running at the document's start is
        never changed: a restart is a new course."""
        L = ('Levothyroxine 25 µg', '2026-06-10', None, '25 µg', None)
        F = ('Ferrous sulfate 325 mg', '2026-05-21', '2026-07-16', None, None)
        D3 = ('Vitamin D3 2,000 IU', '2026-05-21', None, '2,000 IU', None)
        M = [('Metformin 500 mg', '2026-01-01', '2026-12-31', '500 mg', None), ('Metformin 1000 mg', '2027-01-01', None, '1000 mg', None)]
        levo = lambda **f: dict(name='Levotiroxina', start='2026-10-02', **f)
        iron = lambda **f: dict(name='Sulfato ferroso', start='2026-10-02', **f)
        restarted = 'Ferrous sulfate: restarted (on file ended 2026-07-16); starts 2026-10-02'
        for why, got, want in (
            ('new', self.taken([], dict(name='Bisoprolol', dose='2.5 mg', how_often='cada 24 h', start='2026-10-02', stop='2026-11-01')),
             ('new', 'Bisoprolol: not on file; starts 2026-10-02, 2.5 mg, cada 24 h, until 2026-11-01', [('Bisoprolol 2.5 mg', '2026-10-02', '2026-11-01', '2.5 mg', 'cada 24 h')], [])),
            ('matches', self.taken([L], levo(dose='25 µg')), ('matches', 'Levothyroxine: already on file from 2026-06-10', [L], [])),
            ('upgrades', self.taken([L[:3] + (None, None)], levo(dose='25 µg', how_often='cada 24 h')),
             ('upgrades', "Levothyroxine: dose 25 µg, cada 24 h (on file as 'Levothyroxine 25 µg', with no dose recorded)", [L[:3] + ('25 µg', 'cada 24 h')], [])),
            # how often is written only where the course has none, so it is said only then
            ('upgrades, how often on file', self.taken([L[:3] + (None, 'cada 12 h')], levo(dose='25 µg', how_often='cada 24 h')),
             ('upgrades', "Levothyroxine: dose 25 µg (on file as 'Levothyroxine 25 µg', with no dose recorded)", [L[:3] + ('25 µg', 'cada 12 h')], [])),
            ('changes, a new dose', self.taken([L], levo(dose='50 µg')),
             ('changes', 'Levothyroxine: dose 50 µg (on file 25 µg); the 25 µg course ends 2026-10-01, and a new one starts 2026-10-02, 50 µg',
              [L[:2] + ('2026-10-01',) + L[3:], ('Levothyroxine 50 µg', '2026-10-02', None, '50 µg', None)], [])),
            ('a stop on a running course', self.taken([L], levo(dose='25 µg', stop='2026-11-01')),
             ('changes', 'Levothyroxine: ends 2026-11-01 (on file open)', [L[:2] + ('2026-11-01',) + L[3:]], [])),
            ('a restart with a dose and a stop', self.taken([F], iron(dose='325 mg', stop='2026-12-01')),
             ('changes', f'{restarted}, 325 mg, until 2026-12-01', [F, ('Ferrous sulfate 325 mg', '2026-10-02', '2026-12-01', '325 mg', None)], [])),
            ('a restart with a stop and no dose', self.taken([F], iron(how_often='cada 24 h', stop='2026-12-01')),
             ('changes', f'{restarted}, cada 24 h, until 2026-12-01', [F, ('Ferrous sulfate', '2026-10-02', '2026-12-01', None, 'cada 24 h')], [])),
            ('a restart with a dose and no stop', self.taken([F], iron(dose='325 mg')),
             ('changes', f'{restarted}, 325 mg', [F, ('Ferrous sulfate 325 mg', '2026-10-02', None, '325 mg', None)], [])),
            ('a restart with neither', self.taken([F], iron()), ('changes', restarted, [F, ('Ferrous sulfate', '2026-10-02', None, None, None)], [])),
            # a course dated before the one on file, settled as the document says: a course of its own, until its stop or the day before
            ('before a later course, with a stop', self.taken([D3], dict(name='Vitamina D3', dose='2,000 IU', start='2026-03-01', stop='2026-04-01'), '2026-03-01', 'document'),
             ('disagrees', 'Vitamin D3: document dates it from 2026-03-01, but the record has it starting 2026-05-21; as the document says, a course that starts '
              '2026-03-01, 2,000 IU, until 2026-04-01', [('Vitamin D3 2,000 IU', '2026-03-01', '2026-04-01', '2,000 IU', None), D3], [])),
            ('before a later course, kept on file', self.taken([D3], dict(name='Vitamina D3', dose='2,000 IU', start='2026-03-01', stop='2026-04-01'), '2026-03-01', 'on_file')[2:],
             ([D3], [])),
            ('before a later course, no stop', self.taken([D3], dict(name='Vitamina D3', dose='2,000 IU', start='2026-03-01'), '2026-03-01', 'document'),
             ('disagrees', 'Vitamin D3: document dates it from 2026-03-01, but the record has it starting 2026-05-21; as the document says, a course that starts '
              '2026-03-01, 2,000 IU, until 2026-05-20', [('Vitamin D3 2,000 IU', '2026-03-01', '2026-05-20', '2,000 IU', None), D3], [])),
            ('a new dose with a later course', self.taken(M, dict(name='Metformina', dose='850 mg', start='2026-10-02'), settle='document'),
             ('disagrees', 'Metformin: document says 850 mg, the record has 500 mg from 2026-01-01 and a later course; as the document says, the 500 mg course '
              'ends 2026-10-01, and a course that starts 2026-10-02, 850 mg, until 2026-12-31',
              [M[0][:2] + ('2026-10-01',) + M[0][3:], ('Metformin 850 mg', '2026-10-02', '2026-12-31', '850 mg', None), M[1]], [])),
            # a course on file from the same day with another dose: the same course, whose dose is the document's when settled so
            ('a new dose the same day', self.taken([('Levothyroxine 25 µg', '2026-10-02', None, '25 µg', None)], levo(dose='50 µg', how_often='cada 24 h'), settle='document'),
             ('disagrees', 'Levothyroxine: document says 50 µg, the record has 25 µg from the same day; as the document says, the course from 2026-10-02 is 50 µg, cada 24 h',
              [('Levothyroxine 50 µg', '2026-10-02', None, '50 µg', 'cada 24 h')], [])),
        ):
            with self.subTest(why): self.assertEqual(got, want)
    def test_medication_rules(self):
        cm = self.small("""INSERT INTO treatments VALUES ('Levothyroxine 25 µg','Thyroid','span','2026-06-10',NULL,'25 µg',NULL),
          ('Ferrous sulfate 325 mg','S','span','2026-05-21','2026-07-16','325 mg',NULL),
          ('Vitamin D3 2,000 IU','S','span','2026-03-01','2026-04-01',NULL,NULL),
          ('Vitamin D3 2,000 IU','S','span','2026-12-01',NULL,NULL,NULL),
          ('Metformin 500 mg','S','span','2026-01-01','2026-02-01','500 mg',NULL),
          ('Metformin 500 mg','S','span','2026-12-01',NULL,'500 mg',NULL);""")
        self.assertEqual(cm('medication', name='Levotiroxina', dose='25 µg', start='2026-10-02')['compare'], 'matches')
        r = cm('medication', name='Levotiroxina', dose='50 µg', start='2026-10-02')
        self.assertEqual(r['compare'], 'changes'); self.assertIn('2026-10-01', r['says'])
        r = cm('medication', name='Levotiroxina', dose='25 µg', stop='2026-11-01', start='2026-10-02')
        self.assertEqual(r['compare'], 'changes'); self.assertIn('2026-11-01', r['says'])
        self.assertEqual(cm('medication', name='Levotiroxina', dose='25 µg', start='2026-10-02T09:30')['compare'], 'matches')
        self.assertEqual(cm('medication', name='Sulfato ferroso', dose='325 mg', start='2026-07-16T10:00')['compare'], 'matches')
        self.assertEqual(cm('medication', name='Sulfato ferroso', dose='325 mg', start='2026-09-01')['compare'], 'changes')
        self.assertEqual(cm('medication', name='Metformina', dose='500 mg', start='2026-06-01')['compare'], 'disagrees')
        self.assertEqual(cm('medication', name='Metformina', dose='500 mg', start='2026-12-01')['compare'], 'matches')
    def test_rules_in_a_small_vault(self):
        cm = self.small("""INSERT INTO conditions VALUES ('Asma','2020','x',1,'active','reported',NULL,NULL), ('Gastritis','2020','x',0,'active','documented',NULL,NULL),
            ('Migraña','2019','x',1,'past','reported',NULL,NULL), ('Colitis','2019','x',0,'resolved','documented',NULL,NULL), ('Anemia','2026','x',1,'watch','reported',NULL,NULL);
          INSERT INTO surgeries VALUES ('Appendectomy', NULL), ('Colecistectomia', '2015-04-01');
          INSERT INTO vital_signs VALUES ('2026-10-01 08:00', 120, 80, NULL, NULL, NULL, 70.0, NULL);
          INSERT INTO records (type, unit, value, start) VALUES ('BodyMass','lb',154.3235,'2026-10-02 07:00:00'), ('BodyMass','stone',9,'2026-10-02 08:00:00');
          INSERT INTO orders VALUES ('TSH y T4 libre','2026-09-20','open'), ('Holter','2026-09-20','done');""")
        self.assertEqual(cm('condition', name='Asma', status='active')['compare'], 'upgrades')
        self.assertEqual(cm('condition', name='Gastritis', status='past')['compare'], 'changes')
        # the record's states are active, watch and past (and an older vault's resolved): a past one called active came back, reported or
        # not; one being looked into that a document calls active is confirmed
        for name, says in (('Migraña', 'came back, active again (on file past)'), ('Colitis', 'came back, active again (on file past)'), ('Anemia', 'confirmed, now active')):
            r = cm('condition', name=name, status='active')
            self.assertEqual(r['compare'], 'changes', name); self.assertIn(says, r['says'])
        self.assertEqual((cm('condition', name='Anemia', status='past')['compare'], cm('condition', name='Anemia', status='being looked into')['says']),
                         ('matches', 'Anemia: already on file (being looked into)'))
        self.assertEqual(cm('procedure', name='Apendicectomía', date='2009-03-12')['compare'], 'upgrades')
        # a procedure the document gives no date for stays undated: against one on file, dated or not, it says nothing new
        r = cm('procedure', name='Rinoplastia', date=None)
        self.assertEqual((r['compare'], r['says']), ('new', 'Rinoplastia: not on file; date unknown'))
        self.assertEqual([cm('procedure', name='Colecistectomía', date=d)['compare'] for d in (None, '2015', '2015-04', '2015-04-01', '2015-05', '2016')],
                         ['matches', 'matches', 'matches', 'matches', 'disagrees', 'disagrees'])
        self.assertEqual(cm('procedure', name='Apendicectomía', date=None)['compare'], 'matches')
        self.assertEqual(cm('order', test='TSH')['compare'], 'matches')
        self.assertEqual(cm('order', test='Holter')['compare'], 'new')
        v = lambda **f: cm('vital', d='2026-10-01', time='2026-10-01', **f)['compare']
        self.assertEqual(v(weight_kg=70.5), 'matches'); self.assertEqual(v(weight_kg=69.5), 'matches'); self.assertEqual(v(weight_kg=70.6), 'disagrees')
        self.assertEqual(v(systolic=122, diastolic=78), 'matches'); self.assertEqual(v(systolic=123, diastolic=80), 'disagrees')
        self.assertEqual(v(systolic=120, diastolic=83), 'disagrees')
        self.assertEqual(cm('vital', time='2026-10-02', weight_kg=70.2)['compare'], 'matches')   # 154.3 lb is 70 kg; the stone row is skipped
        self.assertEqual(cm('vital', time='2026-10-02', weight_kg=75)['compare'], 'disagrees')
    def test_medications(self):
        r = self.cmp('medication', name='Levotiroxina', dose='25 µg', how_often='cada 24 h', start='2026-10-02')
        self.assertEqual((r['compare'], r['says']), ('upgrades', "Levothyroxine: dose 25 µg, cada 24 h (on file as 'Levothyroxine 25 µg', with no dose recorded)"))
        # every field the build would write is said: the start, the dose, how often and the stop
        r = self.cmp('medication', name='Bisoprolol', dose='2.5 mg', how_often='cada 24 h', start='2026-10-02', stop='2026-11-01')
        self.assertEqual((r['compare'], r['says']), ('new', 'Bisoprolol: not on file; starts 2026-10-02, 2.5 mg, cada 24 h, until 2026-11-01'))
        r = self.cmp('medication', name='Sulfato ferroso', dose='325 mg', start='2026-10-02', stop='2026-12-01')
        self.assertEqual(r['says'], 'Ferrous sulfate: restarted (on file ended 2026-07-16); starts 2026-10-02, 325 mg, until 2026-12-01')
        r = self.cmp('medication', name='Sulfato ferroso', dose='325 mg', start='2026-10-02')
        self.assertEqual((r['compare'], r['on_file']['end']), ('changes', '2026-07-16'))
        self.assertEqual(self.cmp('medication', name='Bisoprolol', dose='2.5 mg', start='2026-10-02')['compare'], 'new')
        self.assertEqual(self.cmp('medication', name='Levotiroxina', start='2026-10-02')['compare'], 'matches')
        self.assertEqual(self.cmp('medication', name='Levotiroxina', dose='25 µg', start='2026-01-01')['compare'], 'disagrees')
    def test_conditions_procedures_orders(self):
        self.assertEqual(self.cmp('condition', name='hipotiroidismo subclínico', status='active')['compare'], 'matches')
        self.assertEqual(self.cmp('condition', name='Deficiencia de hierro', status='active')['compare'], 'changes')
        self.assertEqual(self.cmp('condition', name='Deficiencia de vitamina D', status='active')['compare'], 'new')
        self.assertEqual(self.cmp('procedure', name='Apendicectomía', date='2009-03-12')['compare'], 'upgrades')
        self.assertEqual(self.cmp('procedure', name='Apendicectomía', date='2011-01-01')['compare'], 'disagrees')
        self.assertEqual(self.cmp('order', test='Holter de 24 hrs', date='2026-10-02')['compare'], 'new')
    def test_vitals_on_a_scale_day(self):
        self.assertEqual(self.cmp('vital', d=self.day, time=self.day, weight_kg=round(self.kg + 0.3, 1))['compare'], 'matches')
        r = self.cmp('vital', d=self.day, time=self.day, weight_kg=round(self.kg + 2, 1))
        self.assertEqual((r['compare'], round(r['on_file']['weight_kg'], 1)), ('disagrees', round(self.kg, 1)))
        self.assertEqual(self.cmp('vital', d='2026-11-15', time='2026-11-15', systolic=118, diastolic=76)['compare'], 'new')


# a prescription for the made-up person, dated a day she weighed herself (dmy, as DD/MM/YYYY) and giving another weight (kg)
RX = '''Receta médica. Fecha: {dmy}. Dra. Laura Méndez Ortiz, medicina interna.
Dx: hipotiroidismo subclínico. Deficiencia de vitamina D.
Levotiroxina 25 µg en ayunas cada 24 h.
Sulfato ferroso 325 mg cada 24 h.
TA 118/76. Peso {kg} kg.
Antecedente: apendicectomía el 12/03/2009.
Solicito TSH y T4 libre. Holter de 24 hrs.
Paciente estable, sin datos de alarma.'''
on_a_mac = unittest.skipUnless(shutil.which('swift') and shutil.which('cupsfilter'), 'needs macOS: swift reads the PDF, cupsfilter makes one')


class ReadDocument(unittest.TestCase):
    """A document read into the record: what the person confirmed is kept in record/confirmed.json and built into the vault on top of the
    hand-made record, which is never edited."""
    def person(self, t):
        """the made-up person in t: her vault, her folder and the code copy"""
        os.environ['QUIET'] = '1'
        vault = make.make(os.path.join(t, 'made-up'))
        return vault, os.path.dirname(vault), os.path.join(t, 'made-up', 'code')

    def rebuild(self, person, code, *stages):
        """the stages the record feeds, run for the person as an add runs them (or the stages given)"""
        r = subprocess.run([sys.executable, '-I', os.path.join(code, 'loaders', 'build_db.py'), *(stages or ('record', 'docfacts', 'kept', 'sources', 'fts'))],
                           cwd=person, capture_output=True, text=True, env=dict(os.environ, VAULT_HOME=person))
        self.assertEqual(r.returncode, 0, r.stderr)

    @staticmethod
    def proposal(n, kind, cmp, fields, on=None):
        return dict(n=n, kind=kind, fields=fields, quote='q', found=True, compare=cmp, on_file=on, says=f'{kind} {n}')

    @staticmethod
    def confirm(person, *entries, cleared=()):
        """record/confirmed.json with these entries, in the order they were added"""
        with open(os.path.join(person, 'record', 'confirmed.json'), 'w', encoding='utf-8') as f:
            json.dump(dict(schema=1, documents=list(entries), cleared_orders=list(cleared)), f, ensure_ascii=False)

    @staticmethod
    def scale_day(vault):
        """Elena's last weight day before 2026-10-20 that has no blood-pressure record, and the weight on file that day"""
        db = sqlite3.connect(f'file:{vault}?mode=ro', uri=True)
        bp = "SELECT substr(start,1,10) FROM records WHERE type LIKE '%BloodPressure%'"
        day, kg = db.execute("SELECT substr(start,1,10), value FROM records WHERE type IN ('BodyMass', 'HKQuantityTypeIdentifierBodyMass') "
                             f"AND start < '2026-10-20' AND substr(start,1,10) NOT IN ({bp}) ORDER BY start DESC LIMIT 1").fetchone()
        db.close()
        return day, kg

    @staticmethod
    def prescription(day, kg):
        return RX.format(dmy=f'{day[8:10]}/{day[5:7]}/{day[:4]}', kg=kg)

    @staticmethod
    def reading(day, kg):
        """the fixed reader's answer for prescription(day, kg): one part, each proposal quoting its words in the text, and one that isn't there"""
        P = lambda kind, quote, **f: dict(kind=kind, **f, quote=quote)
        return dict(available=True, reason=None, chunks=[dict(ok=True,
            doc=dict(kind='prescription', date=day, author='Dra. Laura Méndez Ortiz', title='Receta médica'), proposals=[
                P('medication', 'Levotiroxina 25 µg en ayunas cada 24 h', name='Levotiroxina', dose='25 µg', howOften='cada 24 h'),
                P('medication', 'Sulfato ferroso 325 mg cada 24 h', name='Sulfato ferroso', dose='325 mg', howOften='cada 24 h'),
                P('condition', 'hipotiroidismo subclínico', name='hipotiroidismo subclínico', status='active'),
                P('condition', 'Deficiencia de vitamina D', name='Deficiencia de vitamina D', status='active'),
                P('vital', f'TA 118/76. Peso {kg} kg.', systolic=118, diastolic=76, weightKg=kg),   # two kinds of reading: a proposal for each
                P('procedure', 'apendicectomía el 12/03/2009', name='Apendicectomía', date='12/03/2009'),   # a date as a reader may give it
                P('order', 'Solicito TSH y T4 libre', test='TSH'),
                P('order', 'Holter de 24 hrs', test='Holter de 24 hrs'),
                P('finding', 'Paciente estable, sin datos de alarma.', text='Paciente estable, sin datos de alarma'),
                P('medication', 'Metformina 850 mg cada 12 h', name='Metformina', dose='850 mg')])])   # not in the text

    @staticmethod
    def pdf_of(t, text, name):
        txt, pdf = os.path.join(t, name + '.txt'), os.path.join(t, name + '.pdf')
        with open(txt, 'w', encoding='utf-8') as f: f.write('\n\n'.join(text.splitlines()))   # blank lines keep cupsfilter's lines apart
        with open(pdf, 'wb') as f: subprocess.run(['cupsfilter', '-m', 'application/pdf', txt], stdout=f, stderr=subprocess.DEVNULL, check=True)
        return pdf

    def read(self, t, person, code, file, reading, *args):
        """read_document.py on the file with --json, the fixed reader answering the reading (written to t/reading.json when it is a dict,
        else the file it names): (exit code, the one JSON object it printed)"""
        path = reading
        if isinstance(reading, dict):
            path = os.path.join(t, 'reading.json')
            with open(path, 'w', encoding='utf-8') as f: json.dump(reading, f, ensure_ascii=False)
        r = subprocess.run([sys.executable, '-I', os.path.join(code, 'loaders', 'read_document.py'), file, '--json', *args], capture_output=True,
                           text=True, env=dict(os.environ, VAULT_HOME=person, VAULT_READER=f'fixed:{path}'))
        try: return r.returncode, json.loads(r.stdout)
        except ValueError: self.fail(f'stdout is not one JSON object (exit {r.returncode}): {r.stdout[-500:]!r}\n{r.stderr[-2000:]}')

    def doc_command(self, person, code, *args):
        """read_document.py with --json and no reader to ask (an add never runs the model): (exit code, the one JSON object it printed)"""
        r = subprocess.run([sys.executable, '-I', os.path.join(code, 'loaders', 'read_document.py'), *args, '--json'], capture_output=True, text=True,
                           env=dict(os.environ, VAULT_HOME=person, VAULT_READER=f'fixed:{os.path.join(person, "no-reading.json")}'))
        try: return r.returncode, json.loads(r.stdout)
        except ValueError: self.fail(f'stdout is not one JSON object (exit {r.returncode}): {r.stdout[-500:]!r}\n{r.stderr[-2000:]}')

    def add(self, t, person, code, file, review, choices):
        """read_document.py --add on the file, with the review answer and the choices written to t"""
        rv, ch = os.path.join(t, 'review.json'), os.path.join(t, 'choices.json')
        for path, x in ((rv, review), (ch, choices)):
            with open(path, 'w', encoding='utf-8') as f: json.dump(x, f, ensure_ascii=False)
        return self.doc_command(person, code, file, '--add', '--review', rv, '--choices', ch)

    def clear(self, person, code, test, day):
        return self.doc_command(person, code, '--clear-order', test, '--date', day)

    def reviewed_receta(self, t):
        """the made-up person with the prescription reviewed and every proposal taken, each disagreement settled as on file, but not added
        yet: (vault, person, code, the PDF, its review, the choices, the day, the weight it says)"""
        vault, person, code = self.person(t)
        day, kg = self.scale_day(vault); w = round(kg + 2, 1)
        pdf = self.pdf_of(t, self.prescription(day, w), 'receta')
        rc, rev = self.read(t, person, code, pdf, self.reading(day, w), '--review')
        self.assertEqual(rc, 0, rev)
        ch = dict(doc=rev['doc'], choices=[dict(n=p['n'], take=True, **({'settle': 'on_file'} if p['compare'] == 'disagrees' else {})) for p in rev['proposals']])
        return vault, person, code, pdf, rev, ch, day, w

    def test_each_rule_of_a_confirmed_entry(self):
        L = {'name': 'Levothyroxine 25 µg', 'start': '2026-06-10', 'end': None, 'dose': None}
        F = {'name': 'Ferrous sulfate 325 mg', 'start': '2026-05-21', 'end': '2026-07-16', 'dose': None}
        D3 = {'name': 'Vitamin D3 2,000 IU', 'start': '2026-05-21', 'end': None, 'dose': None}
        P = self.proposal
        note = 'Consulta medicina interna 2026-05-20.pdf'   # a document already in her vault
        a = dict(file=note, added='2026-11-20', text_source='ocr', dropped=0,
                 doc=dict(kind='clinical note', date='2026-05-20', issuer=None, author=None, title='Consulta de medicina interna'),
                 kept=[dict(n=6, kind='recommendation', fields=dict(text='Control con TSH en 4 meses'), quote='Control con TSH en 4 meses')], proposals=[
                     P(0, 'order', 'new', dict(test='Ecografía tiroidea', date='2026-05-20')),   # her thyroid ultrasound of 3 June registers it
                     P(1, 'order', 'new', dict(test='TSH', date='2026-05-20')),                  # the October lab registers it
                     P(2, 'medication', 'disagrees', dict(name='Vitamina D3', dose='1,000 UI', start='2026-03-01'), D3),   # before the course on file
                     P(3, 'medication', 'disagrees', dict(name='Levotiroxina', dose='25 µg', start='2026-01-01'), L),
                     P(4, 'condition', 'new', dict(name='Asma', status='active')),
                     P(5, 'medication', 'matches', dict(name='Sulfato ferroso', dose='325 mg', start='2026-05-21'), F)],
                 choices=[dict(n=0, take=True), dict(n=1, take=True), dict(n=2, take=True, settle='document'), dict(n=3, take=True, settle='on_file'),
                          dict(n=4, take=False), dict(n=5, take=True)])
        b = dict(file='Nota 2026-11-10.pdf', added='2026-11-25', text_source='pdf', dropped=0, kept=[],
                 doc=dict(kind='other', date='2026-11-10', issuer=None, author=None, title=None), proposals=[
                     P(0, 'medication', 'new', dict(name='Bisoprolol', dose='2.5 mg', how_often='cada 24 h', start='2026-11-10')),
                     P(1, 'condition', 'upgrades', dict(name='HTA', status='active'), {'name': 'Hypertension', 'state': 'active', 'basis': 'reported', 'since': '2025'}),
                     P(2, 'condition', 'changes', dict(name='Deficiencia de hierro', status='active'), {'name': 'Iron deficiency', 'state': 'past', 'basis': 'documented', 'since': '2026-05'}),
                     P(3, 'procedure', 'new', dict(name='Colecistectomía', date='2015-04-01', by='Dr. Ruiz')),
                     P(4, 'vital', 'disagrees', dict(time='2026-11-10', weight_kg=61.5)),
                     P(5, 'vital', 'disagrees', dict(time='2026-11-09', weight_kg=70.0)),
                     P(6, 'order', 'new', dict(test='T4 libre', date='2026-10-20')),   # only a result of the same day: stays open
                     P(7, 'order', 'new', dict(test='Colecistectomía', date='2015-01-10')),   # the procedure of April registers it
                     P(8, 'condition', 'changes', dict(name='Anemia', status='active'), {'name': 'Anemia', 'state': 'watch', 'basis': 'reported', 'since': '2026-09'}),
                     P(9, 'condition', 'new', dict(name='Migraña', status='past', since='2019')),
                     P(10, 'condition', 'new', dict(name='Rinitis', status='being looked into', since='2026-11-10')),
                     P(11, 'procedure', 'new', dict(name='Amigdalectomía', date=None))],   # no date: stays undated
                 choices=[*(dict(n=i, take=True) for i in range(4)), dict(n=4, take=True, settle='document'), dict(n=5, take=True, settle='on_file'),
                          *(dict(n=i, take=True) for i in range(6, 12))])
        with tempfile.TemporaryDirectory(prefix='read-doc-') as t:
            vault, person, code = self.person(t)
            pf = os.path.join(person, 'profile.json')   # a condition she reported, for the document to upgrade
            with open(pf, encoding='utf-8') as f: p = json.load(f)
            p['conditions'].append(dict(name='Hypertension', since='2025', status='Reported by her', state='active', basis='reported'))
            p['conditions'].append(dict(name='Anemia', since='2026-09', status='Being looked into', state='watch', basis='reported'))
            with open(pf, 'w', encoding='utf-8') as f: json.dump(p, f, ensure_ascii=False)
            self.confirm(person, a, b)
            self.rebuild(person, code)
            db = sqlite3.connect(f'file:{vault}?mode=ro', uri=True)
            q = lambda s, *x: db.execute(s, x).fetchall()
            # a course dated before the one on file, settled as the document says, ends the day before it: never two open courses
            self.assertEqual(q("SELECT name, start, end, dose FROM treatments WHERE name LIKE 'Vitamin D3%' ORDER BY start"),
                             [('Vitamin D3 1,000 UI', '2026-03-01', '2026-05-20', '1,000 UI'), ('Vitamin D3 2,000 IU', '2026-05-21', None, None)])
            self.assertEqual(q("SELECT start, end FROM treatments WHERE name LIKE 'Levothyroxine%'"), [('2026-06-10', None)])   # settled as on file
            self.assertEqual(q("SELECT start, end FROM treatments WHERE name LIKE 'Ferrous%'"), [('2026-05-21', '2026-07-16')])   # matches
            self.assertEqual(q("SELECT name, grp, kind, start, end, dose, how_often, basis, source_file FROM treatments WHERE name LIKE 'Bisoprolol%'"),
                             [('Bisoprolol 2.5 mg', 'Cardiometabolic', 'span', '2026-11-10', None, '2.5 mg', 'cada 24 h', 'doc', 'Nota 2026-11-10.pdf')])
            self.assertEqual(q("SELECT basis, reported, source_file FROM conditions WHERE name='Hypertension'"), [('documented', 0, 'Nota 2026-11-10.pdf')])
            self.assertEqual(q("SELECT state, status FROM conditions WHERE name='Iron deficiency'"), [('active', 'Came back 2026-11-10')])   # on file past
            self.assertEqual(q("SELECT count(*) FROM conditions WHERE name='Asma'"), [(0,)])   # left out
            # the document's status as the record's state: being looked into is watch, past is past; one being looked into that the
            # document calls active is active, and documented
            self.assertEqual(q("SELECT name, state, basis, reported FROM conditions WHERE name IN ('Anemia', 'Migraña', 'Rinitis') ORDER BY name"),
                             [('Anemia', 'active', 'documented', 0), ('Migraña', 'past', 'documented', 0), ('Rinitis', 'watch', 'documented', 0)])
            self.assertEqual(q("SELECT date, by, basis, source, source_file FROM surgeries WHERE name='Colecistectomía'"),
                             [('2015-04-01', 'Dr. Ruiz', 'documented', 'Nota 2026-11-10.pdf', 'Nota 2026-11-10.pdf')])
            self.assertEqual(q("SELECT name, date FROM surgeries WHERE source_file='Nota 2026-11-10.pdf' AND date IS NULL"), [('Tonsillectomy', None)])   # the catalogue's name
            self.assertEqual(q("SELECT test, state, registered_by, registered_on, source_file FROM orders ORDER BY test"),
                             [('Colecistectomía', 'registered', 'procedure', '2015-04-01', 'Nota 2026-11-10.pdf'),
                              ('Ecografía tiroidea', 'registered', 'study', '2026-06-03', note), ('T4 libre', 'open', None, None, 'Nota 2026-11-10.pdf'),
                              ('TSH', 'registered', 'lab', '2026-10-20', note)])
            self.assertEqual(q("SELECT time, weight_kg FROM vital_signs WHERE source='document'"), [('2026-11-10', 61.5)])
            self.assertEqual(q("SELECT * FROM confirmed_conflicts"), [])
            # each document: an event saying what it added, its kind, date and title, and every line read, taken or not
            self.assertEqual(q("SELECT date, category, title, text, reported FROM events WHERE source_file IN (?, ?) AND text LIKE 'Added to the record:%' ORDER BY date",
                               note, 'Nota 2026-11-10.pdf'),
                             [('2026-05-20', 'visit', 'Consulta de medicina interna', 'Added to the record: order 0; order 1; medication 2', 0),
                              ('2026-11-10', 'document', 'Nota 2026-11-10.pdf', 'Added to the record: medication 0; condition 1; condition 2; procedure 3; vital 4; order 6; '
                               'order 7; condition 8; condition 9; condition 10; procedure 11', 0)])
            self.assertEqual(q("SELECT kind, date, title FROM documents WHERE file=?", note), [('Clinical note', '2026-05-20', 'Consulta de medicina interna')])
            self.assertEqual(q("SELECT file, kind, recognised, extract, facts FROM doc_meta WHERE extract='confirmed.json' ORDER BY file"),
                             [(note, 'clinical note', 1, 'confirmed.json', 7), ('Nota 2026-11-10.pdf', 'other', 0, 'confirmed.json', 12)])
            self.assertEqual(q("SELECT doc_kind, type, verified FROM doc_facts WHERE file=? ORDER BY type", note),
                             [('clinical note', t, 1) for t in ('diagnosis', 'medication', 'medication', 'medication', 'order', 'order', 'recommendation')])
            # a line the person left out is still kept with the document, marked as left out; the others aren't
            self.assertEqual(q("SELECT type, json_extract(fields, '$.left_out') FROM doc_facts WHERE file=? AND type IN ('diagnosis', 'order') ORDER BY type, id", note),
                             [('diagnosis', 1), ('order', None), ('order', None)])
            db.close()
            # built again, and with the record stage alone (as clearing an order does): the vault is the same, the document's reading still in it
            before = fingerprint(vault)
            changed = lambda after: sorted(k for k in before.keys() | after.keys() if before.get(k) != after.get(k) and k != '_about')   # _about has the build time
            self.rebuild(person, code)
            self.assertEqual(changed(fingerprint(vault)), [])
            self.rebuild(person, code, 'record', 'sources', 'fts')
            self.assertEqual(changed(fingerprint(vault)), [])

    def test_documents_apply_in_the_order_they_were_added(self):
        """Each document was compared with the vault as the documents added before it left it, so a document dated before another but
        added after it is applied after it, and its snapshot is what it finds."""
        P = self.proposal
        L = {'name': 'Levothyroxine 25 µg', 'start': '2026-06-10', 'end': None, 'dose': None}
        later = dict(file='Receta 2026-12-01.pdf', added='2026-11-20', text_source='pdf', dropped=0, kept=[],
                     doc=dict(kind='prescription', date='2026-12-01', issuer=None, author=None, title='Receta médica'), proposals=[
                         P(0, 'medication', 'changes', dict(name='Levotiroxina', dose='50 µg', start='2026-12-01'), L),
                         P(1, 'procedure', 'upgrades', dict(name='Apendicectomía', date='2009-03-12'), {'name': 'Appendectomy', 'date': '2009'})],
                     choices=[dict(n=0, take=True), dict(n=1, take=True)])
        earlier = dict(file='Receta 2026-10-02.pdf', added='2026-11-25', text_source='pdf', dropped=0, kept=[],
                       doc=dict(kind='prescription', date='2026-10-02', issuer=None, author=None, title='Receta médica'), proposals=[
                           P(0, 'medication', 'changes', dict(name='Levotiroxina', dose='25 µg', start='2026-10-02', stop='2026-11-15'), {**L, 'end': '2026-11-30'}),
                           P(1, 'procedure', 'disagrees', dict(name='Apendicectomía', date='2009-03-13'), {'name': 'Appendectomy', 'date': '2009-03-12'})],
                       choices=[dict(n=0, take=True), dict(n=1, take=True, settle='document')])
        with tempfile.TemporaryDirectory(prefix='read-doc-') as t:
            vault, person, code = self.person(t)
            self.confirm(person, later, earlier)
            self.rebuild(person, code)
            db = sqlite3.connect(f'file:{vault}?mode=ro', uri=True)
            self.assertEqual(db.execute("SELECT * FROM confirmed_conflicts").fetchall(), [])
            self.assertEqual(db.execute("SELECT name, start, end FROM treatments WHERE name LIKE 'Levothyroxine%' ORDER BY start").fetchall(),
                             [('Levothyroxine 25 µg', '2026-06-10', '2026-11-15'), ('Levothyroxine 50 µg', '2026-12-01', None)])
            self.assertEqual(db.execute("SELECT date FROM surgeries WHERE name='Appendectomy'").fetchall(), [('2009-03-13',)])
            db.close()

    def test_confirmed_entries_shape_the_record(self):
        with tempfile.TemporaryDirectory(prefix='read-doc-') as t:
            vault, person, code = self.person(t)
            L = {'name': 'Levothyroxine 25 µg', 'start': '2026-06-10', 'end': None, 'dose': None}
            F = {'name': 'Ferrous sulfate 325 mg', 'start': '2026-05-21', 'end': '2026-07-16', 'dose': None}
            P = lambda n, kind, cmp, fields, on=None: dict(n=n, kind=kind, fields=fields, quote='q', found=True, compare=cmp, on_file=on, says=f'{kind} {n}')
            doc = dict(kind='prescription', date='2026-10-02', issuer=None, author='Dra. Laura Méndez Ortiz', title='Receta médica')
            entry = dict(file='Receta 2026-10-02.pdf', added='2026-11-25', doc=doc, text_source='pdf', dropped=0, kept=[dict(n=9, kind='finding', fields=dict(text='Paciente estable'), quote='Paciente estable', says='Paciente estable')], proposals=[
                P(0, 'medication', 'upgrades', dict(name='Levotiroxina', dose='25 µg', how_often='cada 24 h', start='2026-10-02'), L),
                P(1, 'medication', 'changes', dict(name='Sulfato ferroso', dose='325 mg', how_often='cada 24 h', start='2026-10-02'), F),
                P(2, 'condition', 'new', dict(name='Deficiencia de vitamina D', status='active', since='2026-10-02')),
                P(3, 'procedure', 'upgrades', dict(name='Apendicectomía', date='2009-03-12'), {'name': 'Appendectomy', 'date': '2009'}),
                P(4, 'order', 'new', dict(test='TSH', date='2026-10-02')),
                P(5, 'order', 'new', dict(test='Holter de 24 hrs', date='2026-10-02')),
                P(6, 'vital', 'new', dict(time='2026-10-02', systolic=118, diastolic=76))],
                choices=[dict(n=i, take=True) for i in range(7)])
            with open(os.path.join(person, 'record', 'confirmed.json'), 'w', encoding='utf-8') as f: json.dump(dict(schema=1, documents=[entry], cleared_orders=[dict(test='Holter de 24 hrs', date='2026-10-02', cleared='2026-11-25')]), f, ensure_ascii=False)
            self.rebuild(person, code)
            db = sqlite3.connect(f'file:{vault}?mode=ro', uri=True)
            q = lambda s, *a: db.execute(s, a).fetchall()
            self.assertEqual(q("SELECT dose, how_often, end FROM treatments WHERE name='Levothyroxine 25 µg'"), [('25 µg', 'cada 24 h', None)])
            self.assertEqual(q("SELECT name, grp, start, dose, source_file FROM treatments WHERE start='2026-10-02'"), [('Ferrous sulfate 325 mg', 'Supplements', '2026-10-02', '325 mg', 'Receta 2026-10-02.pdf')])
            self.assertEqual(q("SELECT state, basis, match FROM conditions WHERE source_file='Receta 2026-10-02.pdf'"),
                             [('active', 'documented', '["Vitamin D deficiency", "Deficiencia de vitamina D"]')])   # the catalogue's name, and the document's words
            self.assertEqual(q("SELECT date FROM surgeries WHERE name='Appendectomy'"), [('2009-03-12',)])
            self.assertEqual(dict(q("SELECT test, state FROM orders")), {'TSH': 'registered', 'Holter de 24 hrs': 'cleared'})
            self.assertEqual(q("SELECT systolic, diastolic, source FROM vital_signs WHERE time='2026-10-02'"), [(118, 76, 'document')])
            self.assertEqual(q("SELECT category FROM events WHERE source_file='Receta 2026-10-02.pdf'"), [('visit',)])
            self.assertEqual(q("SELECT count(*), sum(verified) FROM doc_facts WHERE file='Receta 2026-10-02.pdf'"), [(8, 8)])
            db.close()
            # a hand edit after the confirmation: the hand value stays and the pair is listed
            pf = os.path.join(person, 'profile.json')
            with open(pf, encoding='utf-8') as f: p = json.load(f)
            p['surgeries'][0]['date'] = '2010'
            with open(pf, 'w', encoding='utf-8') as f: json.dump(p, f, ensure_ascii=False)
            self.rebuild(person, code)
            db = sqlite3.connect(f'file:{vault}?mode=ro', uri=True)
            self.assertEqual(db.execute("SELECT date FROM surgeries WHERE name='Appendectomy'").fetchall(), [('2010',)])
            self.assertEqual(db.execute("SELECT kind, on_file, document FROM confirmed_conflicts").fetchall(), [('procedure', '2010', '2009-03-12')])
            db.close()

    # ---- the review: loaders/read_document.py --review
    @on_a_mac
    def test_review_reads_checks_and_compares(self):
        with tempfile.TemporaryDirectory(prefix='read-doc-') as t:
            vault, person, code = self.person(t)
            day, kg = self.scale_day(vault)
            pdf = self.pdf_of(t, self.prescription(day, round(kg + 2, 1)), 'receta')
            before = fingerprint(vault)
            rc, j = self.read(t, person, code, pdf, self.reading(day, round(kg + 2, 1)), '--review')
            self.assertEqual(rc, 0, j)
            self.assertEqual((j['dropped'], j['unread'], j['known']), (1, {'parts': 0, 'of': 1}, False))
            self.assertEqual([(p['kind'], p['compare']) for p in j['proposals']], [
                ('medication', 'upgrades'), ('medication', 'changes'), ('condition', 'matches'), ('condition', 'new'),
                ('procedure', 'upgrades'), ('vital', 'new'), ('order', 'new'), ('order', 'new'), ('vital', 'disagrees')])
            self.assertEqual([k['fields']['text'] for k in j['kept']], ['Paciente estable, sin datos de alarma'])
            self.assertEqual(fingerprint(vault), before)   # a review changes nothing
            # the answer's details: numbered in reading order, fields in snake_case with the dates defaulted, and the document's own details
            self.assertEqual((j['name'], j['pages'], j['text_source'], j['same_as'], j['left_out_before']), ('receta.pdf', 1, 'pdf', None, 0))
            self.assertEqual(j['doc'], dict(kind='prescription', date=day, issuer=None, author='Dra. Laura Méndez Ortiz', title='Receta médica'))
            self.assertEqual(sorted(p['n'] for p in j['proposals']), list(range(9))); self.assertEqual(j['kept'][0]['n'], 9)
            levo = j['proposals'][0]
            self.assertEqual((levo['n'], levo['fields'], levo['quote']), (0, dict(name='Levotiroxina', dose='25 µg', how_often='cada 24 h', start=day, stop=None),
                                                                         'Levotiroxina 25 µg en ayunas cada 24 h'))
            self.assertEqual(levo['on_file']['name'], 'Levothyroxine 25 µg'); self.assertTrue(levo['says'])
            self.assertEqual(j['proposals'][4]['fields'], dict(name='Apendicectomía', date='2009-03-12', by=None, where=None))
            self.assertEqual(j['proposals'][-1]['fields'], dict(time=day, systolic=None, diastolic=None, pulse=None, temp_c=None, weight_kg=round(kg + 2, 1), height_cm=None))
            self.assertFalse(os.path.exists(os.path.join(person, 'record', 'confirmed.json')))

    @on_a_mac
    def test_no_date_asks_for_one_and_reuses_the_reading(self):
        # a reading whose doc.date is null and a text with no date; the first review saves the reading, the second (with --date and a
        # fixed reader file that no longer exists) still answers from it
        with tempfile.TemporaryDirectory(prefix='read-doc-') as t:
            vault, person, code = self.person(t)
            day, kg = self.scale_day(vault)
            text = self.prescription(day, kg).replace(f'Fecha: {day[8:10]}/{day[5:7]}/{day[:4]}. ', '')
            reading = self.reading(day, kg); reading['chunks'][0]['doc']['date'] = None
            pdf, fixed, saved = self.pdf_of(t, text, 'receta'), os.path.join(t, 'reading.json'), os.path.join(t, 'saved.json')
            rc, j = self.read(t, person, code, pdf, reading, '--review', '--reading', saved)
            self.assertEqual((rc, j['needs']), (1, 'date')); self.assertTrue(j['proposals'])
            self.assertEqual(j['error'], 'The document does not say its date. Choose one.')
            self.assertIsNone(j['doc']['date']); self.assertNotIn('compare', j['proposals'][0]); self.assertEqual(len(j['kept']), 1)
            os.remove(fixed)
            rc, j = self.read(t, person, code, pdf, fixed, '--review', '--date', '2026-10-02', '--reading', saved)
            self.assertEqual(rc, 0, j)
            self.assertEqual((j['doc']['date'], j['proposals'][0]['fields']['start']), ('2026-10-02', '2026-10-02'))

    @on_a_mac
    def test_reader_unavailable_is_a_plain_error(self):
        with tempfile.TemporaryDirectory(prefix='read-doc-') as t:
            vault, person, code = self.person(t)
            day, kg = self.scale_day(vault)
            pdf = self.pdf_of(t, self.prescription(day, kg), 'receta')
            rc, j = self.read(t, person, code, pdf, dict(available=False, reason='Apple Intelligence is off', chunks=[]), '--review')
            self.assertEqual(rc, 1); self.assertIn("Apple's on-device model isn't available on this Mac: Apple Intelligence is off", j['error'])

    @on_a_mac
    def test_a_refused_part_is_counted_and_the_rest_shown(self):
        # the reading has two chunks: the first is ok with the levothyroxine proposal, the second is {ok: False, error: 'refused'}
        with tempfile.TemporaryDirectory(prefix='read-doc-') as t:
            vault, person, code = self.person(t)
            day, kg = self.scale_day(vault)
            pdf = self.pdf_of(t, self.prescription(day, kg), 'receta')
            first = self.reading(day, kg)['chunks'][0]
            reading = dict(available=True, reason=None, chunks=[dict(first, proposals=first['proposals'][:1]), dict(ok=False, error='refused')])
            rc, j = self.read(t, person, code, pdf, reading, '--review')
            self.assertEqual((rc, j['unread'], len(j['proposals'])), (0, {'parts': 1, 'of': 2}, 1))

    @on_a_mac
    def test_a_document_added_before_is_known_and_what_was_left_out_stays_out(self):
        with tempfile.TemporaryDirectory(prefix='read-doc-') as t:
            vault, person, code = self.person(t)
            day, kg = self.scale_day(vault)
            text = self.prescription(day, kg); pdf = self.pdf_of(t, text, 'receta')
            rc, first = self.read(t, person, code, pdf, self.reading(day, kg), '--review')
            self.assertEqual(rc, 0, first)
            # added before as Receta.pdf, with the levothyroxine left out
            self.confirm(person, dict(file='Receta.pdf', added='2026-11-25', doc=first['doc'], text_source='pdf', dropped=1, kept=first['kept'],
                                      proposals=first['proposals'], choices=[dict(n=p['n'], take=p['n'] != 0) for p in first['proposals']]))
            kept = os.path.join(person, 'originals', 'Receta.pdf'); shutil.copy(pdf, kept)
            for how in ('bytes', 'text'):
                if how == 'text':   # the original gone, only the text saved when it was added
                    os.remove(kept)
                    with open(os.path.join(person, 'pipeline', 'txt', 'Receta.pdf.txt'), 'w', encoding='utf-8') as f: f.write(f'--- page 1 ---\n{text}\n')
                rc, j = self.read(t, person, code, pdf, self.reading(day, kg), '--review')
                self.assertEqual((rc, j['known'], j['same_as'], j['left_out_before']), (0, True, 'Receta.pdf', 1), how)
                self.assertEqual(len(j['proposals']), len(first['proposals']) - 1, how)
                self.assertNotIn('Levotiroxina', [p['fields'].get('name') for p in j['proposals']], how)

    @on_a_mac
    def test_a_document_already_in_the_vault_is_known(self):
        """one of Elena's own documents, chosen again under another name, is known by the text the vault keeps for it; another by the bytes
        of its original, listed in docs_unique.json. Neither was added by this command, so nothing was left out of it"""
        with tempfile.TemporaryDirectory(prefix='read-doc-') as t:
            vault, person, code = self.person(t)
            note = 'Consulta medicina interna 2026-05-20.pdf'
            with open(os.path.join(person, 'pipeline', 'txt', note + '.txt'), encoding='utf-8') as f: pdf = self.pdf_of(t, f.read(), 'nota')
            reading = dict(available=True, reason=None, chunks=[dict(ok=True, doc=dict(kind='clinical note', date='2026-05-20'), proposals=[
                dict(kind='condition', name='hipotiroidismo subclínico', status='active', quote='hipotiroidismo subclínico')])])
            rc, j = self.read(t, person, code, pdf, reading, '--review')
            self.assertEqual((rc, j['known'], j['same_as'], j['left_out_before'], len(j['proposals'])), (0, True, note, 0, 1), j)
            day, kg = self.scale_day(vault)
            rx = self.pdf_of(t, self.prescription(day, kg), 'receta')
            rc, j = self.read(t, person, code, rx, self.reading(day, kg), '--review')
            self.assertEqual((rc, j['known'], j['same_as']), (0, False, None), j)
            shutil.copy(rx, os.path.join(person, 'originals', 'Receta vieja.pdf'))
            listed = os.path.join(person, 'pipeline', 'docs_unique.json')
            with open(listed, encoding='utf-8') as f: rows = json.load(f)
            with open(listed, 'w', encoding='utf-8') as f: json.dump(rows + [['Receta vieja.pdf', 1, 1, 300, 'Receta médica.']], f, ensure_ascii=False)
            rc, j = self.read(t, person, code, rx, self.reading(day, kg), '--review')
            self.assertEqual((rc, j['known'], j['same_as'], j['left_out_before']), (0, True, 'Receta vieja.pdf', 0), j)

    @on_a_mac
    def test_the_document_s_date_and_lines_that_say_too_little(self):
        """a date read as DD/MM/YYYY is turned around, and --date replaces it; a proposal without what it is about, or of a kind the reader
        isn't asked for, is kept as a note"""
        with tempfile.TemporaryDirectory(prefix='read-doc-') as t:
            vault, person, code = self.person(t)
            day, kg = self.scale_day(vault)
            pdf = self.pdf_of(t, self.prescription(day, kg), 'receta')
            reading = self.reading(day, kg); c = reading['chunks'][0]
            c['doc']['date'] = f'{day[8:10]}/{day[5:7]}/{day[:4]}'
            c['proposals'] += [dict(kind='medication', dose='325 mg', quote='Sulfato ferroso 325 mg cada 24 h'),   # no name
                               dict(kind='allergy', text='Sin alergias conocidas', quote='sin datos de alarma'),   # not a kind
                               dict(kind='vital', quote='TA 118/76')]   # no value
            rc, j = self.read(t, person, code, pdf, reading, '--review')
            self.assertEqual((rc, j['doc']['date'], len(j['proposals'])), (0, day, 9), j)
            self.assertEqual([(k['n'], k['kind'], k['fields']['text']) for k in j['kept']],
                             [(9, 'finding', 'Paciente estable, sin datos de alarma'), (10, 'note', 'Sulfato ferroso 325 mg cada 24 h'),
                              (11, 'note', 'Sin alergias conocidas'), (12, 'note', 'TA 118/76')])
            rc, j = self.read(t, person, code, pdf, reading, '--review', '--date', '2026-10-20')
            self.assertEqual((rc, j['doc']['date'], j['proposals'][0]['fields']['start']), (0, '2026-10-20', '2026-10-20'), j)

    @on_a_mac
    def test_what_a_quote_does_not_write_is_not_taken(self):
        """Task 13's faults, on a prescription: a date, a dose or a vital's value the proposal's quote doesn't write is cleared (a start
        falls back to the document's date; a stop, a since and a procedure's date become none), and a vital left with no value is left out
        and counted. A vital of two kinds is a proposal for each: a new blood pressure beside a weight already on file is new. A procedure
        from the history stays undated. The review names every field a new course writes, and the record names what the catalogue knows
        by its name"""
        with tempfile.TemporaryDirectory(prefix='read-doc-') as t:
            vault, person, code = self.person(t)
            day, kg = self.scale_day(vault)
            text = (f'Receta médica. Fecha: {day[8:10]}/{day[5:7]}/{day[:4]}. Dr. Vela Vizcaíno, cardiología.\nRybelsus 3 mg cada 24 h, cita siguiente mes.\n'
                    'Atorvastatina 20 mg cada 24 h hasta el 31/12/2026.\nOzempic, Negazguiento.\n'
                    f'TA 118/76. Peso {kg} kg.\nTalla 1.65 m. Temp 36,7.\nDx: Dislipidemia desde 2017. Hipertensión arterial sistémica.\n'
                    'Intervenido para cirugía de amígdalas.')
            pdf = self.pdf_of(t, text, 'receta-vela')
            P = lambda kind, quote, **f: dict(kind=kind, **f, quote=quote)
            reading = dict(available=True, reason=None, chunks=[dict(ok=True, doc=dict(kind='prescription', date=day, author='Dr. Vela Vizcaíno'), proposals=[
                P('medication', 'Rybelsus 3 mg cada 24 h, cita siguiente mes', name='Rybelsus', dose='3 mg', howOften='cada 24 h', start='2024-04-01', stop='2024-05-16'),
                P('medication', 'Atorvastatina 20 mg cada 24 h hasta el 31/12/2026', name='Atorvastatina', dose='40 mg', howOften='cada 24 h', stop='2026-12-31'),
                P('medication', 'Ozempic, Negazguiento', name='Ozempic', dose='Negazguiento'),
                P('vital', f'TA 118/76. Peso {kg} kg.', systolic=118, diastolic=76, weightKg=kg),
                P('vital', 'Talla 1.65 m. Temp 36,7.', heightCm=165, tempC=36.7, pulse=80),   # the pulse isn't in its quote
                P('vital', 'Talla 1.65 m. Temp 36,7.', pulse=119),                             # nor here: nothing is left of it
                P('condition', 'Dx: Dislipidemia desde 2017.', name='Dislipidemia', status='active', since='2017'),
                P('condition', 'Hipertensión arterial sistémica', name='Hipertensión arterial sistémica', status='active', since='2015-03-02'),
                P('procedure', 'Intervenido para cirugía de amígdalas', name='Amigdalectomía')])])
            rc, j = self.read(t, person, code, pdf, reading, '--review')
            self.assertEqual(rc, 0, j)
            self.assertEqual(j['dropped'], 1)
            by = {(p['kind'], p['fields'].get('name')): p for p in j['proposals']}
            ry, at, oz = by['medication', 'Rybelsus'], by['medication', 'Atorvastatina'], by['medication', 'Ozempic']
            self.assertEqual((ry['fields']['start'], ry['fields']['stop'], ry['fields']['dose']), (day, None, '3 mg'))
            self.assertEqual(ry['says'], f'Semaglutide: not on file; starts {day}, 3 mg, cada 24 h')
            self.assertEqual((at['fields']['dose'], at['fields']['start'], at['fields']['stop']), (None, day, '2026-12-31'))
            self.assertEqual(at['says'], f'Atorvastatin: not on file; starts {day}, cada 24 h, until 2026-12-31')
            self.assertEqual((oz['compare'], oz['fields']['dose']), ('new', None))
            vitals = [(p['compare'], {k: v for k, v in p['fields'].items() if v is not None and k != 'time'}) for p in j['proposals'] if p['kind'] == 'vital']
            self.assertEqual(vitals, [('new', dict(systolic=118, diastolic=76)), ('matches', dict(weight_kg=kg)), ('new', dict(temp_c=36.7)), ('new', dict(height_cm=165))])
            self.assertEqual(len({p['n'] for p in j['proposals']}), len(j['proposals']))
            self.assertEqual([by['condition', n]['fields']['since'] for n in ('Dislipidemia', 'Hipertensión arterial sistémica')], ['2017', None])
            tonsils = by['procedure', 'Amigdalectomía']
            self.assertEqual((tonsils['fields']['date'], tonsils['says']), (None, 'Tonsillectomy: not on file; date unknown'))
            rc, a = self.add(t, person, code, pdf, j, dict(doc=j['doc'], choices=[dict(n=p['n'], take=True) for p in j['proposals']]))
            self.assertEqual(rc, 0, a)
            db = sqlite3.connect(f'file:{vault}?mode=ro', uri=True); q = lambda sql: db.execute(sql).fetchall()
            self.assertEqual(q("SELECT name, grp, start, end, dose FROM treatments WHERE source_file='receta-vela.pdf' ORDER BY name"),
                             [('Atorvastatin', 'Cardiometabolic', day, '2026-12-31', None), ('Semaglutide 3 mg', 'Weight', day, None, '3 mg')])
            self.assertEqual(q("SELECT name, since, state FROM conditions WHERE source_file='receta-vela.pdf' ORDER BY name"),
                             [('Dyslipidemia', '2017', 'active'), ('Hypertension', None, 'active')])
            self.assertEqual(q("SELECT name, date FROM surgeries WHERE source_file='receta-vela.pdf'"), [('Tonsillectomy', None)])
            self.assertEqual(q("SELECT systolic, diastolic, temp_c, weight_kg, height_cm FROM vital_signs WHERE source_file='receta-vela.pdf' ORDER BY rowid"),
                             [(118, 76, None, None, None), (None, None, 36.7, None, None), (None, None, None, None, 165.0)])   # the weight was on file
            db.close()

    @on_a_mac
    def test_an_imaging_report_a_note_with_one_lab_line_and_a_procedure_report(self):
        """An imaging report's conditions quoted from what it saw (its Hallazgos, before its Impresión) are findings, whatever kind the
        reader gives it; its impression's stay. A clinical note with one lab line is read, not handed to Labs, and its history stays
        conditions; a short report with a reference-range column is handed over; a referral is no such mark. A procedure report's
        procedure takes the document's date"""
        with tempfile.TemporaryDirectory(prefix='read-doc-') as t:
            vault, person, code = self.person(t)
            P = lambda kind, quote, **f: dict(kind=kind, **f, quote=quote)
            one = lambda kind, day, *ps: dict(available=True, reason=None, chunks=[dict(ok=True, doc=dict(kind=kind, date=day), proposals=list(ps))])
            ct = self.pdf_of(t, 'Tomografía de abdomen. Fecha: 10/10/2024. Dr. Ramos, radiología.\nTécnica: cortes axiales con contraste.\nHallazgos:\n'
                             'Hígado de tamaño normal con esteatosis leve.\nRiñones sin alteraciones.\nImpresión diagnóstica:\nEsteatosis hepática leve.', 'tac')
            rc, j = self.read(t, person, code, ct, one('clinical note', '2024-10-10',
                P('condition', 'Hígado de tamaño normal con esteatosis leve.', name='Esteatosis', status='active'),
                P('condition', 'Riñones sin alteraciones', name='Riñones', status='active'),
                P('condition', 'Esteatosis hepática leve', name='Esteatosis hepática leve', status='active')), '--review')
            self.assertEqual(rc, 0, j)
            self.assertEqual([(p['kind'], p['says']) for p in j['proposals']], [('condition', 'Fatty liver: not on file (active), since 2024-10-10')])
            self.assertEqual([(k['kind'], k['says']) for k in j['kept']], [('finding', 'Hígado de tamaño normal con esteatosis leve.'), ('finding', 'Riñones sin alteraciones')])
            note = ['Consulta de medicina interna. Fecha: 15/11/2026. Dra. Laura Méndez Ortiz.', 'Antecedentes: hipertensión arterial sistémica.',
                    'Glucosa 98 mg/dL', 'Dx: resistencia a la insulina.', 'Plan: metformina 850 mg cada 12 h.']
            ps = [P('condition', 'Antecedentes: hipertensión arterial sistémica.', name='Hipertensión arterial sistémica', status='active'),
                  P('condition', 'Dx: resistencia a la insulina.', name='Resistencia a la insulina', status='active'),
                  P('medication', 'metformina 850 mg cada 12 h', name='Metformina', dose='850 mg', howOften='cada 12 h')]
            for extra in ([], ['Se envía hoja de referencia a segundo nivel.']):
                pdf = self.pdf_of(t, '\n'.join(note + extra), f'nota-{len(extra)}')
                lab = subprocess.run([sys.executable, '-I', os.path.join(code, 'loaders', 'add_lab_report.py'), pdf, '--json', '--date', '2026-11-15'],
                                     capture_output=True, text=True, env=dict(os.environ, VAULT_HOME=person))
                self.assertEqual(len(json.loads(lab.stdout)['read']), 1, lab.stdout)   # the lab reader does read its one line
                rc, j = self.read(t, person, code, pdf, one('clinical note', '2026-11-15', *ps), '--review')
                self.assertEqual((rc, sorted(p['kind'] for p in j.get('proposals', []))), (0, ['condition', 'condition', 'medication']), j)
            short = self.pdf_of(t, 'Laboratorio Clínico del Centro, análisis clínicos. Paciente: Elena Prueba Sanz.\nPrueba Resultado Unidades Valores de referencia\n'
                                'GLUCOSA 98 mg/dL 70 - 99\nCOLESTEROL TOTAL 182.0 mg/dL 0.0 - 200.0', 'corto')
            rc, j = self.read(t, person, code, short, one('lab report', '2026-11-15'), '--review')
            self.assertEqual((rc, j), (0, dict(lab=True, name='corto.pdf')))
            proc = self.pdf_of(t, 'Nota de procedimiento. Fecha: 20/10/2026. Dr. Ruiz, gastroenterología.\nSe realiza endoscopía digestiva alta sin complicaciones.\n'
                               'Paciente tolera el procedimiento y egresa en buenas condiciones.', 'endoscopia')
            rc, j = self.read(t, person, code, proc, one('procedure report', '2026-10-20',
                P('procedure', 'Se realiza endoscopía digestiva alta sin complicaciones', name='Endoscopía digestiva alta')), '--review')
            self.assertEqual((rc, [p['fields']['date'] for p in j['proposals']]), (0, ['2026-10-20']), j)

    @on_a_mac
    def test_a_document_among_the_originals_or_in_an_archive_is_known(self):
        """known by its bytes when it is any original (a paper photo's folder among them) or an archived one, whose manifest gives its size
        and sha256; and the add refuses a name another original or archived file has"""
        with tempfile.TemporaryDirectory(prefix='read-doc-') as t:
            vault, person, code, pdf, rev, ch, day, w = self.reviewed_receta(t)
            photos, archive = os.path.join(person, 'originals', 'paper-photos'), os.path.join(person, 'originals', 'archive')
            os.makedirs(photos); os.makedirs(archive)
            kept = os.path.join(photos, 'receta en papel.pdf'); shutil.copy(pdf, kept)
            rc, j = self.read(t, person, code, pdf, self.reading(day, w), '--review')
            self.assertEqual((rc, j['known'], j['same_as']), (0, True, 'paper-photos/receta en papel.pdf'), j)
            self.assertEqual(self.add(t, person, code, pdf, dict(rev, known=False), ch), (1, {'error': 'receta.pdf is already in the vault as paper-photos/receta en papel.pdf.'}))
            os.remove(kept)
            with open(pdf, 'rb') as f: data = f.read()
            manifest = lambda *entries: json.dump(dict(collections=dict(documents=dict(archive='documents.zip', entries=list(entries)))), open(os.path.join(archive, 'manifest.json'), 'w'))
            manifest(dict(path='c52a2ac0.pdf', bytes=len(data), sha256=hashlib.sha256(data).hexdigest()))
            rc, j = self.read(t, person, code, pdf, self.reading(day, w), '--review')
            self.assertEqual((rc, j['known'], j['same_as']), (0, True, 'c52a2ac0.pdf'), j)
            # another file of the same name, archived or among the paper photos: the add is refused, and nothing is filed
            refused = (1, {'error': 'Another document named receta.pdf is already in the vault; nothing was added. Rename this one to add it.'})
            manifest(dict(path='receta.pdf', bytes=10, sha256='0' * 64))
            self.assertEqual(self.add(t, person, code, pdf, rev, ch), refused)
            os.remove(os.path.join(archive, 'manifest.json'))
            with open(os.path.join(photos, 'receta.pdf'), 'wb') as f: f.write(b'%PDF-1.4 a photo of another paper')
            self.assertEqual(self.add(t, person, code, pdf, rev, ch), refused)
            self.assertFalse(os.path.exists(os.path.join(person, 'record', 'confirmed.json')))

    @on_a_mac
    def test_a_file_under_the_originals_that_cannot_be_read_is_skipped(self):
        """a link to nothing and a file no one may read, under the originals and listed in pipeline/docs_unique.json: the review and the add
        go on without them, a document among the other originals is still known, and the review says how many couldn't be read"""
        with tempfile.TemporaryDirectory(prefix='read-doc-') as t:
            vault, person, code, pdf, rev, ch, day, w = self.reviewed_receta(t)
            self.assertEqual(rev['unreadable_originals'], 0)
            originals = os.path.join(person, 'originals')
            gone, locked = os.path.join(originals, 'a gone.pdf'), os.path.join(originals, 'a locked.pdf')
            os.symlink(os.path.join(t, 'nowhere.pdf'), gone)
            shutil.copy(pdf, locked); os.chmod(locked, 0)   # the document's own size, so its bytes would be read
            try:
                listed = os.path.join(person, 'pipeline', 'docs_unique.json')
                with open(listed, encoding='utf-8') as f: rows = json.load(f)
                with open(listed, 'w', encoding='utf-8') as f: json.dump(rows + [['a gone.pdf', 1, 1, 0, ''], ['a locked.pdf', 1, 1, 0, '']], f)
                os.makedirs(os.path.join(originals, 'paper-photos'))
                kept = os.path.join(originals, 'paper-photos', 'receta en papel.pdf'); shutil.copy(pdf, kept)
                rc, j = self.read(t, person, code, pdf, self.reading(day, w), '--review')
                self.assertEqual((rc, j.get('known'), j.get('same_as'), j.get('unreadable_originals')), (0, True, 'paper-photos/receta en papel.pdf', 0), j)
                self.assertEqual(self.add(t, person, code, pdf, dict(rev, known=False), ch), (1, {'error': 'receta.pdf is already in the vault as paper-photos/receta en papel.pdf.'}))
                # not among them now: the review says that the two it couldn't read weren't compared, and the add goes on
                os.remove(kept)
                rc, j = self.read(t, person, code, pdf, self.reading(day, w), '--review')
                self.assertEqual((rc, j.get('known'), j.get('unreadable_originals')), (0, False, 2), j)
                r = subprocess.run([sys.executable, '-I', os.path.join(code, 'loaders', 'read_document.py'), pdf, '--review'], capture_output=True, text=True,
                                   env=dict(os.environ, VAULT_HOME=person, VAULT_READER=f'fixed:{os.path.join(t, "reading.json")}'))
                self.assertIn("2 files under the originals couldn't be read, so this document may be in the vault already.", r.stdout, r.stderr)
                rc, j = self.add(t, person, code, pdf, rev, ch)
                self.assertEqual((rc, j), (0, dict(added=len(ch['choices']), file='receta.pdf')))
            finally: os.chmod(locked, 0o644)

    @staticmethod
    def stand_in(code, binary, script):
        """pipeline/tools/<binary> in the code copy as a shell script, newer than its source so that it isn't built again; each run is noted
        in <binary>.runs. Returns how many times it ran."""
        b = os.path.join(code, 'pipeline', 'tools', binary)
        if os.path.exists(b + '.runs'): os.remove(b + '.runs')
        with open(b, 'w', encoding='utf-8') as f: f.write('#!/bin/sh\necho run >> "$0.runs"\nruns=$(wc -l < "$0.runs" | tr -d " ")\n' + script)
        os.chmod(b, 0o755); later = time.time() + 3600; os.utime(b, (later, later))
        def count():
            if not os.path.exists(b + '.runs'): return 0
            with open(b + '.runs') as f: return len(f.read().split())
        return count

    @on_a_mac
    def test_text_recognition_that_fails_is_never_no_text(self):
        """Apple's text recognition failing on a photo (ocrbin's "<path> |ERR <the error>") or a scan (pdfocr's exit code) is tried once
        more, and then said as text that couldn't be recognised, with the reason: never as a document with no text. One that works the
        second time is read."""
        why = 'e5rtError("e5rt_execution_stream_operation_create_precompiled_compute_operation_with_options call failed", 13)'
        reading = dict(available=True, reason=None, chunks=[dict(ok=True, doc=dict(kind='prescription', date='2026-11-15', title='Receta médica'),
                       proposals=[dict(kind='order', test='Holter de 24 hrs', quote='Holter de 24 hrs')])])
        with tempfile.TemporaryDirectory(prefix='read-doc-') as t:
            vault, person, code = self.person(t)
            photo = os.path.join(t, 'foto de la receta.png')
            with open(photo, 'wb') as f: f.write(b'\x89PNG\r\n\x1a\n')   # the stand-ins never look at it
            runs = self.stand_in(code, 'ocrbin', f"printf '%s |ERR %s\\n' \"$1\" '{why}'\n")
            self.assertEqual(self.read(t, person, code, photo, reading, '--review'), (1, {'error': f'The text of foto de la receta.png could not be recognised: {why}.'}))
            self.assertEqual(runs(), 2)
            # one that can't be opened as a picture is not tried again
            runs = self.stand_in(code, 'ocrbin', 'printf \'%s |ERR\\n\' "$1"\n')
            self.assertEqual(self.read(t, person, code, photo, reading, '--review'), (1, {'error': 'foto de la receta.png could not be opened as a picture.'}))
            self.assertEqual(runs(), 1)
            # one that fails once is read the second time
            runs = self.stand_in(code, 'ocrbin', 'if [ "$runs" -lt 2 ]; then printf \'%s |ERR VNErrorTimeout\\n\' "$1"; '
                                 'else printf \'%s | %s\\n\' "$(basename "$1")" \'Receta médica ¦ Holter de 24 hrs\'; fi\n')
            rc, j = self.read(t, person, code, photo, reading, '--review')
            self.assertEqual((rc, j.get('text_source'), [p['fields']['test'] for p in j.get('proposals') or []], runs()), (0, 'ocr', ['Holter de 24 hrs'], 2), j)
            # nothing found, with no error (as Vision can answer while another build compiles its models): tried once more as well, and
            # nothing twice is a picture with no text
            runs = self.stand_in(code, 'ocrbin', 'if [ "$runs" -lt 2 ]; then printf \'%s | \\n\' "$(basename "$1")"; '
                                 'else printf \'%s | %s\\n\' "$(basename "$1")" \'Receta médica ¦ Holter de 24 hrs\'; fi\n')
            rc, j = self.read(t, person, code, photo, reading, '--review')
            self.assertEqual((rc, [p['fields']['test'] for p in j.get('proposals') or []], runs()), (0, ['Holter de 24 hrs'], 2), j)
            runs = self.stand_in(code, 'ocrbin', 'printf \'%s | \\n\' "$(basename "$1")"\n')
            self.assertEqual(self.read(t, person, code, photo, reading, '--review'), (1, {'error': 'foto de la receta.png has no text that could be read.'}))
            self.assertEqual(runs(), 2)
            # a failure, then nothing with no error: still the failure, never no text
            runs = self.stand_in(code, 'ocrbin', 'if [ "$runs" -lt 2 ]; then printf \'%s |ERR e5rt failed\\n\' "$1"; '
                                 'else printf \'%s | \\n\' "$(basename "$1")"; fi\n')
            rc, j = self.read(t, person, code, photo, reading, '--review')
            self.assertEqual((rc, j, runs()), (1, {'error': 'The text of foto de la receta.png could not be recognised: e5rt failed.'}, 2))
            self.assertNotIn('no text', j['error'])
            # a scan: a PDF with almost no text of its own
            scan = self.pdf_of(t, 'Escaneo.', 'escaneo')
            runs = self.stand_in(code, 'pdfocr', f"echo '=== escaneo.pdf'; echo '--- page 1 ---'; echo 'page 1: {why}' >&2; exit 1\n")
            self.assertEqual(self.read(t, person, code, scan, reading, '--review'), (1, {'error': f'The text of escaneo.pdf could not be recognised: page 1: {why}.'}))
            self.assertEqual(runs(), 2)

    @unittest.skipUnless(shutil.which('swiftc') and shutil.which('codesign'), 'needs macOS: swiftc builds the tool, codesign reads its signature')
    def test_every_build_of_a_tool_is_the_same_tool(self):
        """ocrbin is built under its own name in a folder of its own, then put in place: every copy of the code builds the very same
        binary, signed as ocrbin. macOS keeps the models Vision compiles for it the first time it runs (about 40 s) by that signature, so
        a new copy doesn't compile them again, or make another copy's text recognition fail by compiling them at the same time."""
        build = "import importlib.util, sys; s = importlib.util.spec_from_file_location('rd', sys.argv[1]); m = importlib.util.module_from_spec(s); " \
                "s.loader.exec_module(m); print(m.tool('ocrbin', 'ocr.swift'))"
        with tempfile.TemporaryDirectory(prefix='read-doc-') as t:
            vault, person, code = self.person(t)
            other = os.path.join(t, 'other code'); shutil.copytree(code, other)
            built = []
            for c in (code, other):
                r = subprocess.run([sys.executable, '-I', '-c', build, os.path.join(c, 'loaders', 'read_document.py')], capture_output=True, text=True,
                                   env=dict(os.environ, VAULT_HOME=person))
                self.assertEqual(r.returncode, 0, r.stderr)
                built.append(r.stdout.strip())
                self.assertEqual(built[-1], os.path.join(c, 'pipeline', 'tools', 'ocrbin'))
                self.assertEqual(sorted(os.listdir(os.path.dirname(built[-1]))), ['formfields.swift', 'ocr.swift', 'ocrbin', 'pdfocr.swift'])   # nothing left behind
                sign = subprocess.run(['codesign', '-dv', built[-1]], capture_output=True, text=True)
                self.assertIn('Identifier=ocrbin\n', sign.stderr)
            with open(built[0], 'rb') as a, open(built[1], 'rb') as b: self.assertEqual(a.read(), b.read())

    @on_a_mac
    def test_a_reading_with_no_part_read_is_an_error_and_is_not_kept(self):
        """when the model read none of the parts, the review says so (not that the date is missing), and the reading isn't saved, so the
        next review asks the model again"""
        with tempfile.TemporaryDirectory(prefix='read-doc-') as t:
            vault, person, code = self.person(t)
            day, kg = self.scale_day(vault)
            pdf, saved = self.pdf_of(t, self.prescription(day, kg), 'receta'), os.path.join(t, 'saved.json')
            failed = dict(available=True, reason=None, chunks=[dict(ok=False, error='The model declined this part.'), dict(ok=False, error='refused')])
            rc, j = self.read(t, person, code, pdf, failed, '--review', '--reading', saved)
            self.assertEqual((rc, j), (1, {'error': 'None of the document could be read: The model declined this part.'}))
            self.assertFalse(os.path.exists(saved))
            rc, j = self.read(t, person, code, pdf, self.reading(day, kg), '--review', '--reading', saved)
            self.assertEqual((rc, len(j['proposals'])), (0, 9), j); self.assertTrue(os.path.exists(saved))

    @on_a_mac
    def test_a_stop_during_the_lab_check_stops_the_review(self):
        """the app stops a review (SIGTERM) while the lab reader runs: the review ends there with an error and the document isn't read; the
        lab reader is stopped the same way, so it removes its own temporary folder"""
        with tempfile.TemporaryDirectory(prefix='read-doc-') as t:
            vault, person, code = self.person(t)
            day, kg = self.scale_day(vault)
            pdf, its, saved = self.pdf_of(t, self.prescription(day, kg), 'receta'), os.path.join(t, 'lab-report-tmp'), os.path.join(t, 'saved.json')
            with open(os.path.join(code, 'loaders', 'add_lab_report.py'), 'w', encoding='utf-8') as f:   # a lab reader that takes its time
                f.write("import os, sys, time, shutil, signal\nsignal.signal(signal.SIGTERM, lambda *a: sys.exit('stopped'))\n"
                        f"d = {its!r}; os.makedirs(d)\ntry: time.sleep(60)\nfinally: shutil.rmtree(d)\n")
            reading = os.path.join(t, 'reading.json')
            with open(reading, 'w', encoding='utf-8') as f: json.dump(self.reading(day, kg), f, ensure_ascii=False)
            p = subprocess.Popen([sys.executable, '-I', os.path.join(code, 'loaders', 'read_document.py'), pdf, '--review', '--json', '--reading', saved],
                                 stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, env=dict(os.environ, VAULT_HOME=person, VAULT_READER=f'fixed:{reading}'))
            for _ in range(300):
                if os.path.isdir(its) or p.poll() is not None: break
                time.sleep(0.1)
            self.assertTrue(os.path.isdir(its), 'the lab reader never started')
            p.send_signal(signal.SIGTERM)
            out, err = p.communicate(timeout=60)
            self.assertEqual((p.returncode, out), (1, json.dumps({'error': 'Stopped before the document was read.'}) + '\n'), err)
            self.assertFalse(os.path.exists(its)); self.assertFalse(os.path.exists(saved))

    @on_a_mac
    def test_a_lab_report_that_gives_no_sample_date_is_still_a_lab_report(self):
        with tempfile.TemporaryDirectory(prefix='read-doc-') as t:
            vault, person, code = self.person(t)
            nodate = self.pdf_of(t, REPORT.replace('Fecha Toma: 15/11/2026 08:10:00AM\n', ''), 'nodate')
            rc, j = self.read(t, person, code, nodate, self.reading('2026-11-15', 60), '--review')
            self.assertEqual((rc, j), (0, dict(lab=True, name='nodate.pdf')))

    @on_a_mac
    def test_a_lab_report_is_handed_to_the_lab_flow(self):
        with tempfile.TemporaryDirectory(prefix='read-doc-') as t:
            vault, person, code = self.person(t)
            rc, j = self.read(t, person, code, self.pdf_of(t, REPORT, 'lab'), self.reading('2026-11-15', 60), '--review')
            self.assertEqual((rc, j.get('lab')), (0, True))
            self.assertEqual(j, dict(lab=True, name='lab.pdf'))

    # ---- the add: loaders/read_document.py --add, and --clear-order
    @on_a_mac
    def test_review_then_add_then_a_later_dose(self):
        with tempfile.TemporaryDirectory(prefix='read-doc-') as t:
            vault, person, code = self.person(t)
            day, kg = self.scale_day(vault); w = round(kg + 2, 1)
            pdf = self.pdf_of(t, self.prescription(day, w), 'receta')
            rc, rev = self.read(t, person, code, pdf, self.reading(day, w), '--review')
            ch = dict(doc=rev['doc'], choices=[dict(n=p['n'], take=True, **({'settle': 'on_file'} if p['compare'] == 'disagrees' else {})) for p in rev['proposals']])
            rc, j = self.add(t, person, code, pdf, rev, ch)
            self.assertEqual((rc, j.get('added')), (0, 9), j)
            self.assertEqual(j, dict(added=9, file='receta.pdf'))
            db = sqlite3.connect(f'file:{vault}?mode=ro', uri=True); q = lambda s: db.execute(s).fetchall()
            self.assertEqual(q("SELECT dose FROM treatments WHERE name='Levothyroxine 25 µg'"), [('25 µg',)])
            self.assertEqual(q(f"SELECT name FROM treatments WHERE start='{day}'"), [('Ferrous sulfate 325 mg',)])
            self.assertEqual(q("SELECT kind FROM documents WHERE file='receta.pdf'"), [('Prescription',)])
            self.assertEqual(q(f"SELECT count(*) FROM vital_signs WHERE weight_kg={w}"), [(0,)])   # settled as on file
            self.assertEqual(dict(q("SELECT test, state FROM orders")), {'TSH': 'registered', 'Holter de 24 hrs': 'open'})
            db.close()
            # what was filed: the original under its own name, its text, its line in the document list, and the entry as shapes.md gives it
            with open(pdf, 'rb') as a, open(os.path.join(person, 'originals', 'receta.pdf'), 'rb') as b: self.assertEqual(a.read(), b.read())
            self.assertTrue(os.path.isfile(os.path.join(person, 'pipeline', 'txt', 'receta.pdf.txt')))
            with open(os.path.join(person, 'pipeline', 'docs_unique.json'), encoding='utf-8') as f: row = json.load(f)[-1]
            self.assertEqual(row[:4], ['receta.pdf', 1, 1, rev['chars']]); self.assertTrue(row[4].startswith('Receta médica. Fecha:'), row)
            with open(os.path.join(person, 'record', 'confirmed.json'), encoding='utf-8') as f: e = json.load(f)['documents'][0]
            self.assertEqual((e['file'], e['added'], e['doc'], e['text_source'], e['dropped'], e['kept'], e['choices'], e['proposals']),
                             ('receta.pdf', time.strftime('%Y-%m-%d'), rev['doc'], 'pdf', 1, rev['kept'], ch['choices'], rev['proposals']))
            with open(pdf, 'rb') as f: self.assertEqual(e['sha256'], hashlib.sha256(f.read()).hexdigest())
            rc, j = self.clear(person, code, 'Holter de 24 hrs', day)
            self.assertEqual((rc, j), (0, {'cleared': 'Holter de 24 hrs'}))
            self.assertNotEqual(self.clear(person, code, 'Holter de 24 hrs', day)[0], 0)
            self.assertEqual(self.clear(person, code, 'TSH', day), (1, {'error': f'There is no open order for TSH on {day}.'}))   # registered
            db = sqlite3.connect(f'file:{vault}?mode=ro', uri=True)
            self.assertEqual(db.execute("SELECT state FROM orders WHERE test='Holter de 24 hrs'").fetchall(), [('cleared',)]); db.close()
            # a later prescription at a new dose: the course on file ends the day before
            pdf2 = self.pdf_of(t, 'Receta médica. Fecha: 01/12/2026. Dra. Laura Méndez Ortiz, medicina interna.\nLevotiroxina 50 µg en ayunas cada 24 h.\n'
                               'Control en consulta en tres meses.', 'receta-2')   # over 100 characters of its own text: not taken for a scan
            r2 = dict(available=True, reason=None, chunks=[dict(ok=True, doc=dict(kind='prescription', date='2026-12-01', title='Receta médica'),
                      proposals=[dict(kind='medication', name='Levotiroxina', dose='50 µg', howOften='cada 24 h', quote='Levotiroxina 50 µg en ayunas cada 24 h')])])
            rc, rev2 = self.read(t, person, code, pdf2, r2, '--review')
            self.assertEqual(rc, 0, rev2); self.assertEqual(rev2['proposals'][0]['compare'], 'changes')
            rc, j = self.add(t, person, code, pdf2, rev2, dict(doc=rev2['doc'], choices=[dict(n=0, take=True)]))
            self.assertEqual(rc, 0, j)
            db = sqlite3.connect(f'file:{vault}?mode=ro', uri=True)
            self.assertEqual(db.execute("SELECT name, start, end, dose FROM treatments WHERE name LIKE 'Levothyroxine%' ORDER BY start").fetchall(),
                             [('Levothyroxine 25 µg', '2026-06-10', '2026-11-30', '25 µg'), ('Levothyroxine 50 µg', '2026-12-01', None, '50 µg')])
            db.close()

    @on_a_mac
    def test_kept_on_file_changes_nothing_whatever_the_line_says(self):
        """A line taken and settled as on file changes nothing in the record, whatever its verdict: as the app sends one whose edit made it
        disagree and was then undone (its fields as read, its settle kept). It is kept with the document like a disagreement kept on file."""
        with tempfile.TemporaryDirectory(prefix='read-doc-') as t:
            vault, person, code, pdf, rev, ch, day, w = self.reviewed_receta(t)
            meds = {p['fields']['name']: p for p in rev['proposals'] if p['kind'] == 'medication'}
            levo, iron = meds['Levotiroxina'], meds['Sulfato ferroso']
            self.assertEqual((levo['compare'], iron['compare']), ('upgrades', 'changes'))
            kept = {levo['n']: dict(settle='on_file', fields=dict(dose=levo['fields']['dose'])), iron['n']: dict(settle='on_file')}
            ch = dict(doc=rev['doc'], choices=[{**c, **kept.get(c['n'], {})} for c in ch['choices']])
            rc, j = self.add(t, person, code, pdf, rev, ch)
            self.assertEqual(rc, 0, j)
            for when in ('added', 'built again'):
                if when == 'built again': self.rebuild(person, code)
                db = sqlite3.connect(f'file:{vault}?mode=ro', uri=True); q = lambda s, *a: db.execute(s, a).fetchall()
                self.assertEqual(q("SELECT dose, how_often, end FROM treatments WHERE name='Levothyroxine 25 µg'"), [(None, None, None)], when)
                self.assertEqual(q("SELECT name, start, end FROM treatments WHERE name LIKE 'Ferrous%' ORDER BY start"), [('Ferrous sulfate 325 mg', '2026-05-21', '2026-07-16')], when)
                said = q("SELECT text FROM events WHERE source_file='receta.pdf' AND text LIKE 'Added to the record:%'")[0][0]
                self.assertFalse(levo['says'] in said or iron['says'] in said, said)
                # still read from the document, and not left out
                self.assertEqual(q("SELECT text, json_extract(fields, '$.left_out') FROM doc_facts WHERE file='receta.pdf' AND type='medication' ORDER BY text"),
                                 sorted([(iron['says'], None), (levo['says'], None)]), when)
                self.assertEqual(q('SELECT * FROM confirmed_conflicts'), [], when)
                db.close()

    @on_a_mac
    def test_the_same_document_under_another_name_is_known(self):
        with tempfile.TemporaryDirectory(prefix='read-doc-') as t:
            vault, person, code, pdf, rev, ch, day, w = self.reviewed_receta(t)
            self.assertEqual(self.add(t, person, code, pdf, rev, ch)[0], 0)
            other = os.path.join(t, 'otra.pdf'); shutil.copy(pdf, other)
            rc, seen = self.read(t, person, code, other, self.reading(day, w), '--review')
            self.assertEqual((rc, seen['known'], seen['same_as']), (0, True, 'receta.pdf'))
            rc, j = self.add(t, person, code, other, seen, ch); self.assertEqual(rc, 1); self.assertIn('already', j['error'])
            # the review's word isn't taken alone: one that says the document is new is refused as well
            rc, j = self.add(t, person, code, other, dict(seen, known=False, same_as=None), ch); self.assertEqual(rc, 1); self.assertIn('already', j['error'])
            self.assertFalse(os.path.exists(os.path.join(person, 'originals', 'otra.pdf')))
            with open(os.path.join(person, 'record', 'confirmed.json'), encoding='utf-8') as f: docs = json.load(f)['documents']
            self.assertEqual((len(docs), docs[0]['seq']), (1, 1))   # each entry gets its place among the documents and the answers

    @on_a_mac
    def test_a_stop_before_the_start_is_refused(self):
        """and the other refusals: no date, a date other than the review's, a disagreement taken without settling it (also one an edit
        makes: the answer then carries it as compared again, for the app to list under To settle), a choice or an edit that can't be read,
        a different file of the same name in the originals; each in a sentence for the person. An edited proposal is compared again, and
        the entry says what the edit says; the edits of one not taken are dropped"""
        with tempfile.TemporaryDirectory(prefix='read-doc-') as t:
            vault, person, code, pdf, rev, ch, day, w = self.reviewed_receta(t)
            confirmed = os.path.join(person, 'record', 'confirmed.json')
            edit = lambda n, **x: dict(ch, choices=[dict(c, **x) if c['n'] == n else c for c in ch['choices']])
            rc, j = self.add(t, person, code, pdf, rev, edit(0, fields=dict(start=day, stop='2026-01-01')))
            self.assertEqual(rc, 1); self.assertIn('the stop date is before the start', j['error'])
            self.assertEqual(j, {'error': 'Levotiroxina: the stop date is before the start.'})
            rc, j = self.add(t, person, code, pdf, rev, dict(ch, doc=dict(rev['doc'], date=None)))
            self.assertEqual((rc, list(j)), (1, ['error']))
            rc, j = self.add(t, person, code, pdf, rev, dict(ch, doc=dict(rev['doc'], date='2026-01-01')))
            self.assertEqual((rc, j), (1, {'error': "The document's date changed since it was reviewed; review it again."}))
            rc, j = self.add(t, person, code, pdf, rev, dict(ch, choices=[{k: v for k, v in c.items() if k != 'settle'} for c in ch['choices']]))
            self.assertEqual((rc, sorted(j)), (1, ['error', 'settle'])); self.assertIn('settle', j['error'])
            self.assertEqual(j['error'].count(':'), 1, j)   # the vital's own line says what it is about; nothing is put before it
            weight = next(p for p in rev['proposals'] if p['compare'] == 'disagrees')
            self.assertEqual(j['settle'], [{k: weight[k] for k in ('n', 'kind', 'fields', 'quote', 'compare', 'on_file', 'says')}])
            # a choice or an edit that can't be read is said plainly
            weight = weight['n']
            rc, j = self.add(t, person, code, pdf, rev, dict(ch, choices=ch['choices'] + [dict(n=99, take=True)]))
            self.assertEqual((rc, j), (1, {'error': "One of the choices doesn't match a line of the review."}))
            rc, j = self.add(t, person, code, pdf, rev, edit(weight, fields=dict(weight_kg='setenta')))
            self.assertEqual((rc, j), (1, {'error': f"Vital {weight}: the weight 'setenta' isn't a number."}))
            rc, j = self.add(t, person, code, pdf, rev, edit(0, fields=dict(start='pronto')))
            self.assertEqual((rc, j), (1, {'error': "Levotiroxina: the start date 'pronto' isn't a date."}))
            # an edit that makes the procedure disagree with the record (which has only 2009) needs settling too: the answer carries the
            # procedure as compared again with the edit, for the app to move under To settle
            surgery = next(p['n'] for p in rev['proposals'] if p['kind'] == 'procedure')
            self.assertEqual(next(p['compare'] for p in rev['proposals'] if p['n'] == surgery), 'upgrades')
            rc, j = self.add(t, person, code, pdf, rev, edit(surgery, fields=dict(date='2010-05-01')))
            self.assertEqual((rc, sorted(j)), (1, ['error', 'settle'])); self.assertIn('settle', j['error'])
            self.assertEqual([(x['n'], x['kind'], x['fields']['date'], x['compare'], x['on_file']) for x in j['settle']],
                             [(surgery, 'procedure', '2010-05-01', 'disagrees', {'name': 'Appendectomy', 'date': '2009'})])
            self.assertEqual(j['settle'][0]['says'], 'Appendectomy: document says 2010-05-01, the record has 2009')
            self.assertFalse(os.path.exists(confirmed))
            # a different file of the same name in the originals
            kept = os.path.join(person, 'originals', 'receta.pdf')
            with open(kept, 'wb') as f: f.write(b'%PDF-1.4 another document')
            rc, j = self.add(t, person, code, pdf, rev, ch)
            self.assertEqual(rc, 1); self.assertIn('already exists and is a different file', j['error'])
            os.remove(kept); self.assertFalse(os.path.exists(confirmed))
            # settled, the edited proposal is kept compared again: the record's date stays, and the entry says what the edit says. An edit
            # of a proposal not taken is neither checked nor kept
            holter = next(p['n'] for p in rev['proposals'] if p['fields'].get('test') == 'Holter de 24 hrs')
            last = edit(surgery, fields=dict(date='2010-05-01'), settle='on_file')
            last['choices'] = [dict(n=holter, take=False, fields=dict(date='pronto')) if c['n'] == holter else c for c in last['choices']]
            rc, j = self.add(t, person, code, pdf, rev, last)
            self.assertEqual((rc, j.get('added')), (0, 8), j)
            with open(confirmed, encoding='utf-8') as f: e = json.load(f)['documents'][0]
            self.assertEqual(next(c for c in e['choices'] if c['n'] == holter), dict(n=holter, take=False))
            p = next(p for p in e['proposals'] if p['n'] == surgery)
            self.assertEqual((p['fields']['date'], p['compare'], p['on_file']), ('2009-03-12', 'disagrees', {'name': 'Appendectomy', 'date': '2009'}))
            self.assertIn('2010-05-01', p['says'])
            self.assertEqual([p for p in e['proposals'] if p['n'] != surgery], [p for p in rev['proposals'] if p['n'] != surgery])
            db = sqlite3.connect(f'file:{vault}?mode=ro', uri=True)
            self.assertEqual(db.execute("SELECT date FROM surgeries WHERE name='Appendectomy'").fetchall(), [('2009',)])
            db.close()

    @on_a_mac
    def test_an_add_with_nothing_taken_still_files_the_document(self):
        """nothing ticked: the document joins the vault all the same, with every line read kept with it, and the record is as it was"""
        with tempfile.TemporaryDirectory(prefix='read-doc-') as t:
            vault, person, code, pdf, rev, ch, day, w = self.reviewed_receta(t)
            db = sqlite3.connect(f'file:{vault}?mode=ro', uri=True)
            courses = db.execute('SELECT name, start, end, dose FROM treatments ORDER BY name, start').fetchall(); db.close()
            rc, j = self.add(t, person, code, pdf, rev, dict(doc=rev['doc'], choices=[]))
            self.assertEqual((rc, j), (0, dict(added=0, file='receta.pdf')))
            with open(pdf, 'rb') as a, open(os.path.join(person, 'originals', 'receta.pdf'), 'rb') as b: self.assertEqual(a.read(), b.read())
            self.assertTrue(os.path.isfile(os.path.join(person, 'pipeline', 'txt', 'receta.pdf.txt')))
            with open(os.path.join(person, 'pipeline', 'docs_unique.json'), encoding='utf-8') as f: self.assertEqual(json.load(f)[-1][0], 'receta.pdf')
            db = sqlite3.connect(f'file:{vault}?mode=ro', uri=True); q = lambda s: db.execute(s).fetchall()
            self.assertEqual(q("SELECT kind FROM documents WHERE file='receta.pdf'"), [('Prescription',)])
            self.assertEqual(q("SELECT type, text FROM doc_facts WHERE file='receta.pdf' AND type='finding'"), [('finding', 'Paciente estable, sin datos de alarma')])
            self.assertEqual(q("SELECT count(*) FROM doc_facts WHERE file='receta.pdf'"), [(len(rev['proposals']) + len(rev['kept']),)])
            self.assertEqual(q("SELECT text FROM events WHERE source_file='receta.pdf'"), [(None,)])   # it added nothing
            self.assertEqual(q('SELECT name, start, end, dose FROM treatments ORDER BY name, start'), courses)
            self.assertEqual(q("SELECT count(*) FROM orders"), [(0,)])
            db.close()

    @staticmethod
    def files(person):
        """the person's record, originals, saved texts and document list, byte by byte"""
        out = {}
        for top in ('record', 'originals', 'pipeline/txt', 'pipeline/ocr'):
            for root, _, names in os.walk(os.path.join(person, top)):
                for n in names:
                    p = os.path.join(root, n)
                    with open(p, 'rb') as f: out[os.path.relpath(p, person)] = hashlib.sha256(f.read()).hexdigest()
        with open(os.path.join(person, 'pipeline', 'docs_unique.json'), 'rb') as f: out['docs'] = f.read()
        return out

    @staticmethod
    def but_build_time(vault):
        """the vault's fingerprint, with every row of _about but the build time ('built', the one key build_db.py writes a clock into)"""
        out = fingerprint(vault)
        db = sqlite3.connect(f'file:{vault}?mode=ro', uri=True)
        out['_about'] = sorted(db.execute("SELECT key, value FROM _about WHERE key != 'built'").fetchall())
        db.close()
        return out

    @on_a_mac
    def test_a_failed_rebuild_of_the_vault_is_undone(self):
        """build_db.py fails after build2.py ran and after it rebuilt the vault from the new record: the undo puts the files back and
        builds the vault again from them, so it is as it was (but for the build time)"""
        with tempfile.TemporaryDirectory(prefix='read-doc-') as t:
            vault, person, code, pdf, rev, ch, day, w = self.reviewed_receta(t)
            before, vault_before = self.files(person), self.but_build_time(vault)
            bd, real, once = os.path.join(code, 'loaders', 'build_db.py'), os.path.join(code, 'loaders', 'build_db_real.py'), os.path.join(t, 'fail-once')
            os.replace(bd, real); open(once, 'w').close()
            with open(bd, 'w', encoding='utf-8') as f:   # the real build, then a failure the first time only
                f.write(f"import os, sys, runpy\nrunpy.run_path({real!r}, run_name='__main__')\n"
                        f"if os.path.exists({once!r}): os.remove({once!r}); sys.exit('build_db broke on purpose')\n")
            rc, j = self.add(t, person, code, pdf, rev, ch)
            self.assertEqual(rc, 1)
            self.assertIn('build_db.py failed', j['error']); self.assertIn('build_db broke on purpose', j['error'])
            self.assertIn('Nothing was added', j['error']); self.assertNotIn('failed too', j['error'])   # the vault was built again
            self.assertFalse(os.path.exists(once))   # the vault was built from the new record before the failure
            self.assertEqual(self.files(person), before)
            after = self.but_build_time(vault)
            self.assertEqual(sorted(k for k in vault_before.keys() | after.keys() if vault_before.get(k) != after.get(k)), [])
            self.assertIn(('build_state', 'done'), after['_about'])

    @on_a_mac
    def test_a_failed_add_changes_nothing(self):
        """as for a lab report: when a rebuild step fails, the record, the originals, the texts and the document list are as they were, and
        the vault too; the error carries the step's own words, and the add works once the step is fixed"""
        with tempfile.TemporaryDirectory(prefix='read-doc-') as t:
            vault, person, code, pdf, rev, ch, day, w = self.reviewed_receta(t)
            state = lambda: self.files(person)
            before, vault_before = state(), fingerprint(vault)
            b2 = os.path.join(code, 'pipeline', 'build2.py')
            with open(b2, encoding='utf-8') as f: good = f.read()
            with open(b2, 'w', encoding='utf-8') as f: f.write("import sys\nsys.exit('build2 broke on purpose')\n")
            rc, j = self.add(t, person, code, pdf, rev, ch)
            self.assertEqual(rc, 1)
            self.assertIn('build2.py failed', j['error']); self.assertIn('build2 broke on purpose', j['error']); self.assertIn('Nothing was added', j['error'])
            self.assertEqual(state(), before)
            self.assertEqual(fingerprint(vault), vault_before)
            with open(b2, 'w', encoding='utf-8') as f: f.write(good)
            rc, j = self.add(t, person, code, pdf, rev, ch)
            self.assertEqual((rc, j.get('added')), (0, 9), j)


class Reported(unittest.TestCase):
    """What a person said in the guided flow (the answers in record/confirmed.json), built into the vault as reported rows on top of
    the hand-made record and the documents, in the order everything was added."""
    SAID = '2026-11-26'
    TABLES = ('treatments', 'conditions', 'surgeries', 'events', 'symptoms', 'treatment_effects', 'reported_lists', 'care_team', 'profile_facts', 'confirmed_conflicts')

    @staticmethod
    def confirm(person, documents=(), answers=()):
        with open(os.path.join(person, 'record', 'confirmed.json'), 'w', encoding='utf-8') as f:
            json.dump(dict(schema=1, documents=list(documents), answers=list(answers), cleared_orders=[]), f, ensure_ascii=False)

    @staticmethod
    def said(seq, section, *props, **choice):
        """an answer entry, every proposal taken; each is (kind, compare, fields) or (kind, compare, fields, approx)"""
        P = [dict(n=i, kind=k, fields=f, approx=list(a[0]) if a else [], quote=f'quote {i}', compare=c, on_file=None, says='') for i, (k, c, f, *a) in enumerate(props)]
        return dict(seq=seq, kind='answer', section=section, said=Reported.SAID, proposals=P, choices=[dict(n=i, take=True, **choice) for i in range(len(P))])

    @staticmethod
    def about(seq, what, kind, key, **more):
        """a fill, close or correct entry about one of the flow's entries"""
        return dict(seq=seq, kind=what, entry=dict(kind=kind, key=key), said=Reported.SAID, **more)

    def built(self, t, *answers, documents=()):
        """the made-up person's vault rebuilt with these entries: a query on it, her folder, the code copy and the vault"""
        vault, person, code = ReadDocument.person(self, t)
        Reported.confirm(person, documents, answers); ReadDocument.rebuild(self, person, code)
        def q(sql, *args):
            db = sqlite3.connect(f'file:{vault}?mode=ro', uri=True)
            try: return db.execute(sql, args).fetchall()
            finally: db.close()
        return q, person, code, vault

    METFORMIN = ('medication', 'new', dict(name='Metformin', dose='850', how_often='dos veces al día', start='2022-01-01', by='Dra. Ruiz'), ['start'])

    def test_answers_become_reported_rows(self):
        S = Reported.said
        with tempfile.TemporaryDirectory() as t:
            q, *_ = self.built(t,
                S(1, 'medicines', self.METFORMIN),
                S(2, 'conditions', ('condition', 'new', dict(name='Asthma', status='active', since='2010', treated_with='salbutamol')),
                                   ('condition', 'new', dict(name='Celiaquía', basis='suspected'))),
                S(3, 'procedures', ('procedure', 'new', {'name': 'Tonsillectomy', 'date': '1995', 'where': 'Hospital San José', 'by': 'Dr. Pérez', 'why': 'anginas'}, ['date'])),
                S(4, 'symptoms', ('symptom', 'new', dict(area='Sleep', item='Me despierto a las 3', how_long='desde 2024', better_worse='peor con café')),
                                 ('symptom', 'new', dict(area='Sleep', item='Ronco')), ('symptom', 'new', dict(area='Digestión'))),
                S(5, 'effects', ('effect', 'new', dict(treatment='Metformin', area='Sleep', effect='better', note='duermo mejor'))),
                S(6, 'care_team', ('care_team', 'new', {'name': 'Dra. Ana Ruiz', 'role': 'Endocrinóloga', 'where': 'Clínica Norte'})),
                S(7, 'goals', ('goal', 'new', dict(text='Bajar de peso')), ('question', 'new', dict(text='¿Debo seguir con metformina?'))),
                S(8, 'about', ('fact', 'new', dict(key='location', value='Medellín')), ('event', 'new', dict(title='Caída en la escalera', date='2023-05', category='injury'))))
            self.assertEqual(q('SELECT name, grp, kind, start, "end", start_unknown, start_approx, end_approx, basis, note, dose, how_often, source_file FROM treatments WHERE name LIKE ?', 'Metformin%'),
                             [('Metformin 850', 'Cardiometabolic', 'span', '2022-01-01', None, 0, 1, 0, 'reported', 'Prescribed by Dra. Ruiz.', '850', 'dos veces al día', None)])
            self.assertEqual(q("SELECT name, since, status, reported, state, basis, match FROM conditions WHERE basis='reported' ORDER BY name"),
                             [('Asthma', '2010', 'Treated with salbutamol', 1, 'active', 'reported', '["Asthma"]'),
                              ('Celiaquía', None, 'Your own suspicion, not diagnosed by a doctor', 1, 'watch', 'reported', '["Celiaquía"]')])
            self.assertEqual(q('SELECT name, date, date_note, detail, by, "where", basis, source, source_file FROM surgeries WHERE name=?', 'Tonsillectomy'),
                             [('Tonsillectomy', '1995', 'About', 'anginas', 'Dr. Pérez', 'Hospital San José', 'reported', 'You said, 2026-11-26', None)])
            # her record already had the area Energy; Sleep comes after it, and an area with nothing noticed yet has no row
            self.assertEqual(q('SELECT area, area_order, item, item_order, context, note FROM symptoms WHERE area <> ? ORDER BY area_order, item_order', 'Energy'),
                             [('Sleep', 1, 'Me despierto a las 3', 0, 'desde 2024', 'peor con café'), ('Sleep', 1, 'Ronco', 1, 'desde 2024', 'peor con café')])
            self.assertEqual(q('SELECT treatment, area, area_order, effect, note FROM treatment_effects WHERE treatment LIKE ?', 'Metformin%'), [('Metformin 850', 'Sleep', 1, 'better', 'duermo mejor')])
            self.assertEqual(q("SELECT name, role, organization, note, match, basis, source FROM care_team WHERE basis='reported'"),
                             [('Dra. Ana Ruiz', 'Endocrinóloga', 0, 'Clínica Norte', '["Ruiz"]', 'reported', 'You said')])
            self.assertEqual(q("SELECT kind, position, text FROM reported_lists WHERE kind IN ('goal', 'question') ORDER BY kind, position"),
                             [('goal', 0, 'Understand the afternoon tiredness'), ('goal', 1, 'Bajar de peso'), ('question', 0, '¿Debo seguir con metformina?')])
            self.assertEqual(q("SELECT value, basis, source, as_of, label, section FROM profile_facts WHERE key='location'"), [('Medellín', 'reported', 'You said', '2026-11-26', None, None)])
            self.assertEqual(q("SELECT date, category, title, text, source_file, reported FROM events WHERE date IN ('2023-05', '2010', '1995') ORDER BY date"),
                             [('1995', 'procedure', 'Tonsillectomy', None, None, 1), ('2010', 'diagnosis', 'Diagnosed: Asthma', None, None, 1),
                              ('2023-05', 'injury', 'Caída en la escalera', 'quote 1', None, 1)])
            self.assertEqual(q('SELECT * FROM confirmed_conflicts'), [])

    def test_a_fill_and_an_unknown_reach_the_row(self):
        S, A = Reported.said, Reported.about
        with tempfile.TemporaryDirectory() as t:
            q, *_ = self.built(t,
                S(1, 'medicines', ('medication', 'new', dict(name='Metformin')), ('medication', 'new', dict(name='Escitalopram', start='2025-01-01', still='no'), ['start'])),
                A(2, 'close', 'medication', 'metformin', field='start', how='unknown'),
                A(3, 'fill', 'medication', 'metformin', field='dose', value='850'),
                A(4, 'close', 'medication', 'escitalopram', field='dose', how='unknown'),
                A(5, 'close', 'medication', 'escitalopram', field='stop', how='unknown'),
                A(6, 'fill', 'medication', 'escitalopram', field='why_stopped', value='me daba sueño'),
                # her hand-made courses: an empty field is filled, a field that says otherwise is left and listed
                A(7, 'fill', 'medication', 'levothyroxine', field='how_often', value='cada mañana'),
                A(8, 'fill', 'medication', 'ferrous sulfate', field='stop', value='2026-08-31'))
            self.assertEqual(q('SELECT name, kind, start, start_unknown, dose, note FROM treatments WHERE name LIKE ?', 'Metformin%'), [('Metformin 850', 'undated', None, 1, '850', None)])
            # no longer taken, and nobody knows since when: never shown as a course still running
            self.assertEqual(q('SELECT name, kind, start, "end", start_approx, note FROM treatments WHERE name LIKE ?', 'Escitalopram%'),
                             [('Escitalopram', 'undated', '2025-01-01', None, 1, 'Stopped: me daba sueño. Dose unknown. No longer taken; when it stopped is not known.')])
            self.assertEqual(q('SELECT name, basis, how_often, "end" FROM treatments WHERE name LIKE ? OR name LIKE ? ORDER BY name', 'Levothyroxine%', 'Ferrous%'),
                             [('Ferrous sulfate 325 mg', 'doc', None, '2026-07-16'), ('Levothyroxine 25 µg', 'doc', 'cada mañana', None)])
            self.assertEqual(q('SELECT kind, topic, on_file, document, source_file FROM confirmed_conflicts'), [('medication', 'Ferrous sulfate 325 mg', '2026-07-16', '2026-08-31', None)])

    def test_a_correction_amends_and_a_withdraw_removes_across_a_rebuild(self):
        S, A = Reported.said, Reported.about
        with tempfile.TemporaryDirectory() as t:
            q, person, code, vault = self.built(t,
                S(1, 'medicines', self.METFORMIN), S(2, 'conditions', ('condition', 'new', dict(name='Asthma', since='2010'))),
                S(3, 'effects', ('effect', 'new', dict(treatment='Metformin', area='Energy', effect='worse'))),
                A(4, 'correct', 'medication', 'metformin', fields=dict(dose='1000 mg', by=None)),
                A(5, 'correct', 'condition', 'asthma', withdraw=True),
                S(6, 'about', ('fact', 'new', dict(key='tobacco', value='Nunca'))), A(7, 'correct', 'fact', 'tobacco', withdraw=True))
            self.assertEqual(q('SELECT name, dose, note FROM treatments WHERE name LIKE ?', 'Metformin%'), [('Metformin 1000 mg', '1000 mg', None)])
            self.assertEqual(q('SELECT treatment, area, area_order, effect FROM treatment_effects WHERE treatment LIKE ?', 'Metformin%'), [('Metformin 1000 mg', 'Energy', 0, 'worse')])   # the effect follows the new name
            self.assertEqual(q("SELECT count(*) FROM conditions WHERE name='Asthma'") + q("SELECT count(*) FROM events WHERE title LIKE '%Asthma%'") + q("SELECT count(*) FROM profile_facts WHERE key='tobacco'"),
                             [(0,), (0,), (0,)])
            first = {k: v for k, v in fingerprint(vault).items() if k in self.TABLES}
            self.assertEqual(set(first), set(self.TABLES))
            ReadDocument.rebuild(self, person, code)
            self.assertEqual({k: v for k, v in fingerprint(vault).items() if k in self.TABLES}, first)

    def test_a_dated_change_ends_one_course_and_starts_another(self):
        S = Reported.said
        with tempfile.TemporaryDirectory() as t:
            q, *_ = self.built(t, S(1, 'medicines', self.METFORMIN), S(2, 'medicines', ('medication', 'changes', dict(name='Metformin', dose='1000', changed='2025-03-01'))),
                               S(3, 'effects', ('effect', 'new', dict(treatment='Metformin', area='Energy', effect='better'))))
            self.assertEqual(q('SELECT name, start, "end", dose, basis, start_approx FROM treatments WHERE name LIKE ? ORDER BY start', 'Metformin%'),
                             [('Metformin 850', '2022-01-01', '2025-02-28', '850', 'reported', 1), ('Metformin 1000', '2025-03-01', None, '1000', 'reported', 0)])
            self.assertEqual(q('SELECT treatment FROM treatment_effects WHERE treatment LIKE ?', 'Metformin%'), [('Metformin 1000',)])   # the course taken now

    def test_a_document_after_an_answer_documents_it(self):
        S, N = Reported.said, load('pipeline/read/names.py')
        name = N.display('condition', N.condition_key('Migraña'), 'Migraña')
        said = lambda seq, **f: S(seq, 'conditions', ('condition', 'new', dict(name=name, **f)))
        def note(seq, cmp, on=None):
            return dict(seq=seq, file='Nota migraña.pdf', doc=dict(kind='clinical note', date='2026-11-01', title='Nota'), choices=[dict(n=0, take=True)],
                        proposals=[ReadDocument.proposal(0, 'condition', cmp, dict(name='Migraña', status='active'), on)])
        row = 'SELECT name, basis, reported, since, source_file FROM conditions WHERE name=?'
        with tempfile.TemporaryDirectory() as t:   # said first; the document's review saw the reported row
            q, *_ = self.built(t, said(1), documents=[note(2, 'upgrades', dict(name=name, state='active', basis='reported', since=None))])
            self.assertEqual(q(row, name), [(name, 'documented', 0, None, 'Nota migraña.pdf')])
        with tempfile.TemporaryDirectory() as t:   # said first; the document's review didn't see it yet (the vault was still being rebuilt)
            q, *_ = self.built(t, said(1), documents=[note(2, 'new')])
            self.assertEqual(q(row, name), [(name, 'documented', 0, None, 'Nota migraña.pdf')])
        with tempfile.TemporaryDirectory() as t:   # the document first: what the person says later fills what it left empty, and it stays documented
            q, *_ = self.built(t, said(2, since='2015'), documents=[note(1, 'new')])
            self.assertEqual(q(row, name), [(name, 'documented', 0, '2015', 'Nota migraña.pdf')])
            self.assertEqual(q('SELECT * FROM confirmed_conflicts'), [])

    def test_what_a_document_did_to_a_row_the_flow_wrote_stays(self):
        """final review, C2: a later answer about the same medicine never takes back a dose a document gave or a course it ended"""
        S, A = Reported.said, Reported.about
        rx = lambda seq, cmp, fields, on: dict(seq=seq, file='Receta nueva.pdf', doc=dict(kind='prescription', date='2026-11-01', title='Receta'), choices=[dict(n=0, take=True)],
                                               proposals=[ReadDocument.proposal(0, 'medication', cmp, fields, on)])
        rows = "SELECT name, start, \"end\", dose, how_often, basis, note, source_file FROM treatments WHERE name LIKE 'Metformin%' ORDER BY start"
        with tempfile.TemporaryDirectory() as t:   # she named it; a prescription gave its dose; then she said who prescribed it
            q, *_ = self.built(t, S(1, 'medicines', ('medication', 'new', dict(name='Metformin', start='2022-01-01'), ['start'])),
                               A(3, 'fill', 'medication', 'metformin', field='by', value='Dra. Ruiz'),
                               documents=[rx(2, 'upgrades', dict(name='Metformina', dose='850 mg', how_often='cada 12 h'), dict(name='Metformin', start='2022-01-01', end=None, dose=None))])
            self.assertEqual(q(rows), [('Metformin', '2022-01-01', None, '850 mg', 'cada 12 h', 'reported', 'Prescribed by Dra. Ruiz.', 'Receta nueva.pdf')])
            self.assertEqual(q('SELECT * FROM confirmed_conflicts'), [])
        with tempfile.TemporaryDirectory() as t:   # she said 850 since 2022; a prescription raised it to 1000; then she skipped a question about it
            q, *_ = self.built(t, S(1, 'medicines', ('medication', 'new', dict(name='Metformin', dose='850', start='2022-01-01'), ['start'])),
                               A(3, 'close', 'medication', 'metformin', field='by', how='skip'),
                               documents=[rx(2, 'changes', dict(name='Metformina', dose='1000 mg'), dict(name='Metformin 850', start='2022-01-01', end=None, dose='850'))])
            self.assertEqual([r[:6] for r in q(rows)], [('Metformin 850', '2022-01-01', '2026-10-31', '850', None, 'reported'), ('Metformin 1000 mg', '2026-11-01', None, '1000 mg', None, 'doc')])
            self.assertEqual(q('SELECT * FROM confirmed_conflicts'), [])

    def test_a_suspicion_is_not_a_diagnosis_and_a_fact_taken_back_leaves_the_one_before(self):
        """final review, I8 and I9"""
        S, A = Reported.said, Reported.about
        with tempfile.TemporaryDirectory() as t:
            q, *_ = self.built(t, S(1, 'conditions', ('condition', 'new', dict(name='Apnea del sueño', since='2023', basis='suspected')), ('condition', 'new', dict(name='Asthma', since='2010'))),
                               S(2, 'about', ('fact', 'new', dict(key='blood_type', value='B+'))), A(3, 'correct', 'fact', 'blood_type', withdraw=True),
                               S(4, 'medicines', ('medication', 'new', dict(name='Metformin', dose='1000', start='2022-01-01', changed='2025-03-01'), ['start'])))
            self.assertEqual(q("SELECT date, title FROM events WHERE category='diagnosis' AND reported=1 AND date IN ('2023', '2010')"), [('2010', 'Diagnosed: Asthma')])
            # her record's own blood type, as it was before the flow said another and took it back
            self.assertEqual(q("SELECT value, basis, source FROM profile_facts WHERE key='blood_type'"), [('A+', 'reported', 'Entered in the Apple Health profile')])
            # a change of dose told with the medicine: what she took before it has no dose on file, and is not given the new one
            self.assertEqual(q("SELECT name, start, \"end\", dose FROM treatments WHERE name LIKE 'Metformin%' ORDER BY start"),
                             [('Metformin', '2022-01-01', '2025-02-28', None), ('Metformin 1000', '2025-03-01', None, '1000')])

    def test_a_medicine_taken_back_takes_what_it_did_with_it(self):
        """the final review's minors: no effect is left on file for a medicine the person removed"""
        S, A = Reported.said, Reported.about
        with tempfile.TemporaryDirectory() as t:
            q, *_ = self.built(t, S(1, 'medicines', self.METFORMIN), S(2, 'effects', ('effect', 'new', dict(treatment='Metformin', area='Energy', effect='worse'))),
                               A(3, 'correct', 'medication', 'metformin', withdraw=True))
            self.assertEqual(q("SELECT count(*) FROM treatments WHERE name LIKE 'Metformin%'") + q("SELECT count(*) FROM treatment_effects WHERE treatment LIKE 'Metformin%'"), [(0,), (0,)])

    def test_a_medicine_still_taken_whose_start_nobody_knows_is_a_course_running(self):
        """the final review, I2: she takes it now and doesn't know since when: a course with no start, not one with "dates unknown" """
        S, A = Reported.said, Reported.about
        with tempfile.TemporaryDirectory() as t:
            q, *_ = self.built(t, S(1, 'medicines', ('medication', 'new', dict(name='Losartan', dose='50 mg', still='yes')), ('medication', 'new', dict(name='Enalapril')),
                                    ('medication', 'new', dict(name='Metformin', still='no'))),
                               A(2, 'close', 'medication', 'losartan', field='start', how='unknown'))
            self.assertEqual(q("SELECT name, kind, start, \"end\", start_unknown, basis FROM treatments WHERE name LIKE 'Losartan%' OR name IN ('Enalapril', 'Metformin') ORDER BY name"),
                             [('Enalapril', 'undated', None, None, 0, 'reported'),          # whether she still takes it was never said
                              ('Losartan 50 mg', 'span', None, None, 1, 'reported'),
                              ('Metformin', 'undated', None, None, 0, 'reported')])         # no longer taken
        # a document that names it later is compared with that course, and says so without a date
        C = load('pipeline/read/compare.py')
        class On:
            def courses(self, key): return [dict(name='Losartan 50 mg', start=None, end=None, dose='50 mg', how_often=None)]
        x = C.compare(dict(kind='medication', fields=dict(name='Losartán', dose='50 mg'), quote='q'), '2026-11-20', On())
        self.assertEqual((x['compare'], x['says']), ('matches', 'Losartan: already on file, start not known'))

    def test_entries_replay_in_seq_order_and_old_files_still_build(self):
        S, A, C = Reported.said, Reported.about, load('pipeline/read/confirmed.py')
        mixed = dict(documents=[dict(file='a'), dict(file='b', seq=2)], answers=[dict(kind='done', seq=3), dict(kind='done', seq=1)])
        self.assertEqual([(k, e.get('file'), e.get('seq')) for k, e in C.entries(mixed)], [('document', 'a', None), ('answer', None, 1), ('document', 'b', 2), ('answer', None, 3)])
        self.assertEqual((C.last_seq(mixed), C.next_seq(mixed), C.last_seq(C._empty()), C.next_seq(C._empty()), C._empty()['answers']), (3, 4, 0, 1, []))
        old = dict(file='Nota vieja.pdf', doc=dict(kind='clinical note', date='2026-11-01', title='Nota'), choices=[dict(n=0, take=True)],
                   proposals=[ReadDocument.proposal(0, 'condition', 'new', dict(name='Gastritis', status='active'))])
        with tempfile.TemporaryDirectory() as t:   # a 6.2 file: documents with no seq, and no answers
            vault, person, code = ReadDocument.person(self, t)
            ReadDocument.confirm(person, old); ReadDocument.rebuild(self, person, code)
            db = sqlite3.connect(vault)
            self.assertEqual(db.execute("SELECT basis FROM conditions WHERE name='Gastritis'").fetchall() + db.execute("SELECT value FROM _about WHERE key='confirmed_seq'").fetchall(), [('documented',), ('0',)])
            db.close()
            # the correction is first in the file but was added second: seq decides
            Reported.confirm(person, [old], [A(5, 'correct', 'medication', 'metformin', fields=dict(dose='1000')), S(4, 'medicines', self.METFORMIN)])
            ReadDocument.rebuild(self, person, code)
            db = sqlite3.connect(vault)
            self.assertEqual(db.execute("SELECT name FROM treatments WHERE name LIKE 'Metformin%'").fetchall() + db.execute("SELECT value FROM _about WHERE key='confirmed_seq'").fetchall(), [('Metformin 1000',), ('5',)])
            db.close()

    def test_apple_health_facts_reach_profile_unless_said(self):
        with tempfile.TemporaryDirectory() as t:
            os.environ['QUIET'] = '1'; vault = make.make(os.path.join(t, 'new'), new=True)
            db = sqlite3.connect(vault)
            facts = dict((k, (v, b)) for k, v, b in db.execute("SELECT key, value, basis FROM profile_facts WHERE key NOT LIKE 'apple_health.%'"))
            self.assertEqual(facts, {'birth_date': ('1988-03-14', 'device'), 'sex': ('Female', 'device'), 'blood_type': ('A+', 'device')})
            self.assertEqual(db.execute("SELECT DISTINCT source FROM profile_facts WHERE basis='device' AND key NOT LIKE 'apple_health.%'").fetchall(), [('Apple Health',)])
            self.assertEqual(db.execute('SELECT count(*) FROM conditions').fetchone()[0], 0)
            self.assertEqual([db.execute(f'SELECT count(*) FROM {x}').fetchone()[0] for x in ('treatments', 'documents', 'results')], [0, 0, 0])   # her exports, and nothing else
            self.assertGreater(db.execute("SELECT count(*) FROM records").fetchone()[0], 0)
            db.close()
            person = os.path.dirname(vault)
            # she says her blood type is O+: hers wins after a rebuild
            Reported.confirm(person, answers=[dict(seq=1, kind='answer', section='about', said='2026-11-26', proposals=[dict(n=0, kind='fact',
                fields=dict(key='blood_type', value='O+'), approx=[], quote='O+', compare='upgrades', on_file=None, says='')], choices=[dict(n=0, take=True)])])
            ReadDocument.rebuild(self, person, os.path.join(t, 'new', 'code'))
            db = sqlite3.connect(vault)
            self.assertEqual(db.execute("SELECT value, basis FROM profile_facts WHERE key='blood_type'").fetchone(), ('O+', 'reported'))
            self.assertEqual(db.execute("SELECT value, basis FROM profile_facts WHERE key='sex'").fetchone(), ('Female', 'device'))
            db.close()


class Followups(unittest.TestCase):
    """What the guided flow asks next: each missing field once, in order, and never what the exports already hold."""
    F, A = load('pipeline/read/followups.py'), load('pipeline/read/answers.py')

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory(); os.environ['QUIET'] = '1'
        cls.vault = make.make(os.path.join(cls.tmp.name, 'new'), new=True)   # a person with her Apple Health export and nothing said yet
    @classmethod
    def tearDownClass(cls): cls.tmp.cleanup()

    def layer(self, *answers): return self.A.Layer(self.vault, dict(schema=1, documents=[], answers=list(answers), cleared_orders=[]))
    def next(self, section, *answers): return self.F.next_question(section, self.layer(*answers))
    MET = dict(kind='medication', key='metformin')
    fill = staticmethod(lambda seq, entry, field, value: dict(seq=seq, kind='fill', entry=entry, field=field, value=value, said='2026-11-26'))
    close = staticmethod(lambda seq, entry, field, how: dict(seq=seq, kind='close', entry=entry, field=field, how=how, said='2026-11-26'))
    med = staticmethod(lambda seq, name, **f: Reported.said(seq, 'medicines', ('medication', 'new', dict(name=name, **f))))
    area = staticmethod(lambda seq, *items: Reported.said(seq, 'symptoms', *[('symptom', 'new', dict(area=a, item=i)) for a, i in items]))

    def test_each_missing_field_is_asked_once_in_order(self):
        said, asked = [self.med(1, 'Metformin', dose='850')], []
        for value in ('dos veces al día', '2022-01-01', 'no', '2025-06-30', 'me cayó mal', 'Dra. Ruiz'):
            q = self.next('medicines', *said)
            asked.append((q['field'], q['type'], q['question']))
            self.assertEqual(q['entry'], dict(kind='medication', key='metformin', name='Metformin'))
            said.append(self.fill(len(said) + 1, self.MET, q['field'], value))
        self.assertEqual(asked, [('how_often', 'text', 'How often do you take Metformin?'), ('start', 'date', 'Since when have you taken Metformin?'),
                                 ('still', 'choice', 'Do you still take Metformin?'), ('stop', 'date', 'When did you stop Metformin?'),
                                 ('why_stopped', 'text', 'Why did you stop Metformin?'), ('by', 'text', 'Who prescribed Metformin?')])
        self.assertIsNone(self.next('medicines', *said))
        # still taken: when and why it stopped are not asked; a second medicine is asked after the first, in the order they were added
        still = [self.med(1, 'Metformin', dose='850', how_often='x', start='2022-01-01'), self.med(2, 'Escitalopram'), self.fill(3, self.MET, 'still', 'yes')]
        self.assertEqual(self.next('medicines', *still[:2])['choices'], ['yes', 'no'])
        self.assertEqual(self.next('medicines', *still)['field'], 'by')
        self.assertEqual(self.next('medicines', *still, self.fill(4, self.MET, 'by', 'x'))['question'], 'What dose of Escitalopram do (or did) you take?')
        # a section nobody has answered asks its opening question, to be read
        self.assertEqual(self.next('conditions'), dict(entry=None, field=None, type='read', question='What health conditions have you been diagnosed with, or suspect you have?'))
        c = Reported.said(1, 'conditions', ('condition', 'new', dict(name='Asthma')))
        self.assertEqual([(q['field'], q['question'], q.get('choices')) for q in [self.next('conditions', c)]],
                         [('since', 'Since when have you had Asthma?', None)])
        self.assertEqual(self.next('conditions', c, self.fill(2, dict(kind='condition', key='asthma'), 'since', '2010'))['choices'], ['active', 'being looked into', 'past'])

    def test_dont_know_and_skip_close_a_question(self):
        said = [self.med(1, 'Metformin', dose='850'), self.close(2, self.MET, 'how_often', 'unknown')]
        self.assertEqual(self.next('medicines', *said)['field'], 'start')
        said.append(self.close(3, self.MET, 'start', 'skip'))
        self.assertEqual(self.next('medicines', *said)['field'], 'still')
        said += [self.fill(4, self.MET, 'still', 'yes'), self.fill(5, self.MET, 'by', 'Dra. Ruiz')]
        self.assertIsNone(self.next('medicines', *said))   # what was closed is never asked again
        e = self.F.state(self.layer(*said), 5, 0)['sections'][2]['entries'][0]
        self.assertEqual((e['unknown'], e['says']), (['how_often'], 'Metformin 850, prescribed by Dra. Ruiz'))

    def test_what_the_exports_hold_is_not_asked(self):
        fact = lambda key: dict(kind='fact', key=key)
        said, asked = [], []
        while (q := self.next('about', *said)):
            asked.append((q['entry']['key'], q['field'], q['type'], q['question']))
            said.append(self.fill(len(said) + 1, fact(q['entry']['key']), 'value', 'x'))
        self.assertEqual(asked, [('name', 'value', 'text', 'What is your full name?'), ('drug_allergies', 'value', 'text', 'Are you allergic to any medicine?'),
                                 ('tobacco', 'value', 'text', 'Do you smoke, or did you?'), ('location', 'value', 'text', 'Where do you live?')])
        st = self.F.state(self.layer(), 0, 0)
        self.assertEqual(st['device'], [dict(key='birth_date', label='Date of birth', value='1988-03-14', source='Apple Health'), dict(key='sex', label='Sex', value='Female', source='Apple Health'),
                                        dict(key='height_cm', label='Height', value='165', source='Apple Health'), dict(key='blood_type', label='Blood type', value='A+', source='Apple Health')])
        # she corrects her blood type: it is hers now, among her entries, and no longer shown as the device's
        st = self.F.state(self.layer(self.fill(1, fact('blood_type'), 'value', 'O+')), 1, 0)
        self.assertEqual(([d['key'] for d in st['device']], [(e['key'], e['says']) for e in st['sections'][0]['entries']]), (['birth_date', 'sex', 'height_cm'], [('blood_type', 'Blood type: O+')]))

    def test_effects_ask_one_grid_per_medicine(self):
        base = [self.med(1, 'Metformin'), self.med(2, 'Escitalopram'), self.area(3, ('Sleep', 'Ronco'), ('Energy', 'Cansancio'), ('Sleep', 'Insomnio'))]
        grid = lambda key, name, rows: dict(entry=dict(kind='medication', key=key, name=name), field='effect', type='grid', question=f'What did {name} do for each of these?',
                                            rows=rows, choices=['better', 'worse', 'mixed', 'none', 'unclear'])
        self.assertEqual(self.next('effects', *base), grid('metformin', 'Metformin', ['Sleep', 'Energy']))
        fx = Reported.said(4, 'effects', ('effect', 'new', dict(treatment='Metformin', area='Sleep', effect='better')), ('effect', 'new', dict(treatment='Metformin', area='Energy', effect='none')))
        self.assertEqual(self.next('effects', *base, fx), grid('escitalopram', 'Escitalopram', ['Sleep', 'Energy']))
        skipped = self.close(5, dict(kind='effect', key='escitalopram|sleep'), 'effect', 'skip')
        self.assertEqual(self.next('effects', *base, fx, skipped)['rows'], ['Energy'])
        last = self.close(6, dict(kind='effect', key='escitalopram|energy'), 'effect', 'unknown')
        self.assertIsNone(self.next('effects', *base, fx, skipped, last))
        self.assertEqual(self.F.state(self.layer(*base, fx, skipped, last), 6, 6)['sections'][5]['state'], 'done')
        # with no symptom area there is nothing to ask about: the section says so, and counts as done
        s = self.F.state(self.layer(*base[:2]), 2, 2)['sections'][5]
        self.assertEqual((s['id'], s['next'], s['note'], s['state']), ('effects', None, 'This section uses your medicines and your symptoms: add those first.', 'done'))

    def test_an_area_question_closed_stays_closed_when_its_entry_goes(self):
        """the final review's minors: "how long" skipped for an area is not asked again when the entry it was closed under is removed"""
        said = [self.area(1, ('Sleep', 'Ronco'), ('Sleep', 'Insomnio')), self.close(2, dict(kind='symptom', key='sleep|ronco'), 'how_long', 'skip')]
        self.assertEqual(self.next('symptoms', *said)['field'], 'better_worse')
        gone = dict(seq=3, kind='correct', entry=dict(kind='symptom', key='sleep|ronco'), withdraw=True, said='2026-11-26')
        q = self.next('symptoms', *said, gone)
        self.assertEqual((q['field'], q['entry']['key']), ('better_worse', 'sleep|insomnio'))
    def test_section_states(self):
        states = lambda *said: {s['id']: s['state'] for s in self.F.state(self.layer(*said), 0, 0)['sections']}
        nothing = states()
        self.assertEqual(({k: v for k, v in nothing.items() if k != 'effects'}, list(nothing)),
                         (dict.fromkeys(('about', 'conditions', 'medicines', 'procedures', 'symptoms', 'care_team', 'goals'), 'not started'),
                          ['about', 'conditions', 'medicines', 'procedures', 'symptoms', 'effects', 'care_team', 'goals']))
        self.assertEqual(states(self.med(1, 'Metformin'))['medicines'], 'partly')
        self.assertEqual(states(self.med(1, 'Metformin'), dict(seq=2, kind='done', section='medicines', said='2026-11-26'))['medicines'], 'done')
        # every question of About you skipped: it is done, not "not started"
        skip = [self.close(i, dict(kind='fact', key=k), 'value', 'skip') for i, k in enumerate(('name', 'drug_allergies', 'tobacco', 'location'), 1)]
        self.assertEqual((states(*skip[:1])['about'], states(*skip)['about']), ('partly', 'done'))
        # goals have nothing to ask after: answered is done; a pasted text's entries leave their sections partly done until the person says so
        self.assertEqual(states(Reported.said(1, 'goals', ('goal', 'new', dict(text='Dormir mejor'))))['goals'], 'done')
        paste = Reported.said(1, 'paste', ('goal', 'new', dict(text='Dormir mejor')), ('care_team', 'new', dict(name='Dra. Ruiz', role='x', where='y')))
        self.assertEqual((states(paste)['goals'], states(paste)['care_team'], states(paste)['conditions']), ('partly', 'partly', 'not started'))
        st = self.F.state(self.layer(self.med(1, 'Metformin', dose='850', start='2022-01-01')), 7, 3)
        m = st['sections'][2]
        self.assertEqual((st['seq'], st['built_seq'], m['title'], m['answered'], m['opening'][:20], m['next']['field']), (7, 3, 'Medicines, now and before', True, 'What medicines do yo', 'how_often'))
        self.assertEqual(m['entries'], [dict(kind='medication', key='metformin', fields=dict(name='Metformin', dose='850', how_often=None, start='2022-01-01', stop=None, still=None, why_stopped=None,
                         by=None, changed=None), approx=[], unknown=[], said='2026-11-26', says='Metformin 850, since 2022-01-01')])


class Tell(unittest.TestCase):
    """The guided flow's command, loaders/tell.py, run as the app's helper runs it (one JSON object out) for a person built from her
    exports who has said nothing yet. The reader is a fixed reading."""
    MEDS = 'Tomo metformina 850 dos veces al día desde 2022. Tomé escitalopram 10 casi todo 2025 y lo dejé en febrero.'
    P = staticmethod(lambda kind, quote, **f: dict(kind=kind, quote=quote, **f))
    MET = json.dumps(dict(kind='medication', key='metformin'))

    def person(self, t, **how):
        os.environ['QUIET'] = '1'
        vault = make.make(os.path.join(t, 'p'), **(how or dict(new=True)))
        return vault, os.path.dirname(vault), os.path.join(t, 'p', 'code')

    def tell(self, person, code, *args, reading=None):
        """tell.py with --json: (exit code, the one JSON object it printed)"""
        env = dict(os.environ, VAULT_HOME=person, **({'VAULT_READER': f'fixed:{reading}'} if reading else {}))
        r = subprocess.run([sys.executable, '-I', os.path.join(code, 'loaders', 'tell.py'), *args, '--json'], capture_output=True, text=True, env=env)
        try: return r.returncode, json.loads(r.stdout)
        except ValueError: self.fail(f'stdout is not one JSON object (exit {r.returncode}): {r.stdout[-500:]!r}\n{r.stderr[-2000:]}')

    def read(self, t, person, code, section, text, *chunks, more=()):
        """--read of the text, the fixed reader answering one part for each list of proposals given (None: a part it couldn't read; a
        dict: the part as the reader gives it)"""
        self.n = getattr(self, 'n', 0) + 1
        tp, rp = os.path.join(t, f'answer-{self.n}.txt'), os.path.join(t, f'reading-{self.n}.json')
        with open(tp, 'w', encoding='utf-8') as f: f.write(text)
        with open(rp, 'w', encoding='utf-8') as f:
            json.dump(dict(available=True, reason=None, chunks=[c if isinstance(c, dict) else dict(ok=True, proposals=c) if c is not None else dict(ok=False, error='stalled') for c in chunks]), f, ensure_ascii=False)
        return self.tell(person, code, '--read', '--section', section, '--text', tp, *more, reading=rp)

    def add(self, t, person, code, review, choices=None):
        """--add of a review, every proposal taken unless choices are given"""
        rp, cp = os.path.join(t, 'review.json'), os.path.join(t, 'choices.json')
        with open(rp, 'w', encoding='utf-8') as f: json.dump(review, f, ensure_ascii=False)
        with open(cp, 'w', encoding='utf-8') as f: json.dump(dict(choices=choices if choices is not None else [dict(n=p['n'], take=True) for p in review['proposals']]), f)
        return self.tell(person, code, '--add', '--review', rp, '--choices', cp)

    def said(self, t, person, code, section, text, *proposals):
        """an answer read and added whole: the add's answer"""
        rc, r = self.read(t, person, code, section, text, list(proposals)); self.assertEqual(rc, 0, r)
        rc, a = self.add(t, person, code, r); self.assertEqual(rc, 0, a)
        return a

    def section(self, person, code, sid):
        rc, s = self.tell(person, code, '--state'); self.assertEqual(rc, 0, s)
        return next(x for x in s['sections'] if x['id'] == sid), s

    @staticmethod
    def confirmed(person):
        p = os.path.join(person, 'record', 'confirmed.json')
        return open(p, 'rb').read() if os.path.exists(p) else None

    def test_read_add_and_follow_up(self):
        today, P = time.strftime('%Y-%m-%d'), self.P
        with tempfile.TemporaryDirectory() as t:
            vault, person, code = self.person(t)
            rc, r = self.read(t, person, code, 'medicines', self.MEDS, [
                P('medication', 'metformina 850 dos veces al día desde 2022', name='metformina', dose='850', howOften='dos veces al día', start='2022'),
                P('medication', 'escitalopram 10 casi todo 2025 y lo dejé en febrero', name='escitalopram', dose='10', start='2025', stop='2026-02'),
                P('medication', 'losartán 50 mg', name='losartán', dose='50 mg')])   # not in what she wrote
            self.assertEqual(rc, 0, r)
            self.assertEqual((r['section'], r['question'], r['said'], r['chars'], r['text'], r['dropped'], r['unread']),
                             ('medicines', 'What medicines do you take now, and which have you taken before?', today, len(self.MEDS), self.MEDS, 1, dict(parts=0, of=1, sections=[])))
            self.assertEqual([(p['n'], p['kind'], p['section'], p['fields']['name'], p['fields']['dose'], p['fields']['start'], p['fields']['stop'], p['approx'], p['compare'], p['on_file']) for p in r['proposals']],
                             [(0, 'medication', 'medicines', 'Metformin', '850', '2022-01-01', None, ['start'], 'new', None),
                              (1, 'medication', 'medicines', 'Escitalopram', '10', '2025-01-01', None, ['start'], 'new', None)])
            self.assertEqual(r['proposals'][0]['says'], 'Metformin 850: new, dos veces al día, since about 2022')
            self.assertEqual([(x['kind'], x['quote'], x['name'], x['found']) for x in r['not_found']], [('medication', 'losartán 50 mg', 'losartán', False)])
            self.assertIsNone(self.confirmed(person))   # a review changes nothing
            self.assertEqual(self.add(t, person, code, r), (0, dict(added=2, seq=1)))
            med, s = self.section(person, code, 'medicines')
            self.assertEqual((med['state'], med['next']['entry'], med['next']['field'], med['next']['question'], s['seq'], s['built_seq']),
                             ('partly', dict(kind='medication', key='metformin', name='Metformin'), 'still', 'Do you still take Metformin?', 1, 0))
            self.assertEqual(self.tell(person, code, '--fill', '--entry', self.MET, '--field', 'still', '--value', 'Sí'), (0, dict(filled='still', seq=2)))
            self.assertEqual(self.section(person, code, 'medicines')[0]['next']['field'], 'by')
            self.assertEqual(self.tell(person, code, '--fill', '--entry', self.MET, '--field', 'by', '--value', 'no sé'), (0, dict(closed='by', seq=3)))   # "I don't know", typed
            med, _ = self.section(person, code, 'medicines')
            self.assertEqual((med['next']['entry']['key'], med['next']['field'], med['entries'][0]['unknown'], med['entries'][0]['fields']['still']), ('escitalopram', 'how_often', ['by'], 'yes'))
            self.assertEqual(self.tell(person, code, '--rebuild'), (0, dict(rebuilt=3)))
            self.assertEqual(self.section(person, code, 'medicines')[1]['built_seq'], 3)
            db = sqlite3.connect(vault)
            self.assertEqual(db.execute('SELECT name, basis, start, start_approx FROM treatments ORDER BY name').fetchall(),
                             [('Escitalopram 10', 'reported', '2025-01-01', 1), ('Metformin 850', 'reported', '2022-01-01', 1)])
            db.close()
            e = json.loads(self.confirmed(person))['answers'][0]   # the answer is kept whole: the question, her words, what was read and what she chose
            self.assertEqual((e['seq'], e['kind'], e['section'], e['question'], e['text'], e['said'], e['dropped'], len(e['not_found']), e['choices'], len(e['proposals'])),
                             (1, 'answer', 'medicines', r['question'], self.MEDS, today, 1, 1, [dict(n=0, take=True), dict(n=1, take=True)], 2))

    def test_a_fill_that_is_not_a_date_asks_again(self):
        with tempfile.TemporaryDirectory() as t:
            vault, person, code = self.person(t)
            self.said(t, person, code, 'medicines', 'Tomo metformina', self.P('medication', 'metformina', name='metformina'))
            before = self.confirmed(person)
            fill = lambda field, value, entry=self.MET: self.tell(person, code, '--fill', '--entry', entry, '--field', field, '--value', value)
            self.assertEqual(fill('start', 'cuando me casé'), (1, dict(error="That isn't a date we can read. Give a year, or a month and a year.", needs='date')))
            self.assertEqual(fill('still', 'quizás'), (1, dict(error='Choose one of: yes, no.')))
            self.assertEqual(fill('stop', '2024'), (1, dict(error="That question isn't open any more.")))      # not asked while she may still take it
            self.assertEqual(fill('dose', ' '), (1, dict(error="Write an answer, or choose I don't know or Skip.")))
            self.assertEqual(self.confirmed(person), before)
            # a date said in words, counted back from today; a question asked earlier and still open may be answered out of turn
            self.assertEqual(fill('start', 'hace dos años'), (0, dict(filled='start', seq=2)))
            e = self.section(person, code, 'medicines')[0]['entries'][0]
            self.assertEqual((e['fields']['start'], e['approx']), (f'{int(time.strftime("%Y")) - 2}-01-01', ['start']))
            self.assertEqual(fill('start', '2020'), (1, dict(error="That question isn't open any more.")))      # answered: a change now is a correction
            self.assertEqual(fill('still', 'no'), (0, dict(filled='still', seq=3)))
            self.assertEqual(fill('stop', '1999')[1]['error'][:27], 'That is before it was start')
            # what her exports gave is not asked, but she may put her own value over it: a height typed in metres
            fact = lambda k: json.dumps(dict(kind='fact', key=k))
            self.assertEqual(fill('value', '1.70', fact('height_cm')), (0, dict(filled='value', seq=4)))
            self.assertEqual(fill('value', 'alta', fact('name'))[0], 0)                                         # an open fact: any words
            self.assertEqual(fill('value', 'Z+', fact('blood_type')), (1, dict(error='Choose one of: A+, A-, B+, B-, AB+, AB-, O+, O-.')))
            about, s = self.section(person, code, 'about')
            self.assertEqual(([d['key'] for d in s['device']], [x['says'] for x in about['entries']]), (['birth_date', 'sex', 'blood_type'], ['Height: 170 cm', 'Name: alta']))

    def test_an_answer_that_contradicts_an_earlier_one_goes_to_settle(self):
        with tempfile.TemporaryDirectory() as t:
            vault, person, code = self.person(t)
            self.said(t, person, code, 'medicines', 'Tomo metformina 850', self.P('medication', 'metformina 850', name='metformina', dose='850'))
            rc, r = self.read(t, person, code, 'medicines', 'Ahora tomo metformina 1000', [self.P('medication', 'metformina 1000', name='metformina', dose='1000')])
            self.assertEqual((rc, r['proposals'][0]['compare'], r['proposals'][0]['says'], r['proposals'][0]['on_file']['fields']['dose']), (0, 'disagrees', 'Metformin: dose 1000 (you said before: 850)', '850'))
            rc, a = self.add(t, person, code, r)
            self.assertEqual((rc, [(p['n'], p['compare']) for p in a['settle']]), (1, [(0, 'disagrees')]))
            self.assertIn('settle', a['error'].lower())
            self.assertEqual(self.add(t, person, code, r, [dict(n=0, take=True, settle='said')]), (0, dict(added=1, seq=2)))
            self.assertEqual(self.tell(person, code, '--rebuild'), (0, dict(rebuilt=2)))
            db = sqlite3.connect(vault)
            self.assertEqual(db.execute('SELECT name, dose FROM treatments').fetchall(), [('Metformin 1000', '1000')])
            db.close()
            # the same review added again (a second click): everything in it is already there, and nothing is added twice
            self.assertEqual(self.add(t, person, code, r, [dict(n=0, take=True, settle='said')])[1]['added'], 1)
            self.assertEqual([x['says'] for x in self.section(person, code, 'medicines')[0]['entries']], ['Metformin 1000'])
            # an edit in the review is what is added: a dose changed to the one on file matches it, a date said in words is read
            rc, r = self.read(t, person, code, 'medicines', 'tomo metformina 500 y enalapril', [self.P('medication', 'metformina 500', name='metformina', dose='500'), self.P('medication', 'enalapril', name='enalapril')])
            choices = [dict(n=r['proposals'][0]['n'], take=True, fields=dict(start='marzo de 2024', still='sí')), dict(n=r['proposals'][1]['n'], take=True, fields=dict(dose='1000'))]
            self.assertEqual(sorted(p['compare'] for p in r['proposals']), ['disagrees', 'new'])
            self.assertEqual(self.add(t, person, code, r, choices)[0], 0)
            says = [x['says'] for x in self.section(person, code, 'medicines')[0]['entries']]
            self.assertEqual(says, ['Metformin 1000', 'Enalapril, since about 2024-03'])
            bad = lambda **f: self.add(t, person, code, r, [dict(n=r['proposals'][0]['n'], take=True, fields=f)])
            self.assertEqual((bad(start='ayer no')[0], bad(still='tal vez')[0], bad(colour='red')[0], bad(start='2024', stop='2020')[0]), (1, 1, 1, 1))

    def test_a_change_read_as_a_second_proposal_is_kept_apart(self):
        """final review, I3: 850 since 2022, raised to 1000 in March 2025, read as two proposals of one medicine"""
        text = 'Tomo metformina 850 desde 2022. Me subieron la metformina a 1000 en marzo de 2025.'
        with tempfile.TemporaryDirectory() as t:
            vault, person, code = self.person(t)
            rc, r = self.read(t, person, code, 'medicines', text, [self.P('medication', 'metformina 850 desde 2022', name='metformina', dose='850', start='2022'),
                                                                 self.P('medication', 'metformina a 1000 en marzo de 2025', name='metformina', dose='1000', changed='2025-03')])
            self.assertEqual((rc, [(p['fields']['dose'], p['fields']['changed']) for p in r['proposals']]), (0, [('850', None), ('1000', '2025-03-01')]))
            self.assertEqual(self.add(t, person, code, r)[0], 0)
            self.assertEqual(self.tell(person, code, '--rebuild')[0], 0)
            db = sqlite3.connect(vault)
            self.assertEqual(db.execute('SELECT name, start, "end" FROM treatments ORDER BY start').fetchall(), [('Metformin 850', '2022-01-01', '2025-02-28'), ('Metformin 1000', '2025-03-01', None)])
            db.close()

    def test_the_minors_of_the_final_review(self):
        today, P, tell = time.strftime('%Y-%m-%d'), self.P, self.tell
        with tempfile.TemporaryDirectory() as t:
            vault, person, code = self.person(t)
            text = 'Vivo en Bogotá. Tomé enalapril hasta 2024. Tomo metformina 850.'
            rc, r = self.read(t, person, code, 'paste', text, [P('fact', 'Vivo en Bogotá', key='location', value='Bogotá'), P('medication', 'Tomé enalapril hasta 2024', name='enalapril', stop='2024'),
                                                              P('medication', 'Tomo metformina 850', name='metformina', dose='850'),
                                                              P('medication', 'Tomo metformina 850', name='glibenclamida'), P('medication', 'losartán 50 mg', name='losartán')])
            # everything read is kept with the answer, also what was left out and why: a name she didn't write, words that aren't hers
            self.assertEqual((rc, r['dropped'], [(x['name'], x['found']) for x in r['left_out']], [x['name'] for x in r['not_found']]), (0, 2, [('glibenclamida', True), ('losartán', False)], ['losartán']))
            n = {p['fields'].get('name') or p['fields'].get('key'): p['n'] for p in r['proposals']}
            take = lambda **edits: [dict(n=p['n'], take=True, **({'fields': edits[k]} if (k := p['fields'].get('name') or p['fields'].get('key')) in edits else {})) for p in r['proposals']]
            # a fact is one of the flow's own, whatever a choice says; a change of dose can't be before the start
            self.assertEqual(self.add(t, person, code, r, take(location=dict(key='apple_health.BloodType')))[0], 1)
            self.assertEqual(self.add(t, person, code, r, take(Metformin=dict(start='2022', changed='2020')))[0], 1)
            rc, a = self.add(t, person, code, r, take()); self.assertEqual((rc, a['added']), (0, 3), a)
            e = json.loads(self.confirmed(person))['answers'][0]
            self.assertEqual([x['name'] for x in e['left_out']], ['glibenclamida', 'losartán'])
            st = self.section(person, code, 'about')[0]
            self.assertEqual(st['answers'], [dict(seq=1, question='Tell us about your health, in your own words.', text=text, said=today, added=3)])   # her words stay listed, where she pasted them
            # a start after the stop already on file is refused, as a stop before the start is
            ena = json.dumps(dict(kind='medication', key='enalapril'))
            self.assertEqual(tell(person, code, '--fill', '--entry', ena, '--field', 'start', '--value', '2025')[1]['error'][:26], 'That is after it was stopp')
            self.assertEqual(tell(person, code, '--fill', '--entry', ena, '--field', 'start', '--value', '2020')[0], 0)
            # words that look like one of the command's own are still her words
            self.assertEqual(tell(person, code, '--fill', '--entry', self.MET, '--field', 'how_often', '--value', '--json'), (0, dict(filled='how_often', seq=3)))
            self.assertEqual(tell(person, code, '--fill', '--entry', self.MET, '--field', 'by', '--value', '--done')[0], 0)
            med = self.section(person, code, 'medicines')[0]
            self.assertEqual([(x['fields']['how_often'], x['fields']['by']) for x in med['entries'] if x['key'] == 'metformin'], [('--json', '--done')])

    def test_writes_at_once_from_two_copies_of_the_app_all_land(self):
        """the final review's minors: the helper runs one write at a time, but a second copy of the app is another helper"""
        with tempfile.TemporaryDirectory() as t:
            vault, person, code = self.person(t, empty=True)
            ids = ['about', 'conditions', 'medicines', 'procedures', 'symptoms', 'effects', 'care_team', 'goals'] * 3
            env = dict(os.environ, VAULT_HOME=person)
            ps = [subprocess.Popen([sys.executable, '-I', os.path.join(code, 'loaders', 'tell.py'), '--done', '--section', sid, '--json'], stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env) for sid in ids]
            self.assertEqual([p.wait() for p in ps], [0] * len(ids))
            for p in ps: p.stdout.close(); p.stderr.close()
            self.assertEqual(sorted(a['seq'] for a in json.loads(self.confirmed(person))['answers']), list(range(1, len(ids) + 1)))

    def test_a_read_answer_not_added_changes_nothing(self):
        with tempfile.TemporaryDirectory() as t:
            vault, person, code = self.person(t)
            rc, r = self.read(t, person, code, 'medicines', self.MEDS, [self.P('medication', 'metformina 850', name='metformina', dose='850')])
            self.assertEqual((rc, len(r['proposals'])), (0, 1))
            rc, s = self.tell(person, code, '--state')
            self.assertIsNone(self.confirmed(person))
            self.assertEqual(({x['state'] for x in s['sections'] if x['id'] != 'effects'}, s['seq'], [x['entries'] for x in s['sections']]), ({'not started'}, 0, [[]] * 8))
            # what can't be read at all is said, not shown as an answer with nothing in it; a text too long is refused
            self.assertEqual(self.read(t, person, code, 'medicines', self.MEDS, None), (1, dict(error='Your answer could not be read: stalled.')))
            rc, no = self.read(t, person, code, 'medicines', self.MEDS, dict(ok=False, error='The model refused to answer.'))
            self.assertEqual((rc, no['error'][:44]), (1, "Apple's model would not read this answer; it"))
            self.assertEqual(self.read(t, person, code, 'medicines', 'x' * 60001, []), (1, dict(error='That is too long to read at once: paste it in parts of up to 60,000 characters.')))
            self.assertEqual(self.read(t, person, code, 'horoscope', 'x', [])[0], 1)

    def test_a_long_paste_merges_parts(self):
        filler = lambda n: ''.join(f'Línea {i} de mis notas, sin nada que añadir al expediente.\n' for i in range(n))
        text = 'Tomo metformina.\n' + filler(62) + 'Subí a metformina 850 mg.\nMe caí en 2023.\n' + filler(62)
        with tempfile.TemporaryDirectory() as t:
            vault, person, code = self.person(t)
            self.assertGreater(len(text), 7000)
            rc, r = self.read(t, person, code, 'paste', text, dict(ok=True, proposals=[self.P('medication', 'Tomo metformina', name='metformina')], missed=['symptoms']),
                              [self.P('medication', 'metformina 850 mg', name='metformina', dose='850 mg'), self.P('event', 'Me caí en 2023', title='Caída', date='2023')], None)
            self.assertEqual(rc, 0, r)
            self.assertEqual([(p['kind'], p['section'], p['fields'].get('name'), p['fields'].get('dose'), p['quote']) for p in r['proposals']],
                             [('event', 'about', None, None, 'Me caí en 2023'), ('medication', 'medicines', 'Metformin', '850 mg', 'Tomo metformina')])
            # one part wasn't read at all, and of another the reader couldn't read one section: both are said
            self.assertEqual((r['section'], r['dropped'], r['unread']), ('paste', 0, dict(parts=1, of=3, sections=['symptoms'])))
            self.assertEqual(self.add(t, person, code, r)[1]['added'], 2)
            rc, s = self.tell(person, code, '--state')
            self.assertEqual({x['id']: x['state'] for x in s['sections'] if x['id'] in ('about', 'medicines', 'conditions')}, dict(about='partly', medicines='partly', conditions='not started'))

    def test_a_failed_rebuild_keeps_the_answers(self):
        with tempfile.TemporaryDirectory() as t:
            vault, person, code = self.person(t)
            self.said(t, person, code, 'medicines', 'Tomo metformina', self.P('medication', 'metformina', name='metformina'))
            kept = self.confirmed(person)
            core = os.path.join(person, 'pipeline', 'core_built.json')   # what the record stage reads first: without it the build stops
            os.rename(core, core + '.away')
            try:
                rc, out = self.tell(person, code, '--rebuild')
                self.assertEqual((rc, list(out)), (1, ['error']))
                self.assertIn('build_db.py failed', out['error'])
                self.assertEqual(self.confirmed(person), kept)
                rc, s = self.tell(person, code, '--state')
                self.assertEqual((rc, s['seq'], s['built_seq'], [e['says'] for e in s['sections'][2]['entries']]), (0, 1, 0, ['Metformin']))
            finally: os.rename(core + '.away', core)
            self.assertEqual(self.tell(person, code, '--rebuild'), (0, dict(rebuilt=1)))
            db = sqlite3.connect(vault)
            self.assertEqual(db.execute('SELECT name, basis FROM treatments').fetchall(), [('Metformin', 'reported')])
            db.close()

    def test_an_empty_person_skips_everything(self):
        with tempfile.TemporaryDirectory() as t:
            vault, person, code = self.person(t, empty=True)
            ids = ['about', 'conditions', 'medicines', 'procedures', 'symptoms', 'effects', 'care_team', 'goals']
            for i, sid in enumerate(ids, 1): self.assertEqual(self.tell(person, code, '--done', '--section', sid), (0, dict(done=sid, seq=i)))
            self.assertEqual(self.tell(person, code, '--done', '--section', 'horoscope')[0], 1)
            self.assertEqual(self.tell(person, code, '--rebuild'), (0, dict(rebuilt=8)))
            rc, s = self.tell(person, code, '--state')
            self.assertEqual(([x['state'] for x in s['sections']], s['device'], s['built_seq']), (['done'] * 8, [], 8))

    def test_symptoms_effects_and_corrections(self):
        P, tell = self.P, self.tell
        with tempfile.TemporaryDirectory() as t:
            vault, person, code = self.person(t)
            self.said(t, person, code, 'medicines', 'Tomo metformina 850', P('medication', 'metformina 850', name='metformina', dose='850'))
            self.said(t, person, code, 'symptoms', 'Duermo mal: me despierto a las 3. Estoy cansada.', P('symptom', 'me despierto a las 3', area='sueño', item='me despierto a las 3'), P('symptom', 'Estoy cansada', area='energía'))
            sym, _ = self.section(person, code, 'symptoms')
            self.assertEqual(([x['says'] for x in sym['entries']], sym['next']['question'], sym['next']['type']), (['Sueño: me despierto a las 3', 'Energía'], 'How long has Sueño been like this?', 'text'))
            area = lambda key: json.dumps(dict(kind='symptom', key=key))
            self.assertEqual(tell(person, code, '--close', '--entry', area('sueno|me despierto a las 3'), '--field', 'how_long', '--how', 'skip'), (0, dict(closed='how_long', seq=3)))
            self.assertEqual(tell(person, code, '--fill', '--entry', area('sueno|me despierto a las 3'), '--field', 'better_worse', '--value', 'peor con café'), (0, dict(filled='better_worse', seq=4)))
            q = self.section(person, code, 'symptoms')[0]['next']
            self.assertEqual((q['entry'], q['field'], q['type'], q['question']), (dict(kind='symptom', key='energia|', name='Energía'), 'item', 'read', 'What do you notice about Energía?'))
            self.assertEqual(tell(person, code, '--fill', '--entry', area('energia|'), '--field', 'item', '--value', 'me canso')[0], 1)   # read, not typed in
            # what she notices there is read, and takes the area that was asked about
            rc, r = self.read(t, person, code, 'symptoms', 'me canso por las tardes', [P('symptom', 'me canso por las tardes', item='me canso por las tardes')],
                              more=('--question', q['question'], '--entry', area('energia|')))
            self.assertEqual((rc, r['question'], [(p['fields']['area'], p['fields']['item'], p['compare']) for p in r['proposals']]), (0, 'What do you notice about Energía?', [('Energía', 'me canso por las tardes', 'new')]))
            self.assertEqual(self.add(t, person, code, r)[0], 0)
            # one grid for the medicine, a row for each area: one answered with a note, one left empty
            fx, _ = self.section(person, code, 'effects')
            self.assertEqual((fx['next']['type'], fx['next']['rows'], fx['next']['entry']['key']), ('grid', ['Sueño', 'Energía'], 'metformin'))
            grid = lambda value: tell(person, code, '--fill', '--entry', self.MET, '--field', 'effect', '--value', json.dumps(value, ensure_ascii=False))
            self.assertEqual(grid({'Sueño': 'regular'}), (1, dict(error='Choose one of: better, worse, mixed, none, unclear.')))
            self.assertEqual(grid({'Sueño': 'mejor', 'note': 'duermo de corrido'})[1]['added'], 1)
            fx, _ = self.section(person, code, 'effects')
            self.assertEqual((fx['state'], fx['next'], [x['says'] for x in fx['entries']]), ('done', None, ['Metformin on Sueño, better, duermo de corrido']))
            self.assertEqual(grid({'Energía': 'peor'}), (1, dict(error="That question isn't open any more.")))
            # corrections: a field changed, what it is can't be, and an entry withdrawn; nothing is erased from the file
            fix = lambda *a: tell(person, code, '--correct', '--entry', self.MET, *a)
            self.assertEqual(fix('--fields', json.dumps(dict(dose='1000 mg', start='2021'))), (0, dict(corrected='metformin', seq=8)))
            e = self.section(person, code, 'medicines')[0]['entries'][0]
            self.assertEqual((e['says'], e['approx']), ('Metformin 1000 mg, since about 2021', ['start']))
            self.assertEqual((fix('--fields', json.dumps(dict(name='Metoprolol')))[0], fix('--fields', json.dumps(dict(start='nunca')))[0], fix('--fields', '{}')[0]), (1, 1, 1))
            self.assertEqual(tell(person, code, '--correct', '--entry', json.dumps(dict(kind='medication', key='aspirin')), '--withdraw')[0], 1)
            self.assertEqual(json.loads(self.confirmed(person))['answers'][5]['text'], 'Sueño: better. duermo de corrido')   # a grid's answer, as words
            self.assertEqual(fix('--withdraw'), (0, dict(corrected='metformin', seq=9)))
            self.assertEqual(self.section(person, code, 'medicines')[0]['entries'], [])
            self.assertEqual([a['kind'] for a in json.loads(self.confirmed(person))['answers']], ['answer', 'answer', 'close', 'fill', 'answer', 'answer', 'close', 'correct', 'correct'])
            self.assertEqual(tell(person, code, '--rebuild'), (0, dict(rebuilt=9)))
            db = sqlite3.connect(vault)
            self.assertEqual(db.execute('SELECT count(*) FROM treatments').fetchall() + db.execute('SELECT area, item, context, note FROM symptoms ORDER BY area_order, item_order').fetchall(),
                             [(0,), ('Sueño', 'me despierto a las 3', None, 'peor con café'), ('Energía', 'me canso por las tardes', None, None)])
            db.close()


if __name__ == '__main__':
    unittest.main(verbosity=2)

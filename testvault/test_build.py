#!/usr/bin/env python3
"""Tests that build the test vaults and check what is in them. Nothing outside a temporary folder is read or written.

  python3 -I testvault/test_build.py

Two vaults: the made-up person from make.py, and a person with no data and no record. Bitácora's own tests open every screen on both.
"""
import os, sys, glob, json, hashlib, sqlite3, tempfile, subprocess, unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import make   # noqa: E402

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

    def test_no_optional_module_without_its_data(self):
        self.assertEqual(self.one('SELECT count(*) FROM modules'), 0)

    def test_a_second_build_changes_nothing(self):
        before = fingerprint(self.path)
        hd = os.path.dirname(self.path)
        make.run(hd, 'loaders/build_db.py')
        after = fingerprint(self.path)
        changed = sorted(k for k in before.keys() | after.keys() if before.get(k) != after.get(k) and k != '_about')
        self.assertEqual(changed, [])

    # ---- a person with nothing
    def test_an_empty_vault_builds_with_nothing_in_it(self):
        full = [t for t in tables(self.empty) if t not in ('_about', 'lab_panels', 'time_basis', 'sources') and not t.startswith('search_')   # the search index's own tables
                and self.one(f'SELECT count(*) FROM "{t}"', self.empty)]
        self.assertEqual(full, [])
        self.assertEqual(self.one('SELECT count(*) FROM modules', self.empty), 0)


if __name__ == '__main__':
    unittest.main(verbosity=2)

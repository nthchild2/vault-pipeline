"""Compare what a document proposes with what the open vault holds as of the document's date.

compare(p, doc_date, on) adds three keys to a proposal: `compare` (new, matches, upgrades, changes or disagrees), `on_file` (the row it was compared with, or None) and `says` (one plain line for the review). The vault is only ever opened read-only.
"""
import os, re, sqlite3, importlib.util
from datetime import date, timedelta

_p = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'names.py')
_s = importlib.util.spec_from_file_location('names', _p)
names = importlib.util.module_from_spec(_s)
_s.loader.exec_module(names)

HK = 'HKQuantityTypeIdentifier'
WEIGHT, SYS, DIA = 'BodyMass', 'BloodPressureSystolic', 'BloodPressureDiastolic'


class OnFile:
    def __init__(self, db_path):
        self.db = sqlite3.connect(f'file:{db_path}?mode=ro', uri=True)
        self.db.row_factory = sqlite3.Row

    def close(self): self.db.close()
    def __enter__(self): return self
    def __exit__(self, *a): self.close()

    def _cols(self, table):
        return [r[1] for r in self.db.execute(f'PRAGMA table_info("{table}")')]

    def _rows(self, sql, args=()):
        try: return [dict(r) for r in self.db.execute(sql, args)]
        except sqlite3.OperationalError: return []     # a missing table or column means nothing is on file

    def courses(self, key):
        cols = self._cols('treatments')
        if not cols: return []
        sel = ', '.join(c if c in cols else f'NULL AS {c}' for c in ('name', 'start', 'end', 'dose', 'how_often'))
        rows = self._rows(f"SELECT {sel} FROM treatments WHERE kind='span' ORDER BY start")
        return [r for r in rows if names.med_key(r['name']) == key]

    def condition(self, key):
        for r in self._rows('SELECT name, state, basis, since FROM conditions'):
            if names.condition_key(r['name']) == key: return r
        return None

    def surgery(self, key):
        for r in self._rows('SELECT name, date FROM surgeries'):
            if names.procedure_key(r['name']) == key: return r
        return None

    def vitals(self, day):
        out = {'weight_kg': None, 'systolic': None, 'diastolic': None}
        for r in self._rows("SELECT weight_kg, systolic, diastolic FROM vital_signs WHERE substr(time,1,10)=? ORDER BY time", (day,)):
            for k in out:
                if r[k] is not None: out[k] = r[k]     # the last reading of the day wins
        for k, t in (('weight_kg', WEIGHT), ('systolic', SYS), ('diastolic', DIA)):
            if out[k] is None:
                for r in self._rows("SELECT value, unit FROM records WHERE type IN (?, ?) AND substr(start,1,10)=? AND value IS NOT NULL ORDER BY start DESC, id DESC", (HK + t, t, day)):
                    v = _in_unit(k, r['value'], r['unit'])
                    if v is not None: out[k] = v; break
        return out

    def open_orders(self):
        return self._rows("SELECT * FROM orders WHERE state='open'")


def _in_unit(key, value, unit):
    """A record's value in the unit the vault compares in, or None for a unit we don't know."""
    u = (unit or '').strip().lower()
    if key == 'weight_kg':
        if u in ('kg', ''): return value
        if u in ('lb', 'lbs', '[lb_av]'): return value * 0.45359237
        return None
    return value if u in ('mmhg', '') else None


def _dose(s):
    s = (s or '').lower().replace('μ', 'µ').replace('mcg', 'µg')
    return re.sub(r'\s+', '', s) or None


def _day_before(d):
    try: return (date.fromisoformat(d[:10]) - timedelta(days=1)).isoformat()
    except (TypeError, ValueError): return d


def _snap(row, keys): return {k: row.get(k) for k in keys}


def _medication(f, D, on):
    key = names.med_key(f.get('name'))
    nm = names.display('medication', key, f.get('name'))
    courses = on.courses(key)
    new_dose = f.get('dose')
    what = ' '.join(x for x in (new_dose, f.get('how_often')) if x)
    if not courses: return 'new', None, f'{nm}: not on file; starts {D}' + (f' ({what})' if what else '')
    snap = lambda c: _snap(c, ('name', 'start', 'end', 'dose'))
    D = D[:10]
    courses = [{**c, 'start': (c['start'] or '')[:10] or None, 'end': (c['end'] or '')[:10] or None} for c in courses]
    active = [c for c in courses if (c['start'] or '') <= D and (not c['end'] or c['end'] >= D)]
    after = [c for c in courses if (c['start'] or '') > D]
    if active:
        c = active[-1]
        have = f"{c['dose']}" if c['dose'] else 'no dose'
        stop = f.get('stop')
        if _dose(new_dose) and _dose(c['dose']) and _dose(new_dose) != _dose(c['dose']):
            if after: return 'disagrees', snap(c), f'{nm}: document says {new_dose}, the record has {have} from {c["start"]} and a later course'
            return 'changes', snap(c), f'{nm}: dose {new_dose} (on file {have}); the {have} course ends {_day_before(D)}'
        if stop and c['end'] != stop: return 'changes', snap(c), f'{nm}: ends {stop} (on file {"open" if not c["end"] else "until " + c["end"]})'
        if _dose(new_dose) and not _dose(c['dose']):
            return 'upgrades', snap(c), f'{nm}: dose {what} (on file without a dose)'
        return 'matches', snap(c), f'{nm}: already on file from {c["start"]}'
    if after: return 'disagrees', snap(after[0]), f'{nm}: document dates it from {D}, but the record has it starting {after[0]["start"]}'
    c = courses[-1]
    return 'changes', snap(c), f'{nm}: restarted {D} (on file ended {c["end"]})'


def _condition(f, D, on):
    key = names.condition_key(f.get('name'))
    nm = names.display('condition', key, f.get('name'))
    c = on.condition(key)
    if not c: return 'new', None, f'{nm}: not on file ({f.get("status") or "no status"})'
    snap = _snap(c, ('name', 'state', 'basis', 'since'))
    s = f.get('status')
    if c['basis'] == 'reported' and s == 'active': return 'upgrades', snap, f'{nm}: now documented as active (on file as reported by you)'
    if c['state'] == 'resolved' and s == 'active': return 'changes', snap, f'{nm}: came back, active again (on file resolved)'
    if c['state'] == 'active' and s == 'past': return 'changes', snap, f'{nm}: now in the past (on file active)'
    return 'matches', snap, f'{nm}: already on file ({c["state"]})'


def _procedure(f, D, on):
    key = names.procedure_key(f.get('name'))
    nm = names.display('procedure', key, f.get('name'))
    s = on.surgery(key)
    d = f.get('date') or D
    if not s: return 'new', None, f'{nm}: not on file; {d}'
    snap = _snap(s, ('name', 'date'))
    have = s['date'] or ''
    if not have: return 'upgrades', snap, f'{nm}: date {d} (on file without a date)'
    if have == d: return 'matches', snap, f'{nm}: already on file, {have}'
    if len(have) == 4 and d[:4] == have: return 'upgrades', snap, f'{nm}: full date {d} (on file only {have})'
    return 'disagrees', snap, f'{nm}: document says {d}, the record has {have}'


def _vital(f, D, on):
    day = (f.get('time') or D)[:10]
    have = on.vitals(day)
    mine = {k: f.get(k) for k in ('weight_kg', 'systolic', 'diastolic') if f.get(k) is not None}
    tol = {'weight_kg': 0.5, 'systolic': 2, 'diastolic': 2}
    present = {k: v for k, v in have.items() if v is not None and k in mine}
    label = {'weight_kg': 'weight', 'systolic': 'systolic', 'diastolic': 'diastolic'}
    if not present: return 'new', None, f'Vitals {day}: nothing on file'
    diff = [k for k in present if abs(float(mine[k]) - float(present[k])) > tol[k] + 1e-9]
    got = ', '.join(f'{label[k]} {present[k]:g}' for k in present)
    if diff: return 'disagrees', dict(have), f'Vitals {day}: document says ' + ', '.join(f'{label[k]} {mine[k]:g}' for k in diff) + f'; on file {got}'
    return 'matches', dict(have), f'Vitals {day}: already on file ({got})'


def _order(f, D, on):
    t = f.get('test')
    for o in on.open_orders():
        if names.test_matches(o.get('test'), t) or names.test_matches(t, o.get('test')):
            return 'matches', {'test': o.get('test'), 'date': o.get('date')}, f'{t}: already ordered, not yet registered'
    return 'new', None, f'{t}: not on file'


def compare(p, doc_date, on):
    f = p.get('fields') or {}
    fn = {'medication': _medication, 'condition': _condition, 'procedure': _procedure, 'vital': _vital, 'order': _order}.get(p['kind'])
    if not fn: return {**p, 'compare': 'new', 'on_file': None, 'says': ''}
    D = (f.get('start') if p['kind'] == 'medication' else None) or doc_date
    verdict, snap, says = fn(f, D, on)
    return {**p, 'compare': verdict, 'on_file': snap, 'says': says}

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
PAST = ('past', 'resolved')   # a condition in the past: the record's word, and the one older vaults used
STATE_SAID = {'watch': 'being looked into', 'resolved': 'past'}   # a condition's state as the review says it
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
    """The verdict, and a line that names every field the build would write: a new course's start, dose, how often and stop, and the end
    it gives the course running at the document's start."""
    key = names.med_key(f.get('name'))
    nm = names.display('medication', key, f.get('name'))
    courses = on.courses(key)
    new_dose, stop, D = f.get('dose'), f.get('stop'), D[:10]
    what = ', '.join(x for x in (new_dose, f.get('how_often')) if x)
    # the course the document starts, as the build would write it: until its stop, or the day before a later course on file
    course = lambda until=None: f'starts {D}' + (f', {what}' if what else '') + (f', until {stop or until}' if stop or until else '')
    if not courses: return 'new', None, f'{nm}: not on file; {course()}'
    snap = lambda c: _snap(c, ('name', 'start', 'end', 'dose'))
    courses = [{**c, 'start': (c['start'] or '')[:10] or None, 'end': (c['end'] or '')[:10] or None} for c in courses]
    active = [c for c in courses if (c['start'] or '') <= D and (not c['end'] or c['end'] >= D)]
    after = [c for c in courses if (c['start'] or '') > D]
    before_next = _day_before(after[0]['start']) if after else None
    if active:
        c = active[-1]
        have = f"{c['dose']}" if c['dose'] else 'no dose'
        if _dose(new_dose) and _dose(c['dose']) and _dose(new_dose) != _dose(c['dose']):
            # a course on file from the same day is the document's own course: settled as the document says, its dose is the document's
            if c['start'] == D: return 'disagrees', snap(c), f'{nm}: document says {new_dose}, the record has {have} from the same day; as the document says, the course from {D} is {what}' + (f', until {stop}' if stop else '')
            ends = f'the {have} course ends {_day_before(D)}'
            if after: return 'disagrees', snap(c), f'{nm}: document says {new_dose}, the record has {have} from {c["start"]} and a later course; as the document says, {ends}, and a course that {course(before_next)}'
            return 'changes', snap(c), f'{nm}: dose {new_dose} (on file {have}); {ends}, and a new one {course()}'
        if stop and c['end'] != stop: return 'changes', snap(c), f'{nm}: ends {stop} (on file {"open" if not c["end"] else "until " + c["end"]})'
        if _dose(new_dose) and not _dose(c['dose']):
            # the course on file keeps its dose in its name only, which is never read for one: the person sees which course it is. How
            # often is written only where the course has none
            said = ', '.join(x for x in (new_dose, None if c['how_often'] else f.get('how_often')) if x)
            return 'upgrades', snap(c), f"{nm}: dose {said} (on file as '{c['name']}', with no dose recorded)"
        return 'matches', snap(c), f'{nm}: already on file' + (f' from {c["start"]}' if c['start'] else ', start not known')
    # a course on file that isn't running at the document's start is never changed: the document's is a course of its own
    if after: return 'disagrees', snap(after[0]), f'{nm}: document dates it from {D}, but the record has it starting {after[0]["start"]}; as the document says, a course that {course(before_next)}'
    c = courses[-1]
    return 'changes', snap(c), f'{nm}: restarted (on file ended {c["end"]}); {course()}'


def _condition(f, D, on):
    """The record's states are active, watch (being looked into) and past; a document's status is active, being looked into or past.
    Past on file and active in the document: it came back. Being looked into and active: the document confirms it. Either way it is
    active then, and documented."""
    key = names.condition_key(f.get('name'))
    nm = names.display('condition', key, f.get('name'))
    c = on.condition(key)
    if not c: return 'new', None, f'{nm}: not on file ({f.get("status") or "no status"})' + (f', since {f["since"]}' if f.get('since') else '')
    snap = _snap(c, ('name', 'state', 'basis', 'since'))
    s, was = f.get('status'), c['state']
    said = STATE_SAID.get(was, was)
    if was in PAST and s == 'active': return 'changes', snap, f'{nm}: came back, active again (on file {said})'
    if was == 'watch' and s == 'active': return 'changes', snap, f'{nm}: confirmed, now active (on file being looked into)'
    if c['basis'] == 'reported' and s == 'active': return 'upgrades', snap, f'{nm}: now documented as active (on file as reported by you)'
    if was == 'active' and s == 'past': return 'changes', snap, f'{nm}: now in the past (on file active)'
    return 'matches', snap, f'{nm}: already on file ({said})'


def _procedure(f, D, on):
    """A procedure's date is its own (a year, a month or a day), never the document's: one the document gives no date for stays undated,
    and says nothing against a date on file. A date that is the start of the one on file (2009 for 2009-03-12) agrees with it."""
    key = names.procedure_key(f.get('name'))
    nm = names.display('procedure', key, f.get('name'))
    s = on.surgery(key)
    d = f.get('date')
    if not s: return 'new', None, f'{nm}: not on file; {d or "date unknown"}' + ''.join(f', {x}' for x in (f.get('by'), f.get('where')) if x)
    snap = _snap(s, ('name', 'date'))
    have = s['date'] or ''
    if not d: return 'matches', snap, f'{nm}: already on file' + (f', {have}' if have else ', without a date')
    if not have: return 'upgrades', snap, f'{nm}: date {d} (on file without a date)'
    if have == d or have.startswith(d): return 'matches', snap, f'{nm}: already on file, {have}'
    if d.startswith(have): return 'upgrades', snap, f'{nm}: full date {d} (on file only {have})'
    return 'disagrees', snap, f'{nm}: document says {d}, the record has {have}'


def _reading(f):
    """A vital's values as the review says them: 'blood pressure 118/76', 'weight 70.5 kg'."""
    out, g = [], lambda v: '–' if v is None else f'{v:g}'
    if f.get('systolic') is not None or f.get('diastolic') is not None: out.append(f"blood pressure {g(f.get('systolic'))}/{g(f.get('diastolic'))}")
    for k, word, unit in (('pulse', 'pulse', ''), ('temp_c', 'temperature', ' °C'), ('weight_kg', 'weight', ' kg'), ('height_cm', 'height', ' cm')):
        if f.get(k) is not None: out.append(f'{word} {g(f[k])}{unit}')
    return ', '.join(out)


def _vital(f, D, on):
    day = (f.get('time') or D)[:10]
    have = on.vitals(day)
    mine = {k: f.get(k) for k in ('weight_kg', 'systolic', 'diastolic') if f.get(k) is not None}
    tol = {'weight_kg': 0.5, 'systolic': 2, 'diastolic': 2}
    present = {k: v for k, v in have.items() if v is not None and k in mine}
    label = {'weight_kg': 'weight', 'systolic': 'systolic', 'diastolic': 'diastolic'}
    if not present: return 'new', None, f'Vitals {day}: {_reading(f) or "a reading"} (nothing on file that day)'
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

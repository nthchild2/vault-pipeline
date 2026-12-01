"""What a person said in the guided flow, written into the vault during a build (the record stage), as reported rows: "You said".

confirmed.apply_record replays record/confirmed.json in the order everything was added. A document goes through confirmed.py; an
answers entry comes here. The answers are folded one at a time into a flow (answers.step), and after each one the flow entries it
touched are written again, whole, from what the flow now holds: a row is what its entry says, however many fills and corrections
made it so.

  R = reported.Replay(con)
  R.apply(entry)                       one answers entry: an answer, a fill, a close, a correction or a done
  reported.derive_events(con, R.flow)  after every entry: a diagnosis and a procedure with a date get a line on the timeline
  reported.device_facts(con)           last: what the Apple Health profile holds, for the facts nobody stated

Which rows are the flow's own is kept here while the build runs: only a row this replay wrote, and that is still exactly as it wrote
it, is written again or deleted. Any other row of the same medicine, condition, procedure or person (a hand-made one, or one a
document has since touched: given a dose, ended, documented) is never changed where it says something: an empty field is filled,
and a field that says otherwise is left and the pair listed in confirmed_conflicts, with no file (the person said it).
"""
import os, json, importlib.util
from datetime import date, timedelta

_p = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'answers.py')
_s = importlib.util.spec_from_file_location('answers', _p)
answers = importlib.util.module_from_spec(_s)
_s.loader.exec_module(answers)
names, quotes = answers.names, answers.quotes

STATE = {'active': 'active', 'past': 'past', 'being looked into': 'watch'}   # a condition's status as the record's state, as confirmed.py has it
TABLE = {'medication': 'treatments', 'condition': 'conditions', 'procedure': 'surgeries', 'care_team': 'care_team', 'fact': 'profile_facts',
         'symptom': 'symptoms', 'effect': 'treatment_effects', 'event': 'events', **{k: 'reported_lists' for k in answers.LISTS}}
WITH_BASIS = ('treatments', 'conditions', 'surgeries', 'care_team', 'profile_facts')


def _day_before(d):
    try: return (date.fromisoformat(d[:10]) - timedelta(days=1)).isoformat()
    except (TypeError, ValueError): return d


def _same(col, have, new):
    """Whether a row's value says what the answer says: a dose by its numbers, a date when one starts with the other, else the words."""
    if col == 'dose': return answers._agrees('medication', 'dose', new, have) == 'same'
    if col in ('start', 'end', 'since', 'date'): return str(have).startswith(str(new)) or str(new).startswith(str(have))
    return quotes.unaccented(str(have)) == quotes.unaccented(str(new))


class Replay:
    def __init__(self, con):
        self.con, self.flow = con, answers.Flow()
        self.wrote = {}        # what this replay wrote: (kind, key), or ('area', the area's name) for symptoms -> [(rowid, the row as written)]
        self.before = {}       # a fact's row as the record had it before the flow said another: back when the flow's is taken back
        self.clashes = set()

    # ---------------------------------------------------------------- the entries, one at a time
    def apply(self, e):
        for kind, key in answers.step(self.flow, e):
            x = self.flow.entries.get((kind, key))
            if kind == 'symptom': self._symptoms(key.split('|')[0])
            elif kind in answers.LISTS: self._list(kind, key, x)
            else: getattr(self, '_' + kind)(key, x)

    # ---------------------------------------------------------------- helpers
    def _mine(self, slot, table):
        """The rows this replay wrote for the slot, taken out of the table to be written again. A row that is no longer as it was
        written (a document gave it a dose, ended it, documented it) is no longer the flow's own: it stays, and is forgotten here."""
        for rowid, written in self.wrote.pop(slot, []):
            now = self.con.execute(f'SELECT * FROM {table} WHERE rowid=?', (rowid,)).fetchone()
            if now is not None and tuple(now) == tuple(written): self.con.execute(f'DELETE FROM {table} WHERE rowid=?', (rowid,))

    def _write(self, slot, table, values):
        cur = self.con.execute(f'INSERT INTO {table} VALUES ({",".join("?" * len(values))})', values)
        self.wrote.setdefault(slot, []).append((cur.lastrowid, tuple(values)))

    def _fill(self, table, rowid, kind, topic, cols):
        """A row that isn't the flow's own: each empty column given a value is filled; one that says otherwise is left, and listed."""
        names_ = list(cols)
        if not names_: return
        have = self.con.execute(f'SELECT {", ".join(chr(34) + c + chr(34) for c in names_)} FROM {table} WHERE rowid=?', (rowid,)).fetchone()
        for c, was in zip(names_, have):
            new = cols[c]
            if new in (None, ''): continue
            if was in (None, ''): self.con.execute(f'UPDATE {table} SET "{c}"=? WHERE rowid=?', (new, rowid))
            elif not _same(c, was, new) and (kind, topic, c, str(new)) not in self.clashes:
                self.clashes.add((kind, topic, c, str(new)))
                self.con.execute('INSERT INTO confirmed_conflicts VALUES (?,?,?,?,?)', (kind, topic, str(was), str(new), None))

    def _max(self, sql, args=()):
        v = self.con.execute(sql, args).fetchone()[0]
        return -1 if v is None else v

    # ---------------------------------------------------------------- medicines
    def _course_name(self, key):
        """The name the medicine's latest course has in the vault (an effect is told of that course), or None."""
        rows = [r for r in self.con.execute("SELECT name, coalesce(start, '') FROM treatments WHERE kind IN ('span', 'undated')") if names.med_key(r[0]) == key]
        return max(rows, key=lambda r: r[1])[0] if rows else None

    def _medication(self, key, x):
        con, slot = self.con, ('medication', key)
        self._mine(slot, 'treatments')
        if x is not None:
            f, about, unknown = x['fields'], x['approx'], lambda k: ('medication', key, k) in self.flow.unknown
            others = sorted((r for r in con.execute("SELECT rowid, name, coalesce(start, ''), \"end\", dose, how_often FROM treatments WHERE kind IN ('span', 'undated')")
                             if names.med_key(r[1]) == key), key=lambda r: r[2])
            # the courses the entry makes: one, or with dated changes of dose one before the first change and one from each. The dose
            # before the first change told is what the entry had then; the changes may have been told in any order
            changes = sorted((c for c in x['changes'] if c.get('date')), key=lambda c: c['date'])
            doses = [x['changes'][0].get('was') if changes else f['dose']] + [c.get('dose') for c in changes]
            if changes: doses[-1] = f['dose'] or doses[-1]      # a correction since the change is what it is now
            starts, ends = [f['start']] + [c['date'] for c in changes], [_day_before(c['date']) for c in changes] + [f['stop']]
            courses = list(zip(doses, starts, ends))
            if changes and not courses[0][0] and not courses[0][1]: courses = courses[1:]     # nothing is known of the time before the change
            gone = f['still'] == 'no' and not f['stop']      # no longer taken, and nobody knows since when
            note = ' '.join(n for n in (f'Prescribed by {f["by"]}.' if f['by'] else None, f'Stopped: {f["why_stopped"]}.' if f['why_stopped'] else None,
                                        'Dose unknown.' if not f['dose'] and unknown('dose') else None, 'No longer taken; when it stopped is not known.' if gone else None) if n) or None
            if others:
                # the medicine is on file in a row that isn't the flow's (hand-made, from a document, or one of the flow's a document has
                # touched since): what is empty in its latest course is filled, and what the flow says is listed against it only when
                # no course on file says the same. A dated change of dose still starts a course of the flow's own
                last, at = others[-1], {'dose': 4, 'how_often': 5, 'end': 3}
                want = {'dose': None if changes else f['dose'], 'how_often': f['how_often'], 'end': ends[0]}
                self._fill('treatments', last[0], 'medication', last[1], {c: v for c, v in want.items() if v not in (None, '')
                           and not any(r[at[c]] not in (None, '') and _same(c, r[at[c]], v) for r in others)})
                if note: con.execute("UPDATE treatments SET note=? WHERE rowid=? AND coalesce(note, '')=''", (note, last[0]))
                courses = courses[1:]
            nm = names.display('medication', key, f['name'])
            for i, (dose, start, end) in enumerate(courses):
                first, final = i == 0 and not others, i == len(courses) - 1
                # taken now, and since when is not known: a course that is running, with no start (not one "with dates unknown", which
                # Profile and Visit prep leave out of what she takes). Only when she said she still takes it
                running = final and not start and not end and f['still'] == 'yes'
                undated = (not start and not running) or (final and gone)
                self._write(slot, 'treatments', (f'{nm} {dose}' if dose else nm, names.grp(key), 'undated' if undated else 'span', start, end,
                            1 if running or (first and not start and unknown('start')) else 0, 1 if start and ('start' in about if i == 0 and starts[0] == start else 'changed' in about) else 0,
                            1 if final and end and 'stop' in about else 0, 'reported', note if final else (f'Prescribed by {f["by"]}.' if f['by'] else None), dose, f['how_often'], None))
        for (kind, k), e in list(self.flow.entries.items()):   # what it did is told of the course as it is now named
            if kind == 'effect' and k.split('|')[0] == key: self._effect(k, e)

    # ---------------------------------------------------------------- conditions, procedures, the people who treat them
    def _other(self, table, name_key, key):
        """A row of the same name that isn't the flow's own (the flow's were just taken out): (rowid, name), or None."""
        return next(((r[0], r[1]) for r in self.con.execute(f'SELECT rowid, name FROM {table}') if name_key(r[1]) == key), None)

    def _condition(self, key, x):
        self._mine(('condition', key), 'conditions')
        if x is None: return
        f = x['fields']
        status = '. '.join(s for s in (f'Treated with {f["treated_with"]}' if f['treated_with'] else None,
                                       'Your own suspicion, not diagnosed by a doctor' if f['basis'] == 'suspected' else None) if s) or None
        other = self._other('conditions', names.condition_key, key)
        if other: return self._fill('conditions', other[0], 'condition', other[1], {'since': f['since'], 'status': status})
        nm = names.display('condition', key, f['name'])
        self._write(('condition', key), 'conditions', (nm, f['since'], status, 1, STATE.get(f['status'], 'watch' if f['basis'] == 'suspected' else 'active'), 'reported',
                    json.dumps([nm], ensure_ascii=False), '[]', None))

    def _procedure(self, key, x):
        self._mine(('procedure', key), 'surgeries')
        if x is None: return
        f = x['fields']
        other = self._other('surgeries', names.procedure_key, key)
        if other: return self._fill('surgeries', other[0], 'procedure', other[1], {'date': f['date'], 'detail': f['why'], 'by': f['by'], 'where': f['where']})
        self._write(('procedure', key), 'surgeries', (names.display('procedure', key, f['name']), f['date'], 'About' if f['date'] and 'date' in x['approx'] else None, f['why'],
                    f['by'], f['where'], 'reported', f'You said, {x["said"]}', None))

    def _care_team(self, key, x):
        self._mine(('care_team', key), 'care_team')
        if x is None: return
        f = x['fields']
        other = self._other('care_team', names.norm, key)
        if other: return self._fill('care_team', other[0], 'care_team', other[1], {'role': f['role'], 'note': f['where']})
        last = (f['name'] or '').replace(',', ' ').split()[-1:]
        self._write(('care_team', key), 'care_team', (f['name'], f['role'], 0, f['where'], json.dumps(last, ensure_ascii=False), 'reported', 'You said'))

    def _fact(self, key, x):
        """What the person says about themselves replaces what they said before and what a device holds; a fact a document states, or one
        that was worked out, is left, and the pair listed when they differ. When the flow's fact is taken back, the row it replaced is
        back as it was."""
        slot, con = ('fact', key), self.con
        self._mine(slot, 'profile_facts')
        if key in self.before and not con.execute('SELECT 1 FROM profile_facts WHERE key=?', (key,)).fetchone():
            con.execute('INSERT INTO profile_facts VALUES (?,?,?,?,?,?,?,?,?)', self.before[key])
        if x is None or not x['fields']['value']: return
        value = x['fields']['value']
        row = con.execute('SELECT * FROM profile_facts WHERE key=?', (key,)).fetchone()
        if row and row[2] not in (None, 'reported', 'device'):
            rowid = con.execute('SELECT rowid FROM profile_facts WHERE key=?', (key,)).fetchone()[0]
            return self._fill('profile_facts', rowid, 'fact', answers.FACT_LABELS.get(key, key), {'value': value})
        if row: self.before.setdefault(key, tuple(row))
        written = (key, value, 'reported', 'You said', None, x['said'], None, None, None)
        cur = con.execute('INSERT OR REPLACE INTO profile_facts VALUES (?,?,?,?,?,?,?,?,?)', written)
        self.wrote[slot] = [(cur.lastrowid, written)]

    # ---------------------------------------------------------------- symptoms, what treatments did, the lists, events
    def _symptoms(self, area_key):
        """Every row of one area, written again: an item per row, and how long and what makes it better or worse on each. An area the
        record already has keeps its place and its spelling, and the flow's items follow its own."""
        con, slot = self.con, ('area', area_key)
        self._mine(slot, 'symptoms')
        a = next((a for a in self.flow.areas() if names.norm(a['area']) == area_key), None)
        if a is None or not a['items']: return
        there = [r for r in con.execute('SELECT area, area_order, item, item_order, context, note FROM symptoms') if names.norm(r[0]) == area_key]
        area, order = (there[0][0], there[0][1]) if there else (a['area'], self._max('SELECT max(area_order) FROM symptoms') + 1)
        at, had = max((r[3] for r in there), default=-1) + 1, {names.norm(r[2]) for r in there}
        for item in a['items']:
            if names.norm(item) in had: continue
            had.add(names.norm(item))
            self._write(slot, 'symptoms', (area, order, item, at, a['how_long'] or (there[0][4] if there else None), a['better_worse'] or (there[0][5] if there else None)))
            at += 1

    def _effect(self, key, x):
        con, slot = self.con, ('effect', key)
        self._mine(slot, 'treatment_effects')
        if x is None or not x['fields']['effect']: return
        f, med, area_key = x['fields'], key.split('|')[0], key.split('|')[1]
        # what a medicine did is told of a medicine that is there: one the person took back takes it along
        if ('medication', med) not in self.flow.entries and self._course_name(med) is None: return
        treatment = self._course_name(med) or f['treatment']
        rows = con.execute('SELECT treatment, treatment_order, area, area_order FROM treatment_effects').fetchall()
        if any(names.med_key(r[0]) == med and names.norm(r[2]) == area_key for r in rows): return     # the record already says what it did there
        t_order = next((r[1] for r in rows if r[0] == treatment), None)
        if t_order is None: t_order = self._max('SELECT max(treatment_order) FROM treatment_effects') + 1
        sym = next((r for r in con.execute('SELECT area, area_order FROM symptoms') if names.norm(r[0]) == area_key), None)
        fx = next((r for r in rows if names.norm(r[2]) == area_key), None)
        if sym: area, a_order = sym
        elif fx: area, a_order = fx[2], fx[3]
        else: area, a_order = f['area'], max(self._max('SELECT max(area_order) FROM symptoms'), self._max('SELECT max(area_order) FROM treatment_effects')) + 1
        self._write(slot, 'treatment_effects', (treatment, t_order, area, a_order, f['effect'], f['note']))

    def _list(self, kind, key, x):
        self._mine((kind, key), 'reported_lists')
        if x is None: return
        if any(names.norm(r[0]) == key for r in self.con.execute('SELECT text FROM reported_lists WHERE kind=?', (kind,))): return
        self._write((kind, key), 'reported_lists', (kind, self._max('SELECT max(position) FROM reported_lists WHERE kind=?', (kind,)) + 1, x['fields']['text']))

    def _event(self, key, x):
        self._mine(('event', key), 'events')
        if x is None or not x['fields']['date']: return     # the timeline has no place for an event without a date
        f = x['fields']
        if any(names.norm(r[0]) == names.norm(f['title']) for r in self.con.execute('SELECT title FROM events WHERE date=?', (f['date'],))): return
        self._write(('event', key), 'events', (f['date'], f['category'] or 'other', f['title'], x.get('quote'), None, 1))


def device_facts(con):
    """What the Apple Health profile holds (date of birth, sex, blood type), copied into Profile's own facts as device facts, for each
    one that has no row: a fact the person stated, in profile.json or in an answer, is already there and wins. Run last."""
    apple = dict(con.execute("SELECT substr(key, 14), value FROM profile_facts WHERE key LIKE 'apple_health.%'"))
    for k, key in answers.DEVICE.items():
        v = answers.device_value(k, apple.get(k))
        if v and not con.execute('SELECT 1 FROM profile_facts WHERE key=?', (key,)).fetchone():
            con.execute('INSERT INTO profile_facts VALUES (?,?,?,?,?,?,?,?,?)', (key, v, 'device', 'Apple Health', None, None, None, None, None))


def derive_events(con, flow):
    """A line on the timeline for each condition the flow dates and doesn't call a suspicion ("Diagnosed: Asthma", on its since) and each procedure with a date,
    unless that date already has an event that names it."""
    def add(when, category, title, name):
        if any(quotes.unaccented(name) in quotes.unaccented(r[0] or '') for r in con.execute('SELECT title FROM events WHERE date=?', (when,))): return
        con.execute('INSERT INTO events VALUES (?,?,?,?,?,?)', (when, category, title, None, None, 1))
    for x in flow.of('condition'):
        # (a condition that is the person's own suspicion was never diagnosed: it has no such line)
        if x['fields']['since'] and x['fields']['basis'] != 'suspected': add(x['fields']['since'], 'diagnosis', f'Diagnosed: {x["fields"]["name"]}', x['fields']['name'])
    for x in flow.of('procedure'):
        if x['fields']['date']: add(x['fields']['date'], 'procedure', x['fields']['name'], x['fields']['name'])

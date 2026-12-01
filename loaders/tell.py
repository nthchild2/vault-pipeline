#!/usr/bin/env python3
"""The guided flow's command: what a person tells about their own health, section by section, kept in record/confirmed.json.

  python3 -I loaders/tell.py --state [--json]
  python3 -I loaders/tell.py --read --section ID --text FILE [--question Q] [--entry JSON] [--reading R] [--json]     nothing changes
  python3 -I loaders/tell.py --add --review R --choices C [--json]
  python3 -I loaders/tell.py --fill --entry JSON --field F --value TEXT [--json]
  python3 -I loaders/tell.py --close --entry JSON --field F --how unknown|skip [--json]
  python3 -I loaders/tell.py --done --section ID [--json]
  python3 -I loaders/tell.py --correct --entry JSON (--fields JSON | --withdraw) [--json]
  python3 -I loaders/tell.py --rebuild [--json]

--state answers every section (pipeline/read/answers.py names them) with its state, its entries and its next question, as
pipeline/read/followups.py works them out, the facts the exports gave, and `seq` and `built_seq`: how far the answers go, and how far
into them the vault has been rebuilt.

--read reads an answer, the text in FILE, to a section's question: its opening question, or the one given with --question (a
follow-up that is read, such as what is noticed in a symptom area; --entry then names the entry asked about, and a proposal that
doesn't say which area it is of takes that one). The section `paste` reads a long text of any kind. The reader
(pipeline/read/readers.py: Apple's on-device model, or the file VAULT_READER=fixed:<path> names) reads it in parts of at most 3,000
characters; --reading names a file for the reading, used when it is there and saved there otherwise. Each proposal carries the words
it comes from: one whose words aren't in the text is left out, counted in `dropped` and listed in `not_found` (`left_out` lists
every proposal left out, as it was read: those, and one that names what the text doesn't write); one read twice is one
proposal, the later reading filling what the earlier left empty. Each is compared with what the person said before and what the
vault holds from documents and devices (answers.compare), and the ones that disagree come last. `unread` says how many parts
couldn't be read at all, and for a pasted text which sections couldn't be read from some part. What the person wants from their
doctors (the goals section) is read by rules, a sentence at a time, since the model refuses it. A text over 60,000 characters is
refused. Nothing is written.

--add adds a review (--read's answer, saved in R) with the person's choices (C: {"choices": [{"n", "take", "fields", "settle"}]}):
a proposal not listed is not taken; `fields` are the edits made to one taken; `settle` is `said` or `on_file` for one that
disagrees. Every proposal taken is compared again as it now stands (an edit, or an answer added meanwhile, may have changed what it
is), and one that disagrees and isn't settled refuses the add, the answer carrying those proposals as `settle`. The answer is kept
whole: the question, the text, everything read and the choices.

--fill answers a follow-up question about one field of one entry: a date in any form said.date reads (one it can't read is refused
with `needs: date`), a number, one of the choices, or words. "I don't know" in words closes the question as --close does. For a
grid (what a medicine did, one row for each symptom area) the value is a JSON object {area: effect, ..., "note": ...}; a row left
out is closed as skipped. --close closes a question with `unknown` (I don't know) or `skip`: it is not asked again. Both are refused
when the question isn't open: "That question isn't open any more." A fact the exports gave is never asked, but may be filled with
the person's own value.

--done says a section holds nothing more. --correct changes fields of an entry the person added, or withdraws it; what it is (its
name) can't be changed, only removed and added again. Nothing is ever erased from the file: a correction is an entry of its own.

None of these rebuilds the vault. --rebuild runs the record, sources and search stages of build_db.py and answers how far into the
answers the vault now is; when it fails, the answers stay as they are.

With --json, stdout is one JSON object and nothing else (for the app): the state; the review; {"added": n, "seq": s};
{"filled": F, "seq": s} (or {"closed": F, "seq": s} for "I don't know"); {"closed": F, "seq": s}; {"done": ID, "seq": s};
{"corrected": key, "seq": s}; {"rebuilt": built_seq}; on failure {"error": ...} and exit code 1, with "needs": "date" for a date
that can't be read and "settle" for an add refused for disagreements. The folders come from VAULT_HOME and VAULT_RECORD as for every
other script.
"""
import os, sys, json, signal, sqlite3, importlib.util
from datetime import date as Date

CODE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _load(rel):
    """One of the pipeline's modules, by its path: scripts run with -I, so their folders are not on sys.path."""
    path = os.path.join(CODE, rel)
    spec = importlib.util.spec_from_file_location(os.path.splitext(os.path.basename(path))[0], path)
    m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
    return m


O, A = _load('pipeline/originals.py'), _load('loaders/adding.py')
R, C, FU = (_load(f'pipeline/read/{m}.py') for m in ('readers', 'confirmed', 'followups'))
ANS = FU.answers
SAID, Q, N = ANS.said, ANS.quotes, ANS.names
REC = O.REC
VAULT = os.path.join(O.ME, 'health.sqlite')
REBUILD = ('loaders/build_db.py', 'record', 'sources', 'fts')
MAX_CHARS = 60000
TOO_LONG = 'That is too long to read at once: paste it in parts of up to 60,000 characters.'
NOT_OPEN = "That question isn't open any more."
NOT_A_DATE = "That isn't a date we can read. Give a year, or a month and a year."
PASTE = dict(id='paste', title='Your health history', kinds=tuple(ANS.KINDS), opening='Tell us about your health, in your own words.')
ACTIONS = ('--state', '--read', '--add', '--fill', '--close', '--done', '--correct', '--rebuild')


class NeedsDate(SystemExit): pass
class Stopped(SystemExit): pass
class ToSettle(SystemExit):
    def __init__(self, message, proposals): super().__init__(message); self.proposals = proposals


def today(): return Date.today().isoformat()
def plain(v): return None if v is None else str(v).strip() or None


def layer(data=None):
    if not os.path.exists(VAULT): raise SystemExit(f'There is no vault at {VAULT}: build it first.')
    return ANS.Layer(VAULT, C.load(REC) if data is None else data)


def built_seq():
    """How far into confirmed.json the vault was last rebuilt (build_db.py writes it), or 0."""
    try:
        db = sqlite3.connect(f'file:{VAULT}?mode=ro', uri=True)
        try: r = db.execute("SELECT value FROM _about WHERE key='confirmed_seq'").fetchone()
        finally: db.close()
        return int(r[0]) if r else 0
    except (sqlite3.Error, ValueError): return 0


def append(*entries):
    """The entries added to the answers, each with the next seq, and the file written whole. Gives the last seq."""
    with C.locked(REC):   # one writer at a time: a second copy of the app, or a document being added, writes the same file
        data = C.load(REC); data['answers'] = list(data.get('answers') or [])
        for e in entries:
            e['seq'] = C.next_seq(data); data['answers'].append(e)
        C.save(REC, data)
    return entries[-1]['seq']


def ref(text):
    """--entry: {"kind", "key"} of one entry, with its name when the app has it."""
    try: e = json.loads(text)
    except (TypeError, ValueError): e = None
    if not isinstance(e, dict) or e.get('kind') not in ANS.KINDS or not isinstance(e.get('key'), str) or not e['key']:
        raise SystemExit('--entry takes {"kind": ..., "key": ...} of an entry.')
    return e['kind'], e['key'], plain(e.get('name'))


def answer_file(path, what):
    try:
        with open(path, encoding='utf-8') as f: a = json.load(f)
    except (OSError, ValueError): a = None
    if not isinstance(a, dict): raise SystemExit(f'{path} is not {what}.')
    return a


# ---------------------------------------------------------------- the state
def state():
    data = C.load(REC)
    return FU.state(layer(data), C.last_seq(data), built_seq())


# ---------------------------------------------------------------- reading an answer
def read(section_id, text_path, question, entry, saved):
    section = PASTE if section_id == 'paste' else next((s for s in ANS.SECTIONS if s['id'] == section_id), None)
    if section is None: raise SystemExit(f"'{section_id}' is not a section.")
    try:
        with open(text_path, encoding='utf-8') as f: text = f.read().strip()
    except OSError: raise SystemExit(f'{text_path}: there is no such file.')
    if not text: raise SystemExit('There is nothing to read yet: write your answer first.')
    if len(text) > MAX_CHARS: raise SystemExit(TOO_LONG)
    L = layer()
    about = None   # the entry a read follow-up asked about, as the flow has it
    if entry:
        kind, key, _ = ref(entry)
        at = L.flow.find(kind, key)
        if at is None: raise SystemExit(NOT_OPEN)
        about = L.flow.entries[(kind, at)]
    question = question or section['opening']
    kinds = list(section['kinds']) + ([] if 'event' in section['kinds'] else ['event'])
    if saved and os.path.exists(saved): reading = answer_file(saved, 'a reading')
    else:
        reading = R.read(R.chunks(text), answer=dict(id=section_id, section=section['title'], question=question, kinds=kinds))
        if saved: A.write(saved, json.dumps(reading, ensure_ascii=False))
    chunks = reading.get('chunks')
    if not isinstance(chunks, list): raise SystemExit('Your answer could not be read: the reader gave no parts.')
    ok = [c for c in chunks if isinstance(c, dict) and c.get('ok')]
    if chunks and not ok:
        why = next((str(c.get('error')) for c in chunks if isinstance(c, dict) and c.get('error')), 'no reason given')
        if 'refused' in why or 'guardrail' in why:   # Apple's model does this with some wording, and says no more
            raise SystemExit("Apple's model would not read this answer; it does that with some wording. Try saying it another way, or go on to the questions that follow.")
        raise SystemExit(f'Your answer could not be read: {why.rstrip(".")}.')
    lines, not_found, left_out, dropped, day = {}, [], [], 0, today()
    for c in ok:
        for raw in c.get('proposals') or []:
            if not isinstance(raw, dict): dropped += 1; continue
            raw = dict(raw)
            if about and ANS.READER_KINDS.get(raw.get('kind'), raw.get('kind')) == about['kind']:
                first = ANS.IDENTITY[about['kind']][0]     # what the question was about: a symptom's area
                if not plain(raw.get(ANS.READER_FIELDS.get(first, first))): raw[first] = about['fields'][first]
            x = ANS.line(raw, text, day)
            if x is None:
                # left out, and kept as it was read: its words aren't in the text, or it doesn't stand (a name she didn't write, a
                # fact the flow doesn't keep)
                dropped += 1
                found = Q.found(str(raw.get('quote') or ''), text)
                left_out.append({**raw, 'found': found})
                if not found: not_found.append({**raw, 'found': False})
                continue
            k = (x['kind'], ANS.key(x['kind'], x['fields']))
            if k not in lines: lines[k] = x; continue
            was = lines[k]   # read twice (a long text, read in parts): one proposal, the later reading filling what the earlier left empty
            # but a change of dose with its date is a line of its own: adding it ends one course and starts another
            if x['kind'] == 'medication' and x['fields'].get('changed') and x['fields'].get('dose') and was['fields'].get('dose') \
               and ANS._agrees('medication', 'dose', x['fields']['dose'], was['fields']['dose']) != 'same':
                lines[(*k, x['fields']['changed'])] = x; continue
            for f, v in x['fields'].items():
                if was['fields'][f] is None and v is not None:
                    was['fields'][f] = v
                    if f in x['approx']: was['approx'] = sorted({*was['approx'], f})
    order = [s['id'] for s in ANS.SECTIONS]
    proposals = [{**ANS.compare(x, L), 'section': ANS.section_of(x['kind'], section_id)} for x in lines.values()]
    proposals = [p for _, p in sorted(enumerate(proposals), key=lambda ip: (ip[1]['compare'] == 'disagrees', order.index(ip[1]['section']) if ip[1]['section'] in order else 0, ip[0]))]
    for n, p in enumerate(proposals): p['n'] = n
    return dict(section=section_id, question=question, said=day, chars=len(text), text=text, proposals=proposals, dropped=dropped, not_found=not_found, left_out=left_out,
                unread=dict(parts=len(chunks) - len(ok), of=len(chunks), sections=sorted({m for c in ok for m in c.get('missed') or [] if isinstance(m, str)})))


# ---------------------------------------------------------------- adding what was chosen
def cleaned(kind, edits, fields, approx, what):
    """Edits to an entry's fields as the record keeps them: (the fields, the date fields now approximate). A date is read in any form
    said.date reads, a choice must be one of its values, a fact's value is put in Profile's form; None or '' clears a field."""
    if not isinstance(edits, dict): raise SystemExit(f"{what}: the changes made to it can't be read.")
    out, approx = {}, set(approx)
    for k, v in edits.items():
        if k not in ANS.KINDS[kind]: raise SystemExit(f"{what}: one of its changes is to something a {kind.replace('_', ' ')} doesn't have.")
        if kind == 'fact' and k == 'key' and plain(v) not in ANS.FACT_KEYS: raise SystemExit(f"{what}: that isn't a fact About you keeps.")
        if isinstance(v, (dict, list)): raise SystemExit(f"{what}: {k.replace('_', ' ')} can't be read.")
        v = plain(v)
        approx.discard(k)
        if v is None: out[k] = None; continue
        if k in ANS.DATES.get(kind, ()):
            d = SAID.date(v, today())
            if not d: raise SystemExit(f"{what}: '{v}' isn't a date we can read. Give a year, or a month and a year.")
            v, about = d
            if kind == 'medication':
                if len(v) < 10: about = True
                v = SAID.last_day(v) if k == 'stop' else SAID.first_day(v)
            if about: approx.add(k)
        elif (kind, k) in ANS.CHOICES:
            c = ANS.choice(kind, k, v)
            if c is None: raise SystemExit(f"{what}: '{v}' isn't one of {', '.join(ANS.CHOICES[(kind, k)])}.")
            v = c
        elif kind == 'fact' and k == 'value':
            c = ANS.fact_value(fields.get('key'), v, v, today())
            if c is None: raise SystemExit(f"{what}: '{v}' can't be read.")
            v = c
        out[k] = v
    return out, approx


def in_order(kind, fields, what):
    if kind != 'medication': return
    start, stop, changed = fields.get('start'), fields.get('stop'), fields.get('changed')
    if start and stop and stop < start: raise SystemExit(f'{what}: the stop date is before the start.')
    if start and changed and changed < start: raise SystemExit(f'{what}: the change of dose is dated before the start.')
    if stop and changed and changed > stop: raise SystemExit(f'{what}: the change of dose is dated after the stop.')


def add(review_path, choices_path):
    r, ch = answer_file(review_path, 'a review answer'), answer_file(choices_path, 'a set of choices')
    ok = lambda p: isinstance(p, dict) and type(p.get('n')) is int and p.get('kind') in ANS.KINDS and isinstance(p.get('fields'), dict)
    if r.get('error') or not isinstance(r.get('proposals'), list) or not all(ok(p) for p in r['proposals']) or not isinstance(r.get('section'), str):
        raise SystemExit(f'{review_path} is not the review of an answer.')
    if not isinstance(ch.get('choices'), list): raise SystemExit(f'{choices_path} is not a set of choices.')
    L, props, picks, seen, unsettled = layer(), {p['n']: p for p in r['proposals']}, [], set(), []
    for c in ch['choices']:
        n = c.get('n') if isinstance(c, dict) else None
        if n not in props or n in seen: raise SystemExit('The choices name a proposal the review does not have, or name one twice.')
        seen.add(n)
        p, take, settle = props[n], bool(c.get('take')), c.get('settle')
        what = (p.get('says') or p['kind']).split(':')[0]
        if settle not in (None, 'said', 'on_file'): raise SystemExit(f"{what}: settle is 'said' or 'on_file'.")
        pick = dict(n=n, take=take)
        if take:
            edits, approx = cleaned(p['kind'], c.get('fields') or {}, p['fields'], p.get('approx') or [], what)
            f = {**p['fields'], **edits}
            if ANS.key(p['kind'], f) is None: raise SystemExit(f'{what}: the changes leave nothing that says what it is.')
            in_order(p['kind'], f, what)
            again = ANS.compare(dict(kind=p['kind'], fields=f, approx=sorted(approx), quote=p.get('quote')), L)   # as it stands now
            if edits: pick['fields'] = edits
            if edits or again['compare'] != p.get('compare'): pick.update(compare=again['compare'], approx=sorted(approx))
            if settle: pick['settle'] = settle
            if again['compare'] == 'disagrees' and not settle: unsettled.append({**again, 'n': n, 'section': p.get('section')})
        picks.append(pick)
    if unsettled:
        more = f' ({len(unsettled) - 1} more to settle.)' if len(unsettled) > 1 else ''
        raise ToSettle(f"{unsettled[0]['says']}. Settle it first: use what you said now, or keep what's on file.{more}", unsettled)
    seq = append(dict(kind='answer', section=r['section'], question=r.get('question'), text=r.get('text'), said=today(), proposals=r['proposals'],
                      dropped=r.get('dropped') or 0, not_found=r.get('not_found') or [], left_out=r.get('left_out') or [], choices=picks))
    return dict(added=sum(1 for c in picks if c['take']), seq=seq)


# ---------------------------------------------------------------- follow-up questions
def asked(L, kind, key, field):
    """The open question about that field, or the one a fact the exports gave would have: it may be filled with the person's own value."""
    q = FU.open_question(L, kind, key, field)
    if q is None and kind == 'fact' and field == 'value' and (L.on_file('fact', key) or {}).get('from', {}).get('value') == 'device':
        item = next((i for i in FU.CHECKLIST['fact'] if i['field'] == key), None)
        if item: q = {**item, 'entry': dict(kind='fact', key=key, name=ANS.FACT_LABELS[key]), 'field': 'value', 'section': 'about'}
    if q is None: raise SystemExit(NOT_OPEN)
    return q


def grid(L, q, value):
    """What a medicine did, a row for each symptom area: an answer whose proposals are the rows answered, and a close for each left out."""
    try: obj = json.loads(value)
    except (TypeError, ValueError): obj = None
    if not isinstance(obj, dict): raise SystemExit('The answer to a grid is {area: effect, ...}.')
    med, note, day = q['entry'], plain(obj.get('note')) if not isinstance(obj.get('note'), (dict, list)) else None, today()
    rows = {N.norm(a): a for a in q['rows']}
    given = {N.norm(k): v for k, v in obj.items() if k != 'note'}
    if any(k not in rows for k in given): raise SystemExit(NOT_OPEN)
    props, closes, words = [], [], []
    for k, area in rows.items():
        v = given.get(k)
        effect, own = (plain(v.get('effect')), plain(v.get('note'))) if isinstance(v, dict) else (plain(v), None)
        if not effect:
            closes.append(dict(kind='close', section='effects', entry=dict(kind='effect', key=f'{med["key"]}|{k}'), field='effect', how='skip', said=day)); continue
        c = ANS.choice('effect', 'effect', effect)
        if c is None: raise SystemExit(f"Choose one of: {', '.join(q['choices'])}.")
        x = ANS.compare(dict(kind='effect', fields=dict(treatment=med['name'], area=area, effect=c, note=own or note), approx=[], quote=effect), L)
        props.append({**x, 'n': len(props), 'section': 'effects'})
        words.append(f'{area}: {c}' + (f' ({own})' if own else ''))
    # the answer as words, as every other answer is kept: "Sueño: better; Energía: none. duermo de corrido"
    said_as = '; '.join(words) + (f'. {note}' if note and words else '')
    seq = append(dict(kind='answer', section='effects', question=q['question'], text=said_as or None, said=day, proposals=props, dropped=0, not_found=[],
                      choices=[dict(n=p['n'], take=True) for p in props]), *closes)
    return dict(filled='effect', seq=seq, added=len(props))


def fill(entry, field, value):
    kind, key, name = ref(entry)
    L = layer()
    q = asked(L, kind, key, field)
    if q['type'] == 'grid': return grid(L, q, value)
    if q['type'] == 'read': raise SystemExit('That one is answered in your own words and read: use --read with --entry.')
    text = plain(value)
    if not text: raise SystemExit("Write an answer, or choose I don't know or Skip.")
    if SAID.dont_know(text): return close(entry, field, 'unknown')
    about = False
    if q['type'] == 'date':
        d = SAID.date(text, today())
        if not d: raise NeedsDate(NOT_A_DATE)
        v, about = d
        if kind == 'medication':
            if len(v) < 10: about = True
            v = SAID.last_day(v) if field == 'stop' else SAID.first_day(v)
            have = (L.on_file(kind, key) or {'fields': {}})['fields']
            if field == 'stop' and have.get('start') and v < have['start']: raise SystemExit(f'That is before it was started ({have["start"]}).')
            if field == 'start' and have.get('stop') and v > have['stop']: raise SystemExit(f'That is after it was stopped ({have["stop"]}).')
    elif q['type'] == 'number':
        v = ANS.fact_value('height_cm', text, text, today())
        if v is None: raise SystemExit("That isn't a height we can read: give it in centimetres.")
    elif q['type'] == 'choice':
        v = ANS.choice(kind, field, text) if (kind, field) in ANS.CHOICES else ANS.fact_value(key, text, text, today()) if kind == 'fact' else None
        if v not in q['choices']: v = next((c for c in q['choices'] if Q.unaccented(c) == Q.unaccented(text)), None)
        if v is None: raise SystemExit(f"Choose one of: {', '.join(q['choices'])}.")
    else: v = text
    seq = append(dict(kind='fill', section=q['section'], entry=dict(kind=kind, key=key, **({'name': name} if name else {})), field=field, value=v,
                      approx=bool(about), text=text, said=today()))
    return dict(filled=field, seq=seq)


def close(entry, field, how):
    if how not in ('unknown', 'skip'): raise SystemExit('--how takes unknown or skip.')
    kind, key, _ = ref(entry)
    L, day = layer(), today()
    q = asked(L, kind, key, field)
    if q['type'] == 'grid':   # the whole grid: every row still open, and the question counts as answered
        entries = [dict(kind='answer', section='effects', question=q['question'], text=None, said=day, proposals=[], dropped=0, not_found=[], choices=[])]
        entries += [dict(kind='close', section='effects', entry=dict(kind='effect', key=f'{key}|{N.norm(a)}'), field='effect', how=how, said=day) for a in q['rows']]
    else: entries = [dict(kind='close', section=q['section'], entry=dict(kind=kind, key=key), field=field, how=how, said=day)]
    return dict(closed=field, seq=append(*entries))


def done(section_id):
    if not any(s['id'] == section_id for s in ANS.SECTIONS): raise SystemExit(f"'{section_id}' is not a section.")
    return dict(done=section_id, seq=append(dict(kind='done', section=section_id, said=today())))


def correct(entry, fields, withdraw):
    kind, key, _ = ref(entry)
    L = layer()
    at = L.flow.find(kind, key)
    if at is None: raise SystemExit("That isn't among what you told us.")
    e = L.flow.entries[(kind, at)]
    what = ANS.describe(kind, e['fields']).split(',')[0]
    if withdraw: return dict(corrected=at, seq=append(dict(kind='correct', entry=dict(kind=kind, key=at), withdraw=True, said=today())))
    try: edits = json.loads(fields)
    except (TypeError, ValueError): edits = None
    if not isinstance(edits, dict): raise SystemExit('--fields takes {field: value, ...}.')
    if any(k in ANS.IDENTITY[kind] and plain(v) != e['fields'].get(k) for k, v in edits.items()):
        raise SystemExit(f'{what}: to change what it is, remove it and add it again.')
    edits, approx = cleaned(kind, {k: v for k, v in edits.items() if k not in ANS.IDENTITY[kind]}, e['fields'], e['approx'], what)
    edits = {k: v for k, v in edits.items() if v != e['fields'].get(k) or (k in approx) != (k in e['approx'])}
    if not edits: raise SystemExit(f'{what}: nothing was changed.')
    in_order(kind, {**e['fields'], **edits}, what)
    return dict(corrected=at, seq=append(dict(kind='correct', entry=dict(kind=kind, key=at), fields=edits, approx=sorted(k for k in approx if k in edits), said=today())))


def rebuild():
    if not os.path.exists(VAULT): raise SystemExit(f'There is no vault at {VAULT}: build it first.')
    A.run(*REBUILD)
    return dict(rebuilt=built_seq())


# ---------------------------------------------------------------- the command line
VALUED = ('--section', '--text', '--question', '--entry', '--reading', '--review', '--choices', '--field', '--value', '--how', '--fields')


def parse(argv):
    """(the value given after each flag that takes one, the other words). A value is whatever follows its flag, also when it looks
    like one of the command's own words: a person may answer "--json"."""
    given, rest, i = {}, [], 0
    while i < len(argv):
        if argv[i] in VALUED:
            if i + 1 >= len(argv): raise SystemExit(f'{argv[i]} needs a value.')
            given[argv[i]] = argv[i + 1]; i += 2
        else: rest.append(argv[i]); i += 1
    return given, rest


def as_json():
    try: return '--json' in parse(sys.argv[1:])[1]
    except SystemExit: return '--json' in sys.argv


def main():
    given, rest = parse(sys.argv[1:])
    acts = [a for a in rest if a in ACTIONS]
    withdraw = '--withdraw' in rest
    if len(acts) != 1 or any(a not in ACTIONS and a not in ('--json', '--withdraw') for a in rest): raise SystemExit(__doc__)
    act = acts[0]
    def need(*flags, optional=()):
        if any(f not in flags + tuple(optional) for f in given): raise SystemExit(__doc__)
        return [given.get(f) for f in flags + tuple(optional)]
    if act != '--correct' and withdraw: raise SystemExit(__doc__)
    if act == '--state': need(); out = state()
    elif act == '--read':
        section, text, question, entry, saved = need('--section', '--text', optional=('--question', '--entry', '--reading'))
        if not section or not text: raise SystemExit(__doc__)
        out = read(section, text, plain(question), entry, saved)
    elif act == '--add':
        review, choices = need('--review', '--choices')
        if not review or not choices: raise SystemExit(__doc__)
        out = add(review, choices)
    elif act == '--fill':
        entry, field, value = need('--entry', '--field', '--value')
        if not entry or not field or value is None: raise SystemExit(__doc__)
        out = fill(entry, field, value)
    elif act == '--close':
        entry, field, how = need('--entry', '--field', '--how')
        if not entry or not field or not how: raise SystemExit(__doc__)
        out = close(entry, field, how)
    elif act == '--done':
        section, = need('--section')
        if not section: raise SystemExit(__doc__)
        out = done(section)
    elif act == '--correct':
        entry, fields = need('--entry', optional=('--fields',))
        if not entry or (fields is None) == (not withdraw): raise SystemExit(__doc__)
        out = correct(entry, fields, withdraw)
    else:
        need(); out = rebuild()
    print(json.dumps(out, ensure_ascii=False, indent=None if as_json() else 1))


if __name__ == '__main__':
    # the app stops a read that takes too long, and the answer says so. Every other form either writes one file whole or runs a rebuild
    # that the next one repeats, so a stop leaves nothing half done
    def stop(*a): raise Stopped('Stopped before your answer was read.' if '--read' in parse(sys.argv[1:])[1] else 'Stopped.')
    signal.signal(signal.SIGTERM, stop)
    try: main()
    except SystemExit as e:
        if not as_json() or e.code is None or isinstance(e.code, int): raise
        err = dict(error=str(e.code))
        if isinstance(e, NeedsDate): err.update(needs='date')
        if isinstance(e, ToSettle): err.update(settle=e.proposals)
        print(json.dumps(err, ensure_ascii=False)); sys.exit(1)
    except Exception as e:
        if not as_json(): raise
        import traceback; traceback.print_exc()
        print(json.dumps(dict(error=f'{type(e).__name__}: {e}'), ensure_ascii=False)); sys.exit(1)

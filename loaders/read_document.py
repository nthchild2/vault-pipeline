#!/usr/bin/env python3
"""Read one medical document, a PDF or a photo, and show what it would add to the record. Nothing is written to the vault or the record.

  python3 -I loaders/read_document.py <file> --review [--date YYYY-MM-DD] [--reading reading.json] [--json]

The file is a PDF or a photo (JPEG, PNG or HEIC). Its text is the PDF's own or, for a photo or a PDF with almost no text of its own (a
scan), what Apple's text recognition finds in it (pipeline/tools/pdfocr and ocrbin, built from their .swift files when they are missing or
older). A PDF in which the lab reader finds results (loaders/add_lab_report.py) is a lab report: it is not read here, and is added from
there. Any other document is read by the reader (pipeline/read/readers.py: Apple's on-device model, or the file VAULT_READER=fixed:<path>
names), in parts of at most 3,000 characters. Each thing it proposes carries the words of the document it comes from: one whose words
aren't in the text is left out and counted, and one read twice is shown once. Findings, recommendations and notes are kept with the
document as they are. Medications, conditions, procedures, vitals and ordered tests are compared with the vault as it stood on the
document's date, and listed by what they change: Medications, Conditions, Surgeries and procedures, Vitals, Ordered (not registered), and
last To settle, where the document and the record say different things about the same time.

The date is the document's own, as the reader found it (a date read as DD/MM/YYYY is turned around); give --date when it has none, or to
replace it. It is the date of every proposal that gives none. --reading names a file for the reading: when it is there it is used and the
model isn't run again (as when a date is chosen after a first review that had none); otherwise the reading is saved there.

A document already added (record/confirmed.json), under any name, by its bytes or by its text, is reported as known, with the name it was
added under, and what was left out of it then is not proposed again.

With --json, stdout is one JSON object and nothing else (for the app): the review; {"lab": true, "name": ...} for a lab report; on failure
{"error": ...} and exit code 1, with "needs": "date" and what was read ("doc", "proposals" and "kept", not compared) when only the date is
missing. The folders come from VAULT_HOME and VAULT_RECORD as for every other script.
"""
import os, re, sys, json, math, shutil, signal, tempfile, subprocess, importlib.util, unicodedata
from datetime import date as Date

CODE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _load(rel):
    """One of the pipeline's modules, by its path: scripts run with -I, so their folders are not on sys.path."""
    path = os.path.join(CODE, rel)
    spec = importlib.util.spec_from_file_location(os.path.splitext(os.path.basename(path))[0], path)
    m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
    return m


O, A = _load('pipeline/originals.py'), _load('loaders/adding.py')
Q, R, CMP, C = (_load(f'pipeline/read/{m}.py') for m in ('quotes', 'readers', 'compare', 'confirmed'))
HOME, PIPE, REC = O.HOME, O.PIPE, O.REC
DOCS = O.source('documents') or HOME   # where the person's documents are kept: sources.json's documents folder, or the originals themselves
VAULT = os.path.join(O.ME, 'health.sqlite')
TOOLS = os.path.join(CODE, 'pipeline', 'tools')
SWIFTC = 'swiftc'

PHOTOS = ('.jpg', '.jpeg', '.png', '.heic')
DOC_KINDS = ('clinical note', 'prescription', 'imaging report', 'procedure report', 'lab report', 'other')
GROUPS = ('medication', 'condition', 'procedure', 'vital', 'order')   # in the order the review lists them; To settle comes last
TITLES = dict(medication='Medications', condition='Conditions', procedure='Surgeries and procedures', vital='Vitals', order='Ordered, not registered')
KEPT = ('finding', 'recommendation', 'note')   # kept with the document as read, never compared
FIELDS = dict(medication=('name', 'dose', 'how_often', 'start', 'stop'), condition=('name', 'status', 'since'),
              procedure=('name', 'date', 'by', 'where'), vital=('time', 'systolic', 'diastolic', 'pulse', 'temp_c', 'weight_kg', 'height_cm'),
              order=('test', 'by', 'date'), **{k: ('text',) for k in KEPT})
SNAKE = dict(howOften='how_often', tempC='temp_c', weightKg='weight_kg', heightCm='height_cm', place='where')   # the reader's keys
DEFAULT = dict(medication='start', condition='since', procedure='date', vital='time', order='date')   # the date that is the document's when not given
WHAT = dict(medication=('name',), condition=('name',), procedure=('name',), order=('test',),
            vital=('systolic', 'diastolic', 'pulse', 'temp_c', 'weight_kg', 'height_cm'))   # without one of these a proposal says nothing to compare
WHOLE = ('systolic', 'diastolic', 'pulse')
STATUS = ('active', 'being looked into', 'past')
NO_DATE = 'The document does not say its date. Choose one.'


class NoDate(SystemExit):
    """The review stops for a date; what was read so far goes with the error."""
    def __init__(self, answer):
        super().__init__(NO_DATE); self.answer = answer


# ---------------------------------------------------------------- the document's text
def tool(binary, source):
    """A Swift tool in pipeline/tools, built from its source first when it is missing or older, as readers.py builds the reader."""
    b, s = os.path.join(TOOLS, binary), os.path.join(TOOLS, source)
    if os.path.exists(s) and (not os.path.exists(b) or os.path.getmtime(s) > os.path.getmtime(b)):
        new = f'{b}.{os.getpid()}'   # built beside it, then put in place: a run at the same time never finds half a binary
        try: r = subprocess.run([SWIFTC, '-O', s, '-o', new], capture_output=True, text=True)
        except OSError as e:
            raise SystemExit(f"Text recognition needs the Swift compiler ({SWIFTC}), which couldn't be run ({e.strerror or e}): install Xcode or its command line tools.")
        if r.returncode:
            if os.path.exists(new): os.remove(new)
            raise SystemExit(f'{source} could not be built: ' + (r.stderr.strip().splitlines() or ['no message'])[-1])
        os.replace(new, b)
    if not os.path.exists(b): raise SystemExit(f'Text recognition is missing: neither {b} nor {s} is here.')
    return b


def non_space(text):
    """The characters of the text that aren't spaces, without the page marks the readers add."""
    return len(re.sub(r'--- page \d+ ---|\s', '', text or ''))


def ocr_pdf(pdf, name):
    """A scanned PDF's text, page by page, as pdfocr reads it."""
    r = subprocess.run([tool('pdfocr', 'pdfocr.swift'), pdf], capture_output=True, text=True)
    if r.returncode: raise SystemExit(f'The text of {name} could not be recognised: {(r.stderr or r.stdout).strip()[:300]}')
    return '\n'.join(l for l in r.stdout.splitlines() if not l.startswith('=== ') and l != 'could not open') + '\n'


def ocr_photo(photo, name, tmp):
    """A photo's text as ocrbin reads it, one line per line it found. A HEIC photo is made a JPEG first."""
    ext = os.path.splitext(photo)[1].lower()
    img = os.path.join(tmp, 'photo.jpg' if ext == '.heic' else 'photo' + ext)   # a plain name, so its line in ocrbin's answer is known
    if ext == '.heic':
        r = subprocess.run(['sips', '-s', 'format', 'jpeg', photo, '--out', img], capture_output=True, text=True)
        if r.returncode or not os.path.exists(img): raise SystemExit(f'{name} could not be made a JPEG to read it: {(r.stderr or r.stdout).strip()[:300]}')
    else: shutil.copy(photo, img)
    r = subprocess.run([tool('ocrbin', 'ocr.swift'), img], capture_output=True, text=True)
    head = os.path.basename(img) + ' | '   # ocrbin prints "<name> | <lines joined by ' ¦ '>", or "<path> |ERR"
    if r.returncode or not r.stdout.startswith(head): raise SystemExit(f'{name} could not be opened as a picture.')
    return '--- page 1 ---\n' + r.stdout[len(head):].rstrip('\n').replace(' ¦ ', '\n') + '\n'


def text_of(path, name, tmp):
    """(text, pages, text_source): a PDF's own text, or what text recognition reads in a photo or a PDF with almost none of its own."""
    if not path.lower().endswith('.pdf'):
        text, pages, source = ocr_photo(path, name, tmp), 1, 'ocr'
    else:
        text, pages = A.pdf_text(path, tmp); source = 'pdf'
        if non_space(text) < 100:   # a scan
            seen = ocr_pdf(path, name)
            if non_space(seen) > non_space(text): text, source = seen, 'ocr'
    if not non_space(text): raise SystemExit(f'{name} has no text that could be read.')
    return text, pages, source


def is_lab_report(pdf):
    """True when the lab reader finds results in the PDF: add_lab_report.py's own review, for this person, with no date given."""
    env = {k: v for k, v in os.environ.items() if k != 'VAULT_RECORD'}
    env['VAULT_HOME'] = O.ME
    try: j = json.loads(A.run('loaders/add_lab_report.py', pdf, '--json', env=env, stdout=subprocess.PIPE))
    except (SystemExit, ValueError): return False   # it refused the PDF: not a lab report, or not one it can read
    return bool(isinstance(j, dict) and j.get('read'))


def known(path, text):
    """The entry of record/confirmed.json this document repeats under any name, by the bytes of its kept original or the text saved for
    it, or None."""
    h, flat = A.sha(path), Q.squash(text)
    for e in C.load(REC).get('documents') or []:
        f = e.get('file') or ''
        o = os.path.join(DOCS, f)
        if os.path.isfile(o) and A.sha(o) == h: return e
        for d in ('txt', 'ocr'):
            t = os.path.join(PIPE, d, f + '.txt')
            if os.path.isfile(t):
                with open(t, encoding='utf-8', errors='replace') as fh:
                    if Q.squash(fh.read()) == flat: return e
    return None


# ---------------------------------------------------------------- the reading
def reading_of(text, saved):
    """The reading: the one saved at `saved` when it is there, else the reader's, saved there when a path is given."""
    if saved and os.path.exists(saved):
        try:
            with open(saved, encoding='utf-8') as f: a = json.load(f)
        except ValueError: a = None
        fresh = False
    else: a, fresh = R.read(R.chunks(text)), True
    if not isinstance(a, dict) or not isinstance(a.get('chunks'), list):
        raise SystemExit('The reader gave no reading of the document.' if fresh else f'{saved} is not a reading.')
    if not a.get('available', True): raise SystemExit(R.UNAVAILABLE.format(a.get('reason')))
    if fresh and saved: A.write(os.path.abspath(saved), json.dumps(a, ensure_ascii=False, indent=1))
    return a


def plain(v):
    """A text field: trimmed, or None when it's empty."""
    if v is None or isinstance(v, (dict, list)): return None
    return str(v).strip() or None


def when(v, partial=False, clock=False):
    """A date as the record writes it, YYYY-MM-DD, or None when it won't parse. DD/MM/YYYY is turned around. With partial, YYYY and
    YYYY-MM (and MM/YYYY) are dates too, as the record keeps a surgery's year or since when a condition is known; with clock, a time of day
    after the date is kept ('YYYY-MM-DD HH:MM')."""
    s = plain(v) or ''
    m = re.fullmatch(r'(\d{1,2})[/.-](\d{1,2})[/.-](\d{4})', s)
    if m: s = f'{m[3]}-{int(m[2]):02d}-{int(m[1]):02d}'
    m = re.fullmatch(r'(\d{4}-\d{2}-\d{2})(?:[T ](\d{2}:\d{2}(?::\d{2})?))?', s)
    if m:
        try: Date.fromisoformat(m[1])
        except ValueError: return None
        return f'{m[1]} {m[2]}' if clock and m[2] else m[1]
    if partial:
        m = re.fullmatch(r'(\d{1,2})/(\d{4})', s)
        if m: s = f'{m[2]}-{int(m[1]):02d}'
        m = re.fullmatch(r'((?:19|20)\d\d)(?:-(\d{2}))?', s)
        if m and (m[2] is None or 1 <= int(m[2]) <= 12): return s
    return None


def number(v, whole):
    """A measurement as a number (a whole one for blood pressure and pulse), or None."""
    if isinstance(v, bool): return None
    try: x = float(str(v).replace(',', '.')) if isinstance(v, str) else float(v)
    except (TypeError, ValueError): return None
    if not math.isfinite(x): return None
    return int(round(x)) if whole else x


def field(kind, key, v):
    """One field of a proposal in the record's form: a date (a surgery's or a condition's may be a year or a month; a vital's may carry a
    time), a number for a measurement, a condition's status as one of the three, or trimmed text."""
    if key in ('start', 'stop', 'date', 'since', 'time'):
        return when(v, partial=(kind, key) in (('procedure', 'date'), ('condition', 'since')), clock=key == 'time')
    if key in WHAT['vital']: return number(v, key in WHOLE)
    v = plain(v)
    if key == 'status': return v.lower() if v and v.lower() in STATUS else None
    return v


def line_of(raw):
    """One thing the reader proposed, as {kind, fields, quote}: its kind one of the eight (anything else a note), its fields the kind's own
    in snake_case. A proposal without what it is about (a medication without a name, a vital without a value) is a note: it is kept with
    the document, and nothing is compared or added for it."""
    kind = (plain(raw.get('kind')) or '').lower()
    if kind not in FIELDS: kind = 'note'
    got = {SNAKE.get(k, k): v for k, v in raw.items()}
    if kind == 'vital': got['time'] = got.get('time') or got.get('date')   # the reader gives a vital's time as its date
    if kind == 'order': got['test'] = got.get('test') or got.get('name')
    quote = plain(raw.get('quote'))
    fields = {k: field(kind, k, got.get(k)) for k in FIELDS[kind]}
    if kind in WHAT and all(fields[k] is None for k in WHAT[kind]): kind = 'note'
    if kind in KEPT: fields = dict(text=plain(got.get('text')) or quote)
    return dict(kind=kind, fields=fields, quote=quote)


def doc_of(ok):
    """The document's details: for each, the first value a part gives (a kind the reader isn't asked for is 'other')."""
    docs = [c.get('doc') if isinstance(c.get('doc'), dict) else {} for c in ok]
    first = lambda xs: next((x for x in xs if x), None)
    kinds = [k.lower() for k in (plain(d.get('kind')) for d in docs) if k]
    return dict(kind=first(k for k in kinds if k in DOC_KINDS) or ('other' if kinds else None), date=first(when(d.get('date')) for d in docs),
                **{k: first(plain(d.get(k)) for d in docs) for k in ('issuer', 'author', 'title')})


# ---------------------------------------------------------------- the review
def review(path, day=None, saved=None):
    """The review answer for the document at path, or {"lab": true, "name": ...} for a lab report. Raises NoDate when neither the
    document nor `day` gives a date."""
    name = unicodedata.normalize('NFC', os.path.basename(path))
    tmp = tempfile.mkdtemp(prefix='read-document-')
    try:
        text, pages, source = text_of(path, name, tmp)
        if source == 'pdf' and is_lab_report(path): return dict(lab=True, name=name)   # the lab reader reads a PDF's own text only, never a scan's
        if not os.path.exists(VAULT): raise SystemExit(f'There is no vault at {VAULT} to compare the document with: build it first.')
        before = known(path, text)
        a = reading_of(text, saved)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)

    parts = a['chunks']
    ok = [c for c in parts if isinstance(c, dict) and c.get('ok')]
    doc = doc_of(ok)
    if day: doc['date'] = day
    # what was read, in reading order: once each, only what the text says, and not what was left out when this document was added before
    lines, seen = [], set()
    for c in ok:
        for raw in c.get('proposals') or []:
            if not isinstance(raw, dict): continue
            x = line_of(raw); k = (x['kind'], Q.squash(x['quote']))
            if k not in seen: seen.add(k); lines.append(x)
    there = [x for x in lines if Q.found(x['quote'], text)]
    left = set()
    if before:
        took = {p.get('n') for p in C.taken(before)}
        left = {(p.get('kind'), Q.squash(p.get('quote'))) for p in before.get('proposals') or [] if p.get('n') not in took}
    shown = [x for x in there if x['kind'] in KEPT or (x['kind'], Q.squash(x['quote'])) not in left]
    for n, x in enumerate(shown):
        x['n'] = n
        if x['kind'] in GROUPS and x['fields'][DEFAULT[x['kind']]] is None: x['fields'][DEFAULT[x['kind']]] = doc['date']
    numbered = lambda x: dict(n=x['n'], kind=x['kind'], fields=x['fields'], quote=x['quote'])
    kept = [dict(numbered(x), says=x['fields']['text']) for x in shown if x['kind'] in KEPT]
    proposals = [numbered(x) for x in shown if x['kind'] in GROUPS]
    if not doc['date']: raise NoDate(dict(doc=doc, proposals=proposals, kept=kept))

    with CMP.OnFile(VAULT) as on: proposals = [CMP.compare(p, doc['date'], on) for p in proposals]
    proposals.sort(key=lambda p: (p['compare'] == 'disagrees', GROUPS.index(p['kind']), p['n']))
    return dict(name=name, pages=pages, chars=non_space(text), text_source=source, doc=doc, proposals=proposals, kept=kept,
                dropped=len(lines) - len(there), unread=dict(parts=len(parts) - len(ok), of=len(parts)), known=before is not None,
                same_as=before.get('file') if before else None, left_out_before=len(there) - len(shown))


def show(r):
    """The review, for a person reading it in a terminal."""
    d = r['doc']
    print(f"{r['name']}: {r['pages']} page(s), {'its own text' if r['text_source'] == 'pdf' else 'text recognised in it'} ({r['chars']} characters)"
          + (f" (already in the vault as {r['same_as']})" if r['known'] else ''))
    print(' · '.join(str(d[k]) for k in ('kind', 'date', 'author', 'issuer', 'title') if d.get(k)))
    for title, ps in [(TITLES[g], [p for p in r['proposals'] if p['kind'] == g and p['compare'] != 'disagrees']) for g in GROUPS] + \
                     [('To settle', [p for p in r['proposals'] if p['compare'] == 'disagrees'])]:
        if not ps: continue
        print(f'\n{title}')
        for p in ps: print(f"  {p['n']:>2} {p['compare']:<9} {p['says']}\n               \"{p['quote']}\"")
    k = len(r['kept'])
    if k: print(f"\n{k} more line{'s were' if k != 1 else ' was'} read but not used (notes and findings):\n" + '\n'.join(f"  {x['kind']}: {x['says']}" for x in r['kept']))
    if r['dropped']: print(f"{r['dropped']} thing(s) read weren't found in the document's text and were left out.")
    if r['left_out_before']: print(f"{r['left_out_before']} thing(s) left out when this document was added before are not proposed again.")
    if r['unread']['parts']: print(f"{r['unread']['parts']} of {r['unread']['of']} parts could not be read.")
    print('\nNothing was changed.')


def option(args, flag):
    """The value given after flag, taken out of args, or None."""
    if flag not in args: return None
    i = args.index(flag)
    if i + 1 >= len(args): raise SystemExit(f'{flag} needs a value.')
    v = args[i + 1]; del args[i:i + 2]
    return v


def main():
    args = sys.argv[1:]
    as_json, reviewing = '--json' in args, '--review' in args
    args = [a for a in args if a not in ('--json', '--review')]
    day, saved = option(args, '--date'), option(args, '--reading')
    if day is not None and when(day) != day: raise SystemExit('--date takes YYYY-MM-DD')
    if not reviewing or len(args) != 1: raise SystemExit(__doc__)
    path = os.path.abspath(args[0]); name = unicodedata.normalize('NFC', os.path.basename(path))
    if not path.lower().endswith(('.pdf',) + PHOTOS): raise SystemExit(f'{name}: only PDFs and photos (JPEG, PNG, HEIC) can be read.')
    if not os.path.isfile(path): raise SystemExit(f'{name}: there is no such file.')
    try: r = review(path, day, saved)
    except NoDate as e:
        if as_json: raise
        print(f"{name}: {' · '.join(str(v) for v in e.answer['doc'].values() if v)}")
        for p in e.answer['proposals'] + e.answer['kept']: print(f"  {p['n']:>2} {p['kind']:<14} \"{p['quote']}\"")
        raise SystemExit(f'{NO_DATE} Give it with --date YYYY-MM-DD.') from None
    if as_json: print(json.dumps(r, ensure_ascii=False))
    elif r.get('lab'): print(f'{name} is a lab report: add it with loaders/add_lab_report.py.')
    else: show(r)


if __name__ == '__main__':
    # the app stops a review that takes too long: the temporary folder goes, and the answer says so
    signal.signal(signal.SIGTERM, lambda *a: sys.exit('Stopped before the document was read.'))
    try: main()
    except SystemExit as e:
        if '--json' not in sys.argv or e.code is None or isinstance(e.code, int): raise
        err = dict(error=str(e.code))
        if isinstance(e, NoDate): err.update(needs='date', **e.answer)
        print(json.dumps(err, ensure_ascii=False)); sys.exit(1)
    except Exception as e:
        if '--json' not in sys.argv: raise
        import traceback; traceback.print_exc()
        print(json.dumps(dict(error=f'{type(e).__name__}: {e}'), ensure_ascii=False)); sys.exit(1)

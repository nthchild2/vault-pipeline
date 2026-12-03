#!/usr/bin/env python3
"""Read one medical document, a PDF or a photo, show what it would add to the record, and add what the person chose from it.

  python3 -I loaders/read_document.py <file> --review [--date YYYY-MM-DD] [--reading reading.json] [--json]       nothing changes
  python3 -I loaders/read_document.py <file> --add --review review.json --choices choices.json [--json]
  python3 -I loaders/read_document.py --clear-order "<test>" --date YYYY-MM-DD [--json]

The file is a PDF or a photo (JPEG, PNG or HEIC). Its text is the PDF's own or, for a photo or a PDF with almost no text of its own (a
scan), what Apple's text recognition finds in it (pipeline/tools/pdfocr and ocrbin, built from their .swift files when they are missing or
older); recognition that fails is tried once more, then said with its reason, never as no text. A PDF in which the lab reader
(loaders/add_lab_report.py, given today's date when the report doesn't say when its sample was taken) reads 3 or more results, or reads
any and whose text has a lab report's heading or column ("valores de referencia", "toma de muestra", ...), is a lab report: it is not
read here, and is added from there. Any other document is read by the reader
(pipeline/read/readers.py: Apple's on-device model, or the file VAULT_READER=fixed:<path> names), in parts of at most 3,000 characters.
Each thing it proposes carries the words of the document it comes from: one whose words aren't in the text is left out and counted, and
one read twice is shown once. What its words don't write is not taken: a date (a medication's start falls back to the document's date;
its stop, a condition's since and a procedure's date become none), a dose without a number in them (the medication stays), a vital's
value (a vital left with none is left out and counted). A vital of more than one kind (a blood pressure and a weight) is one proposal for
each kind. A condition an imaging report quotes from what it saw (under "Hallazgos" or "Descripción", before an "Impresión" or
"Conclusión") is a finding. Findings, recommendations and notes are kept with the document as they are. Medications, conditions,
procedures, vitals and ordered tests are compared with the vault as it stood on the document's date, and listed by what they change:
Medications, Conditions, Surgeries and procedures, Vitals, Ordered (not registered), and last To settle, where the document and the record
say different things about the same time. A part the model couldn't read is counted; when it read none, the review stops with the reason.
A photo the reader takes for a lab report carries a note: lab values are added from the report's PDF.

The date is the document's own, as the reader found it (a date read as DD/MM/YYYY is turned around); give --date when it has none, or to
replace it. It is the date of every proposal that gives none, but a procedure's: a procedure keeps no date unless the document is a
procedure report. --reading names a file for the reading: when it is there it is used and the model isn't run again (as when a date is
chosen after a first review that had none); otherwise the reading is saved there.

A document already in the vault, under any name, is reported as known, with the name it is kept under: one with the bytes of an original
listed in pipeline/docs_unique.json or added by this command (record/confirmed.json), or the text saved for one in pipeline/txt, txt2 or
ocr, or the bytes of any other original (a paper photo's folder among them) or of an archived one (originals/archive/manifest.json gives
its size and sha256; sizes are compared first). For one added by this command, what was left out of it then is not proposed again. A file
among the originals that can't be sized or read (a link to nothing, one no one may read) is skipped, and the review says how many were.

--add adds the document with what the person chose, so the model isn't run again: review.json is the review's --json answer, and
choices.json gives the document's details ("doc", its date among them) and the proposals taken ("choices": each one's "n", "take", any
"fields" edited, and "settle", document or on_file, for one the record disagrees with; one settled as on_file changes nothing, whatever it
says). A proposal not listed is not taken, and the edits of one not taken are dropped. A proposal taken whose fields were edited is
compared with the vault again with them, so its entry says what the edit says. The add is refused for a document already in the vault
(checked again on the file itself), without a date or with a date other than the review's (review it again then), with a disagreement
taken and not settled (one an edit made among them: the answer then carries those proposals, compared again, as "settle"), with a
medication that stops before it starts, or when another file of the same name is in the vault (the documents folder, the other originals,
an archive); the refusal is a sentence for the person. The file is kept under its
own name in the documents folder (sources.json's documents, or the originals), its text saved in pipeline/txt (pipeline/ocr when it was
recognised), and it joins pipeline/docs_unique.json; its entry in record/confirmed.json holds the document's details, what was read and
compared, the choices, the text's source, today's date and the file's sha256. Then build2.py and the record, docfacts, kept, sources
and search stages of build_db.py run again. If any step fails, or the add is stopped, every change is undone and the steps that ran are
run again, so the vault matches the record as it was.

--clear-order marks an order the vault shows as open (ordered, not registered) as no longer waiting for a result, in
record/confirmed.json, and runs the record, sources and search stages again, undone the same way if they fail.

With --json, stdout is one JSON object and nothing else (for the app): the review; {"lab": true, "name": ...} for a lab report;
{"added": <proposals taken>, "file": <name>} for an add; {"cleared": <test>} for an order cleared; on failure {"error": ...} and exit code
1, with "needs": "date" and what was read ("doc", "proposals" and "kept", not compared) when only the review's date is missing, and with
"settle" (each proposal's n, kind, fields, quote, compare, on_file and says) when an add is refused for disagreements to settle. The
folders come from VAULT_HOME and VAULT_RECORD as for every other script.
"""
import os, re, sys, json, math, time, shutil, signal, sqlite3, tempfile, subprocess, importlib.util, unicodedata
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
CONFIRMED, LISTED = os.path.join(REC, C.FILE), os.path.join(PIPE, 'docs_unique.json')
ADD_STEPS = [('pipeline/build2.py',), ('loaders/build_db.py', 'record', 'docfacts', 'kept', 'sources', 'fts')]   # the rebuild after an add, in order
CLEAR_STEPS = [('loaders/build_db.py', 'record', 'sources', 'fts')]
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
DEFAULT = dict(medication='start', condition='since', vital='time', order='date')   # the date that is the document's when not given
# (a procedure's is the document's only in a procedure report, where the procedure is the visit: one from history keeps no date)
IN_QUOTE = dict(medication=('start', 'stop'), condition=('since',), procedure=('date',))   # the dates kept only when the quote writes them
MEASURES = (('systolic', 'diastolic'), ('pulse',), ('temp_c',), ('weight_kg',), ('height_cm',))   # a vital proposal for each, compared on its own
WHAT = dict(medication=('name',), condition=('name',), procedure=('name',), order=('test',),
            vital=('systolic', 'diastolic', 'pulse', 'temp_c', 'weight_kg', 'height_cm'))   # without one of these a proposal says nothing to compare
WHOLE = ('systolic', 'diastolic', 'pulse')
STATUS = ('active', 'being looked into', 'past')
NO_DATE = 'The document does not say its date. Choose one.'
SAVED = ('txt', 'txt2', 'ocr')   # the folders in pipeline/ where documents' texts are saved, as <file>.txt
ARCHIVED = os.path.join(HOME, 'archive', 'manifest.json')   # the originals kept in zips, each with its size and sha256 (loaders/archive.py)
# a lab report's own headings and columns, accents and case ignored. Never "referencia" alone: in a clinical note it is also a referral
LAB_MARKS = ('valores de referencia', 'intervalo de referencia', 'rango de referencia', 'toma de muestra', 'fecha toma')
LAB_PHOTO = "This looks like a photo of a lab report: lab values are added from the report's PDF, on Labs."
UNREADABLE = lambda n: f"{n} file{'s' if n != 1 else ''} under the originals couldn't be read, so this document may be in the vault already."
# an imaging report's headings: what it saw (a condition quoted there is a finding), then what it concludes
SEEN, CONCLUDED = ('hallazgos', 'descripcion'), ('impresion diagnostica', 'impresion', 'conclusiones', 'conclusion')
HEADING = re.compile(r'^(%s)\b|\b(%s)\s*:' % (('|'.join(SEEN + CONCLUDED),) * 2))


class NoDate(SystemExit):
    """The review stops for a date; what was read so far goes with the error."""
    def __init__(self, answer):
        super().__init__(NO_DATE); self.answer = answer


class ToSettle(SystemExit):
    """The add stops for a disagreement taken and not settled (one an edit made, as well as one the review showed): the proposals, as
    compared again, go with the error, so that the app can move them to To settle."""
    def __init__(self, message, proposals):
        super().__init__(message); self.proposals = proposals


class Stopped(SystemExit):
    """The review was stopped (SIGTERM, as the app stops one that takes too long). Never taken for a step's own refusal."""


# ---------------------------------------------------------------- the document's text
def tool(binary, source):
    """A Swift tool in pipeline/tools, built from its source first when it is missing or older, as readers.py builds the reader. It is
    built under its own name in a folder of its own beside it, then put in place: a run at the same time never finds half a binary, and
    every build of it, in any copy of the code, is the same binary signed as <binary>. macOS keeps the models Vision compiles for a tool
    the first time it runs (about 40 s) in ~/Library/Caches/<binary>, for one signature at a time: a build signed under another name (as
    '<binary>.<pid>' was) compiles them again, and two such builds running at once can make the text recognition fail."""
    b, s = os.path.join(TOOLS, binary), os.path.join(TOOLS, source)
    if os.path.exists(s) and (not os.path.exists(b) or os.path.getmtime(s) > os.path.getmtime(b)):
        folder = tempfile.mkdtemp(prefix=f'.{binary}.', dir=TOOLS)
        try:
            new = os.path.join(folder, binary)
            try: r = subprocess.run([SWIFTC, '-O', s, '-o', new], capture_output=True, text=True)
            except OSError as e:
                raise SystemExit(f"Text recognition needs the Swift compiler ({SWIFTC}), which couldn't be run ({e.strerror or e}): install Xcode or its command line tools.")
            if r.returncode: raise SystemExit(f'{source} could not be built: ' + (r.stderr.strip().splitlines() or ['no message'])[-1])
            os.replace(new, b)
        finally: shutil.rmtree(folder, ignore_errors=True)
    if not os.path.exists(b): raise SystemExit(f'Text recognition is missing: neither {b} nor {s} is here.')
    return b


def recognised(name, run, failed, empty=lambda r: False):
    """run()'s answer, tried once more when failed(answer) gives the reason the text recognition failed, or when empty(answer) (as either
    can happen while macOS compiles its models, or another build compiles them at the same time); still failing, the reason is said,
    never taken for no text. A failure followed by an empty retry is still that failure (the first reason is kept), not a picture with
    no text. Empty twice with no reason is the answer: a picture with no text in it."""
    first = None
    for again in (False, True):
        r = run(); why = failed(r)
        if not why and (not empty(r) or (again and not first)): return r
        first = first or why
        if not again: time.sleep(1)
    raise SystemExit(f"The text of {name} could not be recognised: {(why or first).strip().rstrip('.')[:300]}.")


def non_space(text):
    """The characters of the text that aren't spaces, without the page marks the readers add."""
    return len(re.sub(r'--- page \d+ ---|\s', '', text or ''))


def ocr_pdf(pdf, name):
    """A scanned PDF's text, page by page, as pdfocr reads it (its exit code is 1, with the reason, when the recognition fails)."""
    ocr = tool('pdfocr', 'pdfocr.swift')
    r = recognised(name, lambda: subprocess.run([ocr, pdf], capture_output=True, text=True), lambda r: r.returncode and ((r.stderr or r.stdout).strip() or 'no reason given'))
    return '\n'.join(l for l in r.stdout.splitlines() if not l.startswith('=== ') and l != 'could not open') + '\n'


def ocr_photo(photo, name, tmp):
    """A photo's text as ocrbin reads it, one line per line it found. A HEIC photo is made a JPEG first."""
    ext = os.path.splitext(photo)[1].lower()
    img = os.path.join(tmp, 'photo.jpg' if ext == '.heic' else 'photo' + ext)   # a plain name, so its line in ocrbin's answer is known
    if ext == '.heic':
        r = subprocess.run(['sips', '-s', 'format', 'jpeg', photo, '--out', img], capture_output=True, text=True)
        if r.returncode or not os.path.exists(img): raise SystemExit(f'{name} could not be made a JPEG to read it: {(r.stderr or r.stdout).strip()[:300]}')
    else: shutil.copy(photo, img)
    # ocrbin prints "<name> | <lines joined by ' ¦ '>"; "<path> |ERR" for a file that isn't a picture, and "<path> |ERR <the error>" when
    # the recognition fails on it
    ocr, head, err = tool('ocrbin', 'ocr.swift'), os.path.basename(img) + ' | ', img + ' |ERR '
    r = recognised(name, lambda: subprocess.run([ocr, img], capture_output=True, text=True), lambda r: r.stdout.startswith(err) and r.stdout[len(err):].strip(),
                   lambda r: r.stdout.startswith(head) and not r.stdout[len(head):].strip())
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


def lab_review(pdf, *args):
    """add_lab_report.py's --json review of the PDF for this person: (exit code, its answer or None). A stop while it runs is passed on to
    it as SIGTERM, so it removes its own temporary folder before this stops too."""
    env = {k: v for k, v in os.environ.items() if k != 'VAULT_RECORD'}
    env['VAULT_HOME'] = O.ME
    p = subprocess.Popen([sys.executable, '-I', os.path.join(CODE, 'loaders', 'add_lab_report.py'), pdf, '--json', *args], cwd=CODE, env=env,
                         stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    try: out, err = p.communicate()
    except BaseException:
        p.terminate()
        try: p.wait(30)
        except subprocess.TimeoutExpired: p.kill(); p.wait()
        raise
    sys.stderr.write(err)
    try: j = json.loads(out)
    except ValueError: j = None
    return p.returncode, j if isinstance(j, dict) else None


def is_lab_report(pdf, text):
    """True when the PDF is a lab report: the lab reader reads 3 or more results in it, or reads any and its text carries a lab report's
    heading or column (LAB_MARKS). A clinical note with one lab line is not one, and is read like any other document. The lab reader is
    asked with no date first; a report that doesn't say when its sample was taken is asked again with today as a stand-in, since only
    whether it reads values matters here."""
    rc, j = lab_review(pdf)
    if rc and j and j.get('needs') == 'date': rc, j = lab_review(pdf, '--date', Date.today().isoformat())
    n = len(j.get('read') or []) if rc == 0 and j else 0
    return n >= 3 or n >= 1 and any(m in Q.unaccented(text) for m in LAB_MARKS)


def bare(text):
    """A document's text as two are compared: squashed, without the page marks and file headers the text readers add."""
    return Q.squash(re.sub(r'--- page \d+ ---|^=== .*$', ' ', text or '', flags=re.M))


def known(path, text):
    """(same_as, entry, unreadable): the document in the vault that this one repeats under any name, and its record/confirmed.json entry
    when it was added by this command (else None); (None, None, n) for a new one. A document repeats another when it has the bytes of that
    one's original in the documents source (for one added by this command, the sha256 its entry keeps), or the text saved for it in
    pipeline/txt, txt2 or ocr: first those added from confirmed.json, then any other text saved, then any other original listed in
    pipeline/docs_unique.json. A file among the originals that can't be sized or read (a link to nothing, one no one may read) is skipped,
    never an error: unreadable is how many were, so a new one may be among them."""
    flat, size, digest, skipped = bare(text), os.path.getsize(path), [], set()

    def mine():
        if not digest: digest.append(A.sha(path))
        return digest[0]

    def same_as_mine(o):
        try: n = os.path.getsize(o)
        except OSError: skipped.add(os.path.normpath(o)); return False
        if n != size: return False
        want = mine()   # this document's own bytes: one that can't be read is an error, as before
        try: return A.sha(o) == want
        except OSError: skipped.add(os.path.normpath(o)); return False

    def same_bytes(f):
        o = os.path.join(DOCS, f)
        return bool(f) and os.path.lexists(o) and not os.path.isdir(o) and same_as_mine(o)

    def same_text(t):
        with open(t, encoding='utf-8', errors='replace') as fh: return bare(fh.read()) == flat

    for e in C.load(REC).get('documents') or []:
        f = e.get('file') or ''
        if not f: continue
        if (e['sha256'] == mine() if isinstance(e.get('sha256'), str) else same_bytes(f)) or \
           any(same_text(t) for t in (os.path.join(PIPE, d, f + '.txt') for d in SAVED) if os.path.isfile(t)): return f, e, len(skipped)
    for d in SAVED:
        folder = os.path.join(PIPE, d)
        for n in sorted(os.listdir(folder)) if os.path.isdir(folder) else []:
            if n.endswith('.txt') and same_text(os.path.join(folder, n)): return unicodedata.normalize('NFC', n[:-4]), None, len(skipped)
    try:
        with open(os.path.join(PIPE, 'docs_unique.json'), encoding='utf-8') as fh: listed = json.load(fh)
    except (OSError, ValueError): listed = []
    for row in listed if isinstance(listed, list) else []:
        if isinstance(row, list) and row and isinstance(row[0], str) and same_bytes(row[0]): return unicodedata.normalize('NFC', row[0]), None, len(skipped)
    # any other original: a file under the originals (the paper photos among them), or one kept in an archive, whose manifest gives its
    # size and sha256. Sizes are compared first, so a big file (an export, a scan) is never read
    for rel, full in originals():
        if same_as_mine(full): return rel, None, len(skipped)
    for rel, n, h in archived():
        if n == size and h == mine(): return rel, None, len(skipped)
    return None, None, len(skipped)


def originals():
    """(path in the originals, full path) of each document there: a PDF or a photo, in any folder but hidden ones."""
    for root, dirs, files in os.walk(HOME):
        dirs[:] = sorted(d for d in dirs if not d.startswith('.'))
        for n in sorted(files):
            if n.lower().endswith(('.pdf',) + PHOTOS) and not n.startswith('.'):
                full = os.path.join(root, n)
                yield unicodedata.normalize('NFC', os.path.relpath(full, HOME)), full


def archived():
    """(path in its archive, bytes, sha256) of each document the archives keep, from their manifest."""
    one_zip = os.path.join(REC, 'originals-manifest.json')   # the single zip's manifest, kept beside the record: its entries are one list
    try:
        with open(one_zip if os.path.exists(one_zip) else ARCHIVED, encoding='utf-8') as f: man = json.load(f)
    except (OSError, ValueError): return
    if isinstance(man, dict) and isinstance(man.get('entries'), list): man = {'collections': {'all': {'entries': man['entries']}}}
    for c in (man.get('collections') or {}).values() if isinstance(man, dict) else ():
        for e in c.get('entries') or [] if isinstance(c, dict) else ():
            p = e.get('path') if isinstance(e, dict) else None
            if isinstance(p, str) and p.lower().endswith(('.pdf',) + PHOTOS):
                yield unicodedata.normalize('NFC', p), e.get('bytes'), e.get('sha256')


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
    if not any(isinstance(c, dict) and c.get('ok') for c in a['chunks']):   # not saved, so that the next review asks the model again
        why = next((e for e in (plain(c.get('error')) for c in a['chunks'] if isinstance(c, dict)) if e), None)
        raise SystemExit('None of the document could be read' + (f': {why.rstrip(".")}' if why else '') + '.')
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


def measures(x):
    """A vital that gives more than one kind of reading (a blood pressure and a weight) as one proposal for each kind, all with its quote
    and time, so that each is compared with the record on its own: a new blood pressure is never kept out by a weight already on file."""
    if x['kind'] != 'vital': return [x]
    parts = [dict(x, fields={k: v if k == 'time' or k in g else None for k, v in x['fields'].items()}) for g in MEASURES
             if any(x['fields'][k] is not None for k in g)]
    return parts or [x]


def in_quote(x, year):
    """The fields the proposal's quote doesn't bear out, cleared, and their names returned: a date (a medication's start or stop, a
    condition's since, a procedure's date) not written in the quote in some form, a dose with no number or one the quote doesn't write,
    a vital's value whose number isn't in it ("36,7" is 36.7; a height in centimetres may be written in metres). A day and month written
    without a year are of `year`, the document's."""
    f, q, out = x['fields'], x.get('quote') or '', set()
    for k in IN_QUOTE.get(x['kind'], ()):
        if f[k] and not Q.date_in(f[k], q, year): f[k] = None; out.add(k)
    if x['kind'] == 'medication' and f['dose']:
        ns = Q.numbers(f['dose'])
        if not ns or not all(Q.number_in(n, q) for n in ns): f['dose'] = None; out.add('dose')
    if x['kind'] == 'vital':
        for k in WHAT['vital']:
            if f[k] is not None and not (Q.number_in(f[k], q) or k == 'height_cm' and Q.number_in(f[k] / 100, q)): f[k] = None; out.add(k)
    return out


def seen_parts(text):
    """Where an imaging report says what it saw: the stretches of the text (squashed, accents off) under a "Hallazgos" or "Descripción"
    heading that have an "Impresión" or "Conclusión" heading after them. Headings start a line, or end with a colon."""
    flat, heads, at = [], [], 0
    for line in (text or '').split('\n'):
        line = Q.unaccented(line)
        if not line: continue
        heads += [(at + m.start(), m.group(1) or m.group(2)) for m in HEADING.finditer(line)]
        flat.append(line); at += len(line) + 1
    heads.sort()
    parts = []
    for i, (p, word) in enumerate(heads):
        if word in SEEN and any(w in CONCLUDED for _, w in heads[i + 1:]):
            parts.append((p, heads[i + 1][0] if i + 1 < len(heads) else at))
    return ' '.join(flat), parts


def finding_if_seen(x, flat, parts):
    """A condition whose quote lies only where an imaging report says what it saw, before its impression, as a finding: how an organ
    looks is not a diagnosis. A clinical note's history or diagnosis lines are under no such heading, and stay conditions."""
    if x['kind'] != 'condition' or not parts: return x
    q = Q.unaccented(x['quote'])
    at = [m.start() for m in re.finditer(re.escape(q), flat)] if q else []
    if at and all(any(a <= i < b for a, b in parts) for i in at): return dict(kind='finding', fields=dict(text=x['quote']), quote=x['quote'])
    return x


def same(p):
    """What makes two proposals the same one: their kind, their squashed quote and every field. Two readings from one line ("TA 118/76.
    Peso 70 kg.") are two proposals."""
    return p.get('kind'), Q.squash(p.get('quote')), json.dumps(p.get('fields') or {}, sort_keys=True, ensure_ascii=False)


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
        if source == 'pdf' and is_lab_report(path, text): return dict(lab=True, name=name)   # the lab reader reads a PDF's own text only, never a scan's
        if not os.path.exists(VAULT): raise SystemExit(f'There is no vault at {VAULT} to compare the document with: build it first.')
        same_as, before, unreadable = known(path, text)
        a = reading_of(text, saved)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)

    chunks = a['chunks']
    ok = [c for c in chunks if isinstance(c, dict) and c.get('ok')]
    doc = doc_of(ok)
    if day: doc['date'] = day
    # what was read, in reading order: a vital for each kind of reading, a condition an imaging report only saw as a finding, and each
    # field the quote doesn't bear out cleared; a vital left with no value says nothing, and is left out like a quote not in the text.
    # Then each date the document's when it gives none (a procedure's only in a procedure report; a condition's since not when the quote
    # didn't bear out the one given); once each; only what the text says, and not what was left out when this document was added before
    flat, parts = seen_parts(text)
    read = [finding_if_seen(y, flat, parts) for c in ok for raw in c.get('proposals') or [] if isinstance(raw, dict) for y in measures(line_of(raw))]
    year = int(doc['date'][:4]) if doc['date'] else None
    for x in read:
        cleared = in_quote(x, year)
        if x['kind'] == 'vital' and all(x['fields'][k] is None for k in WHAT['vital']): x['gone'] = True
        k = 'date' if x['kind'] == 'procedure' and doc['kind'] == 'procedure report' else DEFAULT.get(x['kind'])
        if k and x['fields'][k] is None and not (k == 'since' and k in cleared): x['fields'][k] = doc['date']
    lines, seen = [], set()
    for x in read:
        if same(x) not in seen: seen.add(same(x)); lines.append(x)
    there = [x for x in lines if not x.get('gone') and Q.found(x['quote'], text)]
    left = set()
    if before:
        took = {p.get('n') for p in C.taken(before)}
        left = {same(p) for p in before.get('proposals') or [] if p.get('n') not in took}
    shown = [x for x in there if x['kind'] in KEPT or same(x) not in left]
    for n, x in enumerate(shown): x['n'] = n
    numbered = lambda x: dict(n=x['n'], kind=x['kind'], fields=x['fields'], quote=x['quote'])
    kept = [dict(numbered(x), says=x['fields']['text']) for x in shown if x['kind'] in KEPT]
    proposals = [numbered(x) for x in shown if x['kind'] in GROUPS]
    if not doc['date']: raise NoDate(dict(doc=doc, proposals=proposals, kept=kept))

    with CMP.OnFile(VAULT) as on: proposals = [CMP.compare(p, doc['date'], on) for p in proposals]
    proposals.sort(key=lambda p: (p['compare'] == 'disagrees', GROUPS.index(p['kind']), p['n']))
    # a photo the reader takes for a lab report: its values were read as notes, and only a PDF's own text goes to Labs
    note = LAB_PHOTO if not path.lower().endswith('.pdf') and doc['kind'] == 'lab report' else None
    return dict(name=name, pages=pages, chars=non_space(text), text_source=source, doc=doc, proposals=proposals, kept=kept,
                dropped=len(lines) - len(there), unread=dict(parts=len(chunks) - len(ok), of=len(chunks)), known=same_as is not None,
                same_as=same_as, left_out_before=len(there) - len(shown), note=note, unreadable_originals=0 if same_as else unreadable)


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
    if r.get('note'): print(r['note'])
    if r.get('unreadable_originals'): print(UNREADABLE(r['unreadable_originals']))
    print('\nNothing was changed.')


# ---------------------------------------------------------------- the add, and clearing an order
def answer_file(path, what):
    """The JSON object in a file the app wrote (the review answer, or the choices)."""
    try:
        with open(path, encoding='utf-8') as f: x = json.load(f)
    except OSError as e: raise SystemExit(f'{path} could not be read: {e.strerror or e}.')
    except ValueError: x = None
    if not isinstance(x, dict): raise SystemExit(f'{path} is not {what}.')
    return x


def already(name, same_as):
    return f'{name} is already in the vault' + (f' as {same_as}' if same_as and same_as != name else '') + '.'


SAID = dict(name='the name', dose='the dose', how_often='how often', start='the start date', stop='the stop date', status='the status',
            since='since when', date='the date', by='who', where='where', time='the time', systolic='the systolic pressure',
            diastolic='the diastolic pressure', pulse='the pulse', temp_c='the temperature', weight_kg='the weight', height_cm='the height',
            test='the test', text='the text')   # a field as an error names it to the person
DATES = ('start', 'stop', 'date', 'since', 'time')
CHANGED_DATE = "The document's date changed since it was reviewed; review it again."


def about(p, f=None):
    """What a proposal is about, for an error: its name or test, else its kind and number."""
    f = f or p.get('fields') or {}
    return f.get('name') or f.get('test') or f"{p['kind'].capitalize()} {p['n']}"


def chosen(r, ch):
    """The choices, checked against the review: each of one of its proposals, once; settle document or on_file; for one taken, its edited
    fields the kind's own, in the record's form (a date as YYYY-MM-DD, a measurement a number), and one that can't be read refused. The
    edits of a proposal not taken are dropped. Every refusal is a sentence the person can read."""
    props = {p['n']: p for p in r['proposals']}
    if not isinstance(ch.get('choices'), list): raise SystemExit("The choices don't say which lines of the review were taken.")
    out = []
    for c in ch['choices']:
        n = c.get('n') if isinstance(c, dict) else None
        if type(n) is not int or n not in props: raise SystemExit("One of the choices doesn't match a line of the review.")
        p = props[n]
        if any(x['n'] == n for x in out): raise SystemExit(f'{about(p)} is chosen twice.')
        settle = c.get('settle')
        if settle not in (None, 'document', 'on_file'): raise SystemExit(f'{about(p)}: it can be settled only as the document says or as on file.')
        take, edits, fields = bool(c.get('take')), c.get('fields') or {}, {}
        if take and not isinstance(edits, dict): raise SystemExit(f"{about(p)}: the changes made to it can't be read.")
        for k, v in edits.items() if take else ():
            if k not in FIELDS[p['kind']]: raise SystemExit(f"{about(p)}: one of its changes is to something a {p['kind']} doesn't have.")
            if isinstance(v, (dict, list)): raise SystemExit(f"{about(p)}: {SAID[k]} can't be read.")
            fields[k] = field(p['kind'], k, v)
            if fields[k] is None and plain(v) is not None:
                raise SystemExit(f"{about(p)}: {SAID[k]} '{plain(v)}' " + ("isn't a date." if k in DATES else "isn't a number." if k in WHAT['vital']
                                 else "isn't one of active, being looked into or past." if k == 'status' else "can't be read."))
        out.append(dict(n=n, take=take, **({'fields': fields} if fields else {}), **({'settle': settle} if settle else {})))
    return out


def changed(undo, work, nothing):
    """work(), then the rebuild steps the undo was given. On any failure, or a stop, everything is put back as it was (with stops ignored
    meanwhile, so a second one can't cut that short) and the error says so after the failing step's own words."""
    try:
        work()
        for s in undo.steps: undo.ran(s); A.run(*s)
    except BaseException as e:
        try: signal.signal(signal.SIGTERM, signal.SIG_IGN)
        except ValueError: pass   # not the main thread, where no signal arrives anyway
        note = undo.restore().replace('Nothing was added', nothing, 1)
        if isinstance(e, SystemExit) and isinstance(e.code, str): raise SystemExit(f'{e.code} {note}.') from None
        if isinstance(e, Exception):   # a fault of this script's own: its traceback for whoever fixes it, and the note in the answer
            import traceback; traceback.print_exception(type(e), e, e.__traceback__)
            raise SystemExit(f'{type(e).__name__}: {e}. {note}.') from None
        sys.stderr.write(note + '.\n'); raise


def add(path, review_path, choices_path):
    """Adds the document at path with the choices made on its review: {"added": <proposals taken>, "file": <name>}."""
    name = unicodedata.normalize('NFC', os.path.basename(path))
    r, ch = answer_file(review_path, 'a review answer'), answer_file(choices_path, 'a set of choices')
    if r.get('lab'): raise SystemExit(f'{name} is a lab report: add it with loaders/add_lab_report.py.')
    ok = lambda p, kinds: isinstance(p, dict) and type(p.get('n')) is int and p.get('kind') in kinds and isinstance(p.get('fields'), dict)
    if r.get('error') or not isinstance(r.get('doc'), dict) or not isinstance(r.get('proposals'), list) or not isinstance(r.get('kept'), list) \
       or not all(ok(p, GROUPS) for p in r['proposals']) or not all(ok(p, KEPT) for p in r['kept']):
        raise SystemExit(f'{review_path} is not the review of a document' + (f" (it says: {str(r['error']).rstrip('.')})" if r.get('error') else '') + '.')
    if unicodedata.normalize('NFC', str(r.get('name'))) != name: raise SystemExit(f'{review_path} is not the review of {name}.')
    if r.get('known'): raise SystemExit(already(name, r.get('same_as')))
    if not os.path.exists(VAULT): raise SystemExit(f'There is no vault at {VAULT} to add the document to: build it first.')

    # the document's details, its date first, and the choices
    given = ch.get('doc') if isinstance(ch.get('doc'), dict) else {}
    doc = {k: plain(given.get(k)) for k in ('kind', 'date', 'issuer', 'author', 'title')}
    if not doc['date']: raise SystemExit(NO_DATE)
    if not when(doc['date']): raise SystemExit(f"'{doc['date']}' isn't a date: give the document's date as YYYY-MM-DD.")
    doc['date'] = when(doc['date'])
    if doc['date'] != r['doc'].get('date'): raise SystemExit(CHANGED_DATE)   # the review compared everything as of its own date
    if doc['kind']: doc['kind'] = doc['kind'].lower() if doc['kind'].lower() in DOC_KINDS else 'other'
    picks = chosen(r, ch)
    # a proposal whose fields were edited is compared again with them, so that its entry says what the edit says
    edits = {c['n']: c['fields'] for c in picks if c['take'] and c.get('fields')}
    proposals = []
    with CMP.OnFile(VAULT) as on:
        for p in r['proposals']:
            f = {**p['fields'], **edits.get(p['n'], {})}
            if f != p['fields']: p = {**p, **{k: v for k, v in CMP.compare({**p, 'fields': f}, doc['date'], on).items() if k in ('compare', 'on_file', 'says')}}
            proposals.append(p)
    entry = dict(file=name, added=Date.today().isoformat(), sha256=None, doc=doc, text_source=None, proposals=proposals, kept=r['kept'],
                 dropped=r.get('dropped') or 0, choices=picks)
    took = C.taken(entry)
    for p in took:
        f = p['fields']
        if p['kind'] in WHAT and all(f.get(k) is None for k in WHAT[p['kind']]):
            raise SystemExit(f'{about(p)}: the changes leave it saying nothing to add.')
        if p['kind'] == 'medication' and f.get('stop') and f['stop'] < (f.get('start') or doc['date']):
            raise SystemExit(f'{about(p, f)}: the stop date is before the start.')
    # a disagreement taken and not settled, one an edit made among them: refused, with each as compared again (its fields as edited), so
    # that the app can list it under To settle
    open_ = [p for p in took if p.get('compare') == 'disagrees' and not p.get('settle')]
    if open_:
        p = open_[0]   # says starts with what it is about ('<name>: ...')
        more = f' ({len(open_) - 1} more to settle.)' if len(open_) > 1 else ''
        raise ToSettle(f"{(p.get('says') or about(p, p['fields'])).rstrip('.')}. Choose how to settle it (as the document says or as on file) before adding it.{more}",
                       [{k: p.get(k) for k in ('n', 'kind', 'fields', 'quote', 'compare', 'on_file', 'says')} for p in open_])

    # the file itself: not already in the vault, under any name, and its name not another document's
    tmp = tempfile.mkdtemp(prefix='read-document-')
    try: text, pages, source = text_of(path, name, tmp)
    finally: shutil.rmtree(tmp, ignore_errors=True)
    same_as, _, _ = known(path, text)   # files among the originals it couldn't read: the review said so
    if same_as: raise SystemExit(already(name, same_as))
    dest, digest = os.path.join(DOCS, name), A.sha(path)
    if os.path.lexists(dest):   # (a link to nothing among them: never written through)
        try: theirs = A.sha(dest)
        except OSError: raise SystemExit(f"{dest} already exists and can't be read; nothing was added. Rename this one to add it.") from None
        if theirs != digest: raise SystemExit(f'{dest} already exists and is a different file; nothing was added. Rename this one to add it.')
    try:
        with open(LISTED, encoding='utf-8') as f: listed = json.load(f)
    except (OSError, ValueError): listed = []
    names = {unicodedata.normalize('NFC', row[0]) for row in listed if isinstance(row, list) and row and isinstance(row[0], str)}
    names |= {unicodedata.normalize('NFC', e.get('file') or '') for e in C.load(REC).get('documents') or []}
    # and the originals elsewhere (the paper photos), and those kept in an archive
    names |= {os.path.basename(rel) for rel, full in originals() if full != dest} | {os.path.basename(rel) for rel, _, _ in archived()}
    if name in names or any(os.path.exists(os.path.join(PIPE, d, name + '.txt')) for d in SAVED):
        raise SystemExit(f'Another document named {name} is already in the vault; nothing was added. Rename this one to add it.')

    # the add: what it changes is noted first, so that a failure anywhere undoes all of it
    tdir = os.path.join(PIPE, 'txt' if source == 'pdf' else 'ocr'); txt = os.path.join(tdir, name + '.txt')
    entry.update(sha256=digest, text_source=source)
    undo = A.Undo(ADD_STEPS); undo.keep(CONFIRMED, LISTED, txt); undo.made(dest, tdir, DOCS)

    def work():
        os.makedirs(DOCS, exist_ok=True)
        if not os.path.exists(dest): shutil.copy2(path, dest)
        os.makedirs(tdir, exist_ok=True)
        A.write(txt, text)
        rows = json.loads(undo.saved[LISTED]) if undo.saved[LISTED] else []
        rows.append([name, 1, pages, non_space(text), re.sub(r'\s+', ' ', re.sub(r'--- page \d+ ---', ' ', text)).strip()[:70]])
        A.write(LISTED, json.dumps(rows, ensure_ascii=False))
        with C.locked(REC):
            data = C.load(REC); entry['seq'] = C.next_seq(data)   # its place among the documents and the answers, in the order they were added
            data['documents'] = list(data.get('documents') or []) + [entry]
            C.save(REC, data)
    changed(undo, work, 'Nothing was added')
    return dict(added=len(took), file=name)


def clear_order(test, day):
    """The order for the test on that day, open in the vault, marked as cleared: {"cleared": <test>}."""
    if not os.path.exists(VAULT): raise SystemExit(f'There is no vault at {VAULT}: build it first.')
    db = sqlite3.connect(f'file:{VAULT}?mode=ro', uri=True)
    try: is_open = db.execute("SELECT 1 FROM orders WHERE test=? AND date=? AND state='open'", (test, day)).fetchone()
    except sqlite3.OperationalError: is_open = None   # a vault built before orders were kept has none
    finally: db.close()
    data = C.load(REC); cleared = list(data.get('cleared_orders') or [])
    if not is_open or any(c.get('test') == test and c.get('date') == day for c in cleared):
        raise SystemExit(f'There is no open order for {test} on {day}.')
    undo = A.Undo(CLEAR_STEPS); undo.keep(CONFIRMED)

    def work():
        C.save(REC, {**data, 'cleared_orders': cleared + [dict(test=test, date=day, cleared=Date.today().isoformat())]})
    changed(undo, work, 'The order was not cleared')
    return dict(cleared=test)


def option(args, flag):
    """The value given after flag, taken out of args, or None."""
    if flag not in args: return None
    i = args.index(flag)
    if i + 1 >= len(args): raise SystemExit(f'{flag} needs a value.')
    v = args[i + 1]; del args[i:i + 2]
    return v


def main():
    args = sys.argv[1:]
    as_json = '--json' in args
    args = [a for a in args if a != '--json']
    if '--clear-order' in args:
        test, day = plain(option(args, '--clear-order')), option(args, '--date')
        if args or not test or day is None: raise SystemExit(__doc__)
        if when(day) != day: raise SystemExit('--date takes YYYY-MM-DD')
        out = clear_order(test, day)
        print(json.dumps(out, ensure_ascii=False) if as_json else f'Cleared: the order for {test} of {day} is no longer waiting for a result.')
        return
    adding = '--add' in args
    if adding:
        args.remove('--add')
        answer, choices = option(args, '--review'), option(args, '--choices')
        if not answer or not choices: raise SystemExit(__doc__)
    else:
        reviewing = '--review' in args
        args = [a for a in args if a != '--review']
        day, saved = option(args, '--date'), option(args, '--reading')
        if day is not None and when(day) != day: raise SystemExit('--date takes YYYY-MM-DD')
        if not reviewing: raise SystemExit(__doc__)
    if len(args) != 1: raise SystemExit(__doc__)
    path = os.path.abspath(args[0]); name = unicodedata.normalize('NFC', os.path.basename(path))
    if not path.lower().endswith(('.pdf',) + PHOTOS): raise SystemExit(f'{name}: only PDFs and photos (JPEG, PNG, HEIC) can be read.')
    if not os.path.isfile(path): raise SystemExit(f'{name}: there is no such file.')
    if adding:
        out = add(path, answer, choices)
        print(json.dumps(out, ensure_ascii=False) if as_json else
              f"Added {name} to the record with {out['added']} of what it proposed; the vault was rebuilt.")
        return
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
    # the app stops a review that takes too long: the temporary folder goes, a lab reader running is stopped too, and the answer says so.
    # An add or an order cleared that is stopped is undone, as for any other failure
    what = 'the document was added' if '--add' in sys.argv else 'the order was cleared' if '--clear-order' in sys.argv else 'the document was read'
    def stop(*a): raise Stopped(f'Stopped before {what}.')
    signal.signal(signal.SIGTERM, stop)
    try: main()
    except SystemExit as e:
        if '--json' not in sys.argv or e.code is None or isinstance(e.code, int): raise
        err = dict(error=str(e.code))
        if isinstance(e, NoDate): err.update(needs='date', **e.answer)
        if isinstance(e, ToSettle): err.update(settle=e.proposals)
        print(json.dumps(err, ensure_ascii=False)); sys.exit(1)
    except Exception as e:
        if '--json' not in sys.argv: raise
        import traceback; traceback.print_exc()
        print(json.dumps(dict(error=f'{type(e).__name__}: {e}'), ensure_ascii=False)); sys.exit(1)

#!/usr/bin/env python3
"""Add one lab report, a PDF, to the vault, after showing what will be read from it.

  python3 -I loaders/add_lab_report.py report.pdf [--date YYYY-MM-DD]          show what would be read; nothing changes
  python3 -I loaders/add_lab_report.py report.pdf [--date YYYY-MM-DD] --add    add it, and rebuild the parts of the vault it touches

The values are read the way every report is, by pipeline/labs/extract.py with the wordings in catalogue/labs.json, after the other reports
of the same date (the first value of a test on a date wins). The review lists each value read with the line it came from, the lines
skipped and why, and every line that looks like a result but matches no wording. When something is missing, add the report's wording to
that test's "printed" list in the catalogue (or the test itself, if the catalogue lacks it) and run this again. Results in words
(urinalysis, serology) are not read from an added report yet.

With --json, stdout is one JSON object and nothing else (for the app): the review, plus "added" with --add; on failure {"error": ...}
and exit code 1, with "needs": "date" when only the sample date is missing. "not_added" lists the values read that the vault won't take
from this report, and why; "same_as" names the report on file that this one repeats, when it does.

The date is the day the sample was taken, read from the report ("Fecha Toma"); give --date when the report doesn't say it that way.

With --add: the PDF is kept as given in the folder of originals, named by its folio when it is a Salud Digna report (RSV...) and by its own
name otherwise; its text is saved in pipeline/txt; it joins the document list and the lab reports in record/labs.json; then the
extractor, build2.py and the record, sources and search stages of build_db.py run again. A file of the same name already in the originals
is never replaced, and a report already on file, by name, by its bytes or by its text, is refused. If any step fails, every change is
undone and the steps that ran are run again, so the vault matches the record as it was. The folders come from VAULT_HOME and VAULT_RECORD
as for every other script.
"""
import os, re, sys, json, shutil, signal, tempfile, subprocess, importlib.util, unicodedata

CODE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
spec = importlib.util.spec_from_file_location('originals', os.path.join(CODE, 'pipeline', 'originals.py'))
O = importlib.util.module_from_spec(spec); spec.loader.exec_module(O)
spec = importlib.util.spec_from_file_location('adding', os.path.join(CODE, 'loaders', 'adding.py'))
A = importlib.util.module_from_spec(spec); spec.loader.exec_module(A)
sha, write, run, pdf_text, Undo = A.sha, A.write, A.run, A.pdf_text, A.Undo
HOME, PIPE, REC = O.HOME, O.PIPE, O.REC
DOCS = O.source('documents') or HOME   # where the person's documents are kept: sources.json's documents folder, or the originals themselves
LABS = os.path.join(REC, 'labs.json')
# the rebuild after an add, in order
STEPS = [('pipeline/labs/extract.py', PIPE), ('pipeline/build2.py',), ('loaders/build_db.py', 'record', 'sources', 'fts')]


def sample_date(text):
    m = re.search(r'Fecha\s*(?:de\s*)?Toma(?:\s*de\s*muestra)?\s*:?\s*(\d{2})/(\d{2})/(\d{4})', text, re.I)
    return f'{m.group(3)}-{m.group(2)}-{m.group(1)}' if m else None


def text_of(f):
    """A report's saved text, or None."""
    for d in ('txt', 'txt2'):
        p = os.path.join(PIPE, d, f + '.txt')
        if os.path.isfile(p): return p


def main():
    args = sys.argv[1:]
    add = '--add' in args; as_json = '--json' in args; args = [a for a in args if a not in ('--add', '--json')]
    say = (lambda *a, **k: None) if as_json else print   # in --json mode stdout carries the one object only
    date = None
    if '--date' in args:
        i = args.index('--date'); date = args[i + 1]; del args[i:i + 2]
        if not re.fullmatch(r'\d{4}-\d{2}-\d{2}', date): raise SystemExit('--date takes YYYY-MM-DD')
    if len(args) != 1 or not args[0].lower().endswith('.pdf') or not os.path.isfile(args[0]): raise SystemExit(__doc__)
    pdf = os.path.abspath(args[0])

    tmp = tempfile.mkdtemp(prefix='lab-report-')
    try:
        text, pages = pdf_text(pdf, tmp)
        chars = len(re.sub(r'\s', '', text))
        if chars < 100: raise SystemExit(f'{os.path.basename(pdf)} has almost no text ({chars} characters): it is probably a scan, which this cannot read yet.')
        folio = re.search(r'\bRSV\d{6,}\b', text)
        name = unicodedata.normalize('NFC', folio.group(0) + '.pdf' if folio else os.path.basename(pdf))
        date = date or sample_date(text)
        if not date: raise SystemExit('The report does not say when the sample was taken ("Fecha Toma"). Give it with --date YYYY-MM-DD.')
        labs = json.load(open(LABS, encoding='utf-8')) if os.path.exists(LABS) else {}   # a person's first lab report starts the file
        labs.setdefault('reports', [])
        # a report on file under any name: the same bytes as its kept original, or the same text as its saved one
        h, flat = sha(pdf), lambda s: re.sub(r'\s+', ' ', s).strip()
        def repeats(r):
            o, t = os.path.join(DOCS, r['file']), text_of(r['file'])
            return os.path.isfile(o) and sha(o) == h or bool(t) and flat(open(t, encoding='utf-8', errors='replace').read()) == flat(text)
        same_as = next((r['file'] for r in labs['reports'] if repeats(r)), None)
        known = same_as is not None or any(r['file'] == name for r in labs['reports'])

        # the review: the extractor reads this report from a copy, after the other reports of its date as the add will, so nothing real is
        # touched and what it shows is what the vault will take
        rp, rr = os.path.join(tmp, 'pipeline'), os.path.join(tmp, 'record')
        os.makedirs(os.path.join(rp, 'txt')); os.makedirs(os.path.join(rp, 'labs')); os.makedirs(rr)
        others = [r for r in labs['reports'] if r['d'] == date and r['file'] != name and text_of(r['file'])]
        for r in others: shutil.copy(text_of(r['file']), os.path.join(rp, 'txt', r['file'] + '.txt'))
        shutil.copy(os.path.join(tmp, os.path.basename(pdf) + '.txt'), os.path.join(rp, 'txt', name + '.txt'))
        json.dump(dict(labs, reports=others + [dict(d=date, file=name)]), open(os.path.join(rr, 'labs.json'), 'w', encoding='utf-8'), ensure_ascii=False)
        say(f'{name}: {pages} page(s), sample taken {date}' + (f' (already in the vault{f" as {same_as}" if same_as and same_as != name else ""})' if known else ''), flush=True)
        ext = ('pipeline/labs/extract.py', rp, '--show', name)
        env = dict(os.environ, VAULT_RECORD=rr)
        if as_json:
            e = json.loads(run(*ext, '--json', env=env, stdout=subprocess.PIPE))[name]
            # a value another report of the date already gave is read, but not added; nor is one of a test the record keeps by hand only
            given = [s for s in e['skipped'] if s.get('file') not in (None, name)]
            given = [s for i, s in enumerate(given) if all(g['key'] != s['key'] for g in given[:i])]   # its first line of each test
            read = e['read'] + [{k: s[k] for k in ('key', 'test', 'value', 'raw', 'unit', 'lo', 'hi', 'line', 'loose')} for s in given]
            not_added = [dict(key=s['key'], test=s['test'], reason=s['reason']) for s in given]
            not_added += [dict(key=x['key'], test=x['test'], reason='the record keeps only values entered by hand for this test')
                          for x in e['read'] if x['key'] in labs.get('curated_only', [])]
            out = dict(name=name, pages=pages, date=date, known=known, same_as=same_as, read=read, not_added=not_added,
                       skipped=[s for s in e['skipped'] if s not in given], unmatched=e['unmatched'])
        else: run(*ext, env=env, stdout=None)
        if not add:
            if as_json: print(json.dumps(out, ensure_ascii=False)); return
            print('\nNothing was changed. Run again with --add to add it.' if not known else '\nNothing was changed.')
            return
        if known: raise SystemExit(f'{name} is already among the lab reports in {LABS}' + (f', as {same_as}' if same_as and same_as != name else '') + '.')

        # the add: what it changes is noted first, so that a failure anywhere undoes all of it
        dest = os.path.join(DOCS, name)
        if os.path.exists(dest) and sha(dest) != sha(pdf): raise SystemExit(f'{dest} already exists and is a different file; nothing was added.')
        tdir = os.path.join(PIPE, 'txt'); txt = os.path.join(tdir, name + '.txt'); dp = os.path.join(PIPE, 'docs_unique.json')
        undo = Undo(STEPS); undo.keep(LABS, dp, txt); undo.made(dest, tdir)
        try:
            if not os.path.exists(dest): shutil.copy2(pdf, dest)
            os.makedirs(tdir, exist_ok=True)   # a person built by intake.py has no texts yet
            shutil.copy(os.path.join(tmp, os.path.basename(pdf) + '.txt'), txt)
            # list it, and say when its sample was taken
            docs = json.loads(undo.saved[dp]) if undo.saved[dp] else []
            if not any(r[0] == name for r in docs):
                docs.append([name, 1, pages, chars, re.sub(r'\s+', ' ', re.sub(r'--- page \d+ ---', '', text))[:70]])
                write(dp, json.dumps(docs, ensure_ascii=False))
            labs['reports'].append(dict(d=date, file=name))
            write(LABS, json.dumps(labs, ensure_ascii=False, indent=1))
            say(f'\nKept {dest}; rebuilding the lab values, the record and the search index.')
            for s in STEPS: undo.ran(s); run(*s)
        except BaseException as e:
            note = undo.restore()
            if isinstance(e, SystemExit) and isinstance(e.code, str): raise SystemExit(f'{e.code} {note}.') from None
            sys.stderr.write(note + '.\n'); raise
        import sqlite3
        db = sqlite3.connect(f"file:{os.path.join(O.ME, 'health.sqlite')}?mode=ro", uri=True)
        n = db.execute('SELECT count(*) FROM results WHERE source_file=?', (name,)).fetchone()[0]
        kept = {k for k, in db.execute('SELECT DISTINCT std_key FROM results WHERE source_file=?', (name,))}
        db.close()
        if as_json:
            out['not_added'] += [dict(key=x['key'], test=x['test'], reason='the vault kept no value from this report for this test')
                                 for x in out['read'] if x['key'] not in kept and all(y['key'] != x['key'] for y in out['not_added'])]
            print(json.dumps(dict(out, added=n), ensure_ascii=False))
        else: print(f'Added: {n} result(s) from {name} are in the vault.')
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == '__main__':
    # the app stops a run that takes too long: undo the add then, as for any other failure
    signal.signal(signal.SIGTERM, lambda *a: sys.exit('Stopped before the report was added.'))
    try: main()
    except SystemExit as e:
        if '--json' not in sys.argv or e.code is None or isinstance(e.code, int): raise
        msg = str(e.code); err = dict(error=msg)
        if msg.startswith('The report does not say when the sample was taken'): err['needs'] = 'date'
        print(json.dumps(err, ensure_ascii=False)); sys.exit(1)
    except Exception as e:
        if '--json' not in sys.argv: raise
        import traceback; traceback.print_exc()
        print(json.dumps(dict(error=f'{type(e).__name__}: {e}'), ensure_ascii=False)); sys.exit(1)

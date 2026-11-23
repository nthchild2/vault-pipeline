#!/usr/bin/env python3
"""Add one lab report, a PDF, to the vault, after showing what will be read from it.

  python3 -I loaders/add_lab_report.py report.pdf [--date YYYY-MM-DD]          show what would be read; nothing changes
  python3 -I loaders/add_lab_report.py report.pdf [--date YYYY-MM-DD] --add    add it, and rebuild the parts of the vault it touches

The values are read the way every report is, by pipeline/labs/extract.py with the wordings in catalogue/labs.json. The review lists each
value read with the line it came from, and every line that looks like a result but matches no wording. When something is missing, add the
report's wording to that test's "printed" list in the catalogue (or the test itself, if the catalogue lacks it) and run this again.

With --json, stdout is one JSON object and nothing else (for the app): the review, plus "added" with --add; on failure {"error": ...}
and exit code 1, with "needs": "date" when only the sample date is missing.

The date is the day the sample was taken, read from the report ("Fecha Toma"); give --date when the report doesn't say it that way.

With --add: the PDF is kept as given in the folder of originals, named by its folio when it is a Salud Digna report (RSV...) and by its own
name otherwise; its text is saved in pipeline/txt; it joins the document list and the lab reports in record/labs.json; then the
extractor, build2.py and the record, sources and search stages of build_db.py run again. A file of the same name already in the originals
is never replaced. The folders come from VAULT_HOME and VAULT_RECORD as for every other script.
"""
import os, re, sys, json, shutil, hashlib, tempfile, subprocess, importlib.util, unicodedata

CODE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
spec = importlib.util.spec_from_file_location('originals', os.path.join(CODE, 'pipeline', 'originals.py'))
O = importlib.util.module_from_spec(spec); spec.loader.exec_module(O)
HOME, PIPE, REC = O.HOME, O.PIPE, O.REC
LABS = os.path.join(REC, 'labs.json')


def sha(p):
    with open(p, 'rb') as f: return hashlib.sha256(f.read()).hexdigest()


def pdf_text(pdf, out):
    """The PDF's text, as every other document's was read (PDFKit, one block per page), and its page count."""
    r = subprocess.run(['swift', os.path.join(CODE, 'pipeline', 'extract_all.swift'), out, pdf], capture_output=True, text=True)
    m = re.match(r'(\d+)p\t', r.stdout)
    if r.returncode or not m: raise SystemExit(f'Could not read the text of {pdf}: {(r.stderr or r.stdout).strip()[:300]}')
    return open(os.path.join(out, os.path.basename(pdf) + '.txt'), encoding='utf-8').read(), int(m.group(1))


def sample_date(text):
    m = re.search(r'Fecha\s*(?:de\s*)?Toma(?:\s*de\s*muestra)?\s*:?\s*(\d{2})/(\d{2})/(\d{4})', text, re.I)
    return f'{m.group(3)}-{m.group(2)}-{m.group(1)}' if m else None


def run(*args, env=None):
    subprocess.run([sys.executable, '-I', *args], cwd=CODE, check=True, env=env)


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
        known = any(r['file'] == name for r in labs['reports'])

        # the review: the extractor reads this report alone, from a copy, so nothing real is touched
        rp, rr = os.path.join(tmp, 'pipeline'), os.path.join(tmp, 'record')
        os.makedirs(os.path.join(rp, 'txt')); os.makedirs(os.path.join(rp, 'labs')); os.makedirs(rr)
        shutil.copy(os.path.join(tmp, os.path.basename(pdf) + '.txt'), os.path.join(rp, 'txt', name + '.txt'))
        json.dump(dict(labs, reports=[dict(d=date, file=name)]), open(os.path.join(rr, 'labs.json'), 'w', encoding='utf-8'), ensure_ascii=False)
        say(f'{name}: {pages} page(s), sample taken {date}' + (' (already in the vault)' if known else ''), flush=True)
        ext = [sys.executable, '-I', os.path.join(CODE, 'pipeline', 'labs', 'extract.py'), rp, '--show', name]
        env = dict(os.environ, VAULT_RECORD=rr)
        if as_json:
            e = json.loads(subprocess.run(ext + ['--json'], cwd=CODE, check=True, env=env, stdout=subprocess.PIPE, text=True).stdout)[name]
            out = dict(name=name, pages=pages, date=date, known=known, read=e['read'], unmatched=e['unmatched'])
        else: subprocess.run(ext, cwd=CODE, check=True, env=env)
        if not add:
            if as_json: print(json.dumps(out, ensure_ascii=False)); return
            print('\nNothing was changed. Run again with --add to add it.' if not known else '\nNothing was changed.')
            return
        if known: raise SystemExit(f'{name} is already among the lab reports in {LABS}.')

        # keep the PDF as given, and its text
        dest = os.path.join(HOME, name)
        if os.path.exists(dest) and sha(dest) != sha(pdf): raise SystemExit(f'{dest} already exists and is a different file; nothing was added.')
        if not os.path.exists(dest): shutil.copy2(pdf, dest)
        shutil.copy(os.path.join(tmp, os.path.basename(pdf) + '.txt'), os.path.join(PIPE, 'txt', name + '.txt'))
        # list it, and say when its sample was taken
        dp = os.path.join(PIPE, 'docs_unique.json'); docs = json.load(open(dp, encoding='utf-8')) if os.path.exists(dp) else []
        if not any(r[0] == name for r in docs):
            docs.append([name, 1, pages, chars, re.sub(r'\s+', ' ', re.sub(r'--- page \d+ ---', '', text))[:70]])
            open(dp, 'w', encoding='utf-8').write(json.dumps(docs, ensure_ascii=False))
        labs['reports'].append(dict(d=date, file=name))
        open(LABS, 'w', encoding='utf-8').write(json.dumps(labs, ensure_ascii=False, indent=1))
        say(f'\nKept {dest}; rebuilding the lab values, the record and the search index.')
        quiet = dict(stdout=subprocess.DEVNULL)
        subprocess.run([sys.executable, '-I', os.path.join(CODE, 'pipeline', 'labs', 'extract.py'), PIPE], cwd=CODE, check=True, **quiet)
        subprocess.run([sys.executable, '-I', os.path.join(CODE, 'pipeline', 'build2.py')], cwd=CODE, check=True, **quiet)
        subprocess.run([sys.executable, '-I', os.path.join(CODE, 'loaders', 'build_db.py'), 'record', 'sources', 'fts'], cwd=CODE, check=True, **quiet)
        import sqlite3
        db = sqlite3.connect(f"file:{os.path.join(O.ME, 'health.sqlite')}?mode=ro", uri=True)
        n = db.execute('SELECT count(*) FROM results WHERE source_file=?', (name,)).fetchone()[0]
        if as_json: print(json.dumps(dict(out, added=n), ensure_ascii=False))
        else: print(f'Added: {n} result(s) from {name} are in the vault.')
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == '__main__':
    try: main()
    except SystemExit as e:
        if '--json' not in sys.argv or e.code is None or isinstance(e.code, int): raise
        msg = str(e.code); err = dict(error=msg)
        if msg.startswith('The report does not say when the sample was taken'): err['needs'] = 'date'
        print(json.dumps(err, ensure_ascii=False)); sys.exit(1)
    except subprocess.CalledProcessError as e:
        if '--json' not in sys.argv: raise
        print(json.dumps(dict(error=f'{os.path.basename(str(e.cmd[2]))} failed (exit {e.returncode})'))); sys.exit(1)

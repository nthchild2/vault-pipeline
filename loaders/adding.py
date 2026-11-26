"""Helpers shared by the add commands (add_lab_report.py, read_document.py): files written whole, pipeline scripts run, a PDF's text read,
and an Undo that puts everything an add changed back as it was. Loaded by path, since scripts run with -I and their folder is not on sys.path."""
import os, re, sys, hashlib, tempfile, subprocess

CODE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def sha(p):
    with open(p, 'rb') as f: return hashlib.sha256(f.read()).hexdigest()


def write(p, data):
    """A file written whole or not at all: a temporary file beside it, then renamed over it."""
    fd, t = tempfile.mkstemp(dir=os.path.dirname(p), prefix='.' + os.path.basename(p) + '.')
    try:
        with os.fdopen(fd, 'wb') as f: f.write(data if isinstance(data, bytes) else data.encode('utf-8'))
        os.chmod(t, os.stat(p).st_mode & 0o777 if os.path.exists(p) else 0o644)
        os.replace(t, p)
    except BaseException:
        if os.path.exists(t): os.remove(t)
        raise


def run(script, *args, env=None, stdout=subprocess.DEVNULL):
    """One of the pipeline's scripts; a failure stops this with the script's own last words. Its stderr is passed on."""
    r = subprocess.run([sys.executable, '-I', os.path.join(CODE, script), *args], cwd=CODE, env=env, stdout=stdout, stderr=subprocess.PIPE, text=True)
    sys.stderr.write(r.stderr)
    if r.returncode:
        last = ' | '.join(r.stderr.strip().splitlines()[-3:])[-400:]
        raise SystemExit(f'{os.path.basename(script)} failed (exit {r.returncode})' + (f': {last}' if last else '') + '.')
    return r.stdout


def pdf_text(pdf, out_dir):
    """The PDF's text, as every other document's was read (PDFKit, one block per page), and its page count."""
    r = subprocess.run(['swift', os.path.join(CODE, 'pipeline', 'extract_all.swift'), out_dir, pdf], capture_output=True, text=True)
    m = re.match(r'(\d+)p\t', r.stdout)
    if r.returncode or not m: raise SystemExit(f'Could not read the text of {pdf}: {(r.stderr or r.stdout).strip()[:300]}')
    return open(os.path.join(out_dir, os.path.basename(pdf) + '.txt'), encoding='utf-8').read(), int(m.group(1))


class Undo:
    """What an add changes, noted before it changes it, so that a failure anywhere undoes all of it. `steps` are the rebuild steps (run's
    arguments) the add runs after writing; count each with .ran() as it starts."""
    def __init__(self, steps): self.steps, self.saved, self.new, self.count = steps, {}, [], 0

    def keep(self, *paths):
        """Files the add will write or replace: their bytes now, or that they are absent."""
        for p in paths: self.saved[p] = open(p, 'rb').read() if os.path.exists(p) else None

    def made(self, *paths):
        """Files and folders the add will create (those not there yet)."""
        self.new += [p for p in paths if not os.path.exists(p)]

    def ran(self, step): self.count += 1

    def restore(self):
        """Every kept file back (or removed), what was made removed (a folder only when empty), the steps that ran run again from the old
        record. Returns the note to tell the person."""
        for p, b in self.saved.items():
            if b is not None: write(p, b)
            elif os.path.exists(p): os.remove(p)
        for p in self.new:   # the kept original, and the texts folder when this add made it
            if os.path.isfile(p): os.remove(p)
            elif os.path.isdir(p) and not os.listdir(p): os.rmdir(p)
        note = 'Nothing was added: the record and the originals are as they were'
        try:
            for s in self.steps[:self.count]: run(*s)   # the steps that ran wrote from the new record; run them again from the old one
        except SystemExit as again: note += f', but rebuilding the vault from them failed too ({str(again.code).rstrip(".")}); rebuild it once that is fixed'
        return note

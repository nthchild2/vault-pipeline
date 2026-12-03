"""Where this person's originals are, for the scripts in pipeline/. Read from the record's sources.json, as the builders read it.

  import originals                       (after putting pipeline/ on sys.path)
  originals.source('cpap')               the folder, or None when the person has no such source
  originals.Files('apple_health', 'apple_health_zip')   a source's files, from its folder or from its archive when the folder is gone
  originals.Given(path, 'export.xml')    the files of an export given to this build, from its folder or its zip
  originals.scan_folders()               the folders of scans that match sources.json's scan_folder_pattern, with the date each name carries

Nothing about the person is written here. VAULT_HOME names a person's own folder (their record, the files worked out from their originals,
previews and vault); without it, that is this repository's folder, as for the first vault. VAULT_RECORD names another record folder.
"""
import os, io, json, glob, fnmatch, zipfile

HD = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))   # this repository: the code
ME = os.path.abspath(os.environ.get('VAULT_HOME') or HD)            # the person's folder
REC = os.environ.get('VAULT_RECORD') or os.path.join(ME, 'record')
SRC = json.load(open(os.path.join(REC, 'sources.json'), encoding='utf-8'))
HOME = os.path.expanduser(SRC['originals'])
PIPE = os.path.join(ME, 'pipeline')   # where the files worked out from the originals go


def source(key):
    """The path of a source inside the folder of originals, or None when sources.json doesn't name one."""
    return os.path.join(HOME, SRC[key]) if SRC.get(key) else None


def need(key, unpack=None):
    """The folder of a source the person has, or None when they have none. A source that is named but not on disk stops the script,
    since its output would come out empty by mistake."""
    p = source(key)
    if p and not os.path.isdir(p):
        raise SystemExit(f'{key}: {p} is not here' + (f'. Unpack {unpack} there first' if unpack else ''))
    return p


class Files:
    """A source's files by their path inside it ('export.xml', 'electrocardiograms/a.csv'), read from its folder, or from its archive
    when the folder is gone. here is False when the person has neither."""
    def __init__(self, folder_key, zip_key=None):
        self.folder = source(folder_key); self.zip = None; self.prefix = ''
        if self.folder and os.path.isdir(self.folder): return
        z = source(zip_key) if zip_key else None
        if z and os.path.exists(z):
            self.zip = zipfile.ZipFile(z)
            top = os.path.basename(self.folder or '') + '/'
            self.prefix = top if any(n.startswith(top) for n in self.zip.namelist()) else ''
        elif self.folder:
            raise SystemExit(f'{folder_key}: neither {self.folder} nor its archive is here')
        self.folder = None

    @property
    def here(self): return bool(self.folder or self.zip)

    def names(self, pattern):
        if self.folder: return sorted(os.path.relpath(p, self.folder) for p in glob.glob(os.path.join(self.folder, pattern)))
        if self.zip: return sorted(n[len(self.prefix):] for n in self.zip.namelist() if n.startswith(self.prefix) and fnmatch.fnmatch(n[len(self.prefix):], pattern))
        return []

    def open(self, name, binary=False, encoding='utf-8'):
        """A file, as text decoded with bad bytes replaced, or as bytes."""
        if self.folder:
            p = os.path.join(self.folder, name)
            return open(p, 'rb') if binary else open(p, encoding=encoding, errors='replace')
        f = self.zip.open(self.prefix + name)
        return f if binary else io.TextIOWrapper(f, encoding=encoding, errors='replace')

    @property
    def where(self): return self.folder or self.zip.filename


class Given(Files):
    """A given export's files by their path inside it, read from the folder or the zip it was given as. marker is a file at its top
    (export.xml for an Apple Health export), which says where inside the folder or zip the export starts."""
    def __init__(self, path, marker):
        self.folder = self.zip = None; self.prefix = ''; self.given = path
        if os.path.isdir(path):
            hits = sorted(glob.glob(os.path.join(glob.escape(path), '**', marker), recursive=True), key=len)
            self.folder = os.path.dirname(hits[0]) if hits else path
        else:
            self.zip = zipfile.ZipFile(path)
            hits = sorted((n for n in self.zip.namelist() if n == marker or n.endswith('/' + marker)), key=len)
            self.prefix = hits[0][:-len(marker)] if hits else ''

    @property
    def where(self): return self.given


def scan_folders():
    """(folder, date) for each folder of scans that matches scan_folder_pattern: the name is <starts><date><ends>, inside the originals or,
    with pattern 'in', inside that subfolder of them (the folder is then given with it, as in imaging/<name>)."""
    pat = SRC.get('scan_folder_pattern') or {}
    top = os.path.join(HOME, pat.get('in', '')) if pat else None
    if not pat or not os.path.isdir(top): return []
    a, b, pre = pat['starts'], pat['ends'], (pat['in'] + '/' if pat.get('in') else '')
    return [(pre + d, d[len(a):len(d) - len(b)]) for d in sorted(os.listdir(top)) if d.startswith(a) and d.endswith(b) and os.path.isdir(os.path.join(top, d))]


def out(default, i=1):
    """Where a script writes: its argument, or its usual file beside it in pipeline/."""
    import sys
    p = sys.argv[i] if len(sys.argv) > i else os.path.join(PIPE, default)
    os.makedirs(os.path.dirname(os.path.abspath(p)), exist_ok=True)
    return p

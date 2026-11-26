"""The reader: what turns a document's text into a reading (see reader.swift for its shape). Which reader is used comes from VAULT_READER:

  unset or apple   Apple's on-device model, through reader.swift, compiled into pipeline/read/.build/reader when the source is newer
  fixed:<path>     the JSON file at <path>, returned whatever the input is (for tests)

  import readers     (after putting pipeline/read/ on sys.path, or load it by its path)
  readers.chunks(text)   the text in parts of at most 3,000 characters, split at line ends, for the model's 8,192-token context
  readers.read(parts)    a reading of those parts
  readers.check()        (available, reason) for the Apple reader
"""
import os, json, subprocess

HERE = os.path.dirname(os.path.abspath(__file__))
SOURCE = os.path.join(HERE, 'reader.swift')
BINARY = os.path.join(HERE, '.build', 'reader')
PER_CHUNK = 120   # seconds


def chunks(text, size=3000):
    """The text cut at line ends so that no part is over `size`; '\\n'.join(parts) gives the text back when no line is longer than `size`.
    A longer line is cut every `size` characters. Empty parts are dropped."""
    parts, cur = [], None
    for line in (text or '').split('\n'):
        while len(line) > size:
            if cur is not None: parts.append(cur); cur = None
            parts.append(line[:size]); line = line[size:]
        if cur is None: cur = line
        elif len(cur) + 1 + len(line) <= size: cur += '\n' + line
        else: parts.append(cur); cur = line
    if cur is not None: parts.append(cur)
    return [p for p in parts if p.strip()]


def _which():
    """('apple', None) or ('fixed', path), from VAULT_READER."""
    v = os.environ.get('VAULT_READER', '')
    if v in ('', 'apple'): return 'apple', None
    if v.startswith('fixed:') and v[6:]: return 'fixed', v[6:]
    raise SystemExit('VAULT_READER must be apple or fixed:<file>.')


def _binary():
    """The compiled Swift reader, built first when it is missing or older than reader.swift."""
    if not os.path.exists(BINARY) or os.path.getmtime(SOURCE) > os.path.getmtime(BINARY):
        os.makedirs(os.path.dirname(BINARY), exist_ok=True)
        r = subprocess.run(['swiftc', '-O', '-parse-as-library', SOURCE, '-o', BINARY], capture_output=True, text=True)
        if r.returncode: raise SystemExit(f'Could not build the reader:\n{r.stderr.strip()}')
    return BINARY


def check():
    """(True, None) when Apple's on-device model can run here, else (False, the reason it can't)."""
    kind, _ = _which()
    if kind == 'fixed': return True, None
    r = subprocess.run([_binary(), '--check'], capture_output=True, text=True, timeout=PER_CHUNK)
    if r.returncode: return False, (r.stderr.strip() or f'the reader exited with {r.returncode}')
    a = json.loads(r.stdout)
    return bool(a['available']), a.get('reason')


def read(parts):
    """A reading of the parts: {"available", "reason", "chunks": [one per part]}. Stops with a message when the model isn't available."""
    kind, path = _which()
    if kind == 'fixed':
        with open(path, encoding='utf-8') as f: return json.load(f)
    ok, reason = check()
    if not ok:
        raise SystemExit(f"Apple's on-device model isn't available on this Mac: {reason}. "
                         'Reading documents needs macOS 26 or later with Apple Intelligence on.')
    try:
        r = subprocess.run([_binary()], input=json.dumps({'chunks': list(parts)}, ensure_ascii=False), capture_output=True, text=True,
                           timeout=max(1, len(parts)) * PER_CHUNK)
    except subprocess.TimeoutExpired:
        raise SystemExit(f'The reader took longer than {max(1, len(parts)) * PER_CHUNK} seconds for {len(parts)} parts and was stopped.')
    if r.returncode: raise SystemExit(f'The reader failed:\n{r.stderr.strip()}')
    a = json.loads(r.stdout)
    if not a.get('available'):
        raise SystemExit(f"Apple's on-device model isn't available on this Mac: {a.get('reason')}. "
                         'Reading documents needs macOS 26 or later with Apple Intelligence on.')
    return a

"""The reader: what turns a document's text, or a person's answer to a question, into a reading (see reader.swift for its shape).
Which reader is used comes from VAULT_READER:

  unset or apple   Apple's on-device model, through reader.swift, compiled into pipeline/read/.build/reader when the source is newer
  fixed:<path>     the JSON file at <path>, returned whatever the input is (for tests)

  import readers     (after putting pipeline/read/ on sys.path, or load it by its path)
  readers.chunks(text)   the text in parts of at most 3,000 characters, split at line ends, for the model's 8,192-token context
  readers.read(parts)    a reading of those parts, as a document
  readers.read(parts, answer={'section': title, 'question': q, 'kinds': [...]})   a reading of a person's answer to that question
  readers.check()        (available, reason) for the Apple reader
"""
import os, json, subprocess

HERE = os.path.dirname(os.path.abspath(__file__))
SOURCE = os.path.join(HERE, 'reader.swift')
BINARY = os.path.join(HERE, '.build', 'reader')
SWIFTC = 'swiftc'   # the compiler; the tests point it elsewhere
PER_CHUNK = 120   # seconds
UNAVAILABLE = ("Apple's on-device model isn't available on this Mac: {}. "
               'Reading documents needs macOS 26 or later with Apple Intelligence on.')


class Failed(Exception):
    """The Swift reader could not be built or run, or gave no answer; the message says why."""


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
    """The compiled Swift reader, built first when it is missing or older than reader.swift. Raises Failed when it can't be built. It is
    built beside its place and then put there, so that two reviews at once never find half a binary."""
    if not os.path.exists(BINARY) or os.path.getmtime(SOURCE) > os.path.getmtime(BINARY):
        os.makedirs(os.path.dirname(BINARY), exist_ok=True)
        new = f'{BINARY}.{os.getpid()}'
        try:
            r = subprocess.run([SWIFTC, '-O', '-parse-as-library', SOURCE, '-o', new], capture_output=True, text=True, encoding='utf-8')
        except OSError as e:
            raise Failed(f"the Swift compiler ({SWIFTC}) couldn't be run ({e.strerror or e}); install Xcode or its command line tools")
        if r.returncode:
            if os.path.exists(new): os.remove(new)
            raise Failed('the reader could not be built (FoundationModels needs the macOS 26 SDK or later): '
                         + (r.stderr.strip().splitlines() or ['no message'])[-1])
        os.replace(new, BINARY)
    return BINARY


def _run(args, timeout, stdin=None):
    """The JSON the Swift reader prints for these arguments. Raises Failed when it can't be built or run, runs past the timeout,
    exits with an error or prints something that isn't a JSON object."""
    try:
        r = subprocess.run([_binary(), *args], input=stdin, capture_output=True, text=True, encoding='utf-8', timeout=timeout)
    except subprocess.TimeoutExpired:
        raise Failed(f'the reader took longer than {timeout} seconds and was stopped')
    except OSError as e:
        raise Failed(f"the reader couldn't be run ({e.strerror or e})")
    if r.returncode: raise Failed(f'the reader exited with {r.returncode}: {r.stderr.strip() or "no message"}')
    try: a = json.loads(r.stdout)
    except ValueError: a = None
    if not isinstance(a, dict): raise Failed(f'the reader gave an answer that isn\'t a reading: {r.stdout.strip()[:200]!r}')
    return a


def check():
    """(True, None) when Apple's on-device model can run here, else (False, the reason it can't). Never raises for a reader that
    can't be built or run: that is a reason too."""
    kind, _ = _which()
    if kind == 'fixed': return True, None
    try: a = _run(['--check'], PER_CHUNK)
    except Failed as e: return False, str(e)
    if 'available' not in a: return False, f'the reader gave an answer without "available": {a!r}'[:300]
    return bool(a['available']), a.get('reason')


def read(parts, answer=None):
    """A reading of the parts: {"available", "reason", "chunks": [one per part]}. With `answer` (the section's title, the question asked
    and the kinds expected) the parts are a person's own words in answer to that question, and each part comes back as
    {"ok": true, "proposals": [...]} with no "doc". Stops with a message when the model isn't available, or the reader fails or runs
    past len(parts) * 120 seconds."""
    what = 'Your answer' if answer else 'The document'
    kind, path = _which()
    if kind == 'fixed':
        with open(path, encoding='utf-8') as f: return json.load(f)
    ok, reason = check()
    if not ok: raise SystemExit(UNAVAILABLE.format(reason))
    timeout = max(1, len(parts)) * PER_CHUNK
    sent = {'chunks': list(parts)}
    if answer: sent['answer'] = answer
    try: a = _run([], timeout, json.dumps(sent, ensure_ascii=False))
    except Failed as e: raise SystemExit(f'{what} could not be read: {e}.')
    if not a.get('available'): raise SystemExit(UNAVAILABLE.format(a.get('reason')))
    if not isinstance(a.get('chunks'), list): raise SystemExit(f'{what} could not be read: the reader gave no parts.')
    return a

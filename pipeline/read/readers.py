"""The reader: what turns a document's text, or a person's answer to a question, into a reading (see reader.swift for its shape).
Which reader is used comes from VAULT_READER:

  unset or apple   Apple's on-device model, through reader.swift, compiled into pipeline/read/.build/reader when the source is newer
  fixed:<path>     the JSON file at <path>, returned whatever the input is (for tests)

  import readers     (after putting pipeline/read/ on sys.path, or load it by its path)
  readers.chunks(text)   the text in parts of at most 3,000 characters, split at line ends, for the model's 8,192-token context
  readers.read(parts)    a reading of those parts, as a document
  readers.read(parts, answer={'id': section id, 'section': title, 'question': q, 'kinds': [...]})   a reading of a person's answer
  readers.check()        (available, reason) for the Apple reader
  readers.wishes(text, marked)   what a person wants from their doctors, a sentence at a time, by rules: the goals section's reader
"""
import os, re, json, subprocess, unicodedata

HERE = os.path.dirname(os.path.abspath(__file__))
SOURCE = os.path.join(HERE, 'reader.swift')
BINARY = os.path.join(HERE, '.build', 'reader')
SWIFTC = 'swiftc'   # the compiler; the tests point it elsewhere
PER_CHUNK = 120   # seconds
PASSES = 7        # a pasted text is read once for each section of the guided flow the model reads, each with its own fields (reader.swift)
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


# ---------------------------------------------------------------- goals, questions and the rest of what a person wants: read by rules
# Apple's model refuses a text of wishes and questions, or its guardrails stop it ("quiero bajar de peso"): 7 readings out of 9 when it
# was tried. These are plain lists, a sentence each, so they are read here. Accents and case are ignored.
_QUESTION = re.compile(r'\?\s*$|^\s*¿')
_UNKNOWN = re.compile(r'\b(nadie sabe|nadie me ha (explicado|dicho)|no se sabe|no sabemos|aun no se sabe|todavia no se sabe|nobody knows|no one knows|no one has (explained|told)|still (do not|don\'t) know)\b')
_IDEA = re.compile(r'\b(creo que|pienso que|sospecho que|tal vez|quiza|quizas|puede que|i think|i suspect|maybe|perhaps|my theory)\b')
_WISH = re.compile(r'\b(quiero|quisiera|me gustaria|necesito|deseo|espero|mi meta|mi objetivo|i want|i would like|i\'d like|i need|i hope|my goal)\b')
_TEST = re.compile(r'\b(examen|examenes|prueba|pruebas|analisis|estudio|estudios|laboratorio|laboratorios|medir|midan|midieran|polisomnografia|resonancia|tomografia|ecografia|'
                   r'ultrasonido|radiografia|biopsia|holter|endoscopia|colonoscopia|test|tests|scan|mri|x-ray|blood test|sleep study|measured|checked)\b')


_OTHER = re.compile(r'^\s*(chatgpt|gpt|assistant|asistente|ai|ia|claude|gemini|copilot|bot)\s*:', re.I)   # a line another voice said
_OWN = re.compile(r'^\s*(yo|me|user|usuario|you|tu|tú)\s*:\s*', re.I)


def wishes(text, marked):
    """What the text says the person wants, as the reader's proposals, one for each sentence: a question (it is written as one), a test
    wanted (it names a test or a study), something nobody knows yet, an idea of their own, or a goal. Without `marked` every
    sentence is taken, as a goal when it says nothing else. With `marked`, for a pasted text that is about more than this and may
    be a conversation, only a sentence that says in its own words that the person wants something or that nobody knows it is
    taken: never a question or a guess, which are as often the other side's, nor a line that another voice said ("ChatGPT: ...")."""
    out = []
    for line in (text or '').split('\n'):
        if marked and _OTHER.match(line): continue
        if marked: line = _OWN.sub('', line)
        for raw in re.split(r'(?<=[.!?…])\s+', line):
            s = raw.strip().rstrip('.!… ').strip()
            if len(re.sub(r'\W', '', s)) < 4: continue
            u = ''.join(c for c in unicodedata.normalize('NFD', s.lower()) if unicodedata.category(c) != 'Mn')
            wish = bool(_WISH.search(u))
            if marked: kind = 'unknown' if _UNKNOWN.search(u) else 'testWanted' if wish and _TEST.search(u) else 'goal' if wish else None
            else: kind = 'question' if _QUESTION.search(s) else 'unknown' if _UNKNOWN.search(u) else 'idea' if _IDEA.search(u) else 'testWanted' if _TEST.search(u) else 'goal'
            if kind: out.append({'kind': kind, 'text': s, 'quote': s})
    return out


def read(parts, answer=None):
    """A reading of the parts: {"available", "reason", "chunks": [one per part]}. With `answer` (the section's id and title, the
    question asked and the kinds expected) the parts are a person's own words in answer to that question, read with that section's
    fields, and each part comes back as {"ok": true, "proposals": [...]} with no "doc". The section id `paste` reads each part once
    for every section the model reads (PASSES times), and a part's "missed" lists the sections that couldn't be read for it. The
    goals section is read by rules (wishes), in a paste too. Stops with a message when the model isn't available, or the reader
    fails or runs past 120 seconds for each part and pass."""
    what = 'Your answer' if answer else 'The document'
    kind, path = _which()
    if kind == 'fixed':
        with open(path, encoding='utf-8') as f: return json.load(f)
    section = (answer or {}).get('id')
    if section == 'goals':   # read by rules: no model is asked, so none has to be there
        return {'available': True, 'reason': None, 'chunks': [{'ok': True, 'proposals': wishes(p, marked=False)} for p in parts]}
    ok, reason = check()
    if not ok: raise SystemExit(UNAVAILABLE.format(reason))
    timeout = max(1, len(parts)) * PER_CHUNK * (PASSES if answer and answer.get('id') == 'paste' else 1)
    sent = {'chunks': list(parts)}
    if answer: sent['answer'] = answer
    try: a = _run([], timeout, json.dumps(sent, ensure_ascii=False))
    except Failed as e: raise SystemExit(f'{what} could not be read: {e}.')
    if not a.get('available'): raise SystemExit(UNAVAILABLE.format(a.get('reason')))
    if not isinstance(a.get('chunks'), list): raise SystemExit(f'{what} could not be read: the reader gave no parts.')
    if section == 'paste':   # what the person wants is read by rules, from each part the model read
        for part, c in zip(parts, a['chunks']):
            if isinstance(c, dict) and c.get('ok'): c['proposals'] = list(c.get('proposals') or []) + wishes(part, marked=True)
    return a

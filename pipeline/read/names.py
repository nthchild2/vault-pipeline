"""Names in the record (English, with doses) and in documents (Spanish): one key for each, so they can be matched.

The catalogues are catalogue/medicines.json and catalogue/conditions.json. A name not in a catalogue keeps its own normalised form as its key.
"""
import os, re, json, unicodedata, functools

CODE = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
# A number followed by a unit is a dose ("25 µg", "0.5 mg", "2,000 IU"); the 3 in "D3" is not.
DOSE = re.compile(r'\d+(?:[.,]\d+)?\s*(?:mg|µg|μg|mcg|ug|g|ml|ui|iu|u|%)(?![a-z0-9])')
_cache = {}


@functools.lru_cache(maxsize=8192)
def norm(s):
    s = unicodedata.normalize('NFC', s or '').lower()
    s = DOSE.sub(' ', s)
    s = ''.join(c for c in unicodedata.normalize('NFD', s) if not unicodedata.combining(c))
    s = re.sub(r'[^\w\s]|_', ' ', s)
    return ' '.join(s.split())


def _catalogue(name):
    if name not in _cache:
        with open(os.path.join(CODE, 'catalogue', name), encoding='utf-8') as f: _cache[name] = json.load(f)
    return _cache[name]


def _section(kind):
    """The catalogue entries (key -> entry) for a kind of name: medication, condition or procedure."""
    if kind == 'medication': return dict(_catalogue('medicines.json')['medicines'])
    if kind == 'condition': return dict(_catalogue('conditions.json')['conditions'])
    c = _catalogue('conditions.json')
    return {**c.get('procedures', {}), **c.get('studies', {})}


@functools.lru_cache(maxsize=None)
def _names(kind):
    """(the normalised names of a kind, each with its key), and the same as a dict: worked out once, as the catalogues don't change while
    a script runs."""
    names = [(norm(x), k) for k, e in _section(kind).items() for x in [k, *e.get('names', [])]]
    exact = {}
    for x, k in names: exact.setdefault(x, k)
    return names, exact


@functools.lru_cache(maxsize=8192)
def _key(kind, name, prefix=True):
    n = norm(name)
    names, exact = _names(kind)
    if n in exact: return exact[n]
    best = None
    for x, k in names if prefix else ():
        if x and n.startswith(x + ' ') and (best is None or len(x) > len(best[0])): best = (x, k)
    return best[1] if best else n


def med_key(name): return _key('medication', name)
def condition_key(name): return _key('condition', name, prefix=False)   # exact names only: 'hipertension pulmonar' is not 'hta'
def procedure_key(name): return _key('procedure', name)


def display(kind, key, fallback):
    e = _section({'medicine': 'medication'}.get(kind, kind)).get(key)
    if e and e.get('display'): return e['display']
    fallback = fallback or ''
    return fallback[:1].upper() + fallback[1:]


def grp(key):
    return _section('medication').get(key, {}).get('grp', 'Other')


def test_matches(order_test, *names):
    """True when a name is one of the things ordered: 'TSH y T4 libre' is two tests, 'tsh' and 't4 libre'."""
    parts = [p for p in re.split(r'\s+y\s+|,|\+|/', (order_test or '').lower()) if norm(p)]
    for name in names:
        n = norm(name)
        if not n: continue
        for p in parts:
            if norm(p) == n or procedure_key(p) == procedure_key(n): return True
    return False

"""What a person says about their own health in the guided flow (the app's About you screen): the sections and their opening
questions, the kinds of entry and their fields, a reader's proposal checked against the person's own words, the answers kept in
record/confirmed.json folded into the flow's entries, and the comparison of a proposal with what is already there.

  answers = load('pipeline/read/answers.py')
  answers.SECTIONS            the sections in order: id, title, kinds, opening
  answers.KINDS               each kind's fields; answers.IDENTITY the ones that say which entry it is
  answers.section_of(kind, said_in)   the section an entry of that kind belongs to
  answers.key(kind, fields)   an entry's identity, or None when it has none ("Glucophage" and "metformina 850" are one medicine)
  answers.line(raw, text, today)      a reader's proposal as {kind, fields, approx, quote}, or None when it can't stand
  answers.written(kind, name, quote, text)   a name as the person wrote it (a letter or two off is put right), or None
  answers.fold(data)          the flow: every entry the answers make, and which questions are closed
  answers.step(flow, entry)   one more answers entry put into a flow; gives the (kind, key) of each entry it touched
  answers.Layer(vault, data)  the flow plus what the vault holds that the person didn't say: what a proposal is compared with
  answers.compare(p, layer)   p with `compare` (new, matches, upgrades, changes or disagrees), `on_file` and `says`
  answers.describe(kind, fields, approx)   one plain line for an entry
  answers.choice(kind, field, value)       a field with a fixed set of values, in the flow's own word ("sí" is yes), or None
  answers.fact_value(key, value, quote, today)   a fact's value in Profile's form, or None when it can't be read

Nothing here writes. A medication's dates are kept as full days (a year or a month becomes its first day for a start and its last
for a stop, marked approximate); a condition's since and a procedure's date stay as the person gave them.
"""
import os, re, sqlite3, importlib.util


def _load(name):
    p = os.path.join(os.path.dirname(os.path.abspath(__file__)), name + '.py')
    s = importlib.util.spec_from_file_location(name, p)
    m = importlib.util.module_from_spec(s)
    s.loader.exec_module(m)
    return m


names, quotes, said = _load('names'), _load('quotes'), _load('said')

LISTS = ('goal', 'question', 'test_wanted', 'idea', 'unknown')
SECTIONS = [
    dict(id='about', title='About you', kinds=('fact',),
         opening='Tell us a little about yourself: your name, where you live, and anything your doctors should always know, such as allergies.'),
    dict(id='conditions', title='Conditions', kinds=('condition',), opening='What health conditions have you been diagnosed with, or suspect you have?'),
    dict(id='medicines', title='Medicines, now and before', kinds=('medication',), opening='What medicines do you take now, and which have you taken before?'),
    dict(id='procedures', title='Surgeries and procedures', kinds=('procedure',), opening='Have you had any surgeries or procedures? Tell us what and when.'),
    dict(id='symptoms', title='Symptoms', kinds=('symptom',), opening='What symptoms bother you, and in which part of your life or body?'),
    dict(id='effects', title='What treatments did', kinds=('effect',), opening='Did any medicine make a difference to how you feel, better or worse?'),
    dict(id='care_team', title='Care team', kinds=('care_team',), opening='Who looks after your health: your doctors, therapists and others?'),
    dict(id='goals', title='Goals and questions for your doctors', kinds=LISTS,
         opening="What do you want from your doctors? Goals, questions you want answered, tests you'd like, and things nobody knows yet."),
]
KINDS = {
    'fact': ('key', 'value'),
    'condition': ('name', 'status', 'since', 'basis', 'treated_with'),
    'medication': ('name', 'dose', 'how_often', 'start', 'stop', 'still', 'why_stopped', 'by', 'changed'),
    'procedure': ('name', 'date', 'where', 'by', 'why'),
    'symptom': ('area', 'item', 'how_long', 'better_worse'),
    'effect': ('treatment', 'area', 'effect', 'note'),
    'care_team': ('name', 'role', 'where'),
    **{k: ('text',) for k in LISTS},
    'event': ('title', 'date', 'category'),
}
IDENTITY = {'fact': ('key',), 'condition': ('name',), 'medication': ('name',), 'procedure': ('name',), 'symptom': ('area', 'item'),
            'effect': ('treatment', 'area'), 'care_team': ('name',), **{k: ('text',) for k in LISTS}, 'event': ('title', 'date')}
FACT_KEYS = ('name', 'birth_date', 'sex', 'height_cm', 'blood_type', 'drug_allergies', 'other_allergies', 'tobacco', 'alcohol', 'location', 'family_history')
FACT_LABELS = dict(name='Name', birth_date='Date of birth', sex='Sex', height_cm='Height', blood_type='Blood type', drug_allergies='Drug allergies',
                   other_allergies='Other allergies', tobacco='Tobacco', alcohol='Alcohol', location='Where you live', family_history='Family history')
DATES = {'condition': ('since',), 'medication': ('start', 'stop', 'changed'), 'procedure': ('date',), 'event': ('date',)}
AREA = ('how_long', 'better_worse')   # what is said of a whole symptom area, whichever of its entries holds it

# the reader's own names (reader.swift) for kinds and fields
READER_KINDS = {'careTeam': 'care_team', 'testWanted': 'test_wanted'}
READER_FIELDS = {'how_often': 'howOften', 'why_stopped': 'whyStopped', 'treated_with': 'treatedWith', 'how_long': 'howLong', 'better_worse': 'betterWorse', 'where': 'place'}

# a field with a fixed set of values, and the words a person or the reader may use for each
_WORDS = {
    ('condition', 'status'): {'active': 'active activo activa actual current ongoing vigente', 'being looked into': 'being looked into|en estudio|en investigacion|watch|sospecha|suspected',
                              'past': 'past pasado pasada resuelto resuelta resolved curado curada'},
    ('condition', 'basis'): {'diagnosed': 'diagnosed diagnosticado diagnosticada diagnostico doctor medico', 'suspected': 'suspected sospecha sospechado sospechada suspicion'},
    ('medication', 'still'): {'yes': 'yes si true y s actual current', 'no': 'no false n'},
    ('effect', 'effect'): {'better': 'better mejor mejoro improved', 'worse': 'worse peor empeoro', 'mixed': 'mixed mixto mixta', 'none': 'none ninguno ninguna nada|no change|sin cambio',
                           'unclear': 'unclear|no claro|no se|not sure|incierto'},
    ('event', 'category'): {'illness': 'illness enfermedad', 'injury': 'injury lesion accidente caida', 'visit': 'visit visita consulta hospitalizacion',
                            'procedure': 'procedure procedimiento cirugia', 'other': 'other otro otra'},
}
CHOICES = {k: tuple(v) for k, v in _WORDS.items()}
_CHOICE = {k: {quotes.unaccented(w): c for c, ws in v.items() for w in ([c] + (ws.split('|') if '|' in ws else ws.split()))} for k, v in _WORDS.items()}
LABELS = dict(how_often='how often', why_stopped='why it stopped', treated_with='treated with', how_long='how long', better_worse='what makes it better or worse',
              by='by', still='still taking it', value='value')

DEVICE = {'DateOfBirth': 'birth_date', 'BiologicalSex': 'sex', 'BloodType': 'blood_type'}   # the Apple Health profile's keys, as Profile's


def device_value(apple_key, v):
    """An Apple Health profile value as Profile writes it ('HKBloodTypeAPositive' is 'A+'), or None for one that isn't set."""
    v = (v or '').strip()
    if apple_key == 'DateOfBirth': return v[:10] if re.match(r'\d{4}-\d{2}-\d{2}', v) else None
    if apple_key == 'BiologicalSex':
        v = v.replace('HKBiologicalSex', '')
        return v if v in ('Female', 'Male', 'Other') else None
    if apple_key == 'BloodType':
        m = re.fullmatch(r'(?:HKBloodType)?(AB|A|B|O)(Positive|Negative)', v)
        return m[1] + ('+' if m[2] == 'Positive' else '-') if m else None
    return None


def section_of(kind, said_in):
    """The section an entry belongs to: its kind's own; an event belongs where it was said, and one from a pasted text to About you."""
    if kind == 'event': return 'about' if said_in == 'paste' else said_in
    for s in SECTIONS:
        if kind in s['kinds']: return s['id']
    return said_in


def key(kind, fields):
    """Which entry this is, or None when it can't be told. A symptom may name only its area, and an event may have no date yet: the
    flow asks for the rest."""
    f = lambda k: (fields.get(k) or '').strip()
    if kind == 'medication': return names.med_key(f('name')) or None
    if kind == 'condition': return names.condition_key(f('name')) or None
    if kind == 'procedure': return names.procedure_key(f('name')) or None
    if kind == 'care_team': return names.norm(f('name')) or None
    if kind in LISTS: return names.norm(f('text')) or None
    if kind == 'fact': return f('key') or None
    if kind == 'symptom': return f'{names.norm(f("area"))}|{names.norm(f("item"))}' if names.norm(f('area')) else None
    if kind == 'effect':
        t, a = names.med_key(f('treatment')), names.norm(f('area'))
        return f'{t}|{a}' if t and a else None
    if kind == 'event': return f'{names.norm(f("title"))}|{f("date")}' if names.norm(f('title')) else None
    return None


def _number(x):
    return str(int(x)) if float(x) == int(x) else str(x)


def _fact(k, value, quote, today):
    """A fact's value in Profile's form, or None when it can't be read: a birth date as a date written in the quote, a height in
    centimetres ('1.65' is 165), a blood type as 'A+', a sex as Female, Male or Other."""
    v = (value or '').strip()
    if not v: return None
    if k == 'birth_date':
        d = said.date(quote, today) or said.date(v, today)
        return d[0] if d else None
    if k == 'height_cm':
        ns = quotes.numbers(v)
        if not ns: return None
        n = ns[0] * 100 if ns[0] < 3 else ns[0]
        return _number(round(n, 1)) if 30 <= n <= 250 else None
    if k == 'sex':
        return {'female': 'Female', 'femenino': 'Female', 'mujer': 'Female', 'f': 'Female', 'male': 'Male', 'masculino': 'Male', 'hombre': 'Male', 'm': 'Male',
                'other': 'Other', 'otro': 'Other'}.get(quotes.unaccented(v))
    if k == 'blood_type':
        s = quotes.unaccented(v).upper().replace('POSITIVO', '+').replace('POSITIVE', '+').replace('NEGATIVO', '-').replace('NEGATIVE', '-').replace(' ', '')
        s = re.sub(r'^0', 'O', s)
        return s if re.fullmatch(r'(AB|A|B|O)[+-]', s) else None
    return v


# parts of words that say one of a field's values when the value isn't one of the words above: the reader answers "un doctor
# diagnosticó" for diagnosed. In order: the first that is found decides
_STEMS = {
    ('condition', 'status'): (('being looked into', ('estudio', 'looked', 'investig', 'sospech', 'suspect')), ('past', ('pasad', 'past', 'resuel', 'resolv', 'curad')),
                              ('active', ('activ', 'actual', 'current', 'ongoing'))),
    ('condition', 'basis'): (('suspected', ('sospech', 'suspect', 'suspic')), ('diagnosed', ('diagnos', 'doctor', 'medic'))),
    ('medication', 'still'): (('no', ('ya no', 'no longer', 'stopped')),),
    ('effect', 'effect'): (('better', ('mejor', 'better', 'improv')), ('worse', ('peor', 'worse', 'empeor')), ('mixed', ('mixt', 'mixed')),
                           ('none', ('ningun', 'nada')), ('unclear', ('incierto',))),
}
_NOT = re.compile(r'\b(no|not|sin|never|nunca|without)\b')


def choice(kind, field, value):
    """The value of a field that takes one of a fixed set (CHOICES), in the flow's own word, or None when it is none of them."""
    v = quotes.unaccented(str(value or '')).strip(' .!¡')
    exact = _CHOICE[(kind, field)].get(v)
    if exact or not v: return exact
    # a part of a word says the value only at a word's start ("inactiva" is not active) and never in words that deny it ("no mejoró")
    if (kind, field) != ('medication', 'still') and _NOT.search(v): return None
    return next((c for c, stems in _STEMS.get((kind, field), ()) if any(re.search(r'\b' + re.escape(st), v) for st in stems)), None)


_ARTICLE = re.compile(r'^(?:la|el|los|las|un|una|the|an?)\s+', re.I)


def _distance(a, b):
    """How many letters have to change, be added or be taken out to make one word the other."""
    row = list(range(len(b) + 1))
    for i, x in enumerate(a, 1):
        prev, row[0] = row[0], i
        for j, y in enumerate(b, 1):
            prev, row[j] = row[j], min(row[j] + 1, row[j - 1] + 1, prev + (x != y))
    return row[-1]


def written(kind, name, quote, text):
    """A name as the person wrote it, or None when they didn't write it. The reader now and then gives a name that is a letter or two
    off ("hipertiroidismo" where the text says "hipotiroidismo", which is another disease), or one of its own making. A name counts
    when the text writes it, or writes another of its catalogue names (the reader's "Omeprazole" for "omeprazol"). Failing that, each
    word of it the text doesn't have is replaced by the word of the proposal's own quote that is one or two letters away; a name
    with a word that has no such neighbour is not the person's."""
    name = _ARTICLE.sub('', (name or '').strip())
    n, t = names.norm(name), f' {names.norm(text)} '
    if not n: return None
    if f' {n} ' in t: return name
    if kind in ('medication', 'condition', 'procedure'):
        k = key(kind, {'name': name})
        if any(f' {names.norm(x)} ' in t for x in [k, *names._section(kind).get(k, {}).get('names', [])] if names.norm(x)): return name
    said_words = [w for w in re.findall(r'[^\W\d_]+', quote or '') if len(names.norm(w)) >= 5]
    out = []
    for w in name.split():
        nw = names.norm(w)
        if f' {nw} ' in t or (len(nw) < 4 and not any(ch.isdigit() for ch in nw)): out.append(w); continue
        if any(ch.isdigit() for ch in nw): return None      # a number in a name is part of what it is: "tipo 2" is not "tipo 1"
        d, near = min(((_distance(nw, names.norm(o)), o) for o in said_words), default=(9, None))
        if d > 2 or d / len(nw) > 0.34: return None
        out.append(near)
    return ' '.join(out)


fact_value = _fact


def line(raw, text, today):
    """A reader's proposal about a person's answer, as {kind, fields, approx, quote}: its fields under the record's names, each date
    kept only as the quote writes it (or as the quote says it in words: "hace dos años"), a dose only when the quote writes its
    numbers, a choice in the flow's own words, and any other words only when the text has them. `approx` lists the date fields that were said approximately, or given as a year or
    a month where a day is kept. None when the quote isn't in the text, the kind isn't one, the proposal doesn't say which entry it
    is, or it is a fact the flow doesn't keep."""
    kind = READER_KINDS.get(raw.get('kind'), raw.get('kind'))
    if kind not in KINDS: return None
    quote = (raw.get('quote') or '').strip()
    if not quotes.found(quote, text): return None
    f = {}
    for k in KINDS[kind]:
        v = raw.get(READER_FIELDS.get(k, k))
        if v is None: v = raw.get(k)
        f[k] = (str(v).strip() or None) if v is not None else None
    approx = set()
    if kind == 'fact':
        f['key'] = quotes.unaccented(f['key'] or '').replace(' ', '_') or None
        if f['key'] not in FACT_KEYS: return None
        said_as = f['value']
        f['value'] = _fact(f['key'], f['value'], quote, today)
        if f['value'] is None: return None
        # words about the person have to be in the proposal's own quote ("Penicilina" is not in "no tengo alergias")
        if f['value'] == (said_as or '').strip() and not quotes.found(f['value'], quote): return None
    words, used = said.date(quote, today), set()
    for k in DATES.get(kind, ()):
        m = re.match(r'\d{4}(?:-\d{2}(?:-\d{2})?)?', f[k] or '')
        given = m.group() if m else None
        # as much of the reader's date as the quote writes: its day, its month or only its year (a month the reader added is dropped)
        there = next((given[:n] for n in (10, 7, 4) if given and len(given) >= n and quotes.date_in(given[:n], quote) and (n == len(given) or given[:n] not in used)), None)
        if there: v, about = there, bool(words and words[1] and words[0][:4] == there[:4])
        # or the date the quote says in words ("hace dos años"), when it is of the year the reader gave: never another date of the quote
        elif given and words and words[0] not in used and words[0][:4] == given[:4]: v, about = words
        else: f[k] = None; continue
        used.add(v)
        if kind == 'medication':
            if len(v) < 10: about = True
            v = said.last_day(v) if k == 'stop' else said.first_day(v)
        f[k] = v
        if about: approx.add(k)
    if kind == 'medication' and f['dose']:
        ns = quotes.numbers(f['dose'])
        if not ns or not all(quotes.number_in(n, quote) for n in ns): f['dose'] = None
    for (kd, k) in _CHOICE:
        if kd == kind and f[k]: f[k] = choice(kind, k, f[k]) or ('other' if k == 'category' else None)
    # words in a field have to be in the proposal's own quote: the reader fills a field the text gives nothing for with "no especificado",
    # or with what the text says of something else. Not so what
    # is checked in its own way (what the entry is, a date, a dose, a choice, a fact's value) or an area, the reader's word for a part of life
    for k in KINDS[kind]:
        if f[k] and k not in IDENTITY[kind] and k not in DATES.get(kind, ()) and (kind, k) not in _CHOICE and k not in ('dose', 'value') and not quotes.found(f[k], quote):
            f[k] = None
    # what it is called has to be the person's own word for it
    if kind in ('medication', 'condition', 'procedure', 'care_team'): f['name'] = written(kind, f['name'], quote, text)
    if kind == 'effect': f['treatment'] = written('medication', f['treatment'], quote, text)
    k = key(kind, f)
    if k is None: return None
    if kind in ('medication', 'condition', 'procedure'): f['name'] = names.display(kind, k, f['name'])
    if kind == 'effect': f['treatment'] = names.display('medication', names.med_key(f['treatment']), f['treatment'])
    if kind in ('symptom', 'effect'): f['area'] = f['area'][:1].upper() + f['area'][1:]
    return dict(kind=kind, fields=f, approx=sorted(approx), quote=quote)


# ---------------------------------------------------------------- the flow: the answers in confirmed.json, folded
class Flow:
    """Every entry the answers make, in the order they were added, and what was closed along the way."""
    def __init__(self):
        self.entries = {}       # (kind, key) -> {kind, key, section, fields, approx: set, said, changes: [], quote}
        self.closed = set()     # (kind, key, field): answered with "I don't know" or "Skip", so not asked again
        self.unknown = set()    # the closed ones that were "I don't know"
        self.done = set()       # sections the person said hold nothing more
        self.answered = set()   # sections whose opening question has an added answer
        self.told = []          # each answer as the person wrote it: {seq, section, question, text, said, added}

    def find(self, kind, key):
        """The key under which this entry is in the flow, or None. An event said once without a date and once with one is one event,
        when only one event has that title."""
        if (kind, key) in self.entries: return key
        if kind == 'event' and key:
            title = key.split('|')[0] + '|'
            same = [k for (kd, k) in self.entries if kd == 'event' and k.startswith(title)]
            if len(same) == 1 and (key == title or same[0] == title): return same[0]
        return None

    def areas(self):
        """The symptom areas in the order they were first named: {area, key (its first entry's), items, how_long, better_worse}."""
        out = {}
        for (kind, k), e in self.entries.items():
            if kind != 'symptom': continue
            a = out.setdefault(names.norm(e['fields']['area']), dict(area=e['fields']['area'], key=k, items=[], how_long=None, better_worse=None))
            if e['fields'].get('item'): a['items'].append(e['fields']['item'])
            for x in AREA:
                if a[x] is None and e['fields'].get(x): a[x] = e['fields'][x]
        return list(out.values())

    def of(self, kind):
        return [e for (kd, _), e in self.entries.items() if kd == kind]


def _entry(kind, key, section, said_on, quote=None):
    return dict(kind=kind, key=key, section=section, fields={k: None for k in KINDS[kind]}, approx=set(), said=said_on, changes=[], quote=quote)


def _set(e, k, v, about):
    e['fields'][k] = v
    (e['approx'].add if about else e['approx'].discard)(k)


def _answer(F, e):
    if e.get('section') != 'paste': F.answered.add(e.get('section'))
    props, touched = {p['n']: p for p in e.get('proposals') or []}, []
    F.told.append(dict(seq=e.get('seq'), section=e.get('section'), question=e.get('question'), text=e.get('text'), said=e.get('said'),
                       added=sum(1 for c in e.get('choices') or [] if c.get('take'))))
    for c in e.get('choices') or []:
        p = props.get(c.get('n'))
        if not p or not c.get('take'): continue
        kind = p['kind']
        f = {**{k: None for k in KINDS[kind]}, **(p.get('fields') or {}), **{k: (v if v not in ('', None) else None) for k, v in (c.get('fields') or {}).items()}}
        k = key(kind, f)
        if k is None: continue
        # a review edit is compared again when it is added (loaders/tell.py), and what that gave is kept on the choice
        verdict, about = c.get('compare') or p.get('compare') or 'new', set(c['approx'] if 'approx' in c else p.get('approx') or [])
        if verdict == 'matches' or (verdict == 'disagrees' and c.get('settle') != 'said'): continue
        at = F.find(kind, k)
        touched.append((kind, k if at is None else at))
        if at is None:
            x = F.entries[(kind, k)] = _entry(kind, k, p.get('section') or section_of(kind, e.get('section')), e.get('said'), p.get('quote'))
            for fk, v in f.items(): _set(x, fk, v, fk in about and v is not None)
            # a change of dose told the first time the medicine is named: what was taken before it is not known
            if kind == 'medication' and f.get('changed') and f.get('dose'): x['changes'].append(dict(date=f['changed'], dose=f.get('dose'), was=None))
            continue
        x = F.entries[(kind, at)]
        # a change of dose told with the medicine, in the same answer or as its own line: "850 desde 2022; la subieron a 1000 en marzo de 2025"
        if kind == 'medication' and verdict in ('new', 'upgrades') and f.get('changed') and f.get('dose') and x['fields'].get('dose') \
           and _agrees('medication', 'dose', f['dose'], x['fields']['dose']) != 'same': verdict = 'changes'
        if verdict == 'changes':
            x['changes'].append(dict(date=f.get('changed'), dose=f.get('dose'), was=x['fields'].get('dose')))
            latest = max((c for c in x['changes'] if c.get('date')), key=lambda c: c['date'], default=None)   # told in any order: the latest is the dose now
            _set(x, 'dose', (latest or x['changes'][-1]).get('dose'), False)
        for fk, v in f.items():
            if v is None or fk in IDENTITY[kind] or fk == 'changed': continue
            if x['fields'][fk] is None or verdict == 'disagrees': _set(x, fk, v, fk in about)   # disagrees, settled as said: the answer's value
    return touched


def step(F, e):
    """One more entry of confirmed.json's answers put into the flow. Gives the (kind, key) of every flow entry it touched, so that a
    build can write just those again."""
    what = e.get('kind')
    if what == 'answer': return _answer(F, e)
    if what == 'done': F.done.add(e.get('section')); return []
    ref = e.get('entry') or {}
    kind, k = ref.get('kind'), ref.get('key')
    if kind not in KINDS or not k: return []
    at = F.find(kind, k) or k
    if what == 'close':
        F.closed.add((kind, at, e.get('field')))
        if e.get('how') == 'unknown': F.unknown.add((kind, at, e.get('field')))
    elif what == 'fill':
        x = F.entries.get((kind, at))
        if x is None:   # a question about something the flow had no entry for yet: a fact, or a row the vault holds
            x = F.entries[(kind, at)] = _entry(kind, at, e.get('section') or section_of(kind, 'about'), e.get('said'))
            x['fields'][IDENTITY[kind][0]] = at if kind == 'fact' else ref.get('name') or at
        if e.get('field') in x['fields']: _set(x, e['field'], e.get('value'), bool(e.get('approx')))
    elif what == 'correct':
        if e.get('withdraw'): F.entries.pop((kind, at), None); return [(kind, at)]
        x = F.entries.get((kind, at))
        for fk, v in (e.get('fields') or {}).items():
            if x and fk in x['fields']: _set(x, fk, v if v not in ('', None) else None, fk in (e.get('approx') or []))
    else: return []
    return [(kind, at)]


def in_order(entries):
    """Entries in the order they were added: by seq, and one without a seq before every one with, in file order."""
    return [e for _, e in sorted(enumerate(entries or []), key=lambda x: (x[1].get('seq') is not None, x[1].get('seq') or 0, x[0]))]


def fold(data):
    """The flow the answers make, replayed in the order they were added."""
    F = Flow()
    for e in in_order(data.get('answers')): step(F, e)
    return F


# ---------------------------------------------------------------- what a proposal is compared with
class Layer:
    """The flow, plus the vault's rows the person didn't say (documents, devices, what was worked out), read once. The vault's own
    reported rows are left out: while it is rebuilt they lag behind the answers, and the flow's entries say the same."""
    def __init__(self, vault_path, data):
        self.flow = fold(data)
        self.rows = {}     # (kind, key) -> (fields, 'document' | 'device')
        self.device = {}   # birth_date, sex, blood_type, height_cm: whichever the exports hold
        try: db = sqlite3.connect(f'file:{vault_path}?mode=ro', uri=True)
        except sqlite3.Error: return
        db.row_factory = sqlite3.Row
        def rows(sql):
            try: return [dict(r) for r in db.execute(sql)]
            except sqlite3.Error: return []     # a missing table or column: nothing is on file
        where = lambda b: 'device' if b == 'device' else 'document'
        not_said = "coalesce(basis, '') <> 'reported'"
        for r in rows(f'SELECT name, start, "end", dose, how_often, basis FROM treatments WHERE {not_said} AND kind IN (\'span\', \'undated\') ORDER BY start'):
            k = names.med_key(r['name'])
            if k: self.rows[('medication', k)] = (dict(name=names.display('medication', k, r['name']), dose=r['dose'], how_often=r['how_often'], start=(r['start'] or '')[:10] or None,
                                                       stop=(r['end'] or '')[:10] or None, still='no' if r['end'] else None), where(r['basis']))   # the latest course
        state = {'active': 'active', 'watch': 'being looked into', 'past': 'past', 'resolved': 'past'}
        for r in rows(f'SELECT name, since, state, basis FROM conditions WHERE {not_said}'):
            k = names.condition_key(r['name'])
            if k: self.rows[('condition', k)] = (dict(name=r['name'], since=r['since'], status=state.get(r['state']), basis='diagnosed' if r['basis'] == 'documented' else None), where(r['basis']))
        for r in rows(f'SELECT name, date, "where", by, detail, basis FROM surgeries WHERE {not_said}'):
            k = names.procedure_key(r['name'])
            if k: self.rows[('procedure', k)] = ({'name': r['name'], 'date': r['date'], 'where': r['where'], 'by': r['by'], 'why': r['detail']}, where(r['basis']))
        for r in rows(f'SELECT name, role, note, basis FROM care_team WHERE {not_said}'):
            k = names.norm(r['name'])
            if k: self.rows[('care_team', k)] = ({'name': r['name'], 'role': r['role'], 'where': r['note']}, where(r['basis']))
        for r in rows(f"SELECT key, value, basis FROM profile_facts WHERE {not_said} AND key NOT LIKE 'apple_health.%'"):
            if r['key'] in FACT_KEYS and r['value']: self.rows[('fact', r['key'])] = (dict(key=r['key'], value=r['value']), where(r['basis']))
        for r in rows("SELECT key, value FROM profile_facts WHERE key LIKE 'apple_health.%'"):
            k, v = DEVICE.get(r['key'][len('apple_health.'):]), device_value(r['key'][len('apple_health.'):], r['value'])
            if k and v: self.device[k] = v
        for r in rows("SELECT value, unit FROM records WHERE type IN ('Height', 'HeightCm', 'HKQuantityTypeIdentifierHeight') AND value IS NOT NULL ORDER BY start DESC LIMIT 1"):
            cm = {'cm': 1, '': 1, 'm': 100, 'in': 2.54, 'ft': 30.48}.get((r['unit'] or '').strip().lower())
            if cm: self.device['height_cm'] = _number(round(r['value'] * cm, 1))
        for k, v in self.device.items(): self.rows.setdefault(('fact', k), (dict(key=k, value=v), 'device'))
        db.close()

    def on_file(self, kind, key):
        """The entry as it stands: {key, fields, from, in_flow}. The flow's fields lie over the vault row's, and `from` says where each
        came from: said, document or device. None when neither holds it."""
        at, row = self.flow.find(kind, key), self.rows.get((kind, key))
        if at is None and row is None: return None
        fields, origin = {k: None for k in KINDS[kind]}, {}
        for k, v in (row[0] if row else {}).items():
            if v not in (None, ''): fields[k] = v; origin[k] = row[1]
        if at is not None:
            for k, v in self.flow.entries[(kind, at)]['fields'].items():
                if v is not None: fields[k] = v; origin[k] = 'said'
            if kind == 'symptom':
                area = next(a for a in self.flow.areas() if names.norm(a['area']) == names.norm(fields['area']))
                for k in AREA:
                    if area[k] is not None: fields[k] = area[k]; origin[k] = 'said'
        return {'key': at if at is not None else key, 'fields': fields, 'from': origin, 'in_flow': at is not None}


# ---------------------------------------------------------------- one plain line for an entry
def _dose_parts(s):
    s = (s or '').lower().replace('μ', 'µ').replace('mcg', 'µg')
    return quotes.numbers(s), re.sub(r'[\d\s.,/]+', '', s)


def _agrees(kind, k, new, have):
    """'same', 'fills' (the new value says more: a full date where a year was on file) or 'differs'."""
    if k == 'dose':
        (n1, u1), (n2, u2) = _dose_parts(new), _dose_parts(have)
        return 'same' if n1 == n2 and (u1 == u2 or not u1 or not u2) else 'differs'
    if k in DATES.get(kind, ()):
        if new == have or have.startswith(new): return 'same'
        return 'fills' if new.startswith(have) else 'differs'
    a, b = quotes.unaccented(str(new)), quotes.unaccented(str(have))
    if a == b: return 'same'
    return 'same' if kind != 'fact' and names.norm(a) and names.norm(a) == names.norm(b) else 'differs'


def _day(v, about, last=False):
    """A date as it was said: a medication's first or last day of a year or a month, kept approximate, is that year or month again."""
    if about and len(v or '') == 10:
        if v.endswith('-12-31' if last else '-01-01'): v = v[:4]
        elif v == (said.last_day(v[:7]) if last else v[:7] + '-01'): v = v[:7]
    return f'about {v}' if about else v


def _head(kind, f):
    g = lambda k: (f.get(k) or '').strip()
    if kind == 'medication': return ' '.join(x for x in (g('name'), g('dose')) if x)
    if kind == 'symptom': return f'{g("area")}: {g("item")}' if g('item') else g('area')
    if kind == 'effect': return f'{g("treatment")} on {g("area")}'
    if kind == 'fact': return f'{FACT_LABELS.get(g("key"), g("key"))}: {g("value")}' + (' cm' if g('key') == 'height_cm' else '')
    if kind in LISTS: return g('text')
    return g('title') if kind == 'event' else g('name')


def _details(kind, f, approx=()):
    g = lambda k: (f.get(k) or '').strip()
    day = lambda k, last=False: _day(g(k), k in approx, last)
    if kind == 'medication':
        return [x for x in (g('how_often'), g('start') and f'since {day("start")}', g('changed') and f'this dose from {day("changed")}', g('stop') and f'until {day("stop", True)}',
                            not g('stop') and g('still') == 'no' and 'stopped', g('why_stopped') and f'stopped: {g("why_stopped")}', g('by') and f'prescribed by {g("by")}') if x]
    if kind == 'condition':
        return [x for x in (g('status'), g('since') and f'since {day("since")}', g('basis') == 'suspected' and 'your own suspicion', g('treated_with') and f'treated with {g("treated_with")}') if x]
    if kind == 'procedure': return [x for x in (g('date') and day('date'), g('where'), g('by') and f'by {g("by")}', g('why')) if x]
    if kind == 'symptom': return [x for x in (g('how_long'), g('better_worse')) if x]
    if kind == 'effect': return [x for x in (g('effect'), g('note')) if x]
    if kind == 'care_team': return [x for x in (g('role'), g('where')) if x]
    if kind == 'event': return [x for x in (g('date') and day('date'), g('category') not in ('', 'other') and g('category')) if x]
    return []


def describe(kind, fields, approx=()):
    """One plain line for an entry: "Metformin 850, dos veces al día, since about 2022"."""
    return ', '.join([_head(kind, fields)] + _details(kind, fields, approx))


def compare(p, layer):
    """The proposal with three keys added: `compare`, `on_file` (the entry it was compared with, as Layer.on_file gives it, or None)
    and `says`, one plain line for the review. An answer has no document date, so nothing is compared by date: an entry not there is
    new; one that fills an empty field upgrades; one that says the same matches; one that says otherwise disagrees, and the person
    settles it. Only a medication whose answer dates a change of dose ("lo subieron a 20 en marzo de 2025") changes over time, and a
    fact the exports gave is upgraded by what the person says."""
    kind, f, approx = p['kind'], p['fields'], p.get('approx') or ()
    k = key(kind, f)
    of = layer.on_file(kind, k) if k else None
    out = lambda verdict, says: {**p, 'compare': verdict, 'on_file': of, 'says': says}
    if of is None: return out('new', f'{_head(kind, f)}: new' + ''.join(f', {d}' for d in _details(kind, f, approx)))
    # the entry by the name it already has: "Metformin", whichever of its names this answer used
    name = FACT_LABELS.get(f.get('key'), f.get('key')) if kind == 'fact' else of['fields'].get('name') or _head(kind, f)
    label = lambda fk: LABELS.get(fk, fk.replace('_', ' '))
    fills, differs = [], []
    for fk in KINDS[kind]:
        v = f.get(fk)
        if v is None or fk in IDENTITY[kind] or fk == 'changed': continue
        have = of['fields'].get(fk)
        how = 'fills' if have is None else _agrees(kind, fk, v, have)
        if how == 'fills': fills.append(fk)
        elif how == 'differs': differs.append(fk)
    if differs:
        if kind == 'medication' and f.get('changed') and differs == ['dose']:
            return out('changes', f'{name}: dose {f["dose"]} from {_day(f["changed"], "changed" in approx)} (was {of["fields"]["dose"]})')
        if kind == 'fact' and of['from'].get('value') == 'device':
            return out('upgrades', f'{name}: {f["value"]} (Apple Health says {of["fields"]["value"]})')
        where = 'you said before' if all(of['from'].get(fk) == 'said' for fk in differs) else 'on file'
        return out('disagrees', f'{name}: ' + '; '.join(f'{label(fk)} {f[fk]} ({where}: {of["fields"][fk]})' for fk in differs))
    if fills: return out('upgrades', f'{name}: adds ' + ', '.join(f'{label(fk)} ({f[fk]})' for fk in fills))
    return out('matches', f'{name}: already ' + ('added' if of['in_flow'] else 'on file'))

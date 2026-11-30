"""Dates a person says in words, and "I don't know" in words. A person answering a question writes "desde 2022", "en marzo de 2025",
"hace dos años" or "no me acuerdo"; this reads those without a model.

  said = load('pipeline/read/said.py')
  said.date(text, today)   the first date in the text and whether it was said approximately: ('2022', False), ('2025-03', False),
                           ('2009-03-12', False), ('2019', True); None when the text gives no date with a year
  said.dont_know(text)     True when the whole answer is "I don't know" in some form
  said.first_day(value)    the first day of a year or a month ('2022' -> '2022-01-01'); a full day is itself
  said.last_day(value)     the last day of a year or a month ('2024-02' -> '2024-02-29'); a full day is itself

`today` is YYYY-MM-DD and is only used for dates counted back from it ("hace dos años", "last year"), which are always approximate.
Numbers are day first (12/03/2009 is 12 March), as quotes.py reads them.
"""
import os, re, calendar, importlib.util
from datetime import date as _date

_p = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'quotes.py')
_s = importlib.util.spec_from_file_location('quotes', _p)
quotes = importlib.util.module_from_spec(_s)
_s.loader.exec_module(quotes)

_MONTH = '(' + '|'.join(sorted(quotes.MONTHS, key=len, reverse=True)) + r')\.?'
_OF = r'(?:\s+(?:de|del|of))?'
# what marks a date as approximate, standing before it ("como en 2019", "mid-2023") or after it ("2019 más o menos")
_ABOUT = r'(?:about|around|circa|roughly|como|mas o menos|alrededor de|aprox|aproximadamente|mid|mediados|~)'
_BEFORE = re.compile(r'(?:^|[^a-z0-9])' + _ABOUT + r'[\s.-]*(?:(?:en|de|del|el|la|in|of|the)\s+)*$')
_AFTER = re.compile(r'[\s,]*(?:mas o menos|aprox|aproximadamente|approximately|approx|or so)(?![a-z])')
_COUNT = dict(un=1, una=1, uno=1, dos=2, tres=3, cuatro=4, cinco=5, seis=6, siete=7, ocho=8, nueve=9, diez=10,
              a=1, an=1, one=1, two=2, three=3, four=4, five=5, six=6, seven=7, eight=8, nine=9, ten=10)
_N = r'(\d{1,2}|' + '|'.join(sorted(_COUNT, key=len, reverse=True)) + ')'
_UNIT = r'(?!\s*(?:mg|mcg|ug|µg|μg|g|ml|ui|iu|u|unidades|units)\b)'   # "2000 UI" is a dose, not a year
_YEAR = r'(19\d\d|20\d\d|2100)'

# each: a pattern, and what its groups give as (year, month, day)
_FORMS = [
    (re.compile(r'(?<!\d)' + _YEAR + r'-(\d{1,2})(?:-(\d{1,2}))?(?!\d)'), lambda m: (m[1], m[2], m[3])),                       # 2023-07, 2023-07-15
    (re.compile(r'(?<!\d)(\d{1,2})[/.-](\d{1,2})[/.-]' + _YEAR + r'(?!\d)'), lambda m: (m[3],) + _day_first(m[1], m[2])),      # 12/03/2009
    (re.compile(r'(?<!\d)(\d{1,2})[/.-]' + _YEAR + r'(?!\d)'), lambda m: (m[2], m[1], None)),                                  # 03/2009
    (re.compile(r'(?<!\d)(\d{1,2})' + _OF + r'\s+' + _MONTH + _OF + r',?\s+' + _YEAR + r'(?!\d)'), lambda m: (m[3], quotes.MONTHS[m[2]], m[1])),   # 12 de marzo de 2009
    (re.compile(r'(?<![a-z])' + _MONTH + r'\s+(\d{1,2})(?:st|nd|rd|th)?,?\s+' + _YEAR + r'(?!\d)'), lambda m: (m[3], quotes.MONTHS[m[1]], m[2])),  # March 12, 2009
    (re.compile(r'(?<![a-z])' + _MONTH + _OF + r'\s+' + _YEAR + r'(?!\d)'), lambda m: (m[2], quotes.MONTHS[m[1]], None)),      # marzo de 2025, March 2025
    (re.compile(r'(?<!\d)' + _YEAR + r'(?!\d)(?![.,]\d)' + _UNIT), lambda m: (m[1], None, None)),                              # 2022
]
# counted back from today: (pattern, the years back)
_BACK = [
    (re.compile(r'(?<![a-z])hace\s+' + _N + r'\s+anos?(?![a-z])'), lambda m: _count(m[1])),
    (re.compile(r'(?<![a-z0-9])' + _N + r'\s+years?\s+ago(?![a-z])'), lambda m: _count(m[1])),
    (re.compile(r'(?<![a-z])(?:el\s+)?ano\s+pasado(?![a-z])'), lambda m: 1),
    (re.compile(r'(?<![a-z])last\s+year(?![a-z])'), lambda m: 1),
]


def _count(t):
    return int(t) if t.isdigit() else _COUNT[t]


def _day_first(a, b):
    """(month, day) of two numbers written day first; month first only when it can't be the other way round (03/16/2009)."""
    return (a, b) if int(b) > 12 >= int(a) else (b, a)


def _value(y, mo, d):
    """YYYY, YYYY-MM or YYYY-MM-DD, or None when the month or the day can't be."""
    y, mo, d = int(y), mo and int(mo), d and int(d)
    if mo is None: return f'{y:04d}'
    if not 1 <= mo <= 12: return None
    if d is None: return f'{y:04d}-{mo:02d}'
    try: return _date(y, mo, d).isoformat()
    except ValueError: return None


def date(text, today):
    """The first date in the text as (value, approximate), or None. The value is YYYY, YYYY-MM or YYYY-MM-DD, as far as it was said."""
    s = quotes.unaccented(text)
    best = None   # (start, -length, value, approximate): the earliest, and at one place the longest
    for rx, parts in _FORMS:
        for m in rx.finditer(s):
            v = _value(*parts(m))
            if v is None: continue
            about = bool(_BEFORE.search(s[:m.start()]) or _AFTER.match(s, m.end()))
            c = (m.start(), -(m.end() - m.start()), v, about)
            if best is None or c[:2] < best[:2]: best = c
            break   # this form's first is enough: a later one can't be earlier
    for rx, back in _BACK:
        m = rx.search(s)
        if m:
            c = (m.start(), -(m.end() - m.start()), f'{int(today[:4]) - back(m):04d}', True)
            if best is None or c[:2] < best[:2]: best = c
    return (best[2], best[3]) if best else None


_DONT_KNOW = {quotes.unaccented(x) for x in (
    'no sé', 'no lo sé', 'no me acuerdo', 'no recuerdo', 'no lo recuerdo', 'ni idea', 'no tengo idea', 'no estoy seguro', 'no estoy segura',
    'quién sabe', "i don't know", 'i dont know', "don't know", 'dont know', 'not sure', "i'm not sure", 'im not sure', "don't remember",
    'dont remember', "i don't remember", 'i dont remember', "can't remember", 'cant remember', "i can't remember", 'no idea', 'idk', 'unknown', '?')}


def dont_know(text):
    """True when the whole answer says "I don't know": never a part of it, so "sé que fue en 2020" is an answer."""
    s = quotes.unaccented((text or '').replace('’', "'")).strip(' .!¡¿')
    return s in _DONT_KNOW or s.rstrip('?').strip() in _DONT_KNOW


def first_day(value):
    """The first day of a year ('2022') or a month ('2024-02'); a full day is returned as it is."""
    return value + '-01-01' if len(value) == 4 else value + '-01' if len(value) == 7 else value


def last_day(value):
    """The last day of a year or a month; a full day is returned as it is."""
    if len(value) == 4: return value + '-12-31'
    if len(value) == 7: return f'{value}-{calendar.monthrange(int(value[:4]), int(value[5:7]))[1]:02d}'
    return value

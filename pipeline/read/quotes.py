"""Whether a quote is really in a document's text. A model's proposal carries the words it took from the document; they count only when
they are there. Layout is ignored (line ends, runs of spaces), and so are the marks a reader or an OCR adds or drops: soft hyphens, the
OCR separator ¦ and no-break spaces are spaces or nothing, and case is ignored. Failing that, accents are ignored on both sides, since
a reader sometimes drops them.

  import quotes      (after putting pipeline/read/ on sys.path, or load it by its path)
  quotes.squash(s)   the text in the form it is compared in
  quotes.found(quote, text)   True when the quote is in the text
  quotes.unaccented(s)       squash, with accents taken off
  quotes.date_in(day, quote, year=None)   True when the date (YYYY-MM-DD, YYYY-MM or YYYY) is written in the quote, in any usual form
  quotes.numbers(s)          the numbers written in s, as floats ('36,7' is 36.7, '1,000' is 1000)
  quotes.number_in(x, quote) True when the number x is written in the quote
"""
import re, unicodedata
from datetime import date as _date


def squash(s):
    """NFC; soft hyphens dropped; no-break spaces, narrow no-break spaces and the OCR separator ¦ made into spaces; whitespace
    collapsed and stripped; lower case."""
    s = unicodedata.normalize('NFC', s or '').replace('­', '')
    s = s.replace(' ', ' ').replace(' ', ' ').replace('¦', ' ')
    return re.sub(r'\s+', ' ', s).strip().lower()


def _unaccented(s):
    """squash with the combining accents taken off: NFD, then every mark (category Mn) dropped."""
    return squash(''.join(c for c in unicodedata.normalize('NFD', s or '') if unicodedata.category(c) != 'Mn'))


unaccented = _unaccented   # for the other checks on a text: headings, a lab report's marks


def found(quote, text):
    """True when the quote is non-empty and in the text, compared as squash does; failing that, compared with accents taken off both sides."""
    q = squash(quote)
    if q and q in squash(text): return True
    u = _unaccented(quote)
    return bool(u) and u in _unaccented(text)


# ---------------------------------------------------------------- dates and numbers in a quote
# A reader sometimes gives a field the quote doesn't say: a stop date made of the next visit, a dose it guessed, a weight from another
# line. A date or a number counts only when it is written in the proposal's own quote.
MONTHS = {}
for _n, _words in enumerate(('enero january jan ene', 'febrero february feb', 'marzo march mar', 'abril april apr abr', 'mayo may',
                             'junio june jun', 'julio july jul', 'agosto august aug ago', 'septiembre setiembre september sep sept set',
                             'octubre october oct', 'noviembre november nov', 'diciembre december dec dic'), 1):
    for _w in _words.split(): MONTHS[_w] = _n
GLUE = ('de', 'del', 'of', 'el')   # words that may stand inside a date: "16 de mayo de 2024", "May of 2024"


def _year(t):
    """A year written with 2 or 4 digits: 24 is 2024 up to next year, else 19xx."""
    y = int(t)
    if len(t) == 2: y += 2000 if 2000 + y <= _date.today().year + 1 else 1900
    return y if 1900 <= y <= 2100 else None


def _runs(s):
    """The text cut into runs of numbers and month names that may make one date: (kind, value, digits, separator before it). Any other
    word, or a separator that isn't a space or one of / . - , ends a run."""
    out, run, end, glue = [], [], None, ''
    for m in re.finditer(r'\d+|[^\W\d_]+', s):
        t, sep = m.group(), (s[end:m.start()] if end is not None else '')
        end = m.end()
        if t in GLUE: glue += sep + ' '; continue
        sep, glue = glue + sep, ''
        if run and not re.fullmatch(r'[\s/.,-]*', sep): out.append(run); run = []
        if t.isdigit(): run.append(('n', int(t), len(t), sep))
        elif t in MONTHS: run.append(('m', MONTHS[t], 0, sep))
        else:
            if run: out.append(run)
            run = []
    if run: out.append(run)
    return out


def _dates(text):
    """Every date written in the text, as (year, month, day): month and day may be None (a year, a month), and year is None for a day and
    month written without one. Numbers are day first (16/05/2024), as these documents write them; month first only when it can't be
    the other way round (05/16/2024)."""
    s = _unaccented(text)
    out = set()
    num = lambda x, lo, hi: x and x[0] == 'n' and lo <= x[2] <= hi
    mark = lambda x: x[3].strip() in ('/', '.', '-')
    for run in _runs(s):
        for i, a in enumerate(run):
            b, c = (run[i + 1] if i + 1 < len(run) else None), (run[i + 2] if i + 2 < len(run) else None)
            if num(a, 4, 4):
                out.add((_year(str(a[1])), None, None))
                if num(b, 1, 2) and mark(b) and 1 <= b[1] <= 12:   # 2024-05-16, 2024-05
                    out.add((a[1], b[1], c[1] if num(c, 1, 2) and mark(c) else None))
            if num(a, 1, 2) and num(b, 1, 2) and num(c, 2, 4) and c[2] != 3 and mark(b) and mark(c):   # 16/05/2024, 16-05-24
                y = _year(str(c[1]).zfill(c[2]))
                if 1 <= b[1] <= 12: out.add((y, b[1], a[1]))
                if b[1] > 12 and 1 <= a[1] <= 12: out.add((y, a[1], b[1]))
            if num(a, 1, 2) and num(b, 4, 4) and mark(b) and 1 <= a[1] <= 12 and not (i and run[i - 1][0] == 'n' and mark(a)):   # 05/2024
                out.add((b[1], a[1], None))
            if num(a, 1, 2) and b and b[0] == 'm':   # 16 de mayo de 2024, 16-may-24, 16 de mayo
                out.add((_year(str(c[1]).zfill(c[2])) if num(c, 2, 4) and c[2] != 3 else None, b[1], a[1]))
            if a[0] == 'm':
                if num(b, 1, 2) and num(c, 4, 4): out.add((c[1], a[1], b[1]))   # May 16, 2024
                if num(b, 4, 4): out.add((b[1], a[1], None))   # mayo 2024, mayo de 2024
    return out


def date_in(day, quote, year=None):
    """True when the date (YYYY-MM-DD, YYYY-MM or YYYY; a time after it is ignored) is written in the quote in some form: 16/05/2024,
    16-05-24, 16 de mayo de 2024, 2024-05-16; a month as mayo 2024 or 05/2024; a year alone for a year. A day and month written
    without a year count for the year given (the document's)."""
    m = re.match(r'(\d{4})(?:-(\d{2})(?:-(\d{2}))?)?', day or '')
    if not m: return False
    y, mo, d = int(m[1]), m[2] and int(m[2]), m[3] and int(m[3])
    for cy, cm, cd in _dates(quote):
        if cy is None: cy = year
        if cy != y: continue
        if mo is None or (cm == mo and (d is None or cd == d)): return True
    return False


def numbers(s):
    """The numbers written in s, as floats: a comma or a point before decimals ('36,7', '36.7'), and commas between thousands ('1,000')."""
    out = []
    for t in re.findall(r'\d+(?:[.,]\d+)*', unicodedata.normalize('NFKC', s or '')):
        if re.fullmatch(r'\d{1,3}(?:,\d{3})+', t): t = t.replace(',', '')
        elif t.count(',') + t.count('.') > 1: continue   # not one number
        try: out.append(float(t.replace(',', '.')))
        except ValueError: pass
    return out


def number_in(x, quote):
    """True when the number x is written in the quote (70 as 70, 70.0 or 70,0; 36.7 as 36,7)."""
    try: x = float(x)
    except (TypeError, ValueError): return False
    return any(abs(n - x) < 1e-9 for n in numbers(quote))

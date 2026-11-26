"""Whether a quote is really in a document's text. A model's proposal carries the words it took from the document; they count only when
they are there. Layout is ignored (line ends, runs of spaces), and so are the marks a reader or an OCR adds or drops: soft hyphens, the
OCR separator ¦ and no-break spaces are spaces or nothing, and case is ignored. Failing that, accents are ignored on both sides, since
a reader sometimes drops them.

  import quotes      (after putting pipeline/read/ on sys.path, or load it by its path)
  quotes.squash(s)   the text in the form it is compared in
  quotes.found(quote, text)   True when the quote is in the text
"""
import re, unicodedata


def squash(s):
    """NFC; soft hyphens dropped; no-break spaces, narrow no-break spaces and the OCR separator ¦ made into spaces; whitespace
    collapsed and stripped; lower case."""
    s = unicodedata.normalize('NFC', s or '').replace('­', '')
    s = s.replace(' ', ' ').replace(' ', ' ').replace('¦', ' ')
    return re.sub(r'\s+', ' ', s).strip().lower()


def _unaccented(s):
    """squash with the combining accents taken off: NFD, then every mark (category Mn) dropped."""
    return squash(''.join(c for c in unicodedata.normalize('NFD', s or '') if unicodedata.category(c) != 'Mn'))


def found(quote, text):
    """True when the quote is non-empty and in the text, compared as squash does; failing that, compared with accents taken off both sides."""
    q = squash(quote)
    if q and q in squash(text): return True
    u = _unaccented(quote)
    return bool(u) and u in _unaccented(text)

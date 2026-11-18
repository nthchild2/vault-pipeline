"""Print a document's best text (embedded, else recognised from page images), compactly.
Usage: python3 -I show.py <file> [<file> ...]   (a unique prefix of the file name is enough)"""
import os, re, sys, unicodedata
N = lambda x: unicodedata.normalize('NFC', x)
PIPE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

def text_of(f):
    for sub in ('txt', 'txt2', 'ocr'):
        p = os.path.join(PIPE, sub, f + '.txt')
        if os.path.exists(p):
            t = open(p, errors='replace').read()
            if len(re.sub(r'--- page \d+ ---|=== .*|\s', '', t)) > 40: return t, sub
    return '', None

def resolve(prefix):
    names = set()
    for sub in ('txt', 'txt2', 'ocr'):
        for n in os.listdir(os.path.join(PIPE, sub)):
            if n.endswith('.txt') and N(n).startswith(N(prefix)): names.add(n[:-4])
    return sorted(names)

if __name__ == '__main__':
    for a in sys.argv[1:]:
        for f in resolve(a)[:1]:
            t, sub = text_of(f)
            lines = [l.strip() for l in t.split('\n') if l.strip() and not l.startswith('===')]
            print(f'##### {f}  [{sub}]'); print('\n'.join(lines)); print()

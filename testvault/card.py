"""A made-up ResMed CPAP card, written as the EDF files a real card holds, for the tests. It belongs to no one.

  card.write(folder, ['2026-09-01', '2026-09-02'])

A night's files are drawn from the night's own date, so the same night is byte for byte the same in every copy of the card.
Sessions are short (20 to 40 minutes) to keep the files small; nothing that reads a card depends on their length.
"""
import os, struct, random, datetime as dt

PLD = ['MaskPress', 'Press', 'EprPress', 'Leak', 'RespRate', 'TidVol', 'MinVent', 'Snore', 'FlowLim']
RANGE = {'MaskPress': (0, 40), 'Press': (0, 40), 'EprPress': (0, 40), 'Leak': (0, 2), 'RespRate': (0, 60), 'TidVol': (0, 4), 'MinVent': (0, 30),
         'Snore': (0, 5), 'FlowLim': (0, 1), 'Flow': (-3, 3)}
STR = [('Duration', 'min', 0, 1440), ('AHI', '', 0, 200), ('MaskPres.50', 'cmH2O', 0, 40), ('MaskPres.95', 'cmH2O', 0, 40), ('Leak.50', 'L/s', 0, 2),
       ('S.AS.MinPress', 'cmH2O', 0, 40), ('S.AS.MaxPress', 'cmH2O', 0, 40), ('Mode', '', 0, 20), ('S.EPR.Level', '', 0, 5), ('S.RampTime', 'min', 0, 60),
       ('S.HumLevel', '', 0, 10)]
EVENTS = ['Obstructive Apnea', 'Central Apnea', 'Hypopnea']
DMIN, DMAX = -32768, 32767


def _f(v, w): return str(v).ljust(w)[:w].encode('latin1')


def edf(start, drec, signals, records):
    """An EDF file. signals: [(label, unit, physical min, physical max, samples per record)]; records: per record, per signal, the physical
    values. Values are stored as the 16-bit steps the header's ranges give."""
    ns = len(signals); head = 256 + 256 * ns
    h = _f('0', 8) + _f('', 80) + _f('', 80) + start.strftime('%d.%m.%y%H.%M.%S').encode() + _f(head, 8) + _f('', 44) + _f(len(records), 8) + _f(drec, 8) + _f(ns, 4)
    for w, get in ((16, lambda s: s[0]), (80, lambda s: ''), (8, lambda s: s[1]), (8, lambda s: s[2]), (8, lambda s: s[3]), (8, lambda s: DMIN), (8, lambda s: DMAX),
                   (80, lambda s: ''), (8, lambda s: s[4]), (32, lambda s: '')):
        h += b''.join(_f(get(s), w) for s in signals)
    body = bytearray()
    for rec in records:
        for (label, unit, lo, hi, n), vals in zip(signals, rec):
            g = (hi - lo) / (DMAX - DMIN)
            body += struct.pack('<%dh' % n, *[max(DMIN, min(DMAX, round((v - lo) / g + DMIN))) for v in vals])
    return bytes(h) + bytes(body)


def annotations(start, items):
    """An EDF annotation file: items are (seconds from the start, seconds long or None, text)."""
    txt = ''.join('+%g%s\x14%s\x14\x00' % (on, '' if du is None else '\x15%g' % du, name) for on, du, name in items).encode('latin1')
    if len(txt) % 2: txt += b'\x00'
    h = _f('0', 8) + _f('', 80) + _f('', 80) + start.strftime('%d.%m.%y%H.%M.%S').encode() + _f(512, 8) + _f('EDF+C', 44) + _f(1, 8) + _f(0, 8) + _f(1, 4)
    for w, v in ((16, 'EDF Annotations'), (80, ''), (8, ''), (8, -1), (8, 1), (8, DMIN), (8, DMAX), (80, ''), (8, len(txt) // 2), (32, '')): h += _f(v, w)
    return bytes(h) + txt


def night_files(night, short=False):
    """One night's session files, by name."""
    r = random.Random(night); d = dt.date.fromisoformat(night); start = dt.datetime(d.year, d.month, d.day, 23, 0, 0)
    stem = d.strftime('%Y%m%d') + '_230000_'; mins = r.randint(20, 40); n = mins // 2 if short else mins
    press = r.uniform(6, 11)
    pld = [[[max(0, r.gauss({'MaskPress': press, 'Press': press + .4, 'EprPress': press - 1, 'Leak': .1, 'RespRate': 15, 'TidVol': .5, 'MinVent': 7, 'Snore': .1, 'FlowLim': .05}[c],
                             {'MaskPress': .6, 'Press': .6, 'EprPress': .6, 'Leak': .05, 'RespRate': 2, 'TidVol': .1, 'MinVent': 1, 'Snore': .1, 'FlowLim': .03}[c])) for _ in range(30)]
            for c in PLD] for _ in range(n)]
    brp = [[[r.uniform(-1, 1) for _ in range(1500)], [press + r.uniform(-.5, .5) for _ in range(1500)]] for _ in range(n)]
    e = random.Random('events' + night)   # drawn apart from the samples, so a copy made mid-session holds the first of the same events
    ev = [(0, None, 'Recording starts')] + sorted((e.randint(60, mins * 60 - 60), e.randint(10, 30), e.choice(EVENTS)) for _ in range(e.randint(2, 6)))
    ev[1] = (ev[1][0], ev[1][1], 'Obstructive Apnea')   # every night has at least one
    if short: ev = ev[:2] + [x for x in ev[2:] if x[0] < n * 60]   # the session's file had only got that far
    return {
        stem + 'PLD.edf': edf(start, 60, [(c + '.2s', '', *RANGE[c], 30) for c in PLD], pld),
        stem + 'BRP.edf': edf(start, 60, [('Flow.40ms', 'L/s', *RANGE['Flow'], 1500), ('Press.40ms', 'cmH2O', *RANGE['Press'], 1500)], brp),
        stem + 'EVE.edf': annotations(start, ev),
        stem + 'CSL.edf': annotations(start, [(0, None, 'Recording starts')]),
    }, mins


def summary(nights, copied):
    """STR.edf: one record a day from 30 days before the first night to the day the card was copied."""
    first = dt.date.fromisoformat(nights[0]) - dt.timedelta(days=30); last = dt.date.fromisoformat(copied); used = set(nights); recs = []
    for i in range((last - first).days + 1):
        day = (first + dt.timedelta(days=i)).isoformat(); r = random.Random('str' + day)
        mins = night_files(day)[1] if day in used else 0
        vals = dict(zip([s[0] for s in STR], [mins, r.uniform(0, 8) if mins else 0, r.uniform(6, 9) if mins else 0, r.uniform(9, 12) if mins else 0, r.uniform(0, .3) if mins else 0, 5, 14, 1, 2, 10, 4]))
        recs.append([[vals[s[0]]] for s in STR] + [[0]])
    start = dt.datetime(first.year, first.month, first.day, 12, 0, 0)
    return edf(start, 86400, [(n, u, lo, hi, 1) for n, u, lo, hi in STR] + [('Crc16', '', DMIN, DMAX, 1)], recs)


def write(folder, nights, *, copied=None, short_last=False, bad_header=None, settings='MinPress=5\nMaxPress=14\n'):
    """Write a card copy into folder. Returns {'nights': [...], 'files': {relative path: bytes on disk}}."""
    nights = sorted(nights); files = {}
    for k, night in enumerate(nights):
        got, _ = night_files(night, short=short_last and k == len(nights) - 1)
        for name, b in got.items(): files[f'DATALOG/{night.replace("-", "")}/{name}'] = b
    files['STR.edf'] = summary(nights, copied or nights[-1])
    files['SETTINGS/RGL.tgt'] = settings.encode()
    files['Identification.tgt'] = b'#IMF 0001\n#PNA AirSense_10_AutoSet\n#SRN 00000000000\n'
    files['Journal.dat'] = b'\x00' * 64
    for rel, b in files.items():
        if bad_header and rel.endswith(bad_header): b = b'this is not an EDF file'
        p = os.path.join(folder, rel); os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, 'wb') as f: f.write(b)
        files[rel] = len(b)
    return dict(nights=nights, files=files)

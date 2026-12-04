#!/usr/bin/env python3
"""Keep, as the person's own confirmations, what a vault shows about its scans today, before the scans come from the flow alone.

  python3 -I loaders/keep_scans.py [--dry-run]

Before December 2026 the first vault's scans were described by hand: record/imaging.json gave each study's title, summary, report,
its list of series with their names and the pictures that go with the scans (a panoramic view rebuilt from a CT, a screenshot). The
scans now come from the vault's own list of scan files (pipeline/img/scans.py), and what a person says about a study is kept in
record/confirmed.json, under `scans`. This writes one entry per study the vault shows (everything it shows about it, so nothing is
lost), and one per picture, as if the person had confirmed them; each study is tied to its folder of scan files by its date.

It reads the record file the vault was last built from (pipeline/core_built.json), the pictures in record/imaging.json and the vault's
dicom_files. It writes only record/confirmed.json, under the record's lock, and does nothing if that file already holds scans.
"""
import os, sys, json, sqlite3, datetime as dt, importlib.util

ME = os.path.abspath(os.environ.get('VAULT_HOME') or os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
REC = os.environ.get('VAULT_RECORD') or os.path.join(ME, 'record')
_s = importlib.util.spec_from_file_location('confirmed', os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'pipeline', 'read', 'confirmed.py'))
C = importlib.util.module_from_spec(_s); _s.loader.exec_module(C)


def folders_by_date(db):
    """{date: [folder, ...]}: the folder of scan files each day's files are in (the first three parts of their path, as scans.py groups them)."""
    con = sqlite3.connect(f'file:{db}?mode=ro', uri=True); out = {}
    for path, date in con.execute('SELECT path, date FROM dicom_files WHERE date IS NOT NULL'):
        parts = path.split('/'); folder = '/'.join(parts[:3]) if parts[:2] == ['originals', 'imaging'] and len(parts) > 3 else os.path.dirname(path)
        d = f'{date[:4]}-{date[4:6]}-{date[6:8]}'
        if folder not in out.setdefault(d, []): out[d].append(folder)
    con.close(); return out


def entries(core, pictures, by_date):
    """The entries to keep: a study entry for each study the record file lists, in its order, and a picture entry for each picture."""
    out, missing = [], []
    for i, st in enumerate(core.get('img', {}).get('studies', [])):
        where = by_date.get(st['d']) or []
        if len(where) != 1: missing.append(f"{st['id']} ({st['d']}): {len(where)} folders of scan files on that day"); continue
        keep = {k: v for k, v in st.items() if k != 'd'}
        out.append(dict(kind='study', folder=where[0], date=st['d'], set={**keep, 'order': i}))
    for x in pictures:
        out.append(dict(kind='picture', study=x.get('study'), what=x['kind'], path=x['path'], title=x['title'], note=x.get('note')))
    return out, missing


def main(dry=False):
    core = json.load(open(os.path.join(ME, 'pipeline', 'core_built.json'), encoding='utf-8'))
    ip = os.path.join(REC, 'imaging.json'); pictures = json.load(open(ip, encoding='utf-8')).get('extras', []) if os.path.exists(ip) else []
    new, missing = entries(core, pictures, folders_by_date(os.path.join(ME, 'health.sqlite')))
    if missing: raise SystemExit('Not every study could be tied to its scan files; nothing was written:\n  ' + '\n  '.join(missing))
    with C.locked(REC):
        data = C.load(REC)
        if data.get('scans'): raise SystemExit('record/confirmed.json already holds scans; nothing was written.')
        seq = C.next_seq({**data, 'answers': (data.get('answers') or []) + (data.get('scans') or [])})
        today = dt.date.today().isoformat()
        data['scans'] = [dict(seq=seq + k, added=today, by='kept from the hand-made record', **e) for k, e in enumerate(new)]
        if not dry: C.save(REC, data)
    print(f"{sum(e['kind'] == 'study' for e in new)} studies and {sum(e['kind'] == 'picture' for e in new)} pictures kept" + (' (dry run: nothing written)' if dry else ''))


if __name__ == '__main__': main('--dry-run' in sys.argv)

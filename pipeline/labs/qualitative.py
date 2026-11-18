"""Word-valued lab results (urinalysis, infection tests, cultures) from every lab report.

Reads the document text in pipeline/txt and txt2, keeps the exact source line of every
result so it can be checked against the report, and merges duplicate copies of a report.
Writes pipeline/labs/qualitative.json.  Run:  python3 -I qualitative.py
"""
import os, re, json, sqlite3, collections
HERE = os.path.dirname(os.path.abspath(__file__)); PIPE = os.path.dirname(HERE)
DB = os.path.join(os.path.dirname(PIPE), 'health.sqlite')

VAL = (r'No Reactivo|NO REACTIVO|No reactivo|Reactivo|REACTIVO|Negativo|NEGATIVO|Positivo|POSITIVO|Normal|NORMAL|'
       r'Amarillo(?: claro| ámbar)?|Ambar|Ámbar|Claro|Turbio|Ligeramente turbio|Escas[ao]s?|Abundantes?|Moderad[ao]s?|Regular|'
       r'Presentes?|Ausentes?|No se observan?|Sin desarrollo(?: bacteriano)?|\d+(?:\s*-\s*\d+)? por campo')
LINE = re.compile(r'^(?:\+|\d+ )?(?P<test>[A-Za-zÁÉÍÓÚÑáéíóúñ][A-Za-zÁÉÍÓÚÑáéíóúñ0-9 ().,/\-"\'’]+?)\s+(?P<val>' + VAL + r')'
                  r'(?:\s*/\s*S/CO)?(?:\s+(?P<unit>Cel/µL|mg/dL|COI|S/CO|por campo))?(?:\s+(?P<ref>.+?))?\s*$')
SKIP = re.compile(r'RESULTADOS (FUERA|CON)|considera reactivo|cualitativa|^COI (menor|mayor)|^REACTIVO:|^NO REACTIVO:|^Mayor|^Menor|'
                  r'C0l|\d COI|^Rango Normal|^Estadio|TFG normal|^< ?\d|Western blot|período ventana|^MENOR IGUAL|^MAYOR|Tabla de Mediciones|'
                  r'patrón ecográfico|no identifico|dilatación|parénquima', re.I)
SPEC = re.compile(r'^(?:\d+ )?(?P<test>Prueba de [^\n]+?|Prueba de antigeno [^\n]+?)\s+(?P<spec>SANGRE|SUERO)\s+(?P<method>\S+)\s+(?P<val>NO REACTIVO|REACTIVO)\b')
SECTION = re.compile(r'^(EXAMEN F[IÍ]SICO|EXAMEN QU[IÍ]MICO|EXAMEN MICROSC[OÓ]PICO|SEDIMENTO|UROAN[AÁ]LISIS|EXAMEN GENERAL DE ORINA|INMUNOLOG[IÍ]A|'
                     r'SEROLOG[IÍ]A INFECCIOSA|PRUEBAS RAPIDAS|BACTERIOLOG[IÍ]A|MICROBIOLOG[IÍ]A|ESPECIALES|QU[IÍ]MICA CL[IÍ]NICA|HEMATOLOG[IÍ]A|COPROLOG[IÍ]A)', re.I)

def body_lines(text):
    """Drop the repeated patient/folio header block at the top of each page."""
    out, skip = [], False
    for l in text.split('\n'):
        s = l.strip()
        if s.startswith('--- page'): skip = True; continue
        if skip:
            if re.match(r'^(Sexo:|Paciente:.*Edad|Hombre$|\d{2,3}$)', s) or SECTION.match(s): skip = False
            if not SECTION.match(s): continue
        if s: out.append(s)
    return out

def main():
    db = sqlite3.connect(DB)
    docs = db.execute("SELECT file, date, text FROM documents WHERE kind='Lab report' AND text<>'' ORDER BY date").fetchall()
    rows, seen = [], {}
    for f, d, t in docs:
        sec = None
        lines = body_lines(t); i = -1
        while i + 1 < len(lines):
            i += 1; s = lines[i]; flag = None
            if SECTION.match(s): sec = SECTION.match(s).group(1).title(); continue
            fm = re.match(r'^(?P<label>[A-Za-zÁÉÍÓÚÑáéíóúñ ().\-]+?)\s\*$', s)
            if fm and i + 1 < len(lines):
                nxt = lines[i + 1]; i += 1; flag = 'abnormal'
                nm = re.match(r'^(?P<v>[\d.]+)\s*(?P<u>mg/dL|Cel/µL)(?:\s*(?:mg/dL|Cel/µL))?\s*(?P<ref>.*)$', nxt)
                if nm:
                    rec = dict(test=fm.group('label').strip(), value_text=None, value_num=float(nm.group('v')), unit=nm.group('u'), ref=nm.group('ref') or None,
                               specimen=None, method=None, flag=flag, date=d, section=sec, file=f, raw=nxt, label_raw=s)
                    key = (d, rec['test'].lower(), str(rec['value_num']))
                    if key in seen: seen[key]['copies'].append(f)
                    else: rec['copies'] = []; seen[key] = rec; rows.append(rec)
                    continue
                s = fm.group('label').strip() + ' ' + nxt
            if SKIP.search(s): continue
            m = SPEC.match(s)
            if m:
                rec = dict(test=m.group('test').strip(), value_text=m.group('val').title(), unit=None, ref=None, specimen=m.group('spec').title(), method=m.group('method'))
            else:
                m = LINE.match(s)
                if not m: continue
                test = m.group('test').strip(' .:')
                if len(test) < 3 or re.fullmatch(r'[\d .,/-]+', test): continue
                rec = dict(test=test, value_text=m.group('val'), unit=m.group('unit'), ref=(m.group('ref') or '').strip() or None, specimen=None, method=None)
            # a trailing number before the word is a measured value with its interpretation (e.g. COI 0.043 No Reactivo)
            num = re.search(r'\s([\d.]+)\s+(?:C0l|COI|INDEX|S/CO)', s)
            rec.update(date=d, section=sec, file=f, raw=s if not flag else lines[i], label_raw=lines[i-1] if flag else None, flag=flag, value_num=float(num.group(1)) if num else None)
            key = (d, rec['test'].lower(), rec['value_text'].lower())
            if key in seen: seen[key]['copies'].append(f); continue
            rec['copies'] = []; seen[key] = rec; rows.append(rec)
    # every row must appear verbatim in its source text
    texts = {f: t for f, d, t in docs}
    bad = [r for r in rows if r['raw'] not in texts[r['file']] or (r.get('label_raw') and r['label_raw'] not in texts[r['file']])]
    json.dump(rows, open(os.path.join(HERE, 'qualitative.json'), 'w'), ensure_ascii=False, indent=1)
    print(len(rows), 'results from', len({r['file'] for r in rows}), 'reports;', len(bad), 'failed verification')
    for k, v in collections.Counter(r['section'] for r in rows).most_common(): print(' ', k, v)

if __name__ == '__main__':
    main()

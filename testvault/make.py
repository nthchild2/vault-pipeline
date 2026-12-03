#!/usr/bin/env python3
"""Build the test vault: a made-up person, Elena Prueba Sanz, with realistic data that belongs to no one.

  python3 -I testvault/make.py <folder> [--empty | --new]

Writes her Apple Health export as the zip an iPhone makes, and her record, then builds her vault the way any person's is built: with
loaders/intake.py, which keeps the zip in her folder and runs the pipeline with VAULT_HOME set to it. The code runs from a copy in
<folder>/code and her folder is <folder>/person, so the vault is <folder>/person/health.sqlite. Nothing outside <folder> is read or
written, so the real vault next to this code is never touched. --empty builds a person who gives nothing, with a home time zone only.
--new builds her from her Apple Health export and nothing else: no record, no documents, no lab reports, as a vault built from exports
in the app is before the person has said anything.

Everything is drawn from a fixed seed, so every run gives the same vault. What she has:
- Apple Health from an Apple Watch and an iPhone, 1 May to 31 Oct 2026: heart rate, resting heart rate, heart rate variability,
  sleep stages, breathing rate and blood oxygen at night, steps, energy, weight and body fat from a scale, blood pressure from a cuff,
  workouts with their statistics, activity rings, and her phone's profile. A week with a cold in September raises her resting heart rate.
- A trip to Madrid, flying overnight into 10 August and back on 20 August 2026. As in a real export, every time is written on the home clock, and the sleep records carry
  the zone the watch was in (HKTimeZone), which is how the builder finds the trip.
- Three lab reports in Spanish (blood count, chemistry, lipids, thyroid, iron, vitamin D, urinalysis, infection tests), each as the text
  a report's reading would give, with every value quoting its line.
- A clinical note and a thyroid ultrasound report, treatments, conditions, follow-ups and a timeline.
- No CPAP, no Google Fit, no scans and no appointment lists: those parts stay empty, as they would for most people.
"""
import os, sys, glob, json, random, shutil, zipfile, subprocess, datetime as dt
from xml.sax.saxutils import quoteattr

HERE = os.path.dirname(os.path.abspath(__file__))
CODE = os.path.dirname(HERE)   # this repository
SEED = 7
FIRST, LAST = dt.date(2026, 5, 1), dt.date(2026, 10, 31)
TODAY = '2026-11-01'
HOME_TZ, HOME_OFF = 'America/Bogota', '-0500'
TRIP = (dt.date(2026, 8, 10), dt.date(2026, 8, 20), 'Europe/Madrid', 7)   # Madrid in summer time, seven hours ahead of home
COLD = (dt.date(2026, 9, 14), dt.date(2026, 9, 21))

WATCH = ('Apple Watch de Elena', '11.0', '<<HKDevice: 0x0>, name:Apple Watch, manufacturer:Apple Inc., model:Watch, hardware:Watch7,2, software:11.0>')
PHONE = ('iPhone de Elena', '26.0', '<<HKDevice: 0x0>, name:iPhone, manufacturer:Apple Inc., model:iPhone, hardware:iPhone16,1, software:26.0>')
SCALE = ('Health Mate', '6.4', '<<HKDevice: 0x0>, name:Body+, manufacturer:Withings, model:WBS05>')
CUFF = ('OMRON connect', '7.2', '<<HKDevice: 0x0>, name:BP7150, manufacturer:OMRON>')


def write(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, 'w', encoding='utf-8') as f: f.write(text)


def write_json(path, value):
    write(path, json.dumps(value, ensure_ascii=False, indent=1))


CODE_FILES = ('loaders/*.py', 'pipeline/*.py', 'pipeline/*.swift', 'pipeline/*/*.py', 'pipeline/*/*.swift', 'pipeline/*/*.js', 'catalogue/*.json')   # what .gitignore lets into the repository


def copy_code(hd):
    """The code only, as .gitignore allows it into the repository. Worked-out files, the record and the vault are never copied."""
    for pattern in CODE_FILES:
        for src in glob.glob(os.path.join(CODE, pattern)):
            dst = os.path.join(hd, os.path.relpath(src, CODE))
            os.makedirs(os.path.dirname(dst), exist_ok=True); shutil.copy2(src, dst)


# ---------------------------------------------------------------- Apple Health
def apple_export(path, r):
    days = [FIRST + dt.timedelta(n) for n in range((LAST - FIRST).days + 1)]
    away = lambda d: TRIP[0] <= d <= TRIP[1]
    # times below are made on the clock where she is; the export writes them on the home clock, as an iPhone at home would
    stamp = lambda t, d: (t - dt.timedelta(hours=TRIP[3] if away(d) else 0)).strftime('%Y-%m-%d %H:%M:%S ') + HOME_OFF
    zone = lambda d: {'HKTimeZone': TRIP[2] if away(d) else HOME_TZ}
    out = ['<?xml version="1.0" encoding="UTF-8"?>', '<!DOCTYPE HealthData>', '<HealthData locale="es_CO">',
           f' <ExportDate value="{TODAY} 09:00:00 {HOME_OFF}"/>',
           ' <Me HKCharacteristicTypeIdentifierDateOfBirth="1988-03-14" HKCharacteristicTypeIdentifierBiologicalSex="HKBiologicalSexFemale"'
           ' HKCharacteristicTypeIdentifierBloodType="HKBloodTypeAPositive" HKCharacteristicTypeIdentifierFitzpatrickSkinType="HKFitzpatrickSkinTypeNotSet"'
           ' HKCharacteristicTypeIdentifierCardioFitnessMedicationsUse="None"/>']

    def rec(kind, src, unit, value, start, end, d, meta=None, quantity=True):
        name, version, device = src
        t = ('HKQuantityTypeIdentifier' if quantity else 'HKCategoryTypeIdentifier') + kind
        attrs = f'type="{t}" sourceName={quoteattr(name)} sourceVersion="{version}" device={quoteattr(device)}'
        if unit: attrs += f' unit="{unit}"'
        attrs += f' creationDate="{stamp(end, d)}" startDate="{stamp(start, d)}" endDate="{stamp(end, d)}" value={quoteattr(str(value))}'
        if not meta: return f'  <Record {attrs}/>'
        inner = ''.join(f'\n   <MetadataEntry key="{k}" value={quoteattr(str(v))}/>' for k, v in meta.items())
        return f'  <Record {attrs}>{inner}\n  </Record>'

    weight = 68.4
    for i, d in enumerate(days):
        at = lambda h, m=0, s=0, day=d: dt.datetime(day.year, day.month, day.day) + dt.timedelta(hours=h, minutes=m, seconds=s)
        ill = COLD[0] <= d <= COLD[1]
        # ---- the night that ends this morning: in bed, then sleep stages in cycles. The night she flies to Madrid has none
        if d != TRIP[0]:
            bed = at(-1, 0) + dt.timedelta(minutes=r.randint(-50, 35))
            wake = at(6, 40) + dt.timedelta(minutes=r.randint(-25, 45) + (40 if d.weekday() >= 5 else 0))
            out.append(rec('SleepAnalysis', PHONE, None, 'HKCategoryValueSleepAnalysisInBed', bed, wake, d, zone(d), quantity=False))
            t = bed + dt.timedelta(minutes=r.randint(8, 25))
            cycle = 0
            while t < wake - dt.timedelta(minutes=20):
                for stage, lo, hi in (('AsleepCore', 25, 50), ('AsleepDeep', 15 if cycle < 2 else 5, 40 if cycle < 2 else 15), ('AsleepCore', 10, 25), ('AsleepREM', 10 + 5 * cycle, 20 + 8 * cycle)):
                    e = min(t + dt.timedelta(minutes=r.randint(lo, hi)), wake)
                    if e > t: out.append(rec('SleepAnalysis', WATCH, None, f'HKCategoryValueSleepAnalysis{stage}', t, e, d, zone(d), quantity=False))
                    t = e
                if r.random() < 0.6 and t < wake:
                    e = min(t + dt.timedelta(minutes=r.randint(1, 6 + (8 if ill else 0))), wake)
                    out.append(rec('SleepAnalysis', WATCH, None, 'HKCategoryValueSleepAnalysisAwake', t, e, d, zone(d), quantity=False)); t = e
                cycle += 1
            for k in range(4):   # breathing rate and blood oxygen while asleep
                m = bed + (wake - bed) * (k + 1) / 5
                out.append(rec('RespiratoryRate', WATCH, 'count/min', round(r.gauss(14.5 + (1.5 if ill else 0), 0.6), 1), m, m + dt.timedelta(minutes=2), d))
                out.append(rec('OxygenSaturation', WATCH, '%', round(min(1.0, r.gauss(0.965, 0.008)), 2), m, m + dt.timedelta(seconds=30), d))
        # ---- heart through the day
        rest = 58 + (8 if ill else 0) + (3 if TRIP[0] <= d <= TRIP[0] + dt.timedelta(2) else 0) + r.gauss(0, 1.6)
        for k in range(0, 24 * 60, 20):
            m = at(0, k)
            asleep = m < wake - dt.timedelta(days=0) and m.hour < 7
            bpm = rest - 4 + r.gauss(0, 2) if asleep else rest + 14 + r.gauss(0, 9) + (8 if 12 <= m.hour <= 14 else 0)
            out.append(rec('HeartRate', WATCH, 'count/min', round(max(44, bpm)), m, m, d, {'HKMetadataKeyHeartRateMotionContext': 0 if asleep else 1}))
        out.append(rec('RestingHeartRate', WATCH, 'count/min', round(rest), at(0), at(23, 59), d))
        out.append(rec('WalkingHeartRateAverage', WATCH, 'count/min', round(rest + 34 + r.gauss(0, 3)), at(0), at(23, 59), d))
        for h in (3, 11, 19):
            m = at(h, r.randint(0, 50))
            out.append(rec('HeartRateVariabilitySDNN', WATCH, 'ms', round(max(12, r.gauss(46 - (14 if ill else 0), 10)), 2), m, m + dt.timedelta(seconds=58), d))
        # ---- moving
        total = max(1500, r.gauss(8200 if d.weekday() < 5 else 6000, 2600) * (0.5 if ill else 1) * (1.6 if away(d) else 1))
        shares = [r.random() + (1.5 if h in (8, 13, 18) else 0) for h in range(7, 22)]
        for h, sh in zip(range(7, 22), shares):
            n = round(total * sh / sum(shares))
            if n: out.append(rec('StepCount', PHONE, 'count', n, at(h, 2), at(h, 58), d))
            if n: out.append(rec('DistanceWalkingRunning', PHONE, 'km', round(n * 0.00068, 3), at(h, 2), at(h, 58), d))
            out.append(rec('ActiveEnergyBurned', WATCH, 'kcal', round(n * 0.04 + r.uniform(2, 9), 2), at(h), at(h, 59), d))
        if d.day in (1, 11, 21):
            out.append(rec('VO2Max', WATCH, 'mL/min·kg', round(r.gauss(37.5, 0.8), 2), at(18), at(18, 30), d))
        # ---- scale on Mondays, cuff on Thursdays
        if d.weekday() == 0:
            weight += r.gauss(-0.06, 0.25)
            out.append(rec('BodyMass', SCALE, 'kg', round(weight, 1), at(7, 5), at(7, 5), d))
            out.append(rec('BodyFatPercentage', SCALE, '%', round(r.gauss(0.275, 0.006), 3), at(7, 5), at(7, 5), d))
        if d.weekday() == 3:
            s_, d_ = round(r.gauss(117, 6)), round(r.gauss(75, 4))
            s0, s1 = at(8, 15), at(8, 15)
            out.append(f'  <Correlation type="HKCorrelationTypeIdentifierBloodPressure" sourceName="OMRON connect" sourceVersion="7.2" creationDate="{stamp(s1, d)}" startDate="{stamp(s0, d)}" endDate="{stamp(s1, d)}">')
            out.append(rec('BloodPressureSystolic', CUFF, 'mmHg', s_, s0, s1, d))
            out.append(rec('BloodPressureDiastolic', CUFF, 'mmHg', d_, s0, s1, d))
            out.append('  </Correlation>')
        # ---- a period every 28 days
        if (d - dt.date(2026, 5, 6)).days % 28 < 5:
            out.append(rec('MenstrualFlow', PHONE, None, 'HKCategoryValueMenstrualFlowMedium' if (d - dt.date(2026, 5, 6)).days % 28 < 3 else 'HKCategoryValueMenstrualFlowLight',
                           at(0), at(23, 59), d, {'HKMenstrualCycleStart': 1 if (d - dt.date(2026, 5, 6)).days % 28 == 0 else 0}, quantity=False))
        # ---- workouts: runs on Monday and Thursday, a long walk on Saturday
        kind = {0: 'Running', 3: 'Running', 5: 'Walking'}.get(d.weekday()) if not ill else None
        if kind:
            start = at(18, 30) if kind == 'Running' else at(9, 0)
            mins = r.uniform(28, 42) if kind == 'Running' else r.uniform(55, 80)
            end = start + dt.timedelta(minutes=mins)
            km = mins * (0.16 if kind == 'Running' else 0.085)
            hr = 152 if kind == 'Running' else 108
            out.append(f'  <Workout workoutActivityType="HKWorkoutActivityType{kind}" duration="{mins:.2f}" durationUnit="min" sourceName={quoteattr(WATCH[0])} sourceVersion="11.0" '
                       f'device={quoteattr(WATCH[2])} creationDate="{stamp(end, d)}" startDate="{stamp(start, d)}" endDate="{stamp(end, d)}">')
            out.append('   <MetadataEntry key="HKIndoorWorkout" value="0"/>')
            out.append(f'   <WorkoutEvent type="HKWorkoutEventTypeSegment" date="{stamp(start, d)}" duration="{mins / 2:.2f}" durationUnit="min"/>')
            out.append(f'   <WorkoutStatistics type="HKQuantityTypeIdentifierActiveEnergyBurned" startDate="{stamp(start, d)}" endDate="{stamp(end, d)}" sum="{mins * (9.5 if kind == "Running" else 4.2):.1f}" unit="kcal"/>')
            out.append(f'   <WorkoutStatistics type="HKQuantityTypeIdentifierDistanceWalkingRunning" startDate="{stamp(start, d)}" endDate="{stamp(end, d)}" sum="{km:.2f}" unit="km"/>')
            out.append(f'   <WorkoutStatistics type="HKQuantityTypeIdentifierHeartRate" startDate="{stamp(start, d)}" endDate="{stamp(end, d)}" average="{hr + r.gauss(0, 4):.0f}" minimum="{hr - 40}" maximum="{hr + 22}" unit="count/min"/>')
            out.append('  </Workout>')
        move = round(total * 0.045 + r.uniform(120, 220))
        out.append(f'  <ActivitySummary dateComponents="{d.isoformat()}" activeEnergyBurned="{move}" activeEnergyBurnedGoal="450" activeEnergyBurnedUnit="kcal" '
                   f'appleMoveTime="0" appleMoveTimeGoal="0" appleExerciseTime="{(35 if kind == "Running" else 70 if kind else r.randint(4, 22))}" appleExerciseTimeGoal="30" '
                   f'appleStandHours="{r.randint(8, 13)}" appleStandHoursGoal="12"/>')
    out.append(rec('Height', PHONE, 'cm', 165, dt.datetime(2026, 5, 1, 10), dt.datetime(2026, 5, 1, 10), FIRST))
    out.append('</HealthData>')
    write(path, '\n'.join(out) + '\n')


# ---------------------------------------------------------------- lab reports
# Each report: (file, sample date, [(printed panel heading, [(printed test, value, unit, low, high)])]). A value in words has no unit or range.
CBC = lambda hgb, plt: ('Biometría Hemática', [('Eritrocitos', 4.52, '10⁶/µL', 4.0, 5.2), ('Hemoglobina', hgb, 'g/dL', 12.0, 15.5), ('Hematocrito', round(hgb * 3.02, 1), '%', 36.0, 46.0),
                                               ('Volumen Corp. Medio', 88.4, 'fL', 80.0, 100.0), ('Plaquetas', plt, '10³/µL', 150, 450), ('Leucocitos', 6.1, '10³/µL', 4.0, 10.5),
                                               ('Neutrófilos %', 58.2, '%', 40.0, 70.0), ('Linfocitos %', 31.5, '%', 20.0, 45.0)])
REPORTS = [
    ('Laboratorio Clínico Andes 2025-11-20.pdf', '2025-11-20', [
        CBC(12.4, 251),
        ('Química Sanguínea', [('Glucosa', 88, 'mg/dL', 70, 99), ('Creatinina', 0.78, 'mg/dL', 0.5, 1.1), ('Nitrógeno ureico (BUN)', 12.1, 'mg/dL', 7.0, 20.0), ('Ácido úrico', 4.1, 'mg/dL', 2.4, 6.0)]),
        ('Perfil de Lípidos', [('Colesterol total', 198, 'mg/dL', None, 200), ('Colesterol HDL', 61, 'mg/dL', 40, None), ('Colesterol LDL', 117, 'mg/dL', None, 100), ('Triglicéridos', 98, 'mg/dL', None, 150)]),
        ('Perfil Tiroideo', [('Hormona estimulante de la tiroides', 3.1, 'µUI/mL', 0.4, 4.5), ('T4 libre', 1.12, 'ng/dL', 0.8, 1.8)]),
    ]),
    ('Laboratorio Clínico Andes 2026-05-12.pdf', '2026-05-12', [
        CBC(11.6, 268),
        ('Química Sanguínea', [('Glucosa', 92, 'mg/dL', 70, 99), ('Creatinina', 0.81, 'mg/dL', 0.5, 1.1), ('Nitrógeno ureico (BUN)', 11.4, 'mg/dL', 7.0, 20.0)]),
        ('Perfil de Lípidos', [('Colesterol total', 207, 'mg/dL', None, 200), ('Colesterol HDL', 58, 'mg/dL', 40, None), ('Colesterol LDL', 128, 'mg/dL', None, 100), ('Triglicéridos', 104, 'mg/dL', None, 150)]),
        ('Perfil Tiroideo', [('Hormona estimulante de la tiroides', 6.8, 'µUI/mL', 0.4, 4.5), ('T4 libre', 0.94, 'ng/dL', 0.8, 1.8)]),
        ('Perfil de Hierro', [('Hierro', 48, 'µg/dL', 60, 170), ('Porcentaje de saturación de Hierro', 13.5, '%', 20.0, 50.0)]),
        ('Vitaminas', [('Vitamina D (25-hidroxi)', 21.4, 'ng/mL', 30.0, 100.0)]),
    ]),
    ('Laboratorio Clínico Andes 2026-10-20.pdf', '2026-10-20', [
        CBC(12.7, 259),
        ('Química Sanguínea', [('Glucosa', 101, 'mg/dL', 70, 99), ('Creatinina', 0.79, 'mg/dL', 0.5, 1.1), ('Nitrógeno ureico (BUN)', 12.8, 'mg/dL', 7.0, 20.0), ('Ácido úrico', 4.4, 'mg/dL', 2.4, 6.0)]),
        ('Perfil de Lípidos', [('Colesterol total', 196, 'mg/dL', None, 200), ('Colesterol HDL', 63, 'mg/dL', 40, None), ('Colesterol LDL', 112, 'mg/dL', None, 100), ('Triglicéridos', 91, 'mg/dL', None, 150)]),
        ('Perfil Tiroideo', [('Hormona estimulante de la tiroides', 4.9, 'µUI/mL', 0.4, 4.5), ('T4 libre', 1.05, 'ng/dL', 0.8, 1.8)]),
        ('Perfil de Hierro', [('Hierro', 74, 'µg/dL', 60, 170), ('Porcentaje de saturación de Hierro', 22.1, '%', 20.0, 50.0)]),
        ('Vitaminas', [('Vitamina D (25-hidroxi)', 33.8, 'ng/mL', 30.0, 100.0)]),
        ('Examen General de Orina', [('COLOR', 'Amarillo claro', None, None, None), ('ASPECTO', 'Claro', None, None, None), ('Densidad', 1.015, None, 1.005, 1.030),
                                     ('pH', 6.0, None, 5.0, 8.0), ('GLUCOSA', 'Negativo', None, None, None), ('PROTEINAS', 'Negativo', None, None, None),
                                     ('NITRITOS', 'Negativo', None, None, None), ('BACTERIAS', 'Escasas', None, None, None)]),
        ('Serología', [('Anticuerpos contra el VIH-1 y el VIH-2', 'No reactivo', None, None, None), ('VDRL', 'No reactivo', None, None, None)]),
    ]),
]


def lab_reports(hd):
    """The text a reading of each report gives, and each value with the exact line it rests on."""
    results, docs = [], []
    for file, date, panels in REPORTS:
        d = dt.date.fromisoformat(date)
        lines = ['Laboratorio Clínico Andes · Análisis Clínicos', 'Paciente: ELENA PRUEBA SANZ', f'Fecha de toma de muestra: {d:%d/%m/%Y}', '']
        for heading, tests in panels:
            lines.append(heading.upper())
            for test, value, unit, lo, hi in tests:
                rng = '' if lo is None and hi is None else f'{lo} - {hi}' if lo is not None and hi is not None else f'< {hi}' if hi is not None else f'> {lo}'
                flag = None
                if isinstance(value, (int, float)):
                    flag = 'high' if hi is not None and value > hi else 'low' if lo is not None and value < lo else None
                raw = f'{test} {value}{" *" if flag else ""}{f" {unit}" if unit else ""}{f"  {rng}" if rng else ""}'
                lines.append(raw)
                num = isinstance(value, (int, float))
                results.append(dict(date=date, file=file, panel=heading, test=test, test_es=test, value_num=value if num else None, value_text=None if num else value,
                                    unit=unit, ref=rng or None, ref_low=lo, ref_high=hi, flag=flag, specimen='Orina' if 'Orina' in heading else 'Suero', raw=raw))
            lines.append('')
        text = '\n'.join(lines)
        write(os.path.join(hd, 'pipeline', 'txt', file + '.txt'), text)
        docs.append([file, 1, 2, len(text), text[:70]])
    write_json(os.path.join(hd, 'pipeline', 'labs', 'manual_results.json'), dict(_about='Made-up results for the test vault', results=results))
    return docs


OTHER_DOCS = {
    'Consulta medicina interna 2026-05-20.pdf': 'Consulta de medicina interna. Fecha: 20/05/2026. Dra. Laura Méndez Ortiz.\nMotivo: cansancio por las tardes desde inicios de 2026.\n'
        'Laboratorios del 12/05/2026: TSH 6.8, T4 libre 0.94, hierro 48, vitamina D 21.4.\nImpresión diagnóstica: hipotiroidismo subclínico; deficiencia de hierro.\n'
        'Plan: levotiroxina 25 µg en ayunas a partir del 10/06/2026, sulfato ferroso por 8 semanas, vitamina D3 2,000 UI diarias. Ecografía tiroidea. Control con TSH en 4 meses.',
    'Ecografía tiroidea 2026-06-03.pdf': 'Ecografía de tiroides. Fecha: 03/06/2026.\nGlándula de tamaño normal y ecogenicidad homogénea. Nódulo de 4 mm en el lóbulo derecho, sólido, '
        'isoecoico, de bordes regulares, sin calcificaciones. TI-RADS 2.\nConclusión: nódulo tiroideo pequeño con características benignas. No requiere biopsia.',
}


# ---------------------------------------------------------------- the record
def record(hd):
    lab1, lab2, lab3 = (r[0] for r in REPORTS)
    note, echo = list(OTHER_DOCS)
    write_json(os.path.join(hd, 'record', 'person.json'), dict(today=TODAY, sleep_study=None, profile=dict(
        name='Elena', dob='1988-03-14', sex='Female', height='165 cm', blood='A+',
        rows=[['Name', 'Elena Prueba Sanz', 'doc', 'Lab reports'], ['Date of birth', '14 March 1988', 'doc', 'Lab reports and the Apple Health profile'],
              ['Sex', 'Female', 'doc', 'Lab reports'], ['Height', '165 cm', 'dev', 'Apple Health'], ['Blood type', 'A positive', 'rep', 'The Apple Health profile']])))
    write_json(os.path.join(hd, 'record', 'documents.json'), dict(exclude=['Cédula'], invoice_names=['Factura'], insurance_names=['Póliza'], clinical_note_names=['Consulta']))
    write_json(os.path.join(hd, 'record', 'treatments.json'), dict(
        spans=[dict(name='Levothyroxine 25 µg', grp='Thyroid', a='2026-06-10', src='doc', note='Each morning before breakfast'),
               dict(name='Ferrous sulfate 325 mg', grp='Supplements', a='2026-05-21', b='2026-07-16', src='doc', note='Eight weeks'),
               dict(name='Vitamin D3 2,000 IU', grp='Supplements', a='2026-05-21', src='both')],
        points=[dict(name='Influenza vaccine', d='2026-10-05', src='reported', grp='Vaccines')],
        undated=[dict(name='Ibuprofen 400 mg', note='As needed for headaches')],
        cols=['Energy', 'Sleep'],
        matrix=[dict(name='Levothyroxine 25 µg', cells={'Energy': ['+', 'Less tired in the afternoons after about six weeks'], 'Sleep': ['0', 'No change']}),
                dict(name='Ferrous sulfate 325 mg', cells={'Energy': ['?', 'Hard to separate from the thyroid treatment']})],
        symptoms=[dict(area='Energy', why='Since early 2026', items=['Tired in the afternoons', 'Needs a nap on weekends'])],
        goals=['Understand the afternoon tiredness'], hypotheses=['Thyroid'], discussed=['Magnesium'], wanted=['Ferritin'], unknowns=['When the tiredness began']))
    write_json(os.path.join(hd, 'record', 'record.json'), dict(edits=[
        dict(section='followup', add=[
            dict(level='follow', title='Repeat TSH and free T4', found='TSH 4.9 µUI/mL on 20 Oct 2026, above the range, on levothyroxine 25 µg', gap='The dose has not been reviewed since',
                 ask='Whether to raise the dose, and when to repeat the test', date='2026-10-20', file=lab3,
                 about=['lab:tsh', 'lab:ft4'], as_of='2026-10-20'),
            dict(level='track', title='An old lab note', found='Made up, to be removed'),
            dict(level='track', title='Thyroid nodule, 4 mm', found='TI-RADS 2 on the June 2026 ultrasound', gap='No follow-up scan is planned', ask='Whether one is needed', date='2026-06-03', file=echo)]),
        dict(section='followup', match={'title^': 'An old lab note'}, remove=True, why='The rules cover it now'),
        dict(section='timeline', add=[
            dict(d='2026-05-20', cat='visit', title='Internal medicine visit', text='Afternoon tiredness. Started on iron and vitamin D; levothyroxine from 10 June.', file=note),
            dict(d='2026-06-03', cat='study', title='Thyroid ultrasound', text='A 4 mm nodule with benign features.', file=echo),
            dict(d='2026-08-10', cat='travel', title='Trip to Madrid', text='Ten days, seven hours ahead of home.', reported=True),
            dict(d='2026-09-14', cat='illness', title='A cold', text='About a week. No tests. Her resting heart rate was {day rhr 2026-09-16|.0f} on the third day, '
                 'against {month rhr 2026-08|.0f} on average in August; she logged {fact workouts} workouts in the half year.', reported=True)]),
        dict(section='studies', add=[dict(d='2026-06-03', type='Ultrasound', name='Thyroid', result='A 4 mm solid nodule in the right lobe with benign features (TI-RADS 2)', file=echo, state='done')]),
        dict(section='sources.included', add=[['Watch blood oxygen', '{spo2 n|,} readings from {spo2 first} to {spo2 last}, with a median of {spo2 asleep.med|.0f}% asleep']]),
    ]))
    write_json(os.path.join(hd, 'profile.json'), dict(schema=1, about='A made-up person for the test vault', facts=[
        dict(key='name', value='Elena Prueba Sanz', basis='documented', source='Lab reports'),
        dict(key='birth_date', value='1988-03-14', basis='documented', source='Lab reports and the Apple Health profile'),
        dict(key='sex', value='Female', basis='documented', source='Lab reports'),
        dict(key='height_cm', value='165', basis='device', source='Apple Health'),
        dict(key='blood_type', value='A+', basis='reported', source='Entered in the Apple Health profile'),
        dict(key='location', value='Bogotá', basis='reported', as_of=TODAY, source='She said so'),
        dict(key='drug_allergies', value='None known', basis='documented', source='The May 2026 internal medicine note', source_file=note)],
        care_team=[dict(name='Dra. Laura Méndez Ortiz', role='Internal medicine', match=['Méndez'], basis='documented', source='Clinical note, 20 May 2026')],
        devices=[dict(name='Apple Watch', detail='Worn day and night since May 2026', basis='device', source='Apple Health'),
                 dict(name='Withings Body+ scale', detail='Weight and body fat', basis='device', source='Apple Health')],
        surgeries=[dict(name='Appendectomy', date='2009', date_note='Year only', detail='Open surgery, no complications', basis='reported', source='She said so')],
        conditions=[dict(name='Subclinical hypothyroidism', since='2026-05', status='On levothyroxine since June 2026', state='active', basis='documented', match=['thyroid', 'TSH', 'levothyroxine'], metrics=['lab:tsh', 'lab:ft4']),
                    dict(name='Iron deficiency', since='2026-05', status='Iron back in range in October 2026', state='past', basis='documented', match=['iron', 'ferrous'], metrics=['lab:fe', 'lab:hgb'])]))


def run(person, script, *args):
    """Run one of the code copy's scripts for the person in <folder>/person."""
    env = {k: v for k, v in os.environ.items() if k not in ('VAULT_RECORD', 'VAULT_DB')}   # never point at a real record
    env['VAULT_HOME'] = person
    code = os.path.join(os.path.dirname(person), 'code')
    subprocess.run([sys.executable, '-I', os.path.join(code, script), *args], cwd=person, env=env, check=True,
                   stdout=subprocess.DEVNULL if os.environ.get('QUIET') else None)


def make(folder, empty=False, new=False, extra=()):
    """extra: more files or folders handed to intake beside her export (a CPAP card, a Takeout)."""
    folder = os.path.abspath(folder)
    code, person, given = (os.path.join(folder, x) for x in ('code', 'person', 'given'))
    if os.path.exists(folder) and os.listdir(folder): raise SystemExit(f'{folder} is not empty; give a new or empty folder')
    copy_code(code)
    exports = []
    if not empty:
        r = random.Random(SEED)
        # her export as the Health app hands it over: export.zip, with everything inside apple_health_export/
        xml = os.path.join(given, 'apple_health_export', 'export.xml')
        apple_export(xml, r)
        exports.append(os.path.join(given, 'export.zip'))
        with zipfile.ZipFile(exports[0], 'w', zipfile.ZIP_DEFLATED) as z: z.write(xml, 'apple_health_export/export.xml')
        shutil.rmtree(os.path.join(given, 'apple_health_export'))
    if not empty and not new:
        # her documents as a reading of them gives them, and her record
        docs = lab_reports(person)
        for file, text in OTHER_DOCS.items():
            write(os.path.join(person, 'pipeline', 'txt', file + '.txt'), text); docs.append([file, 1, 1, len(text), text[:70]])
        write_json(os.path.join(person, 'pipeline', 'docs_unique.json'), docs)
        record(person)
    env = {k: v for k, v in os.environ.items() if k not in ('VAULT_RECORD', 'VAULT_DB', 'VAULT_HOME')}
    subprocess.run([sys.executable, '-I', os.path.join(code, 'loaders', 'intake.py'), person, *exports, *extra, *(['--tz', HOME_TZ] if empty else []), '--quiet'],
                   env=env, check=True, stdout=subprocess.DEVNULL if os.environ.get('QUIET') else None)
    return os.path.join(person, 'health.sqlite')


if __name__ == '__main__':
    args = [a for a in sys.argv[1:] if not a.startswith('--')]
    if len(args) != 1: raise SystemExit(__doc__)
    print(make(args[0], empty='--empty' in sys.argv, new='--new' in sys.argv))

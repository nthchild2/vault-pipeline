"""What the guided flow asks next. Rules, not a model: a checklist per kind of entry, and a field that is still empty becomes a
question, asked once. "I don't know" and "Skip" close a question for good.

  followups = load('pipeline/read/followups.py')
  followups.CHECKLIST                       per kind: the fields asked about, in order, each with its type and its question
  followups.next_question(section_id, layer)   the next question in a section, or None when it has nothing more to ask
  followups.questions(section_id, layer)    every question the section still has, in the order it will ask them
  followups.open_question(layer, kind, key, field)   that question when it is still open, or None
  followups.state(layer, seq, built_seq)    every section with its state, its entries and its next question, and the device facts

A question is {entry, field, type, question} and, by type, choices or rows:
  text, number, date   typed in; a date may be said in words ("hace dos años")
  choice               one of `choices`
  grid                 one of `choices` for each of `rows` (the symptom areas), asked once for each medicine
  read                 answered in the person's own words and read by the model: a section's opening question (entry None), and what
                       is noticed in a symptom area
Nothing is asked that is already known: a field the flow or the vault holds, or a fact the exports gave (layer.on_file).
"""
import os, importlib.util

_p = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'answers.py')
_s = importlib.util.spec_from_file_location('answers', _p)
answers = importlib.util.module_from_spec(_s)
_s.loader.exec_module(answers)
names = answers.names

EFFECTS = list(answers.CHOICES[('effect', 'effect')])
NO_EFFECTS = 'This section uses your medicines and your symptoms: add those first.'
_choice = lambda kind, field: list(answers.CHOICES[(kind, field)])
# `when` says when a field is asked at all, given the entry's fields; a field already filled or closed is never asked
CHECKLIST = {
    'fact': [dict(field='name', type='text', question='What is your full name?'),
             dict(field='birth_date', type='date', question='When were you born?'),
             dict(field='sex', type='choice', choices=['Female', 'Male', 'Other'], question='What is your sex?'),
             dict(field='height_cm', type='number', question='How tall are you, in centimetres?'),
             dict(field='blood_type', type='choice', choices=['A+', 'A-', 'B+', 'B-', 'AB+', 'AB-', 'O+', 'O-'], question='What is your blood type?'),
             dict(field='drug_allergies', type='text', question='Are you allergic to any medicine?'),
             dict(field='tobacco', type='text', question='Do you smoke, or did you?'),
             dict(field='location', type='text', question='Where do you live?')],
    'condition': [dict(field='since', type='date', question='Since when have you had {name}?'),
                  dict(field='status', type='choice', choices=_choice('condition', 'status'), question='Is {name} still active, being looked into, or in the past?'),
                  dict(field='basis', type='choice', choices=_choice('condition', 'basis'), question='Was {name} diagnosed by a doctor, or is it your own suspicion?'),
                  dict(field='treated_with', type='text', question='How is {name} treated?')],
    'medication': [dict(field='dose', type='text', question='What dose of {name} do (or did) you take?'),
                   dict(field='how_often', type='text', question='How often do you take {name}?'),
                   dict(field='start', type='date', question='Since when have you taken {name}?'),
                   dict(field='still', type='choice', choices=_choice('medication', 'still'), when=lambda f: not f['stop'], question='Do you still take {name}?'),
                   dict(field='stop', type='date', when=lambda f: f['still'] == 'no', question='When did you stop {name}?'),
                   dict(field='why_stopped', type='text', when=lambda f: f['still'] == 'no' or bool(f['stop']), question='Why did you stop {name}?'),
                   dict(field='by', type='text', question='Who prescribed {name}?')],
    'procedure': [dict(field='date', type='date', question='When did you have {name}?'), dict(field='where', type='text', question='Where was {name} done?'),
                  dict(field='by', type='text', question='Who did {name}?'), dict(field='why', type='text', question='Why did you have {name}?')],
    'symptom': [dict(field='item', type='read', question='What do you notice about {name}?'),      # asked of an area with nothing noticed yet
                dict(field='how_long', type='text', question='How long has {name} been like this?'),
                dict(field='better_worse', type='text', question='What makes {name} better or worse?')],
    'effect': [dict(field='effect', type='grid', choices=EFFECTS, question='What did {name} do for each of these?')],   # one grid for each medicine
    'care_team': [dict(field='role', type='text', question='What does {name} do for you?'), dict(field='where', type='text', question='Where does {name} work?')],
    'event': [dict(field='date', type='date', question='When was {name}?')],
}


def _ask(item, kind, key, name, **more):
    q = dict(entry=dict(kind=kind, key=key, name=name), field=item['field'], type=item['type'], question=item['question'].format(name=name))
    if item.get('choices'): q['choices'] = list(item['choices'])
    return {**q, **more}


def _facts(layer):
    for item in CHECKLIST['fact']:
        k = item['field']
        if ('fact', k, 'value') in layer.flow.closed: continue
        on = layer.on_file('fact', k)
        if on and on['fields']['value']: continue      # said, documented, or given by the exports
        yield _ask({**item, 'field': 'value'}, 'fact', k, answers.FACT_LABELS[k])


def _effects(layer):
    """(the grids still to ask, a note): one grid for each medicine the person named, its rows the symptom areas it has no effect for yet."""
    flow = layer.flow
    meds, areas = flow.of('medication'), flow.areas()
    if not meds or not areas: return [], NO_EFFECTS
    grids = []
    for m in meds:
        rows = [a['area'] for a in areas if flow.find('effect', f'{m["key"]}|{names.norm(a["area"])}') is None
                and ('effect', f'{m["key"]}|{names.norm(a["area"])}', 'effect') not in flow.closed]
        if rows: grids.append(_ask(CHECKLIST['effect'][0], 'medication', m['key'], m['fields']['name'], rows=rows))
    return grids, None


def _entry(layer, e):
    """The fields of an entry that are still to be asked, as questions."""
    kind, key, flow = e['kind'], e['key'], layer.flow
    fields = (layer.on_file(kind, key) or {'fields': e['fields']})['fields']
    for item in CHECKLIST.get(kind, ()):
        k = item['field']
        if fields.get(k) or (kind, key, k) in flow.closed: continue
        if item.get('when') and not item['when'](fields): continue
        yield _ask(item, kind, key, fields.get('title' if kind == 'event' else 'name') or key)


def _areas(layer):
    """The symptom areas' questions: what is noticed there when nothing is yet, then how long, then what makes it better or worse."""
    flow = layer.flow
    for a in flow.areas():
        for item in CHECKLIST['symptom']:
            k = item['field']
            # closed for the area, under whichever of its entries it was asked of (that entry may have been removed since)
            if any(kd == 'symptom' and f == k and key.split('|')[0] == names.norm(a['area']) for kd, key, f in flow.closed): continue
            if (a['items'] if k == 'item' else a[k]): continue
            yield _ask(item, 'symptom', a['key'], a['area'])


def questions(section_id, layer):
    """Every question a section still has, in the order it asks them. A section nobody has answered, with nothing in it, asks its
    opening question; then each entry, in the order they were added, is asked its missing fields. About you asks its facts in order,
    whatever was answered. What treatments did asks one grid for each medicine."""
    flow = layer.flow
    section = next(s for s in answers.SECTIONS if s['id'] == section_id)
    mine = [e for e in flow.entries.values() if e['section'] == section_id]
    if section_id == 'effects': yield from _effects(layer)[0]; return
    if section_id == 'about': yield from _facts(layer)
    elif section_id not in flow.answered and not mine:
        yield dict(entry=None, field=None, type='read', question=section['opening']); return
    for e in mine:
        if e['kind'] not in ('fact', 'symptom', 'effect'): yield from _entry(layer, e)
    if section_id == 'symptoms': yield from _areas(layer)


def next_question(section_id, layer):
    """The next question in a section, or None when it has nothing more to ask."""
    return next(questions(section_id, layer), None)


def open_question(layer, kind, key, field):
    """The question about that field of that entry when it is still open, in whichever section, with its section's id; else None."""
    for s in answers.SECTIONS:
        for q in questions(s['id'], layer):
            e = q['entry']
            if e and (e['kind'], e['key'], q['field']) == (kind, key, field): return {**q, 'section': s['id']}
    return None


def state(layer, seq, built_seq):
    """Every section as the app shows it: done, partly or not started; its entries, each with one plain line; its next question; and
    the facts the exports gave, which About you shows instead of asking for. seq is how far the answers go and built_seq how far the
    vault has been rebuilt: the screens that read the vault are behind while the first is ahead."""
    flow, out = layer.flow, []
    for s in answers.SECTIONS:
        mine = [e for e in flow.entries.values() if e['section'] == s['id']]
        q, note = (next_question(s['id'], layer), _effects(layer)[1] if s['id'] == 'effects' else None)
        answered = s['id'] in flow.answered
        # About you asks its facts whatever was answered, so a fact said or closed there is a start, and none left to ask is its end
        begun = answered or bool(mine) or (s['id'] == 'about' and any(k == 'fact' for k, _, _ in flow.closed))
        if s['id'] in flow.done or note or (q is None and (answered or (s['id'] == 'about' and begun))): st = 'done'
        elif not begun: st = 'not started'
        else: st = 'partly'
        # what the person wrote here, in their words, in the order they wrote it; a pasted text is listed where it is pasted, About you
        wrote = [dict(seq=a['seq'], question=a['question'], text=a['text'], said=a['said'], added=a['added']) for a in flow.told
                 if a['text'] and (a['section'] == s['id'] or (a['section'] == 'paste' and s['id'] == 'about'))]
        out.append(dict(id=s['id'], title=s['title'], state=st, opening=s['opening'], answered=answered, next=q, note=note, answers=wrote, entries=[
            dict(kind=e['kind'], key=e['key'], fields=dict(e['fields']), approx=sorted(e['approx']), unknown=sorted(f for (k, key, f) in flow.unknown if (k, key) == (e['kind'], e['key'])),
                 said=e['said'], says=answers.describe(e['kind'], e['fields'], e['approx'])) for e in mine]))
    device = [dict(key=k, label=answers.FACT_LABELS[k], value=layer.device[k], source='Apple Health') for k in ('birth_date', 'sex', 'height_cm', 'blood_type')
              if k in layer.device and flow.find('fact', k) is None]
    return dict(sections=out, device=device, seq=seq, built_seq=built_seq)

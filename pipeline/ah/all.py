import json,sys,collections,datetime as dt,os
sys.path.insert(0,os.path.dirname(os.path.dirname(os.path.abspath(__file__)))); import originals,vault   # the person's folder, and their vault
# The daily series, sleep, workouts and rings from Apple Health, written to ah/all.json for build2.py, from what the vault holds of the
# export (records, workouts, workout_stats, activity_summaries). Every day and hour here is on the home clock, as the export wrote every
# time: the vault's own clock columns follow the person on trips, so the times are taken from the universal time instead.
out=originals.out('ah/all.json')
con=vault.open()
if not vault.has(con,'records') or not con.execute('SELECT 1 FROM records LIMIT 1').fetchone():
    json.dump({},open(out,'w')); print('No Apple Health records in the vault: wrote an empty '+out); sys.exit()   # nothing to read is not an error
H=vault.home_clock
P=''   # the vault keeps a record's type without Apple's prefix
SUM={P+'StepCount':'steps',P+'ActiveEnergyBurned':'energy',P+'BasalEnergyBurned':'basal',P+'AppleExerciseTime':'exercise',P+'DistanceWalkingRunning':'distance',P+'DistanceCycling':'cycling',P+'FlightsClimbed':'flights',P+'AppleStandTime':'standmin',P+'TimeInDaylight':'daylight'}
MEAN={P+'RestingHeartRate':'rhr',P+'HeartRateVariabilitySDNN':'hrv',P+'OxygenSaturation':'spo2',P+'RespiratoryRate':'resp',P+'VO2Max':'vo2',P+'BodyMass':'weight',P+'BodyMassIndex':'bmi',P+'BodyFatPercentage':'fat',P+'LeanBodyMass':'lean',P+'WalkingSpeed':'walkspeed',P+'WalkingStepLength':'steplen',P+'WalkingDoubleSupportPercentage':'dsupport',P+'WalkingAsymmetryPercentage':'asym',P+'WalkingHeartRateAverage':'walkhr',P+'AppleSleepingWristTemperature':'wristtemp',P+'EnvironmentalAudioExposure':'noise',P+'PhysicalEffort':'effort',P+'StairAscentSpeed':'stairup',P+'StairDescentSpeed':'stairdown',P+'HeartRateRecoveryOneMinute':'hrr',P+'AppleWalkingSteadiness':'steady',P+'SixMinuteWalkTestDistance':'sixmw',P+'BodyTemperature':'bodytemp'}
ds=collections.defaultdict(lambda:collections.defaultdict(float)); dm=collections.defaultdict(lambda:[0,0.0])
hrd=collections.defaultdict(lambda:[0,0.0,1e9,-1e9]); hrhour=collections.defaultdict(lambda:[0,0.0]); hrnight=collections.defaultdict(lambda:[0,0.0,1e9])
sleep=collections.defaultdict(lambda:collections.defaultdict(lambda:collections.defaultdict(float)));bed={}
events=[];bp=collections.defaultdict(dict);glu=[];workouts=[];rings=[];counts=collections.Counter();standh=collections.Counter()
CAT={'HighHeartRateEvent':'High heart rate alert','LowCardioFitnessEvent':'Low cardio fitness alert','MindfulSession':'Mindful session','AudioExposureEvent':'Loud noise alert'}
hand=collections.Counter()
def parse(d): return dt.datetime.strptime(d[:19],'%Y-%m-%d %H:%M:%S')
OTHER=('HeartRate','SleepAnalysis','HandwashingEvent','AppleStandHour','BloodPressureSystolic','BloodPressureDiastolic','BloodGlucose')
want=sorted(set(SUM)|set(MEAN)|set(CAT)|set(OTHER))
for t,src,v,vt,su,eu in con.execute(f"SELECT type,source,value,value_text,start_utc,end_utc FROM records WHERE type IN ({','.join('?'*len(want))}) ORDER BY id",want):
    src=src or ''; s=H(su)
    if t=='HeartRate':
        if 'Watch' not in src or v is None: continue
        d=s[:10]; h=int(s[11:13])
        x=hrd[d]; x[0]+=1;x[1]+=v;x[2]=min(x[2],v);x[3]=max(x[3],v)
        y=hrhour[(d[:7],h)]; y[0]+=1;y[1]+=v
        if h<5: z=hrnight[d]; z[0]+=1;z[1]+=v;z[2]=min(z[2],v)
        continue
    if t=='SleepAnalysis':
        st=parse(s); en=parse(H(eu)); stage=(vt or '').replace('SleepAnalysis','')
        night=(st-dt.timedelta(hours=12)).date().isoformat()
        sleep[night][src][stage]+=(en-st).total_seconds()/3600
        if stage.find('Asleep')>=0: bed.setdefault((night,src),[]).append((st,en))
        continue
    if t in CAT: events.append((s[:16],CAT[t])); continue
    if t=='HandwashingEvent': hand[s[:7]]+=1; continue
    if t=='AppleStandHour':
        if (vt or '').endswith('Stood'): standh[s[:10]]+=1
        continue
    if v is None: continue
    d=s[:10]
    if t in SUM: ds[(SUM[t],d)][src]+=v
    elif t in MEAN: x=dm[(MEAN[t],d)]; x[0]+=1;x[1]+=v
    elif t=='BloodGlucose': glu.append((s[:16],v))
    else: bp[s[:16]]['s' if 'Systolic' in t else 'd']=v
stats=collections.defaultdict(list)
if vault.has(con,'workout_stats'):
    for w,ty,sm,avg,mx in con.execute('SELECT workout_id,type,sum,average,maximum FROM workout_stats ORDER BY rowid'): stats[w].append((ty or '',sm,avg,mx))
for w,activity,su,dur in (con.execute('SELECT id,activity,start_utc,duration_min FROM workouts ORDER BY id') if vault.has(con,'workouts') else ()):
    wk=dict(type=activity or '',t=H(su)[:16] if su is not None else '',min=round(dur or 0,1))
    for ty,sm,avg,mx in stats[w]:
        if 'ActiveEnergy' in ty: wk['kcal']=round(sm or 0)
        if 'Distance' in ty and sm is not None: wk['km']=round(sm,2)
        if ty.endswith('HeartRate') and avg is not None: wk['hr']=round(avg);wk['hrmax']=round(mx or 0)
    workouts.append(wk)
z=lambda x:round(x or 0)
for row in (con.execute('SELECT date,energy,energy_goal,exercise_min,exercise_goal,stand_hours,stand_goal FROM activity_summaries ORDER BY rowid') if vault.has(con,'activity_summaries') else ()):
    rings.append((row[0],*[z(x) for x in row[1:]]))
res=collections.defaultdict(dict)
for (k,d),src in ds.items(): res[k][d]=round(max(src.values()),2)
for (k,d),x in dm.items():
    v=x[1]/x[0]
    if k in('spo2','fat','dsupport','asym','steady') and v<=1.5: v*=100
    if k=='spo2' and x[0]<1: continue
    res[k][d]=round(v,2)
for d,x in hrd.items():
    if x[0]>=20: res['hravg'][d]=round(x[1]/x[0],1);res['hrmin'][d]=round(x[2]);res['hrmax'][d]=round(x[3])
for d,x in hrnight.items():
    if x[0]>=5: res['hrnight'][d]=round(x[1]/x[0],1)
for d,c in standh.items(): res['standh'][d]=c
S={}
for n,sr in sleep.items():
    best=None;bt=-1;bs=None
    for s,vals in sr.items():
        asleep=sum(v for k,v in vals.items() if k.startswith('Asleep'))
        if asleep>bt: bt=asleep;best=vals;bs=s
    if not 2<=bt<=16: continue
    res['sleep'][n]=round(bt,2)
    for k,lab in (('AsleepREM','sleeprem'),('AsleepDeep','sleepdeep'),('AsleepCore','sleepcore'),('Awake','sleepawake')):
        if k in best: res[lab][n]=round(best[k],2)
    segs=sorted(bed.get((n,bs),[])); mg=[]
    for x,y in segs:
        if mg and (x-mg[-1][1]).total_seconds()<=1200: mg[-1][1]=max(mg[-1][1],y)
        else: mg.append([x,y])
    if mg: S[n]=[[p.isoformat(timespec='minutes'),q.isoformat(timespec='minutes')] for p,q in mg]
month_hour={}
for (m,h),y in hrhour.items(): month_hour.setdefault(m,[None]*24)[h]=round(y[1]/y[0],1)
bpl=sorted((k,v['s'],v['d']) for k,v in bp.items() if 's' in v and 'd' in v)
json.dump(dict(daily=res,bed=S,hrhour=month_hour,events=sorted(events),bp=bpl,glucose=sorted(glu),workouts=workouts,rings=rings,hand=dict(hand)),open(out,'w'))
print({k:(len(v),min(v),max(v)) for k,v in res.items()})
print(len(workouts),'workouts',len(S),'nights of sleep',len(rings),'rings',len(bpl),'blood pressure readings',len(events),'events')

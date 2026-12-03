import re,json,sys,collections,datetime as dt,os,glob,math
sys.path.insert(0,os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))),'pipeline')); import originals   # where this person's originals are
X=originals.Files('apple_health','apple_health_zip')   # the Apple Health export, from its folder or, when that is gone, its archive
out=originals.out('ah/all.json')
if not X.here: json.dump({},open(out,'w')); print('No Apple Health export in sources.json: wrote an empty '+out); sys.exit()   # nothing to read is not an error
attr=re.compile(r'(\w+)="([^"]*)"')
P='HKQuantityTypeIdentifier'
SUM={P+'StepCount':'steps',P+'ActiveEnergyBurned':'energy',P+'BasalEnergyBurned':'basal',P+'AppleExerciseTime':'exercise',P+'DistanceWalkingRunning':'distance',P+'DistanceCycling':'cycling',P+'FlightsClimbed':'flights',P+'AppleStandTime':'standmin',P+'TimeInDaylight':'daylight'}
MEAN={P+'RestingHeartRate':'rhr',P+'HeartRateVariabilitySDNN':'hrv',P+'OxygenSaturation':'spo2',P+'RespiratoryRate':'resp',P+'VO2Max':'vo2',P+'BodyMass':'weight',P+'BodyMassIndex':'bmi',P+'BodyFatPercentage':'fat',P+'LeanBodyMass':'lean',P+'WalkingSpeed':'walkspeed',P+'WalkingStepLength':'steplen',P+'WalkingDoubleSupportPercentage':'dsupport',P+'WalkingAsymmetryPercentage':'asym',P+'WalkingHeartRateAverage':'walkhr',P+'AppleSleepingWristTemperature':'wristtemp',P+'EnvironmentalAudioExposure':'noise',P+'PhysicalEffort':'effort',P+'StairAscentSpeed':'stairup',P+'StairDescentSpeed':'stairdown',P+'HeartRateRecoveryOneMinute':'hrr',P+'AppleWalkingSteadiness':'steady',P+'SixMinuteWalkTestDistance':'sixmw',P+'BodyTemperature':'bodytemp'}
ds=collections.defaultdict(lambda:collections.defaultdict(float)); dm=collections.defaultdict(lambda:[0,0.0])
hrd=collections.defaultdict(lambda:[0,0.0,1e9,-1e9]); hrhour=collections.defaultdict(lambda:[0,0.0]); hrnight=collections.defaultdict(lambda:[0,0.0,1e9])
sleep=collections.defaultdict(lambda:collections.defaultdict(lambda:collections.defaultdict(float)));bed={}
events=[];bp=collections.defaultdict(dict);glu=[];workouts=[];rings=[];counts=collections.Counter();standh=collections.Counter()
CAT={'HKCategoryTypeIdentifierHighHeartRateEvent':'High heart rate alert','HKCategoryTypeIdentifierLowCardioFitnessEvent':'Low cardio fitness alert','HKCategoryTypeIdentifierMindfulSession':'Mindful session','HKCategoryTypeIdentifierAudioExposureEvent':'Loud noise alert'}
hand=collections.Counter()
def parse(d): return dt.datetime.strptime(d[:19],'%Y-%m-%d %H:%M:%S')
with X.open('export.xml') as f:
    wk=None
    for line in f:
        s=line.lstrip()
        if s.startswith('<Record '):
            m=re.search(r'type="(\w+)"',s); t=m.group(1) if m else ''
            if t=='HKQuantityTypeIdentifierHeartRate':
                a=dict(attr.findall(s))
                if 'Watch' not in a.get('sourceName',''): continue
                v=float(a['value']); d=a['startDate'][:10]; h=int(a['startDate'][11:13])
                x=hrd[d]; x[0]+=1;x[1]+=v;x[2]=min(x[2],v);x[3]=max(x[3],v)
                y=hrhour[(d[:7],h)]; y[0]+=1;y[1]+=v
                if h<5: z=hrnight[d]; z[0]+=1;z[1]+=v;z[2]=min(z[2],v)
                continue
            if t=='HKCategoryTypeIdentifierSleepAnalysis':
                a=dict(attr.findall(s)); st=parse(a['startDate']); en=parse(a['endDate'])
                night=(st-dt.timedelta(hours=12)).date().isoformat(); src=a.get('sourceName','')
                sleep[night][src][a.get('value','').replace('HKCategoryValueSleepAnalysis','')]+=(en-st).total_seconds()/3600
                if a.get('value','').find('Asleep')>=0:
                    bed.setdefault((night,src),[]).append((st,en))
                continue
            if t in CAT:
                a=dict(attr.findall(s)); events.append((a['startDate'][:16],CAT[t])); continue
            if t=='HKCategoryTypeIdentifierHandwashingEvent': a=dict(attr.findall(s)); hand[a['startDate'][:7]]+=1; continue
            if t=='HKCategoryTypeIdentifierAppleStandHour':
                a=dict(attr.findall(s))
                if a.get('value','').endswith('Stood'): standh[a['startDate'][:10]]+=1
                continue
            if t not in SUM and t not in MEAN and t not in (P+'BloodPressureSystolic',P+'BloodPressureDiastolic',P+'BloodGlucose'): continue
            a=dict(attr.findall(s))
            try:v=float(a.get('value',''))
            except: continue
            d=a.get('startDate','')[:10]
            if t in SUM: ds[(SUM[t],d)][a.get('sourceName','')]+=v
            elif t in MEAN: x=dm[(MEAN[t],d)]; x[0]+=1;x[1]+=v
            elif t==P+'BloodGlucose': glu.append((a['startDate'][:16],v))
            else: bp[a['startDate'][:16]]['s' if 'Systolic' in t else 'd']=v
        elif s.startswith('<Workout '):
            if wk is not None: workouts.append(wk)
            a=dict(attr.findall(s)); wk=dict(type=a.get('workoutActivityType','').replace('HKWorkoutActivityType',''),t=a.get('startDate','')[:16],min=round(float(a.get('duration') or 0),1))
        elif s.startswith('<WorkoutStatistics') and wk is not None:
            a=dict(attr.findall(s)); ty=a.get('type','')
            if 'ActiveEnergy' in ty: wk['kcal']=round(float(a.get('sum',0)))
            if 'Distance' in ty and a.get('sum'): wk['km']=round(float(a['sum']),2)
            if ty.endswith('HeartRate') and a.get('average'): wk['hr']=round(float(a['average']));wk['hrmax']=round(float(a.get('maximum',0)))
        elif s.startswith('</Workout>') and wk is not None:
            workouts.append(wk); wk=None
        elif s.startswith('<ActivitySummary '):
            a=dict(attr.findall(s)); rings.append((a.get('dateComponents'),round(float(a.get('activeEnergyBurned',0))),round(float(a.get('activeEnergyBurnedGoal',0))),round(float(a.get('appleExerciseTime',0))),round(float(a.get('appleExerciseTimeGoal',0))),round(float(a.get('appleStandHours',0))),round(float(a.get('appleStandHoursGoal',0)))))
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
print(len(workouts),workouts[:2],workouts[-1]); print(len(S),rings[-1],len(bpl),len(events))

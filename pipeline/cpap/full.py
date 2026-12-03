import json,sys,os,collections
sys.path.insert(0,os.path.dirname(os.path.dirname(os.path.abspath(__file__)))); import originals,vault   # the person's folder, and their vault
# Each night's summary on the CPAP, written to cpap/nights2.json for build2.py, from what the vault holds of the card's session files:
# cpap_sessions and cpap_pld (the detail every 2 seconds) and cpap_events (the events of the _EVE files).
# p50 and p95 are the pressure measured at the mask; d50 and d95 the pressure the machine delivered, which is what its limit applies to.
out=originals.out('cpap/nights2.json')
con=vault.open()
if not vault.has(con,'cpap_sessions'): json.dump({},open(out,'w')); print('No CPAP sessions in the vault: wrote an empty '+out); sys.exit()   # nothing to read is not an error
COLS=('MaskPress','Press','Leak','RespRate','TidVol','MinVent','Snore','FlowLim')
def q(a,pc):
    a=sorted(a); return a[min(len(a)-1,int(len(a)*pc))] if a else None
sessions=collections.defaultdict(list)   # night -> its sessions of a minute or more, in the order of their files
for sid,night,start,dur in con.execute("SELECT id,night,start,duration_s FROM cpap_sessions WHERE kind='PLD' AND duration_s>=60 ORDER BY night,file"):
    sessions[night].append((sid,start,dur))
events=collections.defaultdict(collections.Counter)
for night,kind,n in con.execute("SELECT night,type,count(*) FROM cpap_events WHERE session_file LIKE '%\\_EVE.edf' ESCAPE '\\' AND type NOT LIKE 'Recording%' GROUP BY night,type"):
    events[night][kind]=n
nights={}
for d in sorted(sessions):
    sess=[(start[:10]+'T'+start[11:16],round(dur/60)) for sid,start,dur in sessions[d]]
    mins=sum(x[1] for x in sess)
    if not mins: continue
    all_={k:[] for k in COLS}
    for sid,_,_ in sessions[d]:
        for row in con.execute(f'SELECT {",".join(COLS)} FROM cpap_pld WHERE session_id=? ORDER BY t',(sid,)):
            for k,v in zip(COLS,row):
                if v is not None: all_[k].append(v)
    ev=events[d]
    nights[d]=dict(mins=mins,s=sess,O=ev['Obstructive Apnea'],C=ev['Central Apnea'],H=ev['Hypopnea'],A=ev['Apnea'],R=ev['Arousal'],p50=round(q(all_['MaskPress'],.5),1),p95=round(q(all_['MaskPress'],.95),1),d50=round(q(all_['Press'],.5),1),d95=round(q(all_['Press'],.95),1),l50=round(q(all_['Leak'],.5)*60,1),l95=round(q(all_['Leak'],.95)*60,1),rr=round(q(all_['RespRate'],.5),1),tv=round(q(all_['TidVol'],.5),2),mv=round(q(all_['MinVent'],.5),1),fl=round(q(all_['FlowLim'],.95),2),sn=round(q(all_['Snore'],.95),2))
json.dump(nights,open(out,'w'),separators=(',',':'))
print(len(nights),'nights')

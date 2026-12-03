import json,sys,os,collections
sys.path.insert(0,os.path.dirname(os.path.dirname(os.path.abspath(__file__)))); import originals,vault   # the person's folder, and their vault
# The CPAP machine's daily summary, written to cpap/str.json for build2.py: one entry a day, every summary and setting signal, from the
# vault's cpap_str. Only the days of the most recent copy of the card's summary file are written, in order, because build2.py reads the
# settings by their place in this list (the record's cpap_settings_row); days that only an earlier copy held stay in the vault.
out=originals.out('cpap/str.json')
con=vault.open()
if not vault.has(con,'cpap_str') or not con.execute('SELECT 1 FROM cpap_str LIMIT 1').fetchone():
    json.dump([],open(out,'w')); print('No CPAP daily summary in the vault: wrote an empty '+out); sys.exit()   # nothing to read is not an error
latest=con.execute('SELECT file FROM cpap_str GROUP BY file ORDER BY max(date) DESC, file DESC LIMIT 1').fetchone()[0]   # the copy that reaches the latest day
days=collections.OrderedDict()
for date,signal,idx,value in con.execute('SELECT date,signal,idx,value FROM cpap_str WHERE file=? ORDER BY date,signal,idx',(latest,)):
    days.setdefault(date,{}).setdefault(signal,[]).append(value)
res=[{**sig,'_d':date} for date,sig in days.items()]
json.dump(res,open(out,'w'))
used=[d for d in res if d.get('Duration',[0])[0]>0]
print(len(res),'days',len(used),'used',res[0]['_d'],res[-1]['_d'],'from',latest)

import os,sys,struct,json,collections
LONG={b'OB',b'OW',b'OF',b'SQ',b'UT',b'UN',b'OD',b'OL',b'UC',b'UR'}
WANT={(0x0002,0x0010):'ts',(0x0008,0x0020):'date',(0x0008,0x0060):'mod',(0x0008,0x103e):'series',(0x0008,0x1030):'study',(0x0018,0x0015):'body',(0x0020,0x0013):'inst',(0x0020,0x0011):'snum',(0x0028,0x0010):'rows',(0x0028,0x0011):'cols',(0x0028,0x0100):'bits',(0x0028,0x0103):'signed',(0x0028,0x0002):'spp',(0x0028,0x0004):'photo',(0x0028,0x1050):'wc',(0x0028,0x1051):'ww',(0x0028,0x1052):'ri',(0x0028,0x1053):'rs',(0x0020,0x0037):'iop',(0x0020,0x0032):'ipp',(0x0028,0x0030):'ps',(0x0018,0x0050):'thick',(0x0028,0x0008):'frames',(0x0008,0x0008):'itype',(0x0028,0x0006):'planar'}
def parse(path):
    b=open(path,'rb').read()
    pos=132 if b[128:132]==b'DICM' else 0
    r={}; explicit=True; n=len(b); ts=None
    while pos+8<=n:
        g,e=struct.unpack_from('<HH',b,pos)
        if g>0x0002 and ts=='1.2.840.10008.1.2': explicit=False
        if explicit and b[pos+4:pos+6].isalpha():
            vr=b[pos+4:pos+6]
            if vr in LONG:
                ln=struct.unpack_from('<I',b,pos+8)[0]; dp=pos+12
            else:
                ln=struct.unpack_from('<H',b,pos+6)[0]; dp=pos+8
        else:
            vr=None; ln=struct.unpack_from('<I',b,pos+4)[0]; dp=pos+8
        if (g,e)==(0x7fe0,0x0010):
            r['_pix']=dp; r['_pixlen']=ln; break
        if ln==0xFFFFFFFF:
            # skip undefined-length sequence by delimiter search
            i=b.find(b'\xfe\xff\xdd\xe0\x00\x00\x00\x00',dp)
            if i<0: break
            pos=i+8; continue
        if (g,e) in WANT:
            raw=b[dp:dp+ln]
            k=WANT[(g,e)]
            if k in('rows','cols','bits','signed','spp','planar'):
                r[k]=struct.unpack('<H',raw[:2])[0] if len(raw)>=2 else None
            else: r[k]=raw.decode('latin1').strip(' \x00')
            if k=='ts': ts=r[k]
        pos=dp+ln
    return r
if __name__=='__main__':
    HD=os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))); REC=os.environ.get('VAULT_RECORD') or os.path.join(HD,'record')
    os.chdir(os.path.expanduser(json.load(open(os.path.join(REC,'sources.json'),encoding='utf-8'))['originals']))
    res={}
    for root in [s['folder'] for s in json.load(open(os.path.join(REC,'imaging.json'),encoding='utf-8'))['studies']]:   # each study that has slices
        S=collections.defaultdict(list)
        for d,_,fs in os.walk(root):
            for f in fs:
                if f.lower().endswith('.dcm') or '.' not in f:
                    p=os.path.join(d,f)
                    try: r=parse(p)
                    except Exception as ex: print('ERR',p,ex); continue
                    r['path']=p; S[d].append(r)
        print('==',root,len(S))
        for d,l in sorted(S.items()):
            a=l[0]
            print(os.path.basename(d),len(l),a.get('date'),a.get('mod'),'|',a.get('series'),'|',a.get('body'),'|',a.get('rows'),a.get('cols'),a.get('bits'),a.get('signed'),a.get('photo'),'ts',a.get('ts'),'wc',a.get('wc'),a.get('ww'),'pix',a.get('_pixlen'),'iop',(a.get('iop') or '')[:28],'t',a.get('thick'),'it',(a.get('itype') or '')[:30])
        res[root]={d:l for d,l in S.items()}
    json.dump(res,open(sys.argv[1],'w'))

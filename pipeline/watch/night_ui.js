 const allN=[...new Set([...nk,...(D.watchNights||[])])].sort();
 function openNight(d){SL.night=d;SL.ev=null;$('#nDate').value=d;$('#nFlow').innerHTML='';$('#nSum').textContent='Loading…';
  const got={};const done=()=>{if(!('N' in got)||!('W' in got)||SL.night!==d)return;drawNight(got.N,got.W,d)};
  window.__night=N=>{if(N.d===d)got.N=N};window.__watch=W=>{if(W.d===d)got.W=W};
  const ld=(src,k)=>{const s=document.createElement('script');s.src=src;s.onload=()=>{if(!(k in got))got[k]=null;s.remove();done()};s.onerror=()=>{got[k]=null;s.remove();done()};document.head.appendChild(s)};
  ld(`${AS}cpap/${d.replace(/-/g,'')}.js`,'N');ld(`${AS}watch/${d.replace(/-/g,'')}.js`,'W')}
 function drawNight(N,W,d){
  if(!N&&!W){$('#nSum').textContent=ASSETS_OK?'No mask use or watch sleep recorded for that night.':'Night detail needs the health-dashboard-assets folder. Open this file in Safari or Chrome.';$('#nCh').innerHTML='';$('#nEv').innerHTML='';return}
  const n=N?C[d]:null,wt=o=>T(W.b)+o*6e4;
  const st=W&&W.st?W.st.map(s=>[wt(s[0]),wt(s[0]+s[1]),s[2]]):[];
  const span=[];if(N)N.s.forEach(s=>span.push(T(s.t),T(s.t)+s.m*6e4));if(st.length)span.push(Math.min(...st.map(s=>s[0])),Math.max(...st.map(s=>s[1])));
  if(!span.length)['hr','ox','rr'].forEach(k=>(W[k]||[]).forEach(p=>span.push(wt(p[0]))));
  const t0=Math.min(...span)-10*6e4,t1=Math.max(...span)+10*6e4;
  const inW=a=>W?(a||[]).map(p=>[wt(p[0]),p[1]]).filter(p=>p[0]>=t0&&p[0]<=t1):[];
  const hr=inW(W&&W.hr),ox=inW(W&&W.ox),rr=inW(W&&W.rr);
  const stageAt=t=>{const s=st.find(s=>t>=s[0]&&t<s[1]);return s?s[2]:null};
  const smin=k=>st.filter(s=>s[2]===k).reduce((a,s)=>a+(s[1]-s[0])/6e4,0),asleep=['R','C','D','U'].reduce((a,k)=>a+smin(k),0);
  const fmtClock=t=>{const x=new Date(t);const h=x.getUTCHours();return `${h%12||12}:${String(x.getUTCMinutes()).padStart(2,'0')} ${h<12?'am':'pm'}`};
  const SNM={D:'Deep',C:'Core',R:'REM',W:'Awake',U:'Asleep, stage unknown'};
  let txt=`<b>Night of ${fmtD(d)}</b>. `;
  if(N){const a=(n.O+n.C+n.H+n.A)/(n.mins/60);txt+=`<b>Mask:</b> ${fmtN(n.mins/60,1)} h in ${n.s.length} session${n.s.length>1?'s':''}. AHI <b>${fmtN(a,1)}</b>: ${n.C} central, ${n.O+n.A} obstructive, ${n.H} hypopnea. Median pressure ${n.p50} cmH₂O. `}else txt+='<b>No mask use recorded.</b> ';
  if(st.length)txt+=`<b>Watch:</b> ${fmtN(asleep/60,1)} h asleep, with ${fmtN(smin('R')/60,1)} h REM and ${fmtN(smin('D')/60,1)} h deep. `;else txt+='<b>The watch recorded no sleep stages this night.</b> ';
  if(hr.length){const v=hr.filter(p=>{const s=stageAt(p[0]);return s&&s!=='W'}).map(p=>p[1]),u=v.length?v:hr.map(p=>p[1]);txt+=`Heart rate ${v.length?'asleep ':''}${Math.round(Math.min(...u))}–${Math.round(Math.max(...u))} bpm. `}
  if(ox.length){const v=ox.map(p=>p[1]);txt+=`Oxygen ${Math.min(...v)}–${Math.max(...v)}% in ${v.length} spot reading${v.length>1?'s':''}. `}
  if(N&&st.length){const ce=N.e.filter(e=>e[2]==='C');if(ce.length){const c={};ce.forEach(e=>{const s=stageAt(T(e[0]))||'none';c[s]=(c[s]||0)+1});txt+=`<br><b>Central events by watch stage:</b> ${Object.entries(c).sort((a,b)=>b[1]-a[1]).map(([k,v])=>`${v} ${k==='none'?'outside watch sleep':SNM[k].toLowerCase()}`).join(', ')}.`}}
  $('#nSum').innerHTML=txt;
  const xt=[];for(let t=Math.ceil(t0/36e5)*36e5;t<t1;t+=36e5*(t1-t0>6*36e5?2:1))xt.push([t,fmtClock(t)]);
  const EC={C:'var(--s2)',O:'var(--s1)',H:'var(--s3)',A:'var(--s1)',R:'var(--ink3)'};const EN={C:'Central apnea',O:'Obstructive apnea',H:'Hypopnea',A:'Apnea, type unclear',R:'Arousal from flow limitation'};
  const ser=(k,sc)=>{const o=[];N.s.forEach((s,si)=>{if(si)o.push([T(s.t)-1,null]);s[k].forEach((v,i)=>o.push([T(s.t)+i*6e4,v/sc]))});return o};
  const evLines=op=>({X,h,m})=>N?N.e.map(e=>{const x=X(T(e[0]));return `<line x1="${x}" x2="${x}" y1="${m.t}" y2="${h-m.b}" stroke="${EC[e[2]]||'var(--ink3)'}" stroke-width="1.5" opacity="${op}"/>`}).join(''):'';
  const maskBg=({X,h,m})=>N?N.s.map(s=>{const a=X(Math.max(T(s.t),t0)),b=X(Math.min(T(s.t)+s.m*6e4,t1));return `<rect x="${a}" y="${m.t}" width="${Math.max(0,b-a)}" height="${h-m.t-m.b}" fill="var(--s1)" opacity=".07"/>`}).join(''):'';
  const L=[];
  if(st.length){const lv={D:.5,C:1.5,U:1.5,R:2.5,W:3.5},col={D:SC[0],C:SC[1],U:'var(--ink3)',R:SC[2],W:SC[3]};
   L.push({lab:'Sleep stage · watch',h:78,cfg:{y:[0,4],yt:[.5,1.5,2.5,3.5],yfmt:v=>({0.5:'Deep',1.5:'Core',2.5:'REM',3.5:'Awake'})[v],series:[],extra:a=>maskBg(a)+st.map(s=>{const x0=a.X(Math.max(s[0],t0)),x1=a.X(Math.min(s[1],t1)),l=lv[s[2]];return `<rect x="${x0}" y="${a.Y(l+.4)}" width="${Math.max(1,x1-x0)}" height="${a.Y(l-.4)-a.Y(l+.4)}" fill="${col[s[2]]}"/>`}).join('')+evLines(.45)(a),hover:t=>{const s=stageAt(t);return s&&{t,html:`<b>${fmtClock(t)}</b><br>${SNM[s]}`}}}})}
  if(hr.length){const v=hr.map(p=>p[1]);L.push({lab:'Heart rate, bpm · watch',h:58,cfg:{y:[Math.floor(Math.min(...v)/5)*5-2,Math.ceil(Math.max(...v)/5)*5+2],yn:2,series:[{pts:hr,color:'var(--s8)',w:1.5,gapDays:.014,mark:hr.length<40,r:2.4}],extra:maskBg,hover:t=>{const q=nearest(hr,t);return q&&{t:q[0],html:`<b>${fmtClock(q[0])}</b><br>Heart rate ${Math.round(q[1])} bpm`}}}})}
  if(ox.length){const v=ox.map(p=>p[1]);L.push({lab:'Blood oxygen, % · watch spot readings',h:58,cfg:{y:[Math.min(88,Math.min(...v)-1),100],yt:[90,95,100],yfmt:v=>v+'%',series:[{pts:ox,color:'var(--s6)',line:false,mark:true,r:3.2}],extra:maskBg,hover:t=>{const q=nearest(ox,t);return q&&{t:q[0],html:`<b>${fmtClock(q[0])}</b><br>Oxygen ${q[1]}%`}}}})}
  if(rr.length){const v=rr.map(p=>p[1]);L.push({lab:'Breathing rate, per min · watch',h:50,cfg:{y:[Math.floor(Math.min(...v))-1,Math.ceil(Math.max(...v))+1],yn:2,series:[{pts:rr,color:'var(--s5)',line:false,mark:true,r:2.4}],extra:maskBg,hover:t=>{const q=nearest(rr,t);return q&&{t:q[0],html:`<b>${fmtClock(q[0])}</b><br>${fmtN(q[1],1)} breaths per minute`}}}})}
  if(N){[['Pressure, cmH₂O · CPAP','p',10,'var(--s1)',[3.5,11],78],['Leak, L/min · CPAP','l',1,'var(--s2)',[0,1],46],['Breaths per minute · CPAP','r',10,'var(--s3)',null,50],['Tidal volume, L · CPAP','v',100,'var(--s7)',null,50],['Flow limitation · CPAP','fl',100,'var(--s4)',[0,1],46],['Snore · CPAP','sn',100,'var(--s5)',[0,1],46]].forEach(([lab,k,sc,col,yy,h],i)=>{const pts=ser(k,sc).filter(p=>p[1]!=null);const vals=pts.map(p=>p[1]);if(!vals.length)return;const lo=yy?yy[0]:Math.min(...vals),hi=yy?Math.max(yy[1],Math.max(...vals)):Math.max(...vals);const pad=(hi-lo)*.06||1;
    L.push({lab,h,cfg:{y:[lo-(yy?0:pad),hi+pad],yn:2,series:[{pts,color:col,w:1.5,gapDays:.01}],extra:i===0?evLines(1):null,hover:t=>{const q=nearest(pts,t);return q&&{t:q[0],html:`<b>${fmtClock(q[0])}</b><br>${lab.split(' · ')[0]}: ${fmtN(q[1],sc===100?2:1)}`}}}})})}
  const host=$('#nCh');host.innerHTML='';
  L.forEach((ln,i)=>{const last=i===L.length-1;const dv=document.createElement('div');const [a,b]=ln.lab.split(' · ');dv.innerHTML=`<h4 style="margin-top:${i?5:2}px">${a}${b?` <span class="src" style="font-weight:500">· ${b}</span>`:''}</h4><div class="chart"></div>`;host.appendChild(dv);
   plot($('.chart',dv),Object.assign({h:ln.h+(last?16:0),m:{l:46,r:8,t:3,b:last?18:3},noX:!last,xt,x:[t0,t1],label:ln.lab},ln.cfg))});
  host.insertAdjacentHTML('beforeend',`<div class="bar" style="font-size:12px;color:var(--ink2);margin-top:6px">${st.length?SN.map((s,i)=>`<span><i style="display:inline-block;width:10px;height:10px;background:${SC[i]};margin-right:3px"></i>${s}</span>`).join(''):''}${N?'<span><i style="display:inline-block;width:14px;height:10px;background:var(--s1);opacity:.25;margin-right:3px"></i>Mask on</span>':''}</div><p class="note">Watch and CPAP clocks can differ by a few minutes. Watch oxygen and breathing rate are spot readings, taken only when your wrist is still.</p>`);
  if(!N){$('#nEv').innerHTML='';return}

import {rank, riskLabel, evaluate, WEIGHTS, expectedConfidencePoints, orderEntryRows} from './model.mjs';
import {snapshot} from './data.mjs';
import {analyzePick, reviewFor, FACTORS, totalAnalysis, ANALYSIS_VERSION} from './analysis.mjs';
import {enrichWeek} from './context.mjs';
const $=id=>document.getElementById(id);
const format=p=>(100*p).toFixed(1)+'%';
let state=structuredClone(snapshot), revision=0, local=false, frozen=null, weeks=[], saved=[];
let dirty=false, saving=null, failed=false, busy=false, pulling=false;
let learningReport=null, learningError='', learningRequest=0;
const sortModes=['points-desc','points-asc','kickoff'];
let entrySort='points-desc';
try{const savedSort=localStorage.getItem('pickguide.entrySort');if(sortModes.includes(savedSort))entrySort=savedSort}catch{}
$('entrySort').value=entrySort;
enrichWeek(state);
const readOnly=()=>Boolean(frozen)||busy;
const fields=['awayOdds','homeOdds','statLab','ftt'];
const complete=g=>fields.every(k=>Number.isFinite(g[k]));
const allComplete=()=>view().games.every(complete)&&Number.isInteger(view().mondayTotal);
function seedState(){const s=structuredClone(snapshot);enrichWeek(s);return s}
function status(message){$('storage').textContent=message}
function error(message=''){$('error').textContent=message}
async function api(path,body){
  const response=await fetch('/api/'+path,body===undefined?{}:{method:'POST',headers:{'Content-Type':'application/json','X-PickGuide':'local'},body:JSON.stringify(body)});
  if(!response.headers.get('content-type')?.includes('application/json'))throw Error('Local storage service unavailable.');
  const data=await response.json(); if(!response.ok)throw Error(data.error||'Request failed.'); return data;
}
function option(select,value,label){const o=document.createElement('option');o.value=value;o.textContent=label;select.append(o)}
function renderSelectors(){
  $('week').replaceChildren();
  for(const w of weeks)option($('week'),w.id,w.label);
  if(!weeks.length)option($('week'),state.weekId,state.label);
  $('week').value=state.weekId;
  $('saved').replaceChildren();option($('saved'),'','Working draft');
  for(const s of saved)option($('saved'),s.id,`${new Date(s.createdAt).toLocaleString()} · ${s.submitted?'Recorded entry':s.pregame?'Pregame':'Retrospective'}`);
  $('saved').value=frozen?String(frozen.id):'';
  $('week').disabled=!local||busy;$('saved').disabled=!local||busy;$('freeze').disabled=!local||readOnly()||!allComplete();$('import').disabled=!local||busy;
  $('recordEntry').disabled=!local||readOnly()||!allComplete();$('saveMarketKey').disabled=!local||busy;$('removeMarketKey').disabled=!local||busy;
  $('refreshData').disabled=!local||busy||pulling;$('clearOverrides').disabled=!local||readOnly();$('clearOverrides').hidden=!state.games.some(g=>g.manualFields?.length)&&!state.totalManual;
}
function view(){
  if(!frozen)return state;
  return {...frozen.state,games:frozen.state.games.map(g=>({...g,winner:state.games.find(x=>x.id===g.id)?.winner||''}))};
}
function render(){
  const shown=view(); $('snapshot').textContent=shown.label;
  $('total').value=shown.mondayTotal??'';$('total').disabled=readOnly();
  $('forecastStatus').textContent=frozen?(frozen.submitted?'Recorded pool entry':frozen.pregame?'Pregame snapshot':'Retrospective snapshot (not valid for pregame backtesting)')+' · Predictions locked. Results are read from the working draft.':'Working draft · Click a pick for analysis; results refresh automatically.'+(shown.entryDeadline?' · Pool deadline: '+new Date(shown.entryDeadline).toLocaleString():'');
  renderSelectors();$('games').replaceChildren();
  for(const g of shown.games){
    const tr=document.createElement('tr');tr.dataset.id=g.id;
    const cell=value=>{const td=document.createElement('td');if(value instanceof Node)td.append(value);else td.textContent=value;tr.append(td);return td};
    cell(g.date);cell(g.away+' @ '+g.home).className='matchup';
    for(const field of ['awayOdds','homeOdds','statLab','ftt']){
      const input=document.createElement('input');input.type='number';input.step=field==='statLab'||field==='ftt'?'any':'1';input.value=g[field]??'';input.placeholder='Pending';input.disabled=readOnly();input.setAttribute('aria-label',g.away+' at '+g.home+' '+field);
      if(field==='statLab'||field==='ftt'){input.min=0;input.max=100}
      if(g.manualFields?.includes(field)){input.classList.add('manual-value');input.title='Manual override — preserved during data refresh';}
      input.addEventListener('change',()=>{g[field]=input.value===''?null:Number(input.value);g.manualFields=[...new Set([...(g.manualFields||[]),field])];input.classList.add('manual-value');changed();renderSelectors()});cell(input).className='model-col';
    }
    for(const key of ['pick','probability','points','risk']){const td=cell('—');td.className=key}
    const note=document.createElement('input');note.className='note';note.value=g.note||'';note.title=g.note||'';note.disabled=readOnly();note.maxLength=2000;note.setAttribute('aria-label',g.away+' at '+g.home+' review note');note.addEventListener('change',()=>{g.note=note.value;note.title=g.note;changed()});cell(note).className='note-cell';
    const result=document.createElement('select');result.disabled=readOnly();result.setAttribute('aria-label',g.away+' at '+g.home+' result');
    for(const team of ['',g.away,g.home,'Tie'])option(result,team,team||'Pending');
    result.value=g.winner||'';result.addEventListener('change',()=>{if(g.winner!==result.value)delete g.resultMeta;g.winner=result.value;changed()});cell(result).className='result-cell';
    $('games').append(tr);
  }
  $('sources').replaceChildren();
  for(const [label,url] of shown.sources||[]){try{const parsed=new URL(url);if(!['http:','https:'].includes(parsed.protocol))continue;const a=document.createElement('a');a.textContent=label;a.href=parsed.href;a.target='_blank';a.rel='noopener';$('sources').append(a)}catch{}}
  renderFeed();refresh();renderLearning();
}
function predictions(){
  const shown=view();
  if(shown.mondayTotal!=null&&(!Number.isInteger(shown.mondayTotal)||shown.mondayTotal<0||shown.mondayTotal>200))throw Error('Enter a valid integer tiebreaker (0–200), or leave it pending.');
  for(const g of shown.games){for(const key of fields){const v=g[key];if(v==null)continue;if(!Number.isFinite(v)||(key.endsWith('Odds')?Math.abs(v)<100||Math.abs(v)>100000:v<0||v>100))throw Error('Invalid input for '+g.away+' @ '+g.home);}}
  return frozen?frozen.predictions.map(p=>({...p,...{winner:shown.games.find(g=>g.id===p.id)?.winner||''}})):rank(shown.games.filter(complete)).map(p=>({...p,points:shown.games.every(complete)?p.points:null}));
}
function gradeFrozen(p){
  const a=p.filter(g=>g.winner===g.away||g.winner===g.home);
  if(!a.length)return null;
  const brier=key=>a.reduce((sum,g)=>sum+(g[key]-Number(g.winner===g.away))**2,0)/a.length;
  return {games:a.length,correct:a.filter(g=>g.pick===g.winner).length,marketCorrect:a.filter(g=>g.marketPick===g.winner).length,brier:brier('awayProbability'),marketBrier:brier('market')};
}
function reorderEntry(p){
  const body=$('games');
  const rows=new Map([...body.children].map(row=>[row.dataset.id,row]));
  const order=orderEntryRows(view().games,p,entrySort);
  // Reuse existing rows and leave already-correct positions untouched.
  order.forEach((g,i)=>{const row=rows.get(g.id);if(row&&body.children[i]!==row)body.insertBefore(row,body.children[i]||null)});
  $('pointsHeading').setAttribute('aria-sort',entrySort==='kickoff'?'none':entrySort==='points-asc'?'ascending':'descending');
  $('dateHeading').setAttribute('aria-sort',entrySort==='kickoff'?'ascending':'none');
}
$('entrySort').addEventListener('change',()=>{
  entrySort=$('entrySort').value;
  try{localStorage.setItem('pickguide.entrySort',entrySort)}catch{}
  // Sorting is a display preference; it does not save or modify forecasts.
  try{reorderEntry(predictions())}catch{reorderEntry([])}
});
function refresh(){
  try{
    const p=predictions();
    const pts=expectedConfidencePoints(p,view().games.length);
    $('expectedPoints').textContent=pts===null?'Pending':pts.expected.toFixed(1)+' / '+pts.possible;
    $('expected').textContent=p.length?p.reduce((n,g)=>n+g.probability,0).toFixed(2)+' / '+p.length:'Pending';
    for(const g of view().games){if(!p.some(x=>x.id===g.id)){const tr=$('games').querySelector('[data-id="'+g.id+'"]');if(!tr)continue;tr.querySelector('.pick').textContent='Pending';tr.querySelector('.probability').textContent='—';tr.querySelector('.points').textContent='—';tr.querySelector('.risk').textContent='Missing inputs';}}
    $('differences').textContent=p.filter(g=>g.pick!==g.marketPick).length;
    $('risks').textContent=p.filter(g=>riskLabel(g)==='High').length;
    for(const g of p){
      const tr=$('games').querySelector('[data-id="'+g.id+'"]');
      const pickButton=document.createElement('button');pickButton.type='button';pickButton.className='pick-link';pickButton.textContent=g.pick+' ';const why=document.createElement('span');why.textContent='Why? ↗';pickButton.append(why);pickButton.setAttribute('aria-label','Why pick '+g.pick+' in '+g.away+' at '+g.home+'?');pickButton.addEventListener('click',()=>showPick(g.id));tr.querySelector('.pick').replaceChildren(pickButton);tr.querySelector('.probability').textContent=format(g.probability);tr.querySelector('.points').textContent=p.length===view().games.length?g.points:'—';
      const badge=document.createElement('span');const risk=riskLabel(g);badge.className='badge '+risk;badge.textContent=risk;tr.querySelector('.risk').replaceChildren(badge);
      const original=view().games.find(x=>x.id===g.id);const review=analyzePick(original,g,view());
      tr.classList.toggle('row-hit',g.winner===g.pick);tr.classList.toggle('row-miss',!!g.winner&&g.winner!=='Tie'&&g.winner!==g.pick);
      const playoff=Object.values(original.playoffContext||{}).find(x=>['Top seed guaranteed','Mathematically eliminated'].includes(x.status));if(playoff){const f=document.createElement('span');f.className='badge Watch';f.textContent='Motivation';f.title=playoff.status+' — review actual workload';tr.querySelector('.risk').append(' ',f);}
      const move=original.marketIntel?.schedule;if(move?.count>=2&&Math.abs(move.delta)>=.04){const f=document.createElement('span');f.className='badge Watch';f.textContent='Market move';f.title='At least 4 percentage points since first local market observation';tr.querySelector('.risk').append(' ',f);}
      const injuries=original.injuryIntel?.[g.pick];if(injuries?.priority?.length){const f=document.createElement('span');f.className='badge Watch';f.textContent='Injury';f.title='Picked team has a priority injury concern; click pick for details';tr.querySelector('.risk').append(' ',f);}
      if(review.reviewRisk==='Adverse factor'){const flag=document.createElement('div');flag.className='muted';flag.textContent='Review flag';flag.title='Contextual adverse factor; click pick for details';tr.querySelector('.risk').append(flag);}
    }
    reorderEntry(p);
    const grade=frozen?gradeFrozen(p):evaluate(state.games.filter(complete));
    $('performance').textContent=grade?`${frozen?(frozen.pregame?'Frozen pregame forecast':'Retrospective forecast'):'Working draft (not an immutable forecast)'} · Graded: ${grade.games} · Blend: ${grade.correct}/${grade.games} · Market: ${grade.marketCorrect}/${grade.games} · Brier: ${grade.brier.toFixed(4)} vs market ${grade.marketBrier.toFixed(4)} (lower is better).`:'Awaiting completed game results. Save a forecast before kickoff to include it in season learning.';
    $('download').disabled=busy;$('print').disabled=busy||!allComplete();$('freeze').disabled=!local||readOnly()||!allComplete();
    return true;
  }catch(e){
    error(e.message);$('download').disabled=true;$('print').disabled=true;$('freeze').disabled=true;
    for(const id of ['expected','expectedPoints','differences','risks'])$(id).textContent='—';
    for(const td of document.querySelectorAll('#games .pick,#games .probability,#games .points,#games .risk'))td.textContent='—';
    reorderEntry([]);
    $('performance').textContent='Resolve invalid inputs to grade.';return false;
  }
}
function changed(){
  error();dirty=true;
  if(refresh()&&local){failed=false;void flush()}
  else status(local?'Unsaved edits':'Temporary demo · export to keep edits');
}
async function flush(){
  if(!local)return true;
  if(saving)return saving;
  saving=(async()=>{
      while(dirty){
        if(!refresh())return false;
        const copy=structuredClone(state);dirty=false;status('Saving locally…');
        try{const result=await api('week',{state:copy,revision});revision=result.revision;status('Saved locally · '+new Date(result.updatedAt).toLocaleTimeString());}
        catch(e){dirty=true;failed=true;status('Not saved');error(e.message);return false}
      }return true;
  })();
  try{return await saving}finally{saving=null}
}
async function loadWeek(id){
  const item=await api('week?id='+encodeURIComponent(id));
  state=item.state;revision=item.revision;dirty=enrichWeek(state);failed=false;frozen=null;
  saved=await api('snapshots?id='+encodeURIComponent(id));status('Saved locally · SQLite');render();
  if(dirty)await flush();
  void loadLearning();
}
$('week').addEventListener('change',async()=>{const id=$('week').value;busy=true;renderSelectors();try{if(!await flush())return;await loadWeek(id)}catch(e){error(e.message)}finally{busy=false;render()}});
$('saved').addEventListener('change',async()=>{const id=$('saved').value;busy=true;renderSelectors();try{if(!await flush())return;frozen=id?await api('snapshot?id='+encodeURIComponent(id)):null;error()}catch(e){error(e.message)}finally{busy=false;render()}});
$('freeze').addEventListener('click',async()=>{
  busy=true;renderSelectors();
  try{
    if(!await flush())return;
    const snap=await api('snapshot',{weekId:state.weekId,revision});
    saved=await api('snapshots?id='+encodeURIComponent(state.weekId));frozen=await api('snapshot?id='+snap.id);error();status('Snapshot saved locally');void loadLearning();
  }catch(e){error(e.message)}finally{busy=false;render()}
});
$('total').addEventListener('change',()=>{state.mondayTotal=$('total').value===''?null:Number($('total').value);state.totalManual=true;changed();renderSelectors()});
$('download').addEventListener('click',()=>{
  if(!refresh())return;
  const data={...view(),weights:frozen?.weights||WEIGHTS,predictions:predictions(),snapshotCreatedAt:frozen?.createdAt||null,pregame:frozen?.pregame||false,exportedAt:new Date().toISOString()};
  const link=document.createElement('a');const url=URL.createObjectURL(new Blob([JSON.stringify(data,null,2)],{type:'application/json'}));link.href=url;link.download='pickguide-'+state.weekId+'.json';link.click();setTimeout(()=>URL.revokeObjectURL(url),1000);
});
$('import').addEventListener('click',()=>$('file').click());
$('file').addEventListener('change',async()=>{
  const file=$('file').files[0];$('file').value='';if(!file)return;
  busy=true;renderSelectors();
  try{
    if(!await flush())return;
    if(file.size>1024*1024)throw Error('Choose a JSON file under 1 MB.');
    const payload=JSON.parse(await file.text());
    let {weekId,label,asOf,sources,mondayTotal,games}=payload;
    // Legacy exports from the static Week 17 prototype did not have weekId or kickoff.
    if(!weekId && asOf===snapshot.asOf && Array.isArray(games) &&
       games.length===snapshot.games.length && games.every((g,i)=>g.id===snapshot.games[i].id&&g.away===snapshot.games[i].away&&g.home===snapshot.games[i].home)){
      weekId=snapshot.weekId;games=games.map((g,i)=>({...g,kickoff:snapshot.games[i].kickoff}));
    }
    const existing=weeks.find(w=>w.id===weekId);
    let expected=0;
    if(existing){
      const stored=await api('week?id='+encodeURIComponent(weekId));
      const archives=await api('snapshots?id='+encodeURIComponent(weekId));
      if(weekId!==snapshot.weekId||stored.revision!==1||archives.length||JSON.stringify(stored.state)!==JSON.stringify(seedState()))
        throw Error('This week already contains saved work. Import will not overwrite it.');
      if(!confirm('Replace the untouched Week 17 sample with your exported draft?'))return;
      expected=stored.revision;
    }
    const newState={weekId,label,asOf,sources:Array.isArray(sources)?sources:[],mondayTotal,games};
    for(const k of ['analysisVersion','profileAsOf','profileThroughWeek','profiles','profileSources','tiebreaker','totalManual','feedStatus','lastRefresh','refreshChanges','resultConflicts','entryDeadline'])if(payload[k]!==undefined)newState[k]=payload[k];
    enrichWeek(newState);
    await api('week',{state:newState,revision:expected});weeks=await api('weeks');await loadWeek(weekId);error();
  }catch(e){error(e.message)}finally{busy=false;render()}
});
window.addEventListener('beforeunload',e=>{if(local&&(dirty||saving)){e.preventDefault();e.returnValue='';}});
async function start(){
  try {
    const health=await api('health'); if(health.app!=='PickGuide')throw Error('Not a PickGuide server.');
    local=true;weeks=await api('weeks');
    if(!weeks.length){await api('week',{state:seedState(),revision:0});weeks=await api('weeks')}
    await loadWeek(weeks[0].id);
    if(health.version>=6)void loadMarketConfig();
    if(health.version>=4&&$('autoRefresh').checked&&(!state.lastRefresh||Date.now()-Date.parse(state.lastRefresh)>30*60*1000))void pullData(true);
  }catch(e){
    if(local){status('Local storage unavailable');error(e.message);busy=true;render()}
    else {status('Temporary demo · start local_app.py to enable SQLite');render()}
  }
}

// Analysis uses textContent for all imported/user-entered evidence.
const dialog=$('analysisDialog'), body=$('analysisBody');
function el(tag,text='',cls=''){const n=document.createElement(tag);n.textContent=text;if(cls)n.className=cls;return n}
function append(parent,tag,text='',cls=''){const n=el(tag,text,cls);parent.append(n);return n}
function link(parent,label,url){try{const u=new URL(url);if(!['http:','https:'].includes(u.protocol))return;const a=append(parent,'a',label);a.href=u.href;a.target='_blank';a.rel='noopener noreferrer'}catch{}}
function bullet(parent,items){const l=append(parent,'ul');for(const x of items)append(l,'li',x);return l}
function section(parent,title,items){const s=append(parent,'section');append(s,'h3',title);bullet(s,items);return s}
function detail(title){const d=append(body,'details');append(d,'summary',title);return d}
function openAnalysis(title,subtitle){$('analysisTitle').textContent=title;$('analysisSubtitle').textContent=subtitle;body.replaceChildren();if(!dialog.open)dialog.showModal();}
function displayCard(p,a){
  const card=append(body,'div','','decision');
  for(const [label,value] of [['Pick',p.pick],['Estimated win chance',format(p.probability)],['Confidence points',String(p.points)]]){
    const c=append(card,'div');append(c,'span',label,'muted');append(c,'strong',value);
  }
  const c=append(card,'div');append(c,'span','Model risk','muted');append(c,'span',a.baseRisk,'badge '+a.baseRisk);
  append(body,'p',a.reviewRisk+' · '+a.reviewed+' of '+a.context.length+' contextual checks marked reviewed. '+(a.asOf?'Team stats as of '+a.asOf+'.':'No dated team profile recorded.'),'muted');
}
function showPick(id){
  try{
    const shown=view(),g=shown.games.find(x=>x.id===id),p=predictions().find(x=>x.id===id);
    if(!g||!p)return;
    const a=analyzePick(g,p,shown);
    openAnalysis('Why '+p.pick+'?',g.away+' @ '+g.home+' · '+g.date+(frozen?' · Saved forecast':' · Working draft'));
    displayCard(p,a);
    const grid=append(body,'div','','reason-grid');
    section(grid,'Why this pick',a.why);
    section(grid,'What could go wrong',a.caution);
    const latest=Object.entries(g.autoEvidence||{});
    if(latest.length){
      append(body,'h3','Latest retrieved context');
      bullet(body,latest.filter(([k])=>['qb','weather','rest'].includes(k)||k.startsWith('injury-')||k.startsWith('playoff-')).map(([,v])=>v.text+(v.at?' (retrieved '+new Date(v.at).toLocaleString()+')':'')));
      append(body,'p','Retrieved context is preliminary; source dates are in the details below.','muted');
    }
    showInjuryIntel(g,p);
    showMarketIntel(g,p);
    showMatchupEvidence(g);
    if(g.playoffContext){const late=detail('Late-season motivation & starter usage');for(const team of [g.away,g.home]){const x=g.playoffContext[team];if(x)append(late,'p',team+' · '+x.status+' · '+x.gamesRemaining+' games remaining. '+x.note)}append(late,'p','Conservative record bounds only; tiebreakers and actual starter-rest announcements require official verification. No probability change.','muted');}
    append(body,'h3','Forecast agreement');
    const header=append(body,'div','','source-row muted');for(const k of ['Source','Pick chance','Weight',''])append(header,'span',k);
    for(const s of a.signals){
      const row=append(body,'div','','source-row');append(row,'span',s.name);append(row,'strong',format(s.probability));append(row,'span',format(s.weight));
      const bar=append(row,'div','','bar'),fill=append(bar,'span');fill.style.width=(s.probability*100)+'%';
    }
    append(body,'p','Blend '+format(a.probability)+' · '+(a.marketDelta>=0?'+':'')+(100*a.marketDelta).toFixed(1)+' percentage points versus the no-vig market for '+p.pick+'. Sources are weighted, not assumed independent.','muted');
    const sources=detail('Source timestamps and feed evidence');
    for(const [key,label] of [['market','Market'],['statLab','Football Stat Lab'],['ftt','Fantasy Trade Target']]){
      const m=g.inputMeta?.[key];const r=append(sources,'div','','evidence-row');append(r,'strong',label);
      const override=key==='market'?g.manualFields?.some(k=>k.endsWith('Odds')):g.manualFields?.includes(key);
      append(r,'p',override?'Manual override — feed values are not replacing this input.':m?.retrievedAt?'Retrieved '+new Date(m.retrievedAt).toLocaleString()+(m.published?' · Published '+m.published:' · publication time unknown'):'Original/manual input'+(m?.recordedDate?' · recorded '+m.recordedDate:'')+'; no automatic capture recorded.','muted');
      if(m?.source)link(r,'Source',m.source);
    }
    for(const item of Object.values(g.autoEvidence||{})){
      const r=append(sources,'div','','evidence-row');append(r,'p',String(item.text||''));if(item.at)append(r,'p','Retrieved '+new Date(item.at).toLocaleString()+(item.published?' · Published '+item.published:''),'muted');if(item.source)link(r,'Source',item.source);
    }
    if(!Object.keys(g.autoEvidence||{}).length)append(sources,'p','No automatic matchup evidence recorded.','muted');
    const stats=detail('Matchup evidence · '+(a.rows.length||'not recorded'));
    append(stats,'p','Season statistics are screening indicators; overlapping metrics are not added into the probability or treated as independent evidence.','muted');
    if(!a.rows.length)append(stats,'p','No recorded matchup metrics for this saved forecast.','muted');
    for(const r of a.rows){
      const row=append(stats,'div','','evidence-row');const h=append(row,'strong',r.title);
      append(h,'span',r.favors?(r.favors===a.pick?'Supports '+a.pick:'Favors '+a.opponent):'No clear edge','favors '+(r.favors===a.opponent?'against':''));
      append(row,'p',r.description);
      for(const key of r.source.split(',')){const src=shown.profileSources?.[key];if(Array.isArray(src))link(row,src[0],src[1]);}
    }
    const context=detail('Pregame review · '+a.pending+' checks remaining');
    append(context,'p','Preliminary information is not final verification. Record updates and the team affected; pending or missing information never counts as confirmation. Save changes to the working draft.','muted');
    const draft=structuredClone(reviewFor(g));
    for(const r of a.context){
      const box=append(context,'div','','evidence-row');append(box,'strong',r.title);
      if(readOnly()){
        append(box,'p',r.status==='reviewed'?'Reviewed':r.status==='preliminary'?'Preliminary':'Pending','muted');
        append(box,'p',r.note||'Not recorded');if(r.asOf)append(box,'p','As of '+r.asOf,'muted');if(r.source)link(box,'Source',r.source);continue;
      }
      const entry=draft[r.id], fields=append(box,'div','','evidence-grid');
      const selectField=(label,key,opts)=>{const group=append(fields,'div');const l=append(group,'label',label);const s=append(l,'select');for(const [v,name] of opts)option(s,v,name);s.value=entry[key];s.addEventListener('change',()=>entry[key]=s.value)};
      selectField('Status','status',[['pending','Pending'],['preliminary','Preliminary'],['reviewed','Reviewed']]);
      selectField('Direction','effect',[['neutral','Neutral / uncertain'],[g.away,'Favors '+g.away],[g.home,'Favors '+g.home]]);
      const n=append(box,'label','Evidence / finding');const area=append(n,'textarea');area.maxLength=1000;area.value=entry.note;area.addEventListener('input',()=>entry.note=area.value);
      const x=append(box,'div','','evidence-grid');
      const field=(label,key,type)=>{const l=append(x,'label',label);const input=append(l,'input');input.type=type;input.maxLength=500;input.value=entry[key];input.addEventListener('input',()=>entry[key]=input.value)};
      field('Source URL','source','url');field('As of','asOf','date');
      if(r.source)link(box,'Open recorded source',r.source);
    }
    if(!readOnly()){
      const actions=append(context,'div','','panel-actions');const save=append(actions,'button','Save review','primary');const err=append(actions,'span','','evidence-error');
      save.addEventListener('click',()=>{
        for(const r of Object.values(draft)){
          if(r.status==='reviewed'&&(!r.note.trim()||!r.asOf)){err.textContent='Reviewed checks require a finding and date.';return}
          if(r.source){try{const u=new URL(r.source);if(!['https:','http:'].includes(u.protocol))throw Error()}catch{err.textContent='Use a valid HTTP(S) source URL.';return}}
        }
        const target=state.games.find(x=>x.id===id);if(!target||frozen)return;
        target.review=draft;state.analysisVersion??=ANALYSIS_VERSION;changed();showPick(id);
      });
    }
    append(body,'p','Analytical review v'+(shown.analysisVersion||'1')+' · Only the 60/25/15 blend determines the pick and confidence rank. Context is a review overlay, not a separately calibrated model.','muted');
  }catch(e){error(e.message)}
}
function showTotal(){
  const shown=view(),t=shown.tiebreaker||{},a=totalAnalysis(t);
  openAnalysis('Monday total','Tiebreaker · '+(frozen?'Saved forecast':'Working draft'));
  const card=append(body,'div','','decision');const c=append(card,'div');append(c,'span','Selected total','muted');append(c,'strong',shown.mondayTotal===null?'Pending':String(shown.mondayTotal));
  if(a){const d=append(card,'div');append(d,'span','Median source total','muted');append(d,'strong',String(a.median));append(body,'p','Source range '+a.low+'–'+a.high+' points. Median is a simple rule for this preliminary tiebreaker, not a validated scoring model.');}
  else append(body,'p','No complete set of source totals was recorded. Enter all three to calculate a median.');
  const draft={...t};const fields=append(body,'div','','evidence-grid');
  for(const [key,title] of [['market','Market total'],['statLab','Football Stat Lab total'],['ftt','Fantasy Trade Target total']]){
    const l=append(fields,'label',title+' ');const n=append(l,'input');n.type='number';n.min=0;n.max=200;n.step='.5';n.value=t[key]??'';n.disabled=readOnly();n.addEventListener('input',()=>draft[key]=n.value===''?null:Number(n.value));
  }
  append(body,'p','Check weather, starting quarterbacks, injuries, playoff incentives and final line movement before locking the tiebreaker.','muted');
  const note=append(body,'textarea');note.value=t.note||'';note.maxLength=1000;note.rows=3;note.style.width='100%';note.disabled=readOnly();note.setAttribute('aria-label','Tiebreaker review note');note.addEventListener('input',()=>draft.note=note.value);
  if(!readOnly()){
    const actions=append(body,'div','','panel-actions');
    for(const [label,useMedian] of [['Save totals',false],['Use median and save',true]]){
      const b=append(actions,'button',label,useMedian?'primary':'');b.addEventListener('click',()=>{
        const m=totalAnalysis(draft);if(!m){alert('Enter all three source totals between 0 and 200.');return}
        state.tiebreaker={...draft,asOf:new Date().toISOString().slice(0,10)};state.analysisVersion??=ANALYSIS_VERSION;
        if(useMedian){state.mondayTotal=m.median;state.totalManual=false;$('total').value=m.median;}changed();showTotal();
      });
    }
  }
}
$('closeAnalysis').addEventListener('click',()=>dialog.close());
$('whyTotal').addEventListener('click',showTotal);

const feedNames={schedule:'Schedule & results',market:'Market prices',stats:'Team statistics',statLab:'Football Stat Lab',ftt:'Fantasy Trade Target',injuries:'Injury reports',weather:'Weather',power:'Adjusted ratings',qbStats:'Quarterback statistics'};
function renderFeed(){
  const shown=view();const panel=$('feedStatus');panel.replaceChildren();
  const data=shown.feedStatus||{};const compact=$('feedCompact');compact.replaceChildren();
  for(const [key,label] of Object.entries(feedNames)){
    const s=data[key];const box=el('div','','feed-item');const row=append(box,'div','','feed-row');append(row,'strong',label);
    let status=s?.status||'not pulled';
    const retrieved=Date.parse(s?.lastSuccessAt||''),published=Date.parse(s?.published||'');
    const maxAge=['market','schedule','weather'].includes(key)?4:72;
    if(status==='updated'&&((Number.isFinite(retrieved)&&Date.now()-retrieved>maxAge*3600000)||(['statLab','ftt','power'].includes(key)&&Number.isFinite(published)&&Date.now()-published>36*3600000)))status='stale';
    const cls=status==='updated'?'Lower':status==='unavailable'?'High':'Watch';
    const short={schedule:'Schedule',market:'Market',stats:'Stats',statLab:'Stat Lab',ftt:'FTT',injuries:'Injuries',weather:'Weather',power:'Ratings',qbStats:'QB stats'}[key];
    const mini=append(compact,'span',short+' '+(key==='injuries'&&s?.summary?s.summary:status==='updated'?'✓':status==='not yet due'?'due later':status==='not needed'?'—':status==='unavailable'?'!':status==='partial'?'partial':status==='stale'?'stale':'—'),'badge '+cls);mini.title=label+': '+status+(s?.detail?' · '+s.detail:'');
    append(row,'span',status==='updated'?'Retrieved':status==='partial'?'Partial':status==='not needed'?'Not needed':status==='not yet due'?'Not yet due':status==='unavailable'?'Unavailable':status==='stale'?'Stale':'Not pulled','badge '+cls);
    if(s?.lastSuccessAt)append(box,'p','Last retrieval: '+new Date(s.lastSuccessAt).toLocaleString());
    if(s?.published)append(box,'p','Source time: '+s.published);
    if(s?.detail){const d=append(box,'details');append(d,'summary','Details');append(d,'p',s.detail);if(s.source)link(d,'Source',s.source);}
    panel.append(box);
  }
  const log=$('changeLog');log.replaceChildren();
  if(shown.marketProvider)append(log,'p',shown.marketProvider.detail+(shown.marketProvider.remaining!=null?' · Remaining credits: '+shown.marketProvider.remaining:''),'status-note');
  if(shown.lastRefresh)append(log,'p','Last refresh attempt: '+new Date(shown.lastRefresh).toLocaleString()+(frozen?' (saved forecast)':''),'status-note');
  const changes=shown.refreshChanges||[];
  if(changes.length){const detail=append(log,'details');append(detail,'summary',changes.length+' significant pick changes');bullet(detail,changes.map(x=>x.game+': '+(x.oldPick?x.oldPick+' '+format(x.oldProbability):'Previously missing')+' → '+x.newPick+' '+format(x.newProbability)));}
  if(shown.resultConflicts?.length)bullet(log,shown.resultConflicts.map(x=>'Result conflict — '+x));
  if(!frozen){
    const missing=shown.games.length-shown.games.filter(complete).length;
    const unavailable=Object.values(data).filter(s=>s.status==='unavailable'||s.status==='partial').length;
    if(missing)append(log,'p',missing+' games await complete source inputs; confidence ranking and forecast snapshots are not final.','error');
    if(unavailable)append(log,'p','One or more feeds are incomplete. Last valid inputs are retained; inspect source timestamps before locking your picks.','status-note');
  }
}
async function pullData(autoWeek=false){
  if(!local||busy||pulling||$('analysisDialog').open)return;
  const preserved=frozen?.id; if(preserved)autoWeek=false;
  pulling=true;busy=true;render();
  $('refreshMessage').textContent='Retrieving schedule, results, forecasts and injury reports… This may take a moment.';
  try{
    if(!await flush())throw Error('Save your edits before refreshing.');
    const r=await api('refresh',{weekId:state.weekId,revision,autoWeek});
    weeks=await api('weeks');await loadWeek(r.weekId);if(preserved)frozen=await api('snapshot?id='+preserved);
    $('refreshMessage').textContent='Refresh completed. '+r.resultsAdded+' results recorded; '+r.changes.length+' significant pick changes.'+(r.historicalReplay?' '+r.historicalReplay.added+' historical weeks replayed.':'')+' Check source statuses.';
    if(r.skippedWeeks?.length)error('Another window edited a prior week; its results were not updated.');
  }catch(e){$('refreshMessage').textContent='Refresh did not complete: '+e.message+' Reload if another window changed the draft.';}
  finally{pulling=false;busy=false;render()}
}
$('refreshData').addEventListener('click',()=>pullData(false));
$('clearOverrides').addEventListener('click',async()=>{
  if(readOnly()||!confirm('Allow automatic sources to replace manually edited probabilities, odds and tiebreaker on the next refresh?'))return;
  for(const g of state.games)delete g.manualFields;
  state.totalManual=false;changed();if(await flush())render();
});
try{$('autoRefresh').checked=localStorage.getItem('pickguide-auto-refresh')!=='off'}catch{}
$('autoRefresh').addEventListener('change',()=>{try{localStorage.setItem('pickguide-auto-refresh',$('autoRefresh').checked?'on':'off')}catch{}});
setInterval(()=>{if($('autoRefresh').checked&&!document.hidden&&!dirty&&!saving&&!(['INPUT','TEXTAREA','SELECT'].includes(document.activeElement?.tagName)&&document.activeElement?.type!=='checkbox'))void pullData(state.weekId===weeks[0]?.id)},30*60*1000);
function showInjuryIntel(g,p){
  const d=detail('Injury intelligence · '+(g.injuryIntel?'current-week reports':'awaiting reports'));d.open=true;
  append(d,'p','Practice participation (including estimated walkthroughs), game designations and confirmed inactives are distinct. Recent snap share is a role proxy; replacement quality and final active status are not inferred. No automatic probability adjustment.','muted');
  for(const team of [g.away,g.home]){
    const t=g.injuryIntel?.[team];const box=append(d,'div','','injury-team');
    append(box,'strong',team+(team===p.pick?' · selected team':'')+' — '+(t?.stage||'No report recorded'));
    if(!t){append(box,'p','No current-week evidence; do not assume healthy.','muted');continue}
    append(box,'p',[t.sourceKind,t.reportDate?'Report date / latest practice: '+t.reportDate:'Report date unverified',t.verifiedAt?'Retrieved '+new Date(t.verifiedAt).toLocaleString():''].filter(Boolean).join(' · '),'muted');
    if(t.source)link(box,'Official / structured report',t.source);if(t.inactiveSource)link(box,'Confirmed inactives',t.inactiveSource);if(t.gameCenter)link(box,'NFL game center',t.gameCenter);
    if(t.firstDue&&t.stage==='Not yet due')append(box,'p','First expected practice report: '+new Date(t.firstDue).toLocaleString(),'muted');
    if(t.statusDue)append(box,'p','Expected game-status report: '+new Date(t.statusDue).toLocaleString()+(t.gameStatusDue?' · verify latest report':' · not yet due'),'muted');
    if(t.priority?.length)append(box,'p','Priority review: '+t.priority.join(', '),'injury-alert');
    for(const [group,count] of Object.entries(t.groups||{})){
      if(count>=2)append(box,'p',group+': '+count+' high-usage players with concerns — review unit depth.','injury-alert');
      const alternatives=t.recentContributors?.[group]||[];if(alternatives.length)append(box,'p','Recent '+group.toLowerCase()+' contributors: '+alternatives.map(x=>x.snapPlayer+' ('+format(x.snapShare)+' snaps)').join(', ')+'. Not confirmed replacements or active.','muted');
    }
    if(!t.records?.length)append(box,'p','No current report retrieved; availability unknown.','muted');
    else{
      const all=append(box,'details');append(all,'summary',t.records.length+' reported players · '+t.records.filter(r=>r.concern).length+' availability concerns');
      if(t.priority?.length)all.open=true;
      const ul=append(all,'ul');
      for(const r of [...t.records].sort((a,b)=>Number(b.concern&&b.role!=='Role not verified')-Number(a.concern&&a.role!=='Role not verified')||Number(b.concern)-Number(a.concern))){
        const li=append(ul,'li');append(li,'span',r.name+' ('+r.position+')','injury-name');
        li.append(document.createTextNode(' — '+[r.injury,r.practice?'Practice: '+r.practice:'Practice unknown',r.status?'Game: '+r.status:'Game designation not reported',r.role,r.snapShare!=null?format(r.snapShare)+' recent active-game snaps / '+r.gamesObserved+' games':''].filter(Boolean).join(' · ')));
      }
    }
    append(box,'p',t.inactiveCheck||'Final inactives not verified.','muted');
  }
}
async function loadLearning(){
  if(!local)return;const token=++learningRequest;const season=state.weekId.slice(0,4);
  try{const x=await api('learning?season='+season);if(token!==learningRequest)return;learningReport=x;learningError='';}
  catch(e){if(token!==learningRequest)return;learningReport=null;learningError=e.message}
  renderLearning();
}
function renderLearning(){
  const root=$('learning');root.replaceChildren();
  if(!local){append(root,'p','Local edition required for historical learning.','muted');return}
  const r=learningReport;if(!r||String(r.season)!==state.weekId.slice(0,4)){append(root,'p',learningError||'Loading local performance history…','muted');return}
  const m=r.metrics, focus=r.entryMetrics||m;const summary=append(root,'div','','learning-grid');
  for(const [label,value] of [['Recorded entry weeks',String(r.entryWeeks??0)+' / '+r.weeks.length+' pregame'],[(r.entryMetrics?'Entry accuracy':'Pregame reference accuracy'),focus?focus.sources.blend.correct+'/'+focus.games+' ('+format(focus.sources.blend.correct/focus.games)+')':'—'],[(r.entryMetrics?'Entry points':'Pregame reference points'),focus?focus.earned+' / '+focus.possible:'—'],['Tiebreaker mean error',r.tiebreakerMAE!=null?r.tiebreakerMAE.toFixed(1)+' pts':'—']]){
    const c=append(summary,'div','','learning-stat');append(c,'span',label,'muted');append(c,'strong',value);
  }
  if(r.entryMetrics)append(root,'p','Recorded entry results: '+r.entryMetrics.sources.blend.correct+'/'+r.entryMetrics.games+' correct · '+r.entryMetrics.earned+'/'+r.entryMetrics.possible+' points. Later pregame drafts are excluded from entry learning.','muted');
  else append(root,'p','Record your actual selection before the declared pool deadline to begin selection-time learning. Earlier unmarked snapshots remain a separate pregame reference.','muted');
  append(root,'p',r.recommendation.status+' · '+r.recommendation.detail,'muted');
  if(r.recommendation.weights){
    const rec=r.recommendation;append(root,'p','Candidate '+rec.weights.map(x=>Math.round(x*100)).join('/')+' · '+rec.trainGames+' training / '+rec.holdoutGames+' later holdout games · Brier '+rec.baseline.brier.toFixed(4)+' → '+rec.candidate.brier.toFixed(4)+' · comparable points '+rec.baseline.rankedPoints+' → '+rec.candidate.rankedPoints+' (market '+rec.market.rankedPoints+'). Weights unchanged.','muted');
  }
  if(r.awaiting.length)append(root,'p','Awaiting source-confirmed complete results: '+r.awaiting.join(', '),'muted');
  if(r.missingSnapshots.length)append(root,'p','Completed weeks without verified pregame snapshots: '+r.missingSnapshots.join(', ')+' (excluded from model learning).','muted');
  const full=append(root,'details','','learning-section');append(full,'summary','Pregame snapshot source accuracy, calibration & missed predictions');
  if(!m)append(full,'p','No complete week with a verified pregame forecast and source-confirmed results yet. Save a snapshot before the first game each week.','muted');
  else{
    const tbl=append(full,'table','','learning-table');const head=append(tbl,'thead');const tr=append(head,'tr');for(const x of ['Forecast','Correct','Brier ↓','Log loss ↓','Comparable points'])append(tr,'th',x);
    const names={blend:'PickGuide blend',market:'No-vig market',statLab:'Football Stat Lab',ftt:'Fantasy Trade Target'};
    for(const [k,v] of Object.entries(m.sources)){const tr=append(tbl,'tr');append(tr,'td',names[k]);append(tr,'td',v.correct+'/'+m.games+' · '+format(v.correct/m.games));append(tr,'td',v.brier.toFixed(4));append(tr,'td',v.logLoss?.toFixed(4)??'—');append(tr,'td',v.rankedPoints!=null?v.rankedPoints+'/'+v.rankedPossible:'—')}
    append(full,'p','Comparable points re-rank each source on the same non-tied weekly slate. They may differ from actually submitted confidence points when ties occur.','muted');
    append(full,'h3','Calibration');bullet(full,r.calibration.map(x=>x.label+' · '+x.games+' games · expected '+format(x.expected)+' / actual '+format(x.actual)));
    append(full,'h3','Model disagreement and injury review');bullet(full,[...Object.entries(r.disagreement).map(([k,v])=>k+': '+v.correct+'/'+v.games),...Object.entries(r.injuries).map(([k,v])=>k+': '+v.correct+'/'+v.games)]);
    append(full,'p','Cohorts are descriptive, not causal injury effects. Ties are excluded from accuracy and confidence point scoring.','muted');
    for(const week of [...r.weeks].reverse()){
      const w=append(full,'details','','learning-section');append(w,'summary',week.week+' · '+(week.metrics?week.metrics.sources.blend.correct+'/'+week.metrics.games+' correct · '+week.metrics.earned+'/'+week.metrics.possible+' pts':'No non-tied games')+' · '+week.misses.length+' misses');
      append(w,'p',(week.recordedEntry?'Recorded pool entry: ':'Pregame-only reference: ')+new Date(week.snapshotAt).toLocaleString()+(week.tiebreaker?' · Monday total '+week.tiebreaker.predicted+' vs actual '+week.tiebreaker.actual:''),'muted');
      if(week.ties)append(w,'p',week.ties+' tie(s), '+week.tiePointsExcluded+' points excluded.','muted');
      if(!week.misses.length)append(w,'p','No missed non-tied picks.');
      else bullet(w,week.misses.map(x=>x.game+' · picked '+x.pick+' ('+format(x.probability)+', '+x.points+' pts); winner '+x.winner+' · '+(x.sourceAgreement?'sources agreed':'sources disagreed')+' · '+x.injury+(x.note?' · Pregame note: '+x.note:'')));
    }
  }
  const experiments=append(root,'details','','learning-section');append(experiments,'summary','Selection-time challengers & calibration');
  append(experiments,'p','Training uses earlier recorded entries, evaluation uses later entries. Nothing automatically changes the 60/25/15 weights. Points are compared on the same non-tied slates.','muted');
  if(r.entryMetrics){
    const t=append(experiments,'table','','learning-table'),h=append(t,'tr');for(const x of ['Recorded-entry source','Correct','Brier ↓','Comparable points'])append(h,'th',x);
    for(const [k,v] of Object.entries(r.entryMetrics.sources)){const tr=append(t,'tr');for(const x of [({blend:'Blend',market:'Market',statLab:'Stat Lab',ftt:'FTT'})[k],v.correct+'/'+r.entryMetrics.games,v.brier.toFixed(4),v.rankedPoints+'/'+v.rankedPossible])append(tr,'td',x)}
  }
  for(const [label,z] of [['Probability calibration',r.calibrationReview],['Market-heavy disagreement challenger',r.conditionalReview]]){
    if(!z)continue;append(experiments,'strong',label+' · '+z.status);
    if(z.candidate)append(experiments,'p','Later holdout ('+z.holdoutGames+' games): Brier '+z.baseline.brier.toFixed(4)+' → '+z.candidate.brier.toFixed(4)+' · comparable points '+z.baseline.rankedPoints+' → '+z.candidate.rankedPoints+(z.slope!=null?' · probability slope '+z.slope:'')+'.','muted');
    else append(experiments,'p','Insufficient recorded-entry history.','muted');
  }
  const cc=r.consensusComparison;if(cc){append(experiments,'strong','Named-book consensus blend · '+cc.weeks+' complete entry weeks');if(cc.games)append(experiments,'p',cc.games+' matched games · baseline '+cc.baseline.rankedPoints+' vs consensus '+cc.candidate.rankedPoints+' comparable points · Brier '+cc.baseline.brier.toFixed(4)+' vs '+cc.candidate.brier.toFixed(4),'muted');else append(experiments,'p','Requires fresh named-book consensus for every game at entry recording.','muted')}
  if(r.errorCorrelations?.length){append(experiments,'strong','Paired forecast error correlations');bullet(experiments,r.errorCorrelations.map(x=>x.a+' / '+x.b+': '+x.correlation.toFixed(2)));append(experiments,'p','Shared errors can indicate overlapping information; correlation is descriptive, not proof of redundancy.','muted')}
  if(r.recommendation.pointsInterval)append(experiments,'p','Exploratory paired week-block interval for candidate points gain per week: '+r.recommendation.pointsInterval.map(x=>x.toFixed(1)).join(' to ')+'.','muted');
  const replay=r.replay;
  if(replay){
    const detail=append(root,'details','','learning-section');append(detail,'summary','Historical three-source replay · '+replay.weeks.length+' missed weeks');
    append(detail,'p','Vendor-described archived pregame probabilities, paired with historical market quotes and actual scores. Independently timestamped captures are not available; this is exploratory, not verified local forecast accuracy.','muted');
    if(replay.metrics){const m=replay.metrics;append(detail,'p','Replay: '+m.sources.blend.correct+'/'+m.games+' correct · '+m.earned+'/'+m.possible+' points · Brier '+m.sources.blend.brier.toFixed(4)+' (market '+m.sources.market.brier.toFixed(4)+').');
      const bs=m.sources;append(detail,'p','Comparable points — blend '+bs.blend.rankedPoints+'/'+bs.blend.rankedPossible+' · market '+bs.market.rankedPoints+' · Stat Lab '+bs.statLab.rankedPoints+' · FTT '+bs.ftt.rankedPoints+'. Ties omitted and re-ranked.','muted');
      const rec=replay.review;append(detail,'p','Replay-only review: '+rec.status+' · '+rec.detail,'muted');
      if(rec.weights)append(detail,'p','Exploratory weights '+rec.weights.map(x=>Math.round(x*100)).join('/')+' · later holdout Brier '+rec.baseline.brier.toFixed(4)+' → '+rec.candidate.brier.toFixed(4)+' · points '+rec.baseline.rankedPoints+' → '+rec.candidate.rankedPoints+' (market '+rec.market.rankedPoints+'). Not applied.','muted');
      for(const z of [replay.calibrationReview,replay.conditionalReview])if(z?.candidate)append(detail,'p',z.status+' · Brier '+z.baseline.brier.toFixed(4)+' → '+z.candidate.brier.toFixed(4)+' · points '+z.baseline.rankedPoints+' → '+z.candidate.rankedPoints+'. Replay only.','muted');
      for(const w of [...replay.weeks].reverse()){const d=append(detail,'details','','learning-section');append(d,'summary',w.week+' · '+(w.metrics?w.metrics.sources.blend.correct+'/'+w.metrics.games+' correct':'No non-tied games'));link(d,'Football Stat Lab archive',w.fslSource);link(d,'FTT archive',w.fttSource);if(w.misses.length)bullet(d,w.misses.map(x=>x.game+' · picked '+x.pick+'; actual '+x.winner));}
    }
    if(replay.failed.length){const f=append(detail,'details');append(f,'summary',replay.failed.length+' archived weeks unavailable / incomplete');bullet(f,replay.failed.map(x=>'Week '+x.week+': '+x.error));}
    const action=append(detail,'button','Backfill up to 6 missed weeks');action.type='button';action.disabled=busy;action.addEventListener('click',async()=>{
      if(busy)return;busy=true;renderSelectors();action.disabled=true;action.textContent='Retrieving archived forecasts…';
      try{const x=await api('history',{season:Number(state.weekId.slice(0,4))});$('refreshMessage').textContent='Historical replay: '+x.added+' weeks added, '+x.failed.length+' unavailable, '+x.remaining+' more eligible.';await loadLearning();}
      catch(e){error(e.message)}finally{busy=false;render()}
    });
    append(detail,'p','Two eligible missed weeks are also collected per normal refresh. Failed weeks are retried after six hours.','muted');
  }
  const history=append(root,'details','','learning-section');append(history,'summary','Retrospective market benchmark · '+r.historicalMarket.length+' weeks');
  append(history,'p','Automatically retrieved historical schedule moneylines and outcomes. Quote capture times are not guaranteed; this is a reference only, not a reconstructed three-source forecast. Never used to tune the model.','muted');
  if(r.historicalMarket.length)bullet(history,r.historicalMarket.map(x=>'Week '+x.week+': '+x.correct+'/'+x.games+' correct · Brier '+x.brier.toFixed(4)));
  else append(history,'p','Historical market data will populate on the next successful refresh.','muted');
}
$('toggleInputs').addEventListener('click',()=>{
  const open=$('entry').classList.toggle('model-inputs');$('toggleInputs').textContent=open?'Hide inputs':'Show inputs';$('toggleInputs').setAttribute('aria-expanded',String(open));
});
$('print').addEventListener('click',()=>{
  try{
    const shown=view(),p=predictions();if(!allComplete())throw Error('Complete all predictions and the tiebreaker before printing.');
    const root=$('printSheet');root.replaceChildren();append(root,'h1','PickGuide · Final entry sheet');
    append(root,'p',shown.label+' · '+(frozen?(frozen.submitted?'Recorded pool entry · ':frozen.pregame?'Saved pregame forecast · ':'Retrospective snapshot · ')+new Date(frozen.createdAt).toLocaleString():'Working draft — not locked · Printed '+new Date().toLocaleString()),'print-meta');
    const table=append(root,'table');const tr=append(append(table,'thead'),'tr');
    for(const x of ['Date','Matchup','Pick','Win %','Points','Risk'])append(tr,'th',x);
    const tbody=append(table,'tbody');
    const sorted=orderEntryRows(shown.games,p,entrySort).map(g=>p.find(x=>x.id===g.id));
    for(const g of sorted){const row=append(tbody,'tr');const original=shown.games.find(x=>x.id===g.id);const injury=original.injuryIntel?.[g.pick]?.priority?.length?' / injury review':'';for(const x of [original.date,g.away+' @ '+g.home,g.pick,format(g.probability),String(g.points),riskLabel(g)+injury])append(row,'td',x)}
    append(root,'p','Monday tiebreaker: '+shown.mondayTotal+' points','print-total');
    append(root,'p','Expected confidence points: '+p.reduce((s,g)=>s+g.probability*g.points,0).toFixed(1)+' / '+p.reduce((s,g)=>s+g.points,0)+(frozen?.entryDeadline?' · Declared cutoff: '+new Date(frozen.entryDeadline).toLocaleString():''),'print-meta');
    append(root,'p','60% no-vig market · 25% Football Stat Lab · 15% Fantasy Trade Target. Context flags are advisory.','print-meta');
    window.print();
  }catch(e){error(e.message)}
});
function localDatetime(iso){
  if(!iso)return '';const d=new Date(iso);if(!Number.isFinite(d.getTime()))return '';
  return new Date(d.getTime()-d.getTimezoneOffset()*60000).toISOString().slice(0,16);
}
$('recordEntry').addEventListener('click',()=>{
  if(readOnly()||!allComplete())return;
  openAnalysis('Record final pool entry','Local record only · no external submission');
  append(body,'p','Enter your actual pool submission deadline. Saving this entry locks the current picks and confidence points for selection-time performance analysis. It does not submit to your pool.','muted');
  const label=append(body,'label','Pool deadline (your device’s local time)');const input=append(label,'input');input.type='datetime-local';input.value=localDatetime(state.entryDeadline);
  const controls=append(body,'div','','panel-actions');const save=append(controls,'button','Save deadline');const lock=append(controls,'button','Record current picks','primary');
  const msg=append(body,'p','','status-note');
  async function handle(submitted){
    const t=new Date(input.value);const first=Math.min(...state.games.map(g=>g.kickoff?Date.parse(g.kickoff):NaN));
    if(!input.value||!Number.isFinite(t.getTime())||!Number.isFinite(first)||t.getTime()>first){msg.textContent='Set a valid deadline no later than the first game kickoff.';return}
    if(submitted&&Date.now()>t.getTime()){msg.textContent='Deadline has passed; record was not created.';return}
    if(submitted&&!confirm('Record the current picks and confidence points as your final local pool entry?'))return;
    busy=true;save.disabled=true;lock.disabled=true;renderSelectors();
    try{state.entryDeadline=t.toISOString();dirty=true;if(!await flush())throw Error('Deadline could not be saved.');
      if(submitted){const rec=await api('snapshot',{weekId:state.weekId,revision,submitted:true});saved=await api('snapshots?id='+encodeURIComponent(state.weekId));frozen=await api('snapshot?id='+rec.id);status('Final local entry recorded');void loadLearning();}
      dialog.close();error();
    }catch(e){msg.textContent=e.message}
    finally{busy=false;save.disabled=false;lock.disabled=false;render()}
  }
  save.addEventListener('click',()=>handle(false));lock.addEventListener('click',()=>handle(true));
});
async function loadMarketConfig(){
  try{const x=await api('market-config');$('marketConfigStatus').textContent=x.configured?'API key configured locally. Named-book consensus will be attempted on refresh.':'Not configured. The standard market feed and movement history need no key.';}
  catch{$('marketConfigStatus').textContent='Named-book configuration unavailable.';}
}
async function changeMarketKey(remove){
  if(!local||busy)return;const value=remove?'':$('marketKey').value.trim();
  if(!remove&&!value){$('marketConfigStatus').textContent='Paste your own provider API key first.';return}
  if(remove&&!confirm('Remove the saved local key? Previously captured market observations will remain.'))return;
  busy=true;renderSelectors();
  try{await api('market-config',{key:value});$('marketKey').value='';await loadMarketConfig()}
  catch(e){$('marketConfigStatus').textContent=e.message}
  finally{busy=false;renderSelectors()}
}
$('saveMarketKey').addEventListener('click',()=>changeMarketKey(false));
$('removeMarketKey').addEventListener('click',()=>changeMarketKey(true));
function showMarketIntel(g,p){
  const d=detail('Market intelligence & observed movement');
  append(d,'p','Actual local captures, not presumed opening lines. NFLverse quote publication time is unknown. Manual edits do not create market observations.','muted');
  const intel=g.marketIntel||{};
  if(!intel.schedule&&!intel.consensus){append(d,'p','Awaiting the first automatic pregame market observation.','muted');return}
  for(const [name,label] of [['schedule','NFLverse market reference'],['consensus','Named-book median (challenger)']]){
    const x=intel[name];if(!x)continue;
    append(d,'h3',label);
    append(d,'p',g.away+' first '+format(x.first)+' → latest '+format(x.latest)+' ('+(x.delta>=0?'+':'')+(x.delta*100).toFixed(1)+' pp) · '+x.count+' local captures');
    append(d,'p','First: '+new Date(x.firstAt).toLocaleString()+' · latest: '+new Date(x.latestAt).toLocaleString(),'muted');
    const history=append(d,'details');append(history,'summary','Recent observations');
    bullet(history,(x.history||[]).map(y=>new Date(y.at).toLocaleString()+' · '+g.away+' '+format(y.p)));
    if(name==='consensus'&&x.last?.books){
      const c=x.last;append(d,'p',c.books.length+' books · range '+format(c.min)+'–'+format(c.max)+' away probability. Median of individually no-vig two-sided quotes; membership may change.','muted');
      const list=append(d,'details');append(list,'summary','Named quotes and timestamps');
      bullet(list,c.books.map(b=>b.name+' · '+format(b.awayProbability)+' · '+new Date(b.updatedAt).toLocaleString()));
      const at=frozen?Date.parse(frozen.createdAt):Date.now();
      const fresh=c.books.length>=3&&at-Date.parse(c.capturedAt)>=0&&at-Date.parse(c.capturedAt)<=7200000&&c.books.every(b=>at-Date.parse(b.updatedAt)>=0&&at-Date.parse(b.updatedAt)<=7200000);
      if(fresh){const alt=.6*c.awayProbability+.25*g.statLab/100+.15*g.ftt/100;append(d,'p','Experimental consensus blend: '+(alt>=.5?g.away:g.home)+' '+format(Math.max(alt,1-alt))+'. Baseline remains unchanged.');}
      else append(d,'p','Historical / stale consensus, not eligible for a current challenger comparison.','muted');
    }
  }
}
function showMatchupEvidence(g){
  const d=detail('Recent opponent-adjusted form & quarterback efficiency');
  append(d,'p','Diagnostic evidence from completed prior weeks only; not an added probability adjustment. Form caps extreme margins and shrinks opponent ratings toward average. QB metrics are observed passing EPA per attempt plus sack (dropback proxy), not a verified depth chart.','muted');
  if(g.recentFormRetained||g.quarterbackStatsRetained)append(d,'p','Retained evidence: one or more feeds failed to refresh. Inspect recorded dates.','injury-alert');
  if(g.recentForm){
    const tab=append(d,'table','','learning-table');const head=append(tab,'tr');for(const x of ['Team','Season margin','Last 5','Last 3','Last 5 opponent rating'])append(head,'th',x);
    const val=x=>Number.isFinite(x)?(x>0?'+':'')+x.toFixed(1):'—';
    for(const t of [g.away,g.home]){const x=g.recentForm[t];if(!x)continue;const r=append(tab,'tr');for(const v of [t,val(x.season),val(x.last5),val(x.last3),val(x.last5OpponentRating)])append(r,'td',v)}
    append(d,'p','Adjusted points per game; through Week '+(g.recentForm[g.away]?.throughWeek??'—')+'. Positive is better.','muted');
  }else append(d,'p','Opponent-adjusted form not yet available.','muted');
  for(const t of [g.away,g.home]){
    const x=g.quarterbackStats?.[t];if(!x)continue;
    append(d,'h3',t+' · listed QB: '+(x.listed||'Unknown'));
    function describe(v){const s=v.season,l=v.last3;return v.name+' · season '+s.dropbacks+' dropbacks / '+s.epaPerDropback.toFixed(3)+' EPA per dropback · last '+l.games+' appearance(s): '+l.dropbacks+' dropbacks / '+l.epaPerDropback.toFixed(3)+' EPA · shrunk season EPA '+s.shrunkEPA.toFixed(3)+' · sack rate '+format(s.sackRate)}
    if(x.matched)append(d,'p',describe(x.matched));else append(d,'p','No exact match to a prior-game QB record; starter ability unknown.','muted');
    if(x.otherContributors?.length){const other=append(d,'details');append(other,'summary','Other recent team QB contributors (not confirmed backups)');bullet(other,x.otherContributors.map(describe))}
  }
}
start();

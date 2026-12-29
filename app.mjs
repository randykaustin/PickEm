import {rank, riskLabel, evaluate, WEIGHTS} from './model.mjs';
import {snapshot} from './data.mjs';
import {analyzePick, reviewFor, FACTORS, totalAnalysis, ANALYSIS_VERSION} from './analysis.mjs';
import {enrichWeek} from './context.mjs';
const $=id=>document.getElementById(id);
const format=p=>(100*p).toFixed(1)+'%';
let state=structuredClone(snapshot), revision=0, local=false, frozen=null, weeks=[], saved=[];
let dirty=false, saving=null, failed=false, busy=false, pulling=false;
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
  for(const s of saved)option($('saved'),s.id,`${new Date(s.createdAt).toLocaleString()} · ${s.pregame?'Pregame':'Retrospective'}`);
  $('saved').value=frozen?String(frozen.id):'';
  $('week').disabled=!local||busy;$('saved').disabled=!local||busy;$('freeze').disabled=!local||readOnly()||!allComplete();$('import').disabled=!local||busy;
  $('refreshData').disabled=!local||readOnly()||pulling;$('clearOverrides').disabled=!local||readOnly();$('clearOverrides').hidden=!state.games.some(g=>g.manualFields?.length)&&!state.totalManual;
}
function view(){
  if(!frozen)return state;
  return {...frozen.state,games:frozen.state.games.map(g=>({...g,winner:state.games.find(x=>x.id===g.id)?.winner||''}))};
}
function render(){
  const shown=view(); $('snapshot').textContent=shown.label;
  $('total').value=shown.mondayTotal??'';$('total').disabled=readOnly();
  $('forecastStatus').textContent=frozen?(frozen.pregame?'Pregame snapshot':'Retrospective snapshot (not valid for pregame backtesting)')+' · Predictions locked. Results are read from the working draft.':'Working draft · Edit inputs and enter results here.';
  renderSelectors();$('games').replaceChildren();
  for(const g of shown.games){
    const tr=document.createElement('tr');tr.dataset.id=g.id;
    const cell=value=>{const td=document.createElement('td');if(value instanceof Node)td.append(value);else td.textContent=value;tr.append(td);return td};
    cell(g.date);cell(g.away+' @ '+g.home);
    for(const field of ['awayOdds','homeOdds','statLab','ftt']){
      const input=document.createElement('input');input.type='number';input.step=field==='statLab'||field==='ftt'?'any':'1';input.value=g[field]??'';input.placeholder='Pending';input.disabled=readOnly();input.setAttribute('aria-label',g.away+' at '+g.home+' '+field);
      if(field==='statLab'||field==='ftt'){input.min=0;input.max=100}
      if(g.manualFields?.includes(field)){input.classList.add('manual-value');input.title='Manual override — preserved during data refresh';}
      input.addEventListener('change',()=>{g[field]=input.value===''?null:Number(input.value);g.manualFields=[...new Set([...(g.manualFields||[]),field])];input.classList.add('manual-value');changed();renderSelectors()});cell(input);
    }
    for(const key of ['pick','probability','points','risk']){const td=cell('—');td.className=key}
    const note=document.createElement('input');note.className='note';note.value=g.note||'';note.disabled=readOnly();note.maxLength=2000;note.setAttribute('aria-label',g.away+' at '+g.home+' review note');note.addEventListener('change',()=>{g.note=note.value;changed()});cell(note);
    const result=document.createElement('select');result.disabled=readOnly();result.setAttribute('aria-label',g.away+' at '+g.home+' result');
    for(const team of ['',g.away,g.home,'Tie'])option(result,team,team||'Pending');
    result.value=g.winner||'';result.addEventListener('change',()=>{g.winner=result.value;changed()});cell(result);
    $('games').append(tr);
  }
  $('sources').replaceChildren();
  for(const [label,url] of shown.sources||[]){try{const parsed=new URL(url);if(!['http:','https:'].includes(parsed.protocol))continue;const a=document.createElement('a');a.textContent=label;a.href=parsed.href;a.target='_blank';a.rel='noopener';$('sources').append(a)}catch{}}
  renderFeed();refresh();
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
function refresh(){
  try{
    const p=predictions();
    $('expected').textContent=p.length?p.reduce((n,g)=>n+g.probability,0).toFixed(2)+' / '+p.length:'Pending';
    for(const g of view().games){if(!p.some(x=>x.id===g.id)){const tr=$('games').querySelector('[data-id="'+g.id+'"]');if(!tr)continue;tr.querySelector('.pick').textContent='Pending';tr.querySelector('.probability').textContent='—';tr.querySelector('.points').textContent='—';tr.querySelector('.risk').textContent='Missing inputs';}}
    $('differences').textContent=p.filter(g=>g.pick!==g.marketPick).length;
    $('risks').textContent=p.filter(g=>riskLabel(g)==='High').length;
    for(const g of p){
      const tr=$('games').querySelector('[data-id="'+g.id+'"]');
      const pickButton=document.createElement('button');pickButton.type='button';pickButton.className='pick-link';pickButton.textContent=g.pick+' ';const why=document.createElement('span');why.textContent='Why? ↗';pickButton.append(why);pickButton.setAttribute('aria-label','Why pick '+g.pick+' in '+g.away+' at '+g.home+'?');pickButton.addEventListener('click',()=>showPick(g.id));tr.querySelector('.pick').replaceChildren(pickButton);tr.querySelector('.probability').textContent=format(g.probability);tr.querySelector('.points').textContent=p.length===view().games.length?g.points:'—';
      const badge=document.createElement('span');const risk=riskLabel(g);badge.className='badge '+risk;badge.textContent=risk;tr.querySelector('.risk').replaceChildren(badge);
      const original=view().games.find(x=>x.id===g.id);const review=analyzePick(original,g,view());
      if(review.reviewRisk==='Adverse factor'){const flag=document.createElement('div');flag.className='muted';flag.textContent='Review flag';flag.title='Contextual adverse factor; click pick for details';tr.querySelector('.risk').append(flag);}
    }
    const grade=frozen?gradeFrozen(p):evaluate(state.games.filter(complete));
    $('performance').textContent=grade?`${frozen?(frozen.pregame?'Frozen pregame forecast':'Retrospective forecast'):'Working draft (not an immutable forecast)'} · Graded: ${grade.games} · Blend: ${grade.correct}/${grade.games} · Market: ${grade.marketCorrect}/${grade.games} · Brier: ${grade.brier.toFixed(4)} vs market ${grade.marketBrier.toFixed(4)} (lower is better).`:'Enter completed game winners in the working draft to grade the predictions.';
    $('download').disabled=busy;$('freeze').disabled=!local||readOnly()||!allComplete();
    return true;
  }catch(e){
    error(e.message);$('download').disabled=true;$('freeze').disabled=true;
    for(const id of ['expected','differences','risks'])$(id).textContent='—';
    for(const td of document.querySelectorAll('#games .pick,#games .probability,#games .points,#games .risk'))td.textContent='—';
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
}
$('week').addEventListener('change',async()=>{const id=$('week').value;busy=true;renderSelectors();try{if(!await flush())return;await loadWeek(id)}catch(e){error(e.message)}finally{busy=false;render()}});
$('saved').addEventListener('change',async()=>{const id=$('saved').value;busy=true;renderSelectors();try{if(!await flush())return;frozen=id?await api('snapshot?id='+encodeURIComponent(id)):null;error()}catch(e){error(e.message)}finally{busy=false;render()}});
$('freeze').addEventListener('click',async()=>{
  busy=true;renderSelectors();
  try{
    if(!await flush())return;
    const snap=await api('snapshot',{weekId:state.weekId,revision});
    saved=await api('snapshots?id='+encodeURIComponent(state.weekId));frozen=await api('snapshot?id='+snap.id);error();status('Snapshot saved locally');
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
    for(const k of ['analysisVersion','profileAsOf','profileThroughWeek','profiles','profileSources','tiebreaker','totalManual','feedStatus','lastRefresh','refreshChanges','resultConflicts'])if(payload[k]!==undefined)newState[k]=payload[k];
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
      bullet(body,latest.filter(([k])=>['qb','weather','rest'].includes(k)||k.startsWith('injury-')).map(([,v])=>v.text+(v.at?' (retrieved '+new Date(v.at).toLocaleString()+')':'')));
      append(body,'p','Retrieved context is preliminary; source dates are in the details below.','muted');
    }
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

const feedNames={schedule:'Schedule & results',market:'Market prices',stats:'Team statistics',statLab:'Football Stat Lab',ftt:'Fantasy Trade Target',injuries:'Injury reports',weather:'Weather',power:'Adjusted ratings'};
function renderFeed(){
  const shown=view();const panel=$('feedStatus');panel.replaceChildren();
  const data=shown.feedStatus||{};
  for(const [key,label] of Object.entries(feedNames)){
    const s=data[key];const box=el('div','','feed-item');const row=append(box,'div','','feed-row');append(row,'strong',label);
    let status=s?.status||'not pulled';
    const retrieved=Date.parse(s?.lastSuccessAt||''),published=Date.parse(s?.published||'');
    const maxAge=['market','schedule','weather'].includes(key)?4:72;
    if(status==='updated'&&((Number.isFinite(retrieved)&&Date.now()-retrieved>maxAge*3600000)||(['statLab','ftt','power'].includes(key)&&Number.isFinite(published)&&Date.now()-published>36*3600000)))status='stale';
    const cls=status==='updated'?'Lower':status==='unavailable'?'High':'Watch';
    append(row,'span',status==='updated'?'Retrieved':status==='partial'?'Partial':status==='not needed'?'Not needed':status==='unavailable'?'Unavailable':status==='stale'?'Stale':'Not pulled','badge '+cls);
    if(s?.lastSuccessAt)append(box,'p','Last retrieval: '+new Date(s.lastSuccessAt).toLocaleString());
    if(s?.published)append(box,'p','Source time: '+s.published);
    if(s?.detail){const d=append(box,'details');append(d,'summary','Details');append(d,'p',s.detail);if(s.source)link(d,'Source',s.source);}
    panel.append(box);
  }
  const log=$('changeLog');log.replaceChildren();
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
  if(!local||busy||pulling||frozen||$('analysisDialog').open)return;
  pulling=true;busy=true;render();
  $('refreshMessage').textContent='Retrieving schedule, models, market prices, statistics and conditions… This may take a moment.';
  try{
    if(!await flush())throw Error('Save your edits before refreshing.');
    const r=await api('refresh',{weekId:state.weekId,revision,autoWeek});
    weeks=await api('weeks');await loadWeek(r.weekId);
    $('refreshMessage').textContent='Refresh completed. '+r.resultsAdded+' results recorded; '+r.changes.length+' significant pick changes. Check the individual source statuses.';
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
start();

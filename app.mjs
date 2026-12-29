import {rank, riskLabel, evaluate, WEIGHTS} from './model.mjs';
import {snapshot} from './data.mjs';
const $=id=>document.getElementById(id);
const format=p=>(100*p).toFixed(1)+'%';
let state=structuredClone(snapshot), revision=0, local=false, frozen=null, weeks=[], saved=[];
let dirty=false, saving=null, failed=false, busy=false;
const readOnly=()=>Boolean(frozen)||busy;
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
  $('week').disabled=!local||busy;$('saved').disabled=!local||busy;$('freeze').disabled=!local||readOnly();$('import').disabled=!local||busy;
}
function view(){
  if(!frozen)return state;
  return {...frozen.state,games:frozen.state.games.map(g=>({...g,winner:state.games.find(x=>x.id===g.id)?.winner||''}))};
}
function render(){
  const shown=view(); $('snapshot').textContent=shown.label;
  $('total').value=shown.mondayTotal;$('total').disabled=readOnly();
  $('forecastStatus').textContent=frozen?(frozen.pregame?'Pregame snapshot':'Retrospective snapshot (not valid for pregame backtesting)')+' · Predictions locked. Results are read from the working draft.':'Working draft · Edit inputs and enter results here.';
  renderSelectors();$('games').replaceChildren();
  for(const g of shown.games){
    const tr=document.createElement('tr');tr.dataset.id=g.id;
    const cell=value=>{const td=document.createElement('td');if(value instanceof Node)td.append(value);else td.textContent=value;tr.append(td);return td};
    cell(g.date);cell(g.away+' @ '+g.home);
    for(const field of ['awayOdds','homeOdds','statLab','ftt']){
      const input=document.createElement('input');input.type='number';input.step='1';input.value=g[field];input.disabled=readOnly();input.setAttribute('aria-label',g.away+' at '+g.home+' '+field);
      if(field==='statLab'||field==='ftt'){input.min=0;input.max=100}
      input.addEventListener('change',()=>{g[field]=input.value===''?NaN:Number(input.value);changed()});cell(input);
    }
    for(const key of ['pick','probability','points','risk']){const td=cell('—');td.className=key}
    const note=document.createElement('input');note.className='note';note.value=g.note||'';note.disabled=readOnly();note.maxLength=2000;note.setAttribute('aria-label',g.away+' at '+g.home+' review note');note.addEventListener('change',()=>{g.note=note.value;changed()});cell(note);
    const result=document.createElement('select');result.disabled=readOnly();result.setAttribute('aria-label',g.away+' at '+g.home+' result');
    for(const team of ['',g.away,g.home])option(result,team,team||'Pending');
    result.value=g.winner||'';result.addEventListener('change',()=>{g.winner=result.value;changed()});cell(result);
    $('games').append(tr);
  }
  $('sources').replaceChildren();
  for(const [label,url] of shown.sources||[]){try{const parsed=new URL(url);if(!['http:','https:'].includes(parsed.protocol))continue;const a=document.createElement('a');a.textContent=label;a.href=parsed.href;a.target='_blank';a.rel='noopener';$('sources').append(a)}catch{}}
  refresh();
}
function predictions(){
  const shown=view();
  if(!Number.isInteger(shown.mondayTotal)||shown.mondayTotal<0||shown.mondayTotal>200)throw Error('Enter a valid integer tiebreaker (0–200).');
  return frozen?frozen.predictions.map(p=>({...p,...{winner:shown.games.find(g=>g.id===p.id)?.winner||''}})):rank(shown.games);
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
    $('expected').textContent=p.reduce((n,g)=>n+g.probability,0).toFixed(2)+' / '+p.length;
    $('differences').textContent=p.filter(g=>g.pick!==g.marketPick).length;
    $('risks').textContent=p.filter(g=>riskLabel(g)==='High').length;
    for(const g of p){
      const tr=$('games').querySelector('[data-id="'+g.id+'"]');
      tr.querySelector('.pick').textContent=g.pick;tr.querySelector('.probability').textContent=format(g.probability);tr.querySelector('.points').textContent=g.points;
      const badge=document.createElement('span');const risk=riskLabel(g);badge.className='badge '+risk;badge.textContent=risk;tr.querySelector('.risk').replaceChildren(badge);
    }
    const grade=frozen?gradeFrozen(p):evaluate(state.games);
    $('performance').textContent=grade?`${frozen?(frozen.pregame?'Frozen pregame forecast':'Retrospective forecast'):'Working draft (not an immutable forecast)'} · Graded: ${grade.games} · Blend: ${grade.correct}/${grade.games} · Market: ${grade.marketCorrect}/${grade.games} · Brier: ${grade.brier.toFixed(4)} vs market ${grade.marketBrier.toFixed(4)} (lower is better).`:'Enter completed game winners in the working draft to grade the predictions.';
    $('download').disabled=busy;$('freeze').disabled=!local||readOnly();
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
  state=item.state;revision=item.revision;dirty=false;failed=false;frozen=null;
  saved=await api('snapshots?id='+encodeURIComponent(id));status('Saved locally · SQLite');render();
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
$('total').addEventListener('change',()=>{state.mondayTotal=$('total').value===''?NaN:Number($('total').value);changed()});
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
      if(weekId!==snapshot.weekId||stored.revision!==1||archives.length||JSON.stringify(stored.state)!==JSON.stringify(snapshot))
        throw Error('This week already contains saved work. Import will not overwrite it.');
      if(!confirm('Replace the untouched Week 17 sample with your exported draft?'))return;
      expected=stored.revision;
    }
    const newState={weekId,label,asOf,sources:Array.isArray(sources)?sources:[],mondayTotal,games};
    await api('week',{state:newState,revision:expected});weeks=await api('weeks');await loadWeek(weekId);error();
  }catch(e){error(e.message)}finally{busy=false;render()}
});
window.addEventListener('beforeunload',e=>{if(local&&(dirty||saving)){e.preventDefault();e.returnValue='';}});
async function start(){
  try {
    const health=await api('health'); if(health.app!=='PickGuide')throw Error('Not a PickGuide server.');
    local=true;weeks=await api('weeks');
    if(!weeks.length){await api('week',{state:structuredClone(snapshot),revision:0});weeks=await api('weeks')}
    await loadWeek(weeks[0].id);
  }catch(e){
    if(local){status('Local storage unavailable');error(e.message);busy=true;render()}
    else {status('Temporary demo · start local_app.py to enable SQLite');render()}
  }
}
start();

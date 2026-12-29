import {test} from 'node:test';
import assert from 'node:assert/strict';
import {noVig, predict, rank, riskLabel, evaluate, expectedConfidencePoints, orderEntryRows, applyEntryRowOrder} from './model.mjs';
import {snapshot} from './data.mjs';
test('normalizes symmetric odds',()=>assert.equal(noVig(-110,-110),.5));
test('validates odds',()=>assert.throws(()=>noVig(0,-110)));
test('validates probability',()=>assert.throws(()=>predict({...snapshot.games[0],ftt:101})));
test('reproduces Week 17 selections and rankings',()=>{
  const expected=['CIN','JAX','KC','DAL','SEA','LAR','PIT','MIN','BUF','NO','CLE','LV','CHI','SF','DEN','GB'];
  const p=rank(snapshot.games);assert.deepEqual(p.map(g=>g.pick),expected);
  assert.equal(p.find(g=>g.pick==='BUF').points,16);
  assert.equal(p.find(g=>g.pick==='PIT').points,1);
  assert.equal(new Set(p.map(g=>g.points)).size,16);
  assert.equal(p.reduce((n,g)=>n+g.probability,0).toFixed(2),'10.57');
});
test('flags model disagreement',()=>assert.equal(riskLabel(predict(snapshot.games[7])),'High'));
test('grades predictions against market with Brier score',()=>{
  const g={...snapshot.games[0],winner:'CIN'};
  const result=evaluate([g]);assert.equal(result.correct,1);assert.equal(result.marketCorrect,1);
  assert.ok(result.brier>=0 && result.brier<=1);assert.equal(evaluate(snapshot.games),null);
});

test("expected points use assigned points and require a complete slate",()=>{const x=expectedConfidencePoints([{probability:.8,points:2},{probability:.6,points:1}],2);assert.deepEqual(x,{expected:2.2,possible:3});assert.equal(expectedConfidencePoints([{probability:.8,points:1}],2),null)});

test('entry order sorts assigned points both ways without changing forecasts or slate',()=>{
  const games=structuredClone(snapshot.games), before=structuredClone(games), p=rank(games), saved=structuredClone(p);
  for(const [mode,expected] of [['points-desc',Array.from({length:16},(_,i)=>16-i)],['points-asc',Array.from({length:16},(_,i)=>i+1)]]){
    const result=orderEntryRows(games,p,mode);
    assert.deepEqual(result.map(g=>p.find(x=>x.id===g.id).points),expected);
  }
  assert.deepEqual(games,before);assert.deepEqual(p,saved);
});
test('kickoff order and pending points are chronological, with pending last in both point sorts',()=>{
  const games=[{id:'c',kickoff:'2027-01-03T22:00:00Z'},{id:'b',kickoff:'2027-01-03T20:00:00Z'},{id:'a',kickoff:'2027-01-02T20:00:00Z'}];
  const p=[{id:'a',points:null},{id:'b',points:2},{id:'c',points:1}];
  assert.deepEqual(orderEntryRows(games,p,'kickoff').map(g=>g.id),['a','b','c']);
  assert.deepEqual(orderEntryRows(games,p,'points-desc').map(g=>g.id),['b','c','a']);
  assert.deepEqual(orderEntryRows(games,p,'points-asc').map(g=>g.id),['c','b','a']);
  assert.deepEqual(orderEntryRows(games,[]).map(g=>g.id),['a','b','c']);
  assert.deepEqual(orderEntryRows(games,p.map(g=>({...g,points:null})),'points-asc').map(g=>g.id),['a','b','c']);
});

test('table rows with string dataset IDs actually move for numeric game IDs',()=>{
  const games=structuredClone(snapshot.games), p=rank(games);
  const rows=games.map(g=>({dataset:{id:String(g.id)},value:g.note}));
  // Minimal tbody with HTML dataset coercion and DOM insertBefore move semantics.
  const body={children:[...rows],moves:0,insertBefore(row,before){
    if(row===before)return;
    this.children.splice(this.children.indexOf(row),1);
    const i=before===null?this.children.length:this.children.indexOf(before);
    assert.ok(i>=0);this.children.splice(i,0,row);this.moves++;
  }};
  for(const mode of ['points-desc','points-asc','kickoff','points-desc']){
    const target=orderEntryRows(games,p,mode);
    applyEntryRowOrder(body,target);
    assert.deepEqual(body.children.map(row=>Number(row.dataset.id)),target.map(g=>g.id));
    assert.ok(body.children.every(row=>rows.includes(row)));
    const moves=body.moves;applyEntryRowOrder(body,target);assert.equal(body.moves,moves);
  }
  assert.deepEqual(body.children.map(row=>p.find(g=>String(g.id)===row.dataset.id).points),Array.from({length:16},(_,i)=>16-i));
  assert.ok(body.moves>0);
});

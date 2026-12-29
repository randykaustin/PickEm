import test from 'node:test';
import assert from 'node:assert/strict';
import {snapshot} from './data.mjs';
import {rank} from './model.mjs';
import {enrichWeek} from './context.mjs';
import {analyzePick,totalAnalysis} from './analysis.mjs';
const state=()=>{const s=structuredClone(snapshot);enrichWeek(s);return s};
test('every Week 17 game has a full profile-backed, game-specific explanation',()=>{
  const s=state(), predictions=rank(s.games);
  assert.equal(Object.keys(s.profiles).length,32);
  assert.equal(s.profiles.BUF.epa,.133);
  assert.equal(s.profiles.SF.epa,.158);
  assert.equal(s.profiles.DET.epa,.095);
  for(const p of predictions){
    const g=s.games.find(g=>g.id===p.id);const a=analyzePick(g,p,s);
    assert.equal(a.rows.length,9);
    assert.ok(a.why[0].includes(p.pick));assert.ok(a.caution[0].includes(a.opponent));
    assert.ok(a.pending>0);assert.equal(a.signals.length,3);
    assert.ok(Math.abs(a.signals.reduce((n,x)=>n+x.contribution,0)-p.probability)<1e-10);
    assert.equal(a.context.length,11);
    assert.ok(a.rows.every(r=>r.description.includes(g.away)&&r.description.includes(g.home)));
  }
});
test('context never changes the original probability, pick or confidence points',()=>{
  const s=state();assert.deepEqual(rank(s.games).map(({id,pick,probability,points})=>({id,pick,probability,points})),rank(snapshot.games).map(({id,pick,probability,points})=>({id,pick,probability,points})));
});
test('pick reversal orients source probabilities and statistical evidence correctly',()=>{
  const s=state(),g=s.games.find(x=>x.away==='BAL');
  const original=analyzePick(g,rank([g])[0],s);
  g.awayOdds=-1000;g.homeOdds=600;g.statLab=97;g.ftt=95;
  const p=rank([g])[0],a=analyzePick(g,p,s);
  assert.equal(p.pick,'BAL');assert.equal(a.opponent,'CIN');
  assert.equal(original.rows[0].favors,'CIN');assert.equal(a.rows[0].favors,'CIN');
  assert.equal(a.context.find(x=>x.id==='qb').effect,'CIN');
  assert.equal(a.reviewRisk,'Adverse factor');
});
test('close call has explicit downside and unreviewed factors',()=>{
  const s=state(),g=s.games.find(x=>x.away==='PIT'),a=analyzePick(g,rank([g])[0],s);
  assert.equal(a.baseRisk,'High');assert.equal(a.reviewRisk,'Adverse factor');
  assert.ok(a.caution.some(t=>t.includes('Allar')));
  assert.ok(a.caution.some(t=>t.includes('thin')));
});
test('old forecasts are not backfilled and missing factors remain pending',()=>{
  const s=structuredClone(snapshot),g=s.games[0],a=analyzePick(g,rank([g])[0],s);
  assert.equal(a.rows.length,0);assert.equal(a.pending,11);assert.ok(a.caution.some(t=>t.includes('No statistical')));
});
test('migration preserves user changes, results and review and is idempotent',()=>{
  const s=structuredClone(snapshot);s.games[0].winner='BAL';s.games[0].ftt=12;s.games[0].review={qb:{note:'custom',source:'',asOf:'2026-12-29',status:'reviewed',effect:'BAL'}};
  assert.ok(enrichWeek(s));assert.equal(s.games[0].winner,'BAL');assert.equal(s.games[0].ftt,12);assert.equal(s.games[0].review.qb.note,'custom');assert.equal(enrichWeek(s),false);
  const other=structuredClone(snapshot);other.weekId='2026-W18';assert.equal(enrichWeek(other),false);
});
test('Monday tiebreaker uses median without overriding the user total',()=>{
  const s=state();assert.deepEqual(totalAnalysis(s.tiebreaker),{median:44,low:43,high:44});
  s.mondayTotal=45;assert.equal(totalAnalysis(s.tiebreaker).median,44);assert.equal(s.mondayTotal,45);assert.equal(totalAnalysis({market:null,statLab:44,ftt:44}),null);
});

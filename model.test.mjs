import {test} from 'node:test';
import assert from 'node:assert/strict';
import {noVig, predict, rank, riskLabel, evaluate, expectedConfidencePoints} from './model.mjs';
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

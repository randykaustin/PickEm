// PickGuide: probabilities are entered for the away team.
export const WEIGHTS = Object.freeze({market: .60, statLab: .25, ftt: .15});
export function implied(odds) {
  if (!Number.isFinite(odds) || Math.abs(odds) < 100) throw Error("American odds must be ≤ -100 or ≥ +100.");
  return odds < 0 ? -odds / (-odds + 100) : 100 / (100 + odds);
}
export function noVig(awayOdds, homeOdds) {
  const a = implied(awayOdds), h = implied(homeOdds);
  return a / (a + h);
}
function probability(x) {
  if (!Number.isFinite(x) || x < 0 || x > 100) throw Error("Model probability must be 0–100%.");
  return x / 100;
}
export function predict(game) {
  const market = noVig(game.awayOdds, game.homeOdds);
  const statLab = probability(game.statLab);
  const ftt = probability(game.ftt);
  const awayProbability = WEIGHTS.market * market + WEIGHTS.statLab * statLab + WEIGHTS.ftt * ftt;
  const away = awayProbability >= .5;
  return {...game, market, awayProbability, pick: away ? game.away : game.home,
    probability: Math.max(awayProbability, 1 - awayProbability),
    marketPick: market >= .5 ? game.away : game.home,
    modelDisagreement: (statLab >= .5) !== (ftt >= .5) || (market >= .5) !== (statLab >= .5),
    modelSpread: Math.max(market,statLab,ftt)-Math.min(market,statLab,ftt)};
}
export function rank(games) {
  const predictions = games.map(predict);
  const sorted = [...predictions].sort((a,b) => b.probability-a.probability);
  const points = new Map(sorted.map((g,i) => [g.id, sorted.length-i]));
  return predictions.map(g => ({...g, points: points.get(g.id)}));
}
// Presentation only: never change the assigned confidence points or the stored slate.
export function orderEntryRows(games, predictions, order='points-desc') {
  const byId = new Map(predictions.map(p => [p.id, p.points]));
  const kickoff = g => Number.isFinite(Date.parse(g.kickoff)) ? Date.parse(g.kickoff) : Infinity;
  const chronological = (a,b) => (kickoff(a)-kickoff(b)) || 0;
  return [...games].sort((a,b)=>{
    if(order === 'kickoff') return chronological(a,b);
    const x = byId.get(a.id), y = byId.get(b.id);
    // Pending points stay last in both directions; ties stay chronological.
    if(Number.isInteger(x) !== Number.isInteger(y)) return Number.isInteger(x) ? -1 : 1;
    if(Number.isInteger(x) && x!==y) return order === 'points-asc' ? x-y : y-x;
    return chronological(a,b);
  });
}
// HTML data-* values are strings even when assigned numeric game IDs.
export function applyEntryRowOrder(body, orderedGames) {
  const rows = new Map([...body.children].map(row => [String(row.dataset.id), row]));
  orderedGames.forEach((game,i)=>{
    const row = rows.get(String(game.id));
    if(row && body.children[i] !== row) body.insertBefore(row,body.children[i] || null);
  });
}
export function expectedConfidencePoints(predictions, slateSize=predictions.length) {
  if (!predictions.length || predictions.length !== slateSize ||
      predictions.some(g => !Number.isFinite(g.probability) || !Number.isInteger(g.points))) return null;
  return {expected: predictions.reduce((sum,g)=>sum+g.probability*g.points,0),
    possible: predictions.reduce((sum,g)=>sum+g.points,0)};
}
export function riskLabel(game) {
  if (game.probability < .60 || game.modelDisagreement) return "High";
  if (game.probability < .75 || game.modelSpread >= .15) return "Watch";
  return "Lower";
}
export function evaluate(games) {
  const graded = games.filter(g => g.winner === g.away || g.winner === g.home);
  if (!graded.length) return null;
  const predictions = graded.map(predict);
  const brier = key => predictions.reduce((sum,g) => sum + (g[key] - Number(g.winner === g.away))**2,0)/graded.length;
  return {games: graded.length, correct: predictions.filter(g=>g.pick===g.winner).length,
    marketCorrect: predictions.filter(g=>g.marketPick===g.winner).length,
    brier: brier("awayProbability"), marketBrier: brier("market")};
}

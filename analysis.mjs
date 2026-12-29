// Versioned descriptive intelligence. It never reweights or overrides the probability blend.
import {WEIGHTS, riskLabel} from './model.mjs';
export const ANALYSIS_VERSION = 1;
export const FACTORS = [
  ['qb','Quarterback / starting lineup'],['injuries','Key injuries / availability'],
  ['matchup','Offensive / defensive matchup'],['trenches','Pass protection / pass rush'],
  ['turnovers','Turnovers / ball security'],['form','Recent form / opponent quality'],
  ['motivation','Playoff stakes / starter rest'],['situational','Home, travel / rest'],
  ['weather','Weather / field conditions'],['market','Line movement / updated forecasts'],
  ['final','Final inactives / pregame confirmation']
];
const pct=p=>(p*100).toFixed(1)+'%';
const signed=(n,places=1)=>(n>=0?'+':'')+n.toFixed(places);
const valid=(...xs)=>xs.every(Number.isFinite);
const gp=t=>t.w+t.l+t.t;
const pp=(t,k)=>t[k]/gp(t);
const winRate=s=>{if(typeof s!=='string'||!/^\d+-\d+-\d+$/.test(s))return NaN;const [w,l,t]=s.split('-').map(Number);return (w+.5*t)/(w+l+t)};
const side=(delta,threshold,pick,opponent)=>delta>=threshold?pick:delta<=-threshold?opponent:'';
export const evidenceDefaults=()=>Object.fromEntries(FACTORS.map(([id])=>[id,{status:'pending',effect:'neutral',note:'',source:'',asOf:''}]));
export function reviewFor(g){return {...evidenceDefaults(),...(g.review||{})}}
export function analyzePick(g,p,week){
  const pick=p.pick, opponent=pick===g.away?g.home:g.away, isAway=pick===g.away;
  const orient=x=>isAway?x:1-x;
  const signals=[['Market (no-vig)',orient(p.market),WEIGHTS.market],['Football Stat Lab',orient(g.statLab/100),WEIGHTS.statLab],['Fantasy Trade Target',orient(g.ftt/100),WEIGHTS.ftt]].map(([name,probability,weight])=>({name,probability,weight,contribution:probability*weight,favors:probability>.5?pick:probability<.5?opponent:''}));
  const supporting=signals.filter(s=>s.favors===pick).length, opposing=signals.filter(s=>s.favors===opponent).length, neutral=3-supporting-opposing;
  const rows=[];
  const add=(title,description,favors,source)=>rows.push({title,description,favors,source});
  const a=week.profiles?.[pick], b=week.profiles?.[opponent];
  if(a&&b&&valid(gp(a),gp(b))&&gp(a)>0&&gp(b)>0){
    const af=pp(a,'pf'),aa=pp(a,'pa'),bf=pp(b,'pf'),ba=pp(b,'pa');
    if(valid(af,aa,bf,ba)){
      const delta=(af-aa)-(bf-ba);
      add('Scoring strength',`${pick} scores ${af.toFixed(1)} and allows ${aa.toFixed(1)} points/game (net ${signed(af-aa)}); ${opponent} scores ${bf.toFixed(1)} and allows ${ba.toFixed(1)} (net ${signed(bf-ba)}).`,side(delta,3,pick,opponent),'standings');
      add('Offense vs. defense',`${pick} offense ${af.toFixed(1)} points/game faces a defense allowing ${ba.toFixed(1)}; ${opponent} offense ${bf.toFixed(1)} faces a defense allowing ${aa.toFixed(1)}. Season averages, not projected scores.`,side((af+ba)-(bf+aa),3,pick,opponent),'standings');
    }
    if(valid(a.epa,b.epa))add('Offensive efficiency',`EPA/play: ${pick} ${signed(a.epa,3)} vs ${opponent} ${signed(b.epa,3)}. Higher is better.`,side(a.epa-b.epa,.035,pick,opponent),'offense');
    if(valid(a.passYards,a.rushYards,a.passAllowed,a.rushAllowed,b.passYards,b.rushYards,b.passAllowed,b.rushAllowed)){
      add('Passing matchup',`${pick} averages ${a.passYards.toFixed(1)} pass yards/game against a defense allowing ${b.passAllowed.toFixed(1)}; ${opponent} averages ${b.passYards.toFixed(1)} against ${a.passAllowed.toFixed(1)}. Raw yardage, not a forecast.`,side((a.passYards+b.passAllowed)-(b.passYards+a.passAllowed),35,pick,opponent),'offense,defense');
      add('Rushing matchup',`${pick} averages ${a.rushYards.toFixed(1)} rush yards/game against a defense allowing ${b.rushAllowed.toFixed(1)}; ${opponent} averages ${b.rushYards.toFixed(1)} against ${a.rushAllowed.toFixed(1)}.`,side((a.rushYards+b.rushAllowed)-(b.rushYards+a.rushAllowed),35,pick,opponent),'offense,defense');
    }
    if(valid(a.turnover,b.turnover))add('Turnover differential',`${pick} ${signed(a.turnover)} vs ${opponent} ${signed(b.turnover)} per game. Turnover margin is volatile.`,side(a.turnover-b.turnover,.4,pick,opponent),'turnover');
    if(valid(a.sacks,b.sacks,a.sacksAllowed,b.sacksAllowed)){
      const pa=a.sacksAllowed/gp(a),pb=b.sacksAllowed/gp(b);
      add('Pass protection / pressure',`${pick} allows ${pa.toFixed(1)} sacks/game against a defense recording ${b.sacks.toFixed(1)}; ${opponent} allows ${pb.toFixed(1)} against ${a.sacks.toFixed(1)}. Higher combined exposure is a concern, not a sack prediction.`,side((pb+a.sacks)-(pa+b.sacks),.8,pick,opponent),'offense,defense');
    }
    const aw=winRate(a.last5),bw=winRate(b.last5);
    if(valid(aw,bw))add('Recent form',`Last five: ${pick} ${a.last5}; ${opponent} ${b.last5}. Not adjusted for opponent strength.`,side(aw-bw,.2,pick,opponent),'standings');
    const locationA=isAway?a.road:a.home,locationB=isAway?b.home:b.road;
    const av=winRate(locationA),bv=winRate(locationB);
    if(valid(av,bv))add('Venue performance',`${pick} ${isAway?'road':'home'} record ${locationA}; ${opponent} ${isAway?'home':'road'} record ${locationB}. Small samples; travel and rest reviewed separately.`,side(av-bv,.2,pick,opponent),'standings');
  }
  const review=reviewFor(g);
  const context=FACTORS.map(([id,title])=>({id,title,...review[id]}));
  const pending=context.filter(x=>x.status!=='reviewed').length;
  const adverse=context.filter(x=>x.effect===opponent&&x.note&&x.status!=='pending');
  const helpful=context.filter(x=>x.effect===pick&&x.note&&x.status!=='pending');
  const supports=rows.filter(r=>r.favors===pick), risks=rows.filter(r=>r.favors===opponent);
  // Scoring and offense/defense can overlap. Prefer distinct categories in the summary.
  const distinct=ls=>ls.filter(r=>r.title!=='Offense vs. defense');
  const top=distinct(supports).slice(0,2);
  const counter=distinct(risks).slice(0,2);
  const why=[`${supporting} of 3 forecast sources favor ${pick}${opposing? `; ${opposing} favor ${opponent}`:''}${neutral? `; ${neutral} ${neutral===1?'is':'are'} even`:''}. The weighted blend gives ${pick} ${pct(p.probability)}.`,...top.map(r=>r.title+' favors '+pick+': '+r.description),...helpful.slice(0,1).map(x=>x.note)];
  const caution=[`${opponent} still has a ${pct(1-p.probability)} blended chance of winning.`];
  if(p.probability<.60)caution.push('The blended edge is thin (below 60%).');
  if(p.modelDisagreement)caution.push('Forecast sources disagree about the winner or include an even forecast.');
  else if(p.modelSpread>=.15)caution.push('The sources differ materially on the size of the edge.');
  if(adverse.length)caution.push(...adverse.slice(0,2).map(x=>x.note));
  caution.push(...counter.slice(0,adverse.length?1:2).map(r=>r.title+' favors '+opponent+': '+r.description));
  if(g.note)caution.push(g.note);
  if(!rows.length)caution.push('No statistical matchup profile was recorded for this forecast.');
  const currentRisk=riskLabel(p), reviewRisk=adverse.length?'Adverse factor':risks.length?'Counterevidence':pending?'Review pending':'Reviewed';
  return {pick,opponent,probability:p.probability,signals,why,caution,rows,context,pending,reviewed:context.length-pending,baseRisk:currentRisk,reviewRisk,marketDelta:p.probability-orient(p.market),asOf:week.profileAsOf||'',supporting,opposing,neutral};
}
export function totalAnalysis(tiebreaker){
  const entries=['market','statLab','ftt'].map(k=>tiebreaker?.[k]);
  if(!entries.every(x=>Number.isFinite(x)&&x>=0&&x<=200))return null;
  return {median:Math.round([...entries].sort((a,b)=>a-b)[1]),low:Math.min(...entries),high:Math.max(...entries)};
}

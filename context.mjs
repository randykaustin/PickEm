import {profiles,profileSources} from './profiles.mjs';
import {ANALYSIS_VERSION} from './analysis.mjs';
const day='2026-12-29';
const playoff='https://ca.sports.yahoo.com/news/nfl-playoff-picture-week-17-nfc-north-showdown-looming-and-qb-questions-in-the-afc-054746188.html';
const injuries='https://ca.sports.yahoo.com/news/live/nfl-injury-news-live-updates-140206473.html';
const item=(effect,note,source='',status='preliminary')=>({status,effect,note,source,asOf:day});
const entry={
  'BAL-CIN':{qb:item('CIN','Baltimore’s starting quarterback situation is a major concern; Lamar Jackson was reported out for the season. Confirm the replacement and final lineup.',injuries)},
  'WAS-JAX':{motivation:item('JAX','Jacksonville is still in the AFC top-seed race; a win matters if Buffalo loses.',playoff)},
  'KC-LAC':{situational:item('neutral','Divisional road matchup for Kansas City. Verify rest, travel and starting lineups.')},
  'NYG-DAL':{injuries:item('NYG','CeeDee Lamb concussion status requires follow-up; availability can affect Dallas’s passing attack.',injuries)},
  'SEA-CAR':{motivation:item('neutral','Carolina has clinched its division; verify seeding incentive and starter usage.',playoff)},
  'LAR-TB':{motivation:item('neutral','Verify both teams’ remaining playoff paths and starter plans.')},
  'PIT-TEN':{qb:item('TEN','Rookie Drew Allar made his first NFL start in Week 16. Verify Pittsburgh’s Week 17 starter and the effect on its passing game.','https://www.steelers.com/news/allar-s-poise-a-reassuring-tap-for-pat-punting-demons')},
  'MIN-NYJ':{turnovers:item('NYJ','Minnesota lost scoring opportunities to red-zone turnovers in Week 16; review whether this is an isolated game or a continuing issue.','https://www.vikings.com/news/commanders-week-16-game-observations-red-zone-turnovers-ruin-chances')},
  'BUF-MIA':{motivation:item('neutral','Buffalo can clinch the AFC top seed with a win or Jacksonville loss. Saturday’s JAX result could change Sunday’s starter-rest risk.',playoff)},
  'NO-ATL':{market:item('neutral','Check current source probabilities closely: the original forecasts disagree on the winner.')},
  'IND-CLE':{market:item('neutral','Check updated market and statistical forecasts; the original sources differ substantially in confidence.')},
  'LV-ARI':{market:item('neutral','Stat Lab initially gave Las Vegas only a narrow edge; verify later model updates.')},
  'DET-CHI':{motivation:item('neutral','Division title at stake for both teams.',playoff),situational:item('CHI','Chicago enters the divisional matchup with a reported three extra days of rest.','https://staging-aws.sports.yahoo.com/nfl/articles/nfl-playoffs-far-division-winners-190700147.html')},
  'PHI-SF':{injuries:item('neutral','San Francisco had multiple players ruled out for Week 16. Do not assume the same list applies in Week 17.','https://www.49ers.com/news/evans-lenoir-puni-and-samuel-sr-ruled-out-vs-chiefs-practice-report-sfvskc'),motivation:item('SF','San Francisco remains in the NFC top-seed discussion.',playoff)},
  'DEN-NE':{motivation:item('DEN','Denver has clinched a playoff berth; its division race remains relevant. Check current seeding and starter decisions.','https://amp.nfl.com/news/broncos-clinch-playoff-berth')},
  'HOU-GB':{motivation:item('neutral','Green Bay could be eliminated before Monday’s kickoff; Houston is already eliminated. Recheck both lineups and playoff scenarios.','https://www.packers.com/news/regardless-of-playoff-chances-packers-expecting-dogfight-vs-texans-dec-28-2026'),weather:item('neutral','Check Lambeau field conditions, wind and precipitation closer to kickoff.')}
};
// Add context to matching Week 17 working drafts only. Do not modify archived forecasts.
export function enrichWeek(state){
  if(state.weekId!=='2026-W17'||state.analysisVersion)return false;
  if(!state.games.every(g=>Object.hasOwn(entry,g.away+'-'+g.home)))return false;
  state.analysisVersion=ANALYSIS_VERSION;
  state.profileAsOf=day;
  state.profiles=structuredClone(profiles);
  state.profileSources=structuredClone(profileSources);
  state.tiebreaker??={market:43,statLab:44,ftt:44,asOf:day,note:'Median of three preliminary source totals. Check late weather, QB availability and starter plans.'};
  for(const g of state.games)g.review={...structuredClone(entry[g.away+'-'+g.home]),...g.review};
  return true;
}

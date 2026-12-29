// Preliminary Week 17 snapshot captured Dec 29, 2026 (not live).
// Each model input is away-team win probability, including when the model favors home.
export const snapshot = {
  weekId: "2026-W17",
  label: "2026 Week 17 • Dec 29 snapshot",
  asOf: "2026-12-29",
  sources: [
    ["Market odds", "https://agentbets.ai/odds/williamhill/nfl"],
    ["Football Stat Lab", "https://footballstatlab.com/model"],
    ["Fantasy Trade Target", "https://fantasytradetarget.com/nfl-straight-up-picks/week-17"]
  ],
  mondayTotal: 44,
  games: [
    ["Dec 31","BAL","CIN",305,-400,32,37,"Baltimore QB availability; division stakes."],
    ["Jan 2","WAS","JAX",250,-320,23,21,"Jacksonville top-seed incentive."],
    ["Jan 2","KC","LAC",-335,270,68,70,"Divisional road game."],
    ["Jan 3","NYG","DAL",133,-157,43,47,"CeeDee Lamb concussion status; review inactives."],
    ["Jan 3","SEA","CAR",-176,148,64,58,"Carolina playoff context."],
    ["Jan 3","LAR","TB",-197,161,58,61,"Playoff motivation."],
    ["Jan 3","PIT","TEN",-124,105,50,67,"Rookie Drew Allar expected to start."],
    ["Jan 3","MIN","NYJ",-205,170,54,47,"Turnover risk; models disagree."],
    ["Jan 3","BUF","MIA",-1450,800,89,88,"Check Saturday result and potential starter rest."],
    ["Jan 3","NO","ATL",-157,133,45,65,"Models disagree on winner."],
    ["Jan 3","IND","CLE",196,-240,48,38,"Market and statistical model confidence differ."],
    ["Jan 3","LV","ARI",-265,215,52,64,"Stat Lab only marginally favors Las Vegas."],
    ["Jan 3","DET","CHI",177,-213,40,41,"Chicago rest advantage; divisional matchup."],
    ["Jan 3","PHI","SF",800,-1450,14,14,"Check San Francisco's injury report."],
    ["Jan 3","DEN","NE",-162,137,61,53,"Division race; road game."],
    ["Jan 4","HOU","GB",156,-190,45,36,"Green Bay could be eliminated before kickoff; weather."]
  ].map(([date,away,home,awayOdds,homeOdds,statLab,ftt,note],i)=>({id:i+1,date,away,home,awayOdds,homeOdds,statLab,ftt,note,winner:"", kickoff: [
    "2026-12-31T20:15:00-05:00","2027-01-02T16:30:00-05:00","2027-01-02T20:00:00-05:00",
    ...Array(8).fill("2027-01-03T13:00:00-05:00"),
    "2027-01-03T16:05:00-05:00","2027-01-03T16:25:00-05:00","2027-01-03T16:25:00-05:00",
    "2027-01-03T20:20:00-05:00","2027-01-04T20:15:00-05:00"
  ][i]}))
};

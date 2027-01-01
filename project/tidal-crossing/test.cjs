// Run with node test.cjs. Load the actual offline game, not a second copy of its rules.
'use strict';
const assert=require('node:assert/strict');
const fs=require('node:fs');
const path=require('node:path');
const html=fs.readFileSync(path.join(__dirname,'index.html'),'utf8');
const engine=html.match(/<script id="engine">([\s\S]+?)<\/script>/)[1];
const ai=html.slice(html.indexOf('function chooseOpponent()'),html.indexOf('function prepare()'));
const Coast=new Function(engine+'\nreturn Coast')();
const bot=new Function('Coast','state',
  'const {acts,route,resolve}=Coast;const {pos,turn,flags,past,cargo,mode,share}=state;\n'+ai+'\nreturn chooseOpponent()');
const {cargo,inspectRoute,resolve,acts,ordersForGame}=Coast;
assert.deepEqual(resolve([0,0],[[4,4],[0,4]],cargo[0],true).points,[4,0]);
assert.deepEqual(resolve([0,0],[[4,4],[0,4]],cargo[0],false).points,[0,4]);
assert.equal(inspectRoute(0,4,4,true).status,'borrow');
assert.equal(inspectRoute(0,4,4,false).status,'blocked');
assert.equal(inspectRoute(0,2,5,false).status,'safe');
assert.deepEqual(resolve([2,6],[[5,2],[5,2]],cargo[0],true).points,[2,0]);
assert.deepEqual(resolve([0,0],[[4,2],[4,2]],cargo[0],true).points,[0,0]);
assert.deepEqual(resolve([0,0],[[0,4],[0,4]],cargo[0],true).end,[4,4]);
assert(!acts(0).some(([w])=>w===4));
// Check every build/destination pair, including moves the UI must reject.
const {trials,evaluateTrial}=Coast;
assert.equal(trials.length,3);
const originalPuzzles=JSON.stringify(trials);
for(const [i,p] of trials.entries()){
 const winners=[];
 for(const move of acts(1)){
  const trial=evaluateTrial(p,move);
  const [w,t]=move;
  if((w===4&&!p.flags)||inspectRoute(p.start[0],t,w,p.shared).status==='blocked'){
   assert.equal(trial,null);continue;
  }
  const results=p.red.map(red=>resolve(p.start,[move,red],p.prices,p.shared));
  assert.deepEqual(trial.rows,results);
  assert.equal(trial.won,results.every(r=>r.points[0]>=r.points[1]+p.lead));
  if(trial.won)winners.push(move);
 }
 assert.deepEqual(winners,[[[4,4],[1,5],[1,4]][i]],p.title);
}
assert.equal(JSON.stringify(trials),originalPuzzles);
assert.equal(evaluateTrial(trials[1],[4,5]),null);
assert.equal(evaluateTrial(trials[1],[5,5]),null);
assert.deepEqual(evaluateTrial(trials[2],[0,4]).rows.map(x=>x.points),[[0,4],[4,2]]);
assert.deepEqual(evaluateTrial(trials[2],[1,4]).rows.map(x=>x.points),[[4,0],[4,2]]);
console.log('PASS: 3 unique tactical solutions across 144 inputs, including both final-round branches.');
for(const shared of [false,true]){
 for(let s=0;s<8;s++)for(let t=0;t<8;t++)for(let m=0;m<6;m++){
  const {status,need}=inspectRoute(s,t,m,shared);
  for(let n=0;n<6;n++){
   const r=resolve([s,0],[[m,t],[n,0]],cargo[0],shared);
   assert.equal(r.reached[0],status==='safe'||need.includes(n));
   assert.equal(r.borrow[0],need.includes(n));
  }
 }
}
// Deterministic test fixtures for order generation and all six turns.
let seed=7;
function rng(){seed=seed*16807%2147483647;return seed/2147483647}
const originalRandom=Math.random;
try{
 Math.random=rng;
 for(let trial=0;trial<100;trial++){
  const deck=ordersForGame(rng),share=trial%2===0;
  assert.equal(deck.length,6);
  const flags=[2,2],past=[];
  let pos=[0,0];
  for(const [turn,q] of deck.entries()){
   assert.deepEqual([...q].sort(),[0,0,0,0,0,2,2,4]);
   if(turn>0)assert.notEqual(q.indexOf(4),deck[turn-1].indexOf(4));
   for(let s=0;s<8;s++)assert(q.some((v,t)=>v&&inspectRoute(s,t,5,false).status==='safe'));
   const order=bot(Coast,{pos,turn,flags,past,cargo:deck,mode:'cpu',share});
   assert.notEqual(inspectRoute(pos[1],order[1],order[0],share).status,'blocked');
   assert(flags[1]>0||order[0]!==4);
   const options=acts(flags[0]).filter(([m,t])=>q[t]&&inspectRoute(pos[0],t,m,share).status!=='blocked');
   const orders=[options[Math.floor(rng()*options.length)],order];
   const r=resolve(pos,orders,q,share);
   past.push({orders,r});
   pos=r.end;
   orders.forEach(([m],i)=>{if(m===4)flags[i]--;assert(flags[i]>=0)});
  }
 }
}finally{Math.random=originalRandom}
console.log('PASS: bridge ownership, route previews, contested cargo, 100 seeded six-round games.');

// The largest single-round swing is calculated at the recorded starting positions.
const demoOrders=[[4,4],[0,4]],demo={start:[0,0],orders:demoOrders,r:resolve([0,0],demoOrders,cargo[0],true)};
const snap=JSON.stringify(demo),view=Coast.voyage([demo],[cargo[0]],true);
assert.deepEqual(view.key,{j:0,change:8,actual:[4,0],alternate:[0,4]});
assert.deepEqual(view.teams[0],{flags:1,won:1,borrowed:1,misses:0});
assert.equal(JSON.stringify(demo),snap);
const silent=[[4,4],[5,2]];
const noBridge=Coast.voyage([{start:[0,0],orders:silent,r:resolve([0,0],silent,cargo[0],true)}],cargo,true);
assert.equal(noBridge.key,null);
assert.deepEqual(noBridge.teams[0],{flags:1,won:0,borrowed:0,misses:1});
assert.equal(Coast.voyage([],[],false).key,null);
console.log('PASS: bridge access comparison, flag wins and failed crossings.');

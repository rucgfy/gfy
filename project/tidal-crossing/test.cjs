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

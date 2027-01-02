// Run with node test.cjs. Test the same rules that the offline page executes.
'use strict';
const assert=require('node:assert/strict');
const fs=require('node:fs');
const path=require('node:path');
const html=fs.readFileSync(path.join(__dirname,'index.html'),'utf8');
const rules=html.match(/<script id="rules">([\s\S]+?)<\/script>/)[1];
const bot=html.match(/function pickBot\(actions,history\)\{[\s\S]*?\n\}/)[0];
const {Optics,Blueprints,pickBot,Lessons}=new Function(rules+'\nconst add=a=>a.reduce((n,v)=>n+v,0);\n'+bot+'\nreturn {Optics,Blueprints,pickBot,Lessons}')();
const {pack,unpack,inspect}=Blueprints;
assert.deepEqual(Optics.maps,JSON.parse(fs.readFileSync(path.join(__dirname,'maps.json'),'utf8')).maps);
for(const bad of ['','PR1-0-'+'.'.repeat(35),'PR1-2-'+'.'.repeat(36),'PR1-2-'+'.'.repeat(34)+'?', 'PR1-5-<b>'])assert.equal(unpack(bad),null);
assert.equal(inspect(unpack('PR1-3-'+'#'.repeat(35))).ok,false);
assert.equal(inspect(unpack('PR1-3-'+'.'.repeat(35))).ok,true);
const m=Optics.maps[0];
for(const [p,b,points] of [[1,1,[5,0,0]],[3,1,[3,2,0]],[3,2,[4,3,0]]]){
 const actual=Optics.trace(m,{2:1,16:p},b);
 assert.deepEqual(actual.points,points);
}
assert.deepEqual([0,1,2].map(g=>Optics.score([3,2,0],g)),[2,3,5]);
assert.deepEqual([0,1,2].map(g=>Optics.score([4,3,0],g)),[3,4,7]);
let pairs=0,ai=0;
for(const map of Optics.maps){
 assert.equal(pack(unpack(pack(map))),pack(map));
 for(const base of [1,2]){
  const info=inspect(map,base);
  assert(info.ok&&info.peak.every(Boolean)&&info.dual);
  const pool=Optics.options(map,base),moves=[];
  for(const plan of pool){
   assert.equal(Optics.cost(plan.tiles),plan.spent);
   assert(plan.spent<=4&&Object.values(plan.tiles).filter(v=>v>2).length<=1);
   for(const p of Object.keys(plan.tiles))assert(!map.walls.includes(+p)&&!map.stars.includes(+p));
   assert.deepEqual(Optics.trace(map,plan.tiles,base).points,plan.points);
   for(const guard of plan.spent===4?[-1]:[0,1,2])moves.push({...plan,guard});
  }
  for(const a of moves)for(const b of moves){
   const [x,y]=Optics.settle(a,b);
   assert.deepEqual(Optics.settle(b,a),[y,x]);assert(x>=0&&y>=0);pairs++;
  }
  for(let i=0;i<100;i++){
   const cpu=pickBot(pool,[{sides:[moves[i%moves.length],null]}]);
   assert.equal(cpu.guard===-1,cpu.spent===4);
   assert([-1,0,1,2].includes(cpu.guard));
   assert.deepEqual(Optics.trace(map,cpu.tiles,base).points,cpu.points);
   ai++;
  }
 }
}
console.log('PASS: editor codes, 5 maps, 2 scoring rules, %d move pairs and %d CPU choices.',pairs,ai);

// Check real solutions, including the reserve requirement and the third lesson's counterplay.
const solutions=[{2:1,16:1},{2:1,16:3},{20:4,34:2}];
for(const [index,task] of Lessons.tasks.entries()){
 const defense=task.enemy?1:-1;
 assert.equal(Lessons.evaluate(index,task.tiles,-1).solved,false);
 const answer=solutions[index],result=Lessons.evaluate(index,answer,defense);
 assert(result.solved);
 assert.equal(result.spent,task.limit);
 assert.deepEqual(result.scores,[[0,5,5],[2,3,5],[6,3,3]][index]);
 const pool=Optics.options(task.map,1);
 assert(pool.some(({tiles})=>Lessons.evaluate(index,tiles,defense).solved));
 for(const {tiles} of pool){
  const actual=Lessons.evaluate(index,tiles,defense);
  if(!actual.solved)continue;
  assert(actual.spent<=task.limit);
  for(const g of [0,1,2]){
   const [mine,theirs]=Optics.settle({points:actual.points,guard:defense},{points:task.enemy||[0,0,0],guard:g});
   assert.equal(mine,actual.scores[g]);assert.equal(theirs,0);
   if(index)assert(mine>=index+1);
  }
 }
}
assert(!Lessons.evaluate(1,{...solutions[1],0:1},-1).solved);
for(const g of [-1,0,2])assert(!Lessons.evaluate(2,solutions[2],g).solved);
console.log('PASS: 3 challenges, solution scans and all counter-blocks.');

const recorded={sides:[{points:[3,2,0],guard:-1},{points:[0,0,6],guard:1}]};
const snapshot=JSON.stringify(recorded);
assert.deepEqual(Optics.replayStats(recorded,0),{guard:1,blocked:2,earned:3,alternatives:[2,3,5]});
assert.deepEqual(Optics.replayStats(recorded,1),{guard:-1,blocked:0,earned:6,alternatives:[]});
assert.equal(JSON.stringify(recorded),snapshot);
console.log('PASS: replay scoring with and without defense.');

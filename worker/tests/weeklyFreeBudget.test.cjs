const test=require('node:test');
const assert=require('node:assert/strict');
const {jstWeekWindow,parseWeeklyLimit,reserveWeeklyRequest,readWeeklyBudget}=require('../.tmp/weekly-free-budget-test/weeklyFreeBudget.js');

function database() {
  const rows=new Map();
  const calls=[];
  return {
    rows,calls,
    prepare(sql) {
      calls.push(sql);
      return {bind(...args) {
        return {
          async run() {
            const [week,limit]=args;
            if (!sql.includes('ON CONFLICT') || !sql.includes('WHERE free_gateway_weekly_requests.used < ?')) throw Error('missing atomic upsert');
            const n=rows.get(week)??0;
            if(n>=limit)return {meta:{changes:0}};
            rows.set(week,n+1);return {meta:{changes:1}};
          },
          async first() {
            return rows.has(args[0])?{used:rows.get(args[0])}:null;
          }
        };
      }};
    }
  };
}

test('Monday 00:00 JST starts a new week, including UTC Sunday',()=>{
  const before=Date.parse('2026-11-22T14:59:59Z');
  const after=Date.parse('2026-11-22T15:00:00Z');
  const a=jstWeekWindow(before), b=jstWeekWindow(after);
  assert.equal(a.start,'2026-11-15T15:00:00.000Z');
  assert.equal(a.reset,'2026-11-22T15:00:00.000Z');
  assert.equal(b.start,'2026-11-22T15:00:00.000Z');
  assert.equal(b.reset,'2026-11-29T15:00:00.000Z');
});

test('limits must be explicitly configured to valid positive integers',()=>{
  for (const v of [undefined,'', '0','-1','2.1','1e3','9999999999',' 7 ']) assert.equal(parseWeeklyLimit(v),null);
  assert.equal(parseWeeklyLimit('3'),3);
});

test('one shared weekly counter across concurrent callers, no per-user allocation',async()=>{
  const db=database(),now=Date.parse('2026-11-24T00:00:00Z');
  const outcomes=await Promise.all(Array.from({length:13},()=>reserveWeeklyRequest(db,'7',now)));
  assert.equal(outcomes.filter(x=>x.allowed).length,7);
  assert.equal(outcomes.filter(x=>!x.allowed&&x.status===429).length,6);
  const state=await readWeeklyBudget(db,'7',now);
  assert.deepEqual({limit:state.limit,used:state.used,remaining:state.remaining},{limit:7,used:7,remaining:0});
  assert.equal(state.reset_at,'2026-11-29T15:00:00.000Z');
});

test('new week begins with full balance without a scheduled reset',async()=>{
  const db=database();const d=Date.parse('2026-11-22T14:59:59Z');
  assert.equal((await reserveWeeklyRequest(db,'1',d)).allowed,true);
  assert.equal((await reserveWeeklyRequest(db,'1',d)).allowed,false);
  assert.equal((await reserveWeeklyRequest(db,'1',d+1000)).allowed,true);
});

test('invalid quota or persistence errors reject without recording or forwarding',async()=>{
  const db=database();const now=Date.parse('2026-11-24T00:00:00Z');
  assert.deepEqual((await reserveWeeklyRequest(db,undefined,now)).status,503);
  assert.equal(db.calls.length,0);
  const bad={prepare(){throw Error('D1 unavailable')}};
  assert.equal((await reserveWeeklyRequest(bad,'10',now)).status,503);
  await assert.rejects(()=>readWeeklyBudget(bad,'10',now));
});

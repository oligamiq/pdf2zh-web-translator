/** PDFTR-owned, single shared Free Gemini request pool; Google quotas are independent. */
type DbStatement = {
  bind(...values: (string | number)[]): {
    run(): Promise<{meta: {changes: number}}>;
    first<T>(): Promise<T | null>;
  };
};
export type BudgetDatabase = {prepare(sql: string): DbStatement};
const DAY=24*60*60*1000;
const JST=9*60*60*1000;

export function parseWeeklyLimit(raw: unknown): number | null {
  if(typeof raw!=='string'||!/^[1-9][0-9]{0,8}$/.test(raw))return null;
  const n=Number(raw);
  return Number.isSafeInteger(n)?n:null;
}

/** Monday 00:00 in Asia/Tokyo (Sunday 15:00 UTC), fixed UTC+9 year-round. */
export function jstWeekWindow(nowMs: number=Date.now()): {start: string;reset: string;retryAfter: number} {
  if(!Number.isFinite(nowMs))throw Error('invalid timestamp');
  const day=Math.floor((nowMs+JST)/DAY);
  const dayOfWeek=((day+3)%7+7)%7; // Thu 1970-01-01 is weekday index 3 (Mon=0).
  const startMs=(day-dayOfWeek)*DAY-JST;
  const endMs=startMs+7*DAY;
  return {
    start:new Date(startMs).toISOString(),
    reset:new Date(endMs).toISOString(),
    retryAfter:Math.max(1,Math.ceil((endMs-nowMs)/1000))
  };
}
export type WeeklyFreeState={
  limit:number;used:number;remaining:number;week_start:string;
  reset_at:string;unit:'gateway_requests';shared:true
};
export async function readWeeklyBudget(db: BudgetDatabase,rawLimit: unknown,nowMs=Date.now()): Promise<WeeklyFreeState> {
  const limit=parseWeeklyLimit(rawLimit);
  if(limit===null)throw Error('weekly Free budget unconfigured');
  const w=jstWeekWindow(nowMs);
  const row=await db.prepare('SELECT used FROM free_gateway_weekly_requests WHERE week_start = ?')
    .bind(w.start).first<{used:number}>();
  const used=Math.max(0,Number(row?.used??0));
  if(!Number.isSafeInteger(used))throw Error('invalid stored count');
  return {
    limit,used,remaining:Math.max(0,limit-used),week_start:w.start,
    reset_at:w.reset,unit:'gateway_requests',shared:true
  };
}
export async function reserveWeeklyRequest(db: BudgetDatabase|undefined,rawLimit:unknown,nowMs=Date.now()):
Promise<{allowed:true;status:200}|{allowed:false;status:429|503;retryAfter?:number}> {
  const limit=parseWeeklyLimit(rawLimit);
  if(!db||limit===null)return {allowed:false,status:503};
  const w=jstWeekWindow(nowMs);
  try{
    // One SQLite statement serializes all Free requests across all users/agents.
    // Only the Gateway reserves admitted upstream attempts, including 429/5xx. If transport is interrupted after commit, conservatively retain the reservation.
    const result=await db.prepare(`
      INSERT INTO free_gateway_weekly_requests (week_start, used, updated_at)
      VALUES (?, 1, CURRENT_TIMESTAMP)
      ON CONFLICT(week_start) DO UPDATE SET
        used = free_gateway_weekly_requests.used + 1,
        updated_at = CURRENT_TIMESTAMP
      WHERE free_gateway_weekly_requests.used < ?
    `).bind(w.start,limit).run();
    if(result.meta.changes!==1)return {allowed:false,status:429,retryAfter:w.retryAfter};
    return {allowed:true,status:200};
  }catch {
    // Never bypass the budget if D1 or the migration is missing.
    return {allowed:false,status:503};
  }
}

import type { FareOption, PlanAdvice } from './api';

const MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];
const DAYS = ['Sun', 'Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat'];

function parse(iso: string): Date | null {
  const m = /^(\d{4})-(\d{2})-(\d{2})/.exec(iso);
  return m ? new Date(Number(m[1]), Number(m[2]) - 1, Number(m[3])) : null;
}

/** "2027-03-27" -> "Mar 27"; with weekday: "Sat, Mar 27". */
export function day(iso: string, weekday = false): string {
  const d = parse(iso);
  if (!d) return iso;
  const text = `${MONTHS[d.getMonth()]} ${d.getDate()}`;
  return weekday ? `${DAYS[d.getDay()]}, ${text}` : text;
}

/** "Mar 27 – Apr 4" */
export function span(start: string, end: string): string {
  return `${day(start, true)} – ${day(end, true)}`;
}

/** 0 -> "now", 1 -> "tomorrow", 9 -> "in 9 days", 30 -> "in 4 weeks", 100 -> "in 3 months". */
export function away(days: number, now = false): string {
  if (now || days <= 0) return 'Now';
  if (days === 1) return 'Tomorrow';
  if (days < 14) return `In ${days} days`;
  if (days < 70) return `In ${Math.floor(days / 7)} weeks`;
  return `In ${Math.round(days / 30.4)} months`;
}

export function money(n: number | null | undefined): string {
  return n === null || n === undefined ? '' : `$${n.toLocaleString('en-US')}`;
}

export type Tone = 'good' | 'warn' | 'wait' | 'muted' | 'error';
export type PriceVerdict = { label: string; tone: Tone; hint: string };

/** The one thing to know about a trip's price. */
export function priceVerdict(a: PlanAdvice | null, flies: boolean, pricesOn: boolean): PriceVerdict {
  if (!flies) return { label: 'Drive', tone: 'muted', hint: 'No flight to watch' };
  if (!a) return { label: 'No home airport', tone: 'muted', hint: 'Add your airport on the Mac: shield plan airports EWR' };
  switch (a.status) {
    case 'good': return { label: 'Good time to book', tone: 'good', hint: a.headline };
    case 'book now': return { label: 'Book soon', tone: 'warn', hint: a.headline };
    case 'high': return { label: 'High: wait', tone: 'wait', hint: a.headline };
    case 'watch': return { label: 'Keep watching', tone: 'wait', hint: a.headline };
    case 'early': return { label: 'Early: watching', tone: 'wait', hint: a.headline };
    case 'unavailable': return { label: 'Check failed', tone: 'error', hint: a.headline };
    default:
      return pricesOn
        ? { label: 'Not checked yet', tone: 'muted', hint: a.headline }
        : { label: 'Prices off', tone: 'muted', hint: 'Add a flight-price key on the Mac: shield plan key' };
  }
}

/** Where today sits in the booking window: 0..1, or null outside it. */
export function windowProgress(today: string, from: string, by: string): number | null {
  const t = parse(today), a = parse(from), b = parse(by);
  if (!t || !a || !b || b <= a) return null;
  const p = (t.getTime() - a.getTime()) / (b.getTime() - a.getTime());
  return Math.max(0, Math.min(1, p));
}

export const SEASON_LABELS: Record<string, string> = {
  thanksgiving: 'Thanksgiving', winter: 'Winter', february: 'February', spring: 'Spring',
  summer: 'Summer', 'long weekend': 'Long weekends', any: 'Any break',
};

export function stopsText(n: number | null | undefined): string {
  if (n === null || n === undefined) return '';
  return n === 0 ? 'nonstop' : `${n} stop${n > 1 ? 's' : ''}`;
}

/** "$1,135 for 3 · about $378 each" */
export function eachText(price: number, seats: number | null): string {
  return seats && seats > 1 ? `${money(Math.round(price / seats))} each × ${seats}` : '';
}

export function hm(minutes: number | null | undefined): string {
  if (!minutes) return '';
  const h = Math.floor(minutes / 60), m = minutes % 60;
  return h ? `${h}h ${String(m).padStart(2, '0')}m` : `${m}m`;
}

/** "EWR 8:15 AM → 12:20 PM · 4h 05m · change in FLL (2h 10m)" */
export function tripText(f: FareOption): string {
  const bits: string[] = [];
  if (f.leave) bits.push(`${f.from ? `${f.from} ` : ''}${f.leave}${f.arrive ? ` → ${f.arrive}` : ''}`);
  if (f.minutes) bits.push(f.stops ? `${hm(f.minutes)} in all` : hm(f.minutes));
  for (const v of f.via ?? []) {
    if (v.id) bits.push(`change in ${v.id}${v.minutes ? ` (${hm(v.minutes)}${v.overnight ? ', overnight' : ''})` : ''}`);
  }
  return bits.join(' · ');
}

/** "2027-04-10T08:15" -> "8:15 AM" */
export function clock(iso: string): string {
  const m = /T(\d{2}):(\d{2})/.exec(iso);
  if (!m) return '';
  const h = Number(m[1]);
  return `${h % 12 || 12}:${m[2]} ${h < 12 ? 'AM' : 'PM'}`;
}

/** "2027-04-09T08:15" -> "Fri, Apr 9, 8:15 AM" */
export function when(iso: string): string {
  return `${day(iso, true)}, ${clock(iso)}`;
}

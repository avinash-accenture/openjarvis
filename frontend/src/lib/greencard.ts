import type { ChecklistStatus, GreenCardStanding } from './api';

const MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];

/** "2015-01-15" -> "15 Jan 2015"; C and U in words. */
export function cutoffLabel(value: string): string {
  if (value === 'C') return 'Current';
  if (value === 'U') return 'Unavailable';
  const m = /^(\d{4})-(\d{2})-(\d{2})$/.exec(value);
  if (!m) return value || '?';
  return `${Number(m[3])} ${MONTHS[Number(m[2]) - 1]} ${m[1]}`;
}

/** "October 2026" -> "Oct 2026" for narrow screens. */
export function shortMonth(month: string): string {
  const m = /^([A-Z][a-z]+) (\d{4})$/.exec(month);
  return m && m[1].length > 3 ? `${m[1].slice(0, 3)} ${m[2]}` : month;
}

export type Verdict = { label: string; tone: 'good' | 'wait' | 'off' | 'unknown' };

export function verdict(s: GreenCardStanding): Verdict {
  if (s.cutoff === 'U') return { label: 'Unavailable', tone: 'off' };
  if (s.current === true) return { label: 'You can file', tone: 'good' };
  if (s.current === false) return { label: 'Not yet', tone: 'wait' };
  return { label: 'Check the chart', tone: 'unknown' };
}

/** Final Action Dates for one month: when an approval can happen. */
export function finalVerdict(s: GreenCardStanding): Verdict {
  if (!s.final_cutoff) return { label: 'Not read', tone: 'unknown' };
  if (s.final_cutoff === 'U') return { label: 'Unavailable', tone: 'off' };
  if (s.final_current === true) return { label: 'Approval possible', tone: 'good' };
  if (s.final_current === false) return { label: 'Not yet', tone: 'wait' };
  return { label: 'Check the chart', tone: 'unknown' };
}

export function who(whose: string): string {
  return whose === 'me' ? 'You' : whose;
}

export function isDone(status: ChecklistStatus): boolean {
  return status === 'ready' || status === 'on file' || status === 'not needed';
}

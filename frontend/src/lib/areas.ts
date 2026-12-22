// Pure helpers for the Areas page: what's coming up, in date order, and how
// to say a day ("Today", "Tomorrow", "Thu Dec 24").
import type { LifeArea } from './api';

export interface UpcomingItem {
  day: string; // YYYY-MM-DD
  time: string; // "15:25", "4:00 PM" or ""
  text: string;
  kind: 'special' | 'duty' | 'event';
}

const DAY = 86_400_000;

function parseDay(iso: string): number {
  const [y, m, d] = iso.slice(0, 10).split('-').map(Number);
  return Date.UTC(y, (m || 1) - 1, d || 1);
}

export function dayLabel(iso: string, today: string): string {
  const diff = Math.round((parseDay(iso) - parseDay(today)) / DAY);
  if (diff === 0) return 'Today';
  if (diff === 1) return 'Tomorrow';
  if (diff === -1) return 'Yesterday';
  const d = new Date(parseDay(iso));
  const wd = d.toLocaleDateString('en-US', { weekday: 'short', timeZone: 'UTC' });
  const md = d.toLocaleDateString('en-US', { month: 'short', day: 'numeric', timeZone: 'UTC' });
  return diff > 1 && diff < 7 ? wd : `${wd} ${md}`;
}

export function clock(hhmm: string): string {
  const m = /^(\d{1,2}):(\d{2})/.exec(hhmm || '');
  if (!m) return '';
  const h = Number(m[1]);
  return `${h % 12 || 12}:${m[2]} ${h < 12 ? 'AM' : 'PM'}`;
}

/** Special days, responsibilities and events, by day then time. A daily
 * responsibility shows once (its first day) with how many days it comes up;
 * one a calendar event already names isn't repeated. */
export function upcoming(area: LifeArea): UpcomingItem[] {
  const items: UpcomingItem[] = [];
  for (const s of area.special_days) items.push({ day: s.day, time: '', text: `${s.who}: ${s.text}`, kind: 'special' });
  const linked = new Set(area.events.map((e) => `${e.start.slice(0, 10)}|${e.responsibility}`));
  for (const r of area.responsibilities) {
    const where = r.place ? ` · ${r.place}` : '';
    if (r.days.length > 2) {
      items.push({ day: r.days[0], time: clock(r.time), text: `${r.title}${where} (${r.days.length} days)`, kind: 'duty' });
      continue;
    }
    for (const day of r.days) {
      if (linked.has(`${day}|${r.title}`)) continue;
      items.push({ day, time: clock(r.time), text: `${r.title}${where}`, kind: 'duty' });
    }
  }
  for (const e of area.events) {
    const time = e.all_day || e.start.length <= 10 ? '' : clock(e.start.slice(11, 16));
    items.push({ day: e.start.slice(0, 10), time, text: e.location ? `${e.title} · ${e.location}` : e.title, kind: 'event' });
  }
  const minutes = (t: string) => {
    const m = /^(\d+):(\d+) (AM|PM)$/.exec(t);
    return m ? ((Number(m[1]) % 12) + (m[3] === 'PM' ? 12 : 0)) * 60 + Number(m[2]) : -1;
  };
  return items.sort((a, b) => a.day.localeCompare(b.day) || minutes(a.time) - minutes(b.time));
}

export function title(area: string): string {
  return area.charAt(0).toUpperCase() + area.slice(1);
}

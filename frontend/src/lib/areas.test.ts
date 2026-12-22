import { describe, expect, it } from 'vitest';
import { clock, dayLabel, upcoming } from './areas';
import type { LifeArea } from './api';

const area: LifeArea = {
  area: 'school', description: 'School, homework, events, buses', start: '2026-12-21', end: '2026-12-27',
  members: ['Lincoln Elementary'], empty: false, problems: [],
  special_days: [{ day: '2026-12-24', who: 'Maya', text: 'No school (Winter break)' }],
  responsibilities: [
    { title: 'Meet Maya at the bus', time: '15:25', place: '', cadence: 'weekdays', days: ['2026-12-21', '2026-12-22', '2026-12-23'] },
    { title: 'Maya dance class', time: '16:00', place: 'Sunrise Dance Studio', cadence: 'weekly', days: ['2026-12-23'] },
    { title: 'Pay lunch account', time: '', place: '', cadence: 'once', days: ['2026-12-22'] },
  ],
  events: [{ title: 'Dance', start: '2026-12-23T16:00:00', all_day: false, location: 'Sunrise Dance Studio', responsibility: 'Maya dance class', people: [] }],
  mail: [],
};

describe('areas helpers', () => {
  it('says days the way people do', () => {
    expect(dayLabel('2026-12-21', '2026-12-21')).toBe('Today');
    expect(dayLabel('2026-12-22', '2026-12-21')).toBe('Tomorrow');
    expect(dayLabel('2026-12-24', '2026-12-21')).toBe('Thu');
    expect(dayLabel('2027-01-04', '2026-12-21')).toBe('Mon Jan 4');
    expect(clock('15:25')).toBe('3:25 PM');
    expect(clock('00:05')).toBe('12:05 AM');
  });

  it('puts everything in date order without saying anything twice', () => {
    const items = upcoming(area);
    expect(items.map((i) => i.text)).toEqual([
      'Meet Maya at the bus (3 days)',
      'Pay lunch account',
      'Dance · Sunrise Dance Studio',
      'Maya: No school (Winter break)',
    ]);
    expect(items[2].time).toBe('4:00 PM');
  });
});

import { renderToStaticMarkup } from 'react-dom/server';
import { describe, expect, it } from 'vitest';
import { AreaCard } from './AreasPage';
import type { LifeArea } from '../lib/api';

const school: LifeArea = {
  area: 'school', description: 'School, homework, events, buses', start: '2026-12-21', end: '2026-12-27',
  members: ['Lincoln Elementary'], empty: false, problems: [],
  special_days: [{ day: '2026-12-24', who: 'Maya', text: 'No school (Winter break)' }],
  responsibilities: [{ title: 'Pay lunch account', time: '', place: '', cadence: 'once', days: ['2026-12-22'] }],
  events: [],
  mail: [
    { who: 'Lincoln Elementary', subject: 'Winter concert', sender: 'Lincoln Office', received: '2026-12-20T15:00:00+00:00', unread: true, message_id: 'm1' },
    { who: 'Lincoln Elementary', subject: 'Library books', sender: 'Lincoln Office', received: '2026-12-19T15:00:00+00:00', unread: false, message_id: 'm2' },
    { who: 'Lincoln Elementary', subject: 'Spirit week', sender: 'Lincoln Office', received: '2026-12-18T15:00:00+00:00', unread: false, message_id: 'm3' },
  ],
};

describe('Areas page card', () => {
  it('shows counts, what is coming up and recent mail', () => {
    const html = renderToStaticMarkup(<AreaCard area={school} today="2026-12-21" />);
    expect(html).toContain('School');
    expect(html).toContain('Lincoln Elementary');
    expect(html).toContain('1 special day');
    expect(html).toContain('3 emails, 1 unread');
    expect(html).toContain('Tomorrow');
    expect(html).toContain('Pay lunch account');
    expect(html).toContain('Maya: No school (Winter break)');
    expect(html).toContain('Winter concert');
    expect(html).not.toContain('Spirit week'); // two emails until expanded
    expect(html).toContain('1 more');
  });
});

import { renderToStaticMarkup } from 'react-dom/server';
import { describe, expect, it } from 'vitest';
import { ChecklistCard, PetitionCard } from './GreenCardPage';
import { cutoffLabel, finalVerdict, shortMonth, verdict } from '../lib/greencard';
import type { GreenCardPerson, GreenCardPetition } from '../lib/api';

const petition: GreenCardPetition = {
  id: 1, whose: 'me', category: 'EB-2', priority_date: '2016-03-01', country: 'India', subject: 'EB-2 India',
  standing: [
    { month: 'January 2027', chart: 'Dates for Filing', cutoff: '2015-01-15', current: false, final_cutoff: '2013-01-01', final_current: false, final_status: 'read' },
    { month: 'February 2027', chart: 'Dates for Filing', cutoff: 'C', current: true, final_cutoff: '', final_current: null, final_status: 'not reachable (HTTP 403)' },
  ],
  timeline: Array.from({ length: 8 }, (_, i) => ({ month: `Month ${i + 1}`, chart: 'Dates for Filing', cutoff: '2015-01-15', moved: i ? 'no change' : '' })),
  projection: { chart: 'Dates for Filing', span: 'x', rate: 0.5, gap: 13.5, eta: 27, current: false, text: 'Your priority date is 13.5 months past the latest cutoff.' },
};

const person: GreenCardPerson = {
  whose: 'Jordan Example', role: 'family', ready: 2, total: 4,
  items: [
    { whose: 'Jordan Example', role: 'family', id: 'photo_id', text: 'Government-issued photo ID', prepare: '', optional: false, status: 'on file', why: 'Passport #2 in records' },
    { whose: 'Jordan Example', role: 'family', id: 'medical', text: 'Form I-693 medical exam', prepare: 'Book a civil surgeon', optional: false, status: 'todo', why: '' },
    { whose: 'Jordan Example', role: 'family', id: 'prior_marriage', text: 'Proof prior marriages ended', prepare: '', optional: true, status: 'not needed', why: '' },
    { whose: 'Jordan Example', role: 'family', id: 'arrest', text: 'Arrest records', prepare: 'Court records', optional: true, status: 'todo', why: '' },
  ],
};

describe('Green card page', () => {
  it('formats cutoffs and verdicts', () => {
    expect(cutoffLabel('2015-01-15')).toBe('15 Jan 2015');
    expect(cutoffLabel('C')).toBe('Current');
    expect(shortMonth('October 2026')).toBe('Oct 2026');
    expect(shortMonth('May 2026')).toBe('May 2026');
    expect(verdict({ month: 'm', chart: 'c', cutoff: 'U', current: false }).label).toBe('Unavailable');
    expect(verdict({ month: 'm', chart: 'c', cutoff: 'C', current: true }).label).toBe('You can file');
    expect(finalVerdict({ month: 'm', chart: 'c', cutoff: 'C', current: true, final_cutoff: '2013-01-01', final_current: true }).label).toBe('Approval possible');
    expect(finalVerdict({ month: 'm', chart: 'c', cutoff: 'C', current: true }).label).toBe('Not read');
  });

  it('shows where the priority date stands and the recent history', () => {
    const html = renderToStaticMarkup(<PetitionCard petition={petition} />);
    expect(html).toContain('EB-2 India');
    expect(html).toContain('priority date 1 Mar 2016');
    expect(html).toContain('Not yet');
    expect(html).toContain('You can file');
    expect(html).toContain('13.5 months past');
    expect(html).toContain('Month 8');
    expect(html).not.toContain('Month 2<'); // last six until expanded
    expect(html).toContain('2 earlier months');
    expect(html).toContain('Final Action Dates · cutoff 1 Jan 2013');
    expect(html).toContain('not reachable (HTTP 403)'); // said, not guessed
    expect(html).toContain('Final action');
  });

  it('shows checklist progress, records on file and what to prepare', () => {
    const html = renderToStaticMarkup(<ChecklistCard person={person} />);
    expect(html).toContain('Family member · 2 of 4 ready');
    expect(html).toContain('Passport #2 in records');
    expect(html).toContain('Prepare: Book a civil surgeon');
    expect(html).toContain('aria-checked="true"');
    expect(html).toContain('Not needed'); // offered for the optional item still to do
    expect(html.match(/Not needed/g)?.length).toBe(1);
  });
});

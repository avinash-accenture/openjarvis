import { renderToStaticMarkup } from 'react-dom/server';
import { describe, expect, it } from 'vitest';
import { BreakCard, IdeaRow, WishForm } from './PlansPage';
import { away, day, money, priceVerdict, span, windowProgress } from '../lib/plans';
import type { PlanAdvice, PlanBreak, PlanIdea } from '../lib/api';

const advice: PlanAdvice = {
  status: 'watch', headline: 'Typical price ($1,135): keep watching; book by Feb 25.', window: 'Best time to book: Dec 27 to Feb 25',
  details: [], lowest: 1090, price: 1135, airline: 'JetBlue', stops: 1, typical_low: 630, typical_high: 1300,
  preferred_price: 1210, preferred_airline: 'United', checked_at: '2027-01-02T09:00:00', seats: 3,
  picks: [
    { who: 'Best price', price: 1135, airline: 'JetBlue', stops: 0, cheaper: { price: 890, airline: 'Spirit', stops: 1 } },
    { who: 'United', price: 1290, airline: 'United', stops: 0, cheaper: null },
    { who: 'American', price: 1180, airline: 'American Airlines', stops: 1, cheaper: null },
    { who: 'Alaska', price: null, airline: '', stops: null, cheaper: null },
  ],
};
const flyIdea: PlanIdea = {
  place: 'Orlando', airports: ['MCO'], flies: true, abroad: false, country: 'US', depart: '2027-03-27', return: '2027-04-02',
  days: 7, advice, link: 'https://www.google.com/travel/flights?q=x', issues: [], notes: '',
};
const driveIdea: PlanIdea = { ...flyIdea, place: 'Lake cabin', airports: [], flies: false, advice: null, link: '', days: 3 };
const plan: PlanBreak = {
  key: 'spring:2027-03-27', name: 'Spring Break', kind: 'spring', start: '2027-03-27', end: '2027-04-04', days: 9,
  estimated: false, days_away: 85, now: false, book_from: '2026-12-27', book_by: '2027-02-25', ideas: [flyIdea, driveIdea],
};

describe('Plans page', () => {
  it('formats dates, money and how far away', () => {
    expect(day('2027-03-27')).toBe('Mar 27');
    expect(day('2027-03-27', true)).toBe('Sat, Mar 27');
    expect(span('2027-03-27', '2027-04-04')).toBe('Sat, Mar 27 – Sun, Apr 4');
    expect(money(1135)).toBe('$1,135');
    expect(away(0)).toBe('Now');
    expect(away(9)).toBe('In 9 days');
    expect(away(30)).toBe('In 4 weeks');
    expect(away(100)).toBe('In 3 months');
    expect(windowProgress('2027-01-26', '2026-12-27', '2027-02-25')).toBeCloseTo(0.5, 1);
  });

  it('gives one clear verdict per trip', () => {
    expect(priceVerdict({ ...advice, status: 'good' }, true, true)).toMatchObject({ label: 'Good time to book', tone: 'good' });
    expect(priceVerdict({ ...advice, status: 'book now' }, true, true).label).toBe('Book soon');
    expect(priceVerdict(advice, true, true).label).toBe('Keep watching');
    expect(priceVerdict({ ...advice, status: 'not checked' }, true, false).label).toBe('Prices off');
    expect(priceVerdict(null, false, true).label).toBe('Drive');
    expect(priceVerdict(null, true, true).label).toBe('No home airport');
  });

  it('shows the best price and each preferred airline, nonstop first', () => {
    const html = renderToStaticMarkup(<ul><IdeaRow idea={flyIdea} pricesOn /></ul>);
    expect(html).toContain('Orlando');
    expect(html).toContain('7 days · Mar 27 – Apr 2 · fly to MCO');
    expect(html).toContain('Keep watching');
    expect(html).toContain('$1,135');
    expect(html).toContain('nonstop · JetBlue');
    expect(html).toContain('round trip for everyone · about $378 each for 3');
    expect(html).toContain('or $890 with 1 stop on Spirit');
    expect(html).toMatch(/United<\/span><span[^>]*>\$1,290<\/span><span[^>]*>nonstop</);
    expect(html).toContain('1 stop · no nonstop');
    expect(html).toContain('Alaska: no flights on these dates');
    expect(html).not.toContain('$1,400');
    expect(html).toContain('Usually $630 – $1,300 for everyone on these dates');
    expect(html).toContain('See flights');
  });

  it('copes with a reply from an older server (no airline prices)', () => {
    const old = { ...advice } as Partial<PlanAdvice>;
    delete old.picks;
    const html = renderToStaticMarkup(<ul><IdeaRow idea={{ ...flyIdea, advice: old as PlanAdvice }} pricesOn /></ul>);
    expect(html).toContain('Keep watching');
  });

  it('shows a break with its booking window and ideas', () => {
    const html = renderToStaticMarkup(<BreakCard plan={plan} today="2027-01-01" pricesOn onAddFor={() => undefined} />);
    expect(html).toContain('Spring Break');
    expect(html).toContain('Sat, Mar 27 – Sun, Apr 4 · 9 days');
    expect(html).toContain('In 3 months');
    expect(html).toContain('Best time to book: Dec 27 – Feb 25');
    expect(html).toContain('Lake cabin');
    expect(html).toContain('Drive');
    const empty = renderToStaticMarkup(<BreakCard plan={{ ...plan, ideas: [] }} today="2027-01-01" pricesOn onAddFor={() => undefined} />);
    expect(empty).toContain('Nothing on your wishlist fits this break yet.');
    expect(empty).toContain('Add a place');
    expect(empty).not.toContain('Best time to book');
  });

  it('offers simple choices when adding a place', () => {
    const html = renderToStaticMarkup(
      <WishForm seasons={['thanksgiving', 'winter', 'spring', 'summer', 'long weekend', 'any']} initialSeason="spring"
        busy={false} onAdd={() => undefined} onCancel={() => undefined} />);
    expect(html).toContain('Airport code there (leave empty for a drive)');
    expect(html).toContain('Long weekend · 3–4 days');
    expect(html).toContain('About a week · 5–7 days');
    expect(html).toMatch(/aria-pressed="true"[^>]*>Spring</);
    expect(html).not.toContain('>Any break<');
  });
});

import { renderToStaticMarkup } from 'react-dom/server';
import { describe, expect, it } from 'vitest';
import { BreakCard, DateOptions, IdeaRow, MilesBox, ReadyBookCard, TripCard, WishForm } from './PlansPage';
import { away, day, money, priceVerdict, span, windowProgress } from '../lib/plans';
import type { BookedTrip, PlanAdvice, PlanBreak, PlanIdea, ReadyCard } from '../lib/api';

const advice: PlanAdvice = {
  status: 'watch', headline: 'Typical price ($1,135): keep watching; book by Feb 25.', window: 'Best time to book: Dec 27 to Feb 25',
  details: [], lowest: 1090, price: 1135, airline: 'JetBlue', stops: 1, typical_low: 630, typical_high: 1300,
  preferred_price: 1210, preferred_airline: 'United', checked_at: '2027-01-02T09:00:00', seats: 3,
  picks: [
    { who: 'Best price', price: 1446, airline: 'JetBlue', stops: 0, from: 'EWR', leave: '8:15 AM', arrive: '12:20 PM', minutes: 245, via: [],
      cheaper: { price: 1135, airline: 'JetBlue', stops: 1, from: 'EWR', leave: '6:00 AM', arrive: '2:10 PM', minutes: 490,
        via: [{ id: 'FLL', minutes: 130, overnight: false }] } },
    { who: 'United', price: 1597, airline: 'United', stops: 0, leave: '9:30 AM', arrive: '1:40 PM', from: 'EWR', minutes: 250, via: [], cheaper: null },
    { who: 'American', price: 1180, airline: 'American', stops: 1, cheaper: null },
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
    expect(html).toContain('Round trip, price for everyone · times are the flight out');
    expect(html).toContain('Nonstop · JetBlue');
    expect(html).toContain('$1,446');
    expect(html).toContain('$482 each × 3 · EWR 8:15 AM → 12:20 PM · 4h 05m');
    expect(html).toContain('1 stop · JetBlue');
    expect(html).toContain('$311 less · $378 each × 3 · EWR 6:00 AM → 2:10 PM · 8h 10m in all · change in FLL (2h 10m)');
    expect(html).toContain('United · nonstop');
    expect(html).toContain('American · 1 stop · no nonstop');
    expect(html).toContain('Alaska: no flights on these dates');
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
  it('shows a ready-to-book card: what to book, why, links, checklist', () => {
    const ready: ReadyCard = {
      watch: 'spring:2027-04-10:orlando', break_key: 'spring:2027-04-10', break_name: 'Spring Break', place: 'Orlando',
      depart: '2027-04-10', return: '2027-04-16', why: 'Good price: $1,500 is below the typical range.', tone: 'good',
      choice: { price: 1500, airline: 'United', stops: 0, from: 'EWR', leave: '9:30 AM', arrive: '12:15 PM', minutes: 165, via: [] },
      label: 'Nonstop on United, your airline ($54 more than JetBlue)',
      others: ['Cheapest nonstop: JetBlue, $1,446', 'With 1 stop on JetBlue: $1,135, $365 less'],
      links: [{ label: 'Open in Google Flights', url: 'https://www.google.com/travel/flights?q=x' }, { label: 'Book on united.com', url: 'https://www.united.com' }],
      checklist: ['Names exactly as on each ID.', 'Avoid Basic Economy if plans might change.'], book_by: '2027-03-11', seats: 3, summary: '',
    };
    const html = renderToStaticMarkup(<ReadyBookCard ready={ready} busy={false} onDecide={() => undefined} />);
    expect(html).toContain('Ready to book');
    expect(html).toContain('Orlando · Spring Break');
    expect(html).toContain('Nonstop on United, your airline ($54 more than JetBlue)');
    expect(html).toContain('$1,500');
    expect(html).toContain('for everyone · $500 each × 3 · EWR 9:30 AM → 12:15 PM · 2h 45m');
    expect(html).toContain('Book by Mar 11.');
    expect(html).toContain('With 1 stop on JetBlue: $1,135, $365 less');
    expect(html).toContain('Open in Google Flights');
    expect(html).toContain('Book on united.com');
    expect(html).toContain('Before you pay (2)');
    expect(html).toContain('I booked it');
    expect(html).toContain('Not now');
  });

  it('marks a booked trip and stops showing the booking window', () => {
    const booked = { ...plan, booked: 'Orlando', ideas: [{ ...flyIdea, booked: true, watch: 'w1' }] };
    const html = renderToStaticMarkup(<BreakCard plan={booked} today="2027-01-01" pricesOn onAddFor={() => undefined} onUndo={() => undefined} />);
    expect(html).toContain('Orlando<span');
    expect(html).toContain('no more price checks for this break');
    expect(html).toContain('>Booked<');
    expect(html).toContain('Resume price checks');
    expect(html).not.toContain('Best time to book');
  });
  it('shows a booked trip: code, flights, reminders, forecast, calendar', () => {
    const trip: BookedTrip = {
      id: 'jetblue:qzx7rt', code: 'QZX7RT', airline: 'JetBlue', status: 'booked', source: 'mail', received: '2027-01-05T09:00',
      place: 'Orlando', break_key: 'spring:2027-04-10', note: '', start: '2027-04-10T08:15:00', end: '2027-04-16T16:10:00', destination: 'MCO',
      legs: [
        [{ airline: 'JetBlue', number: 'B6 1203', origin: 'EWR', dest: 'MCO', depart: '2027-04-10T08:15', arrive: '2027-04-10T11:00' }],
        [{ airline: 'JetBlue', number: 'B6 1204', origin: 'MCO', dest: 'EWR', depart: '2027-04-16T13:30', arrive: '2027-04-16T16:10' }],
      ],
      reminders: [
        { kind: 'checkin', at: '2027-04-09T08:15', text: 'Online check-in opens', past: false },
        { kind: 'leave', at: '2027-04-10T05:30', text: 'Leave for EWR by 5:30 AM: B6 1203 departs 8:15 AM (2 hours early for a domestic flight, plus a 45-minute drive).', past: false },
      ],
      forecast: ['Sat Apr 10: high 84°F, low 68°F, sunny'],
    };
    const html = renderToStaticMarkup(<TripCard trip={trip} busy={false} onCalendar={async () => 2} onRemove={() => undefined} />);
    expect(html).toContain('Orlando · JetBlue');
    expect(html).toContain('QZX7RT');
    expect(html).toContain('Out · Sat, Apr 10');
    expect(html).toContain('Back · Fri, Apr 16');
    expect(html).toContain('EWR 8:15 AM → MCO 11:00 AM');
    expect(html).toContain('Check-in opens Fri, Apr 9, 8:15 AM');
    expect(html).toContain('Leave by 5:30 AM');
    expect(html).toContain('Forecast at MCO');
    expect(html).toContain('high 84°F');
    expect(html).toContain('Add to calendar');
    expect(html).toContain('Read from JetBlue&#x27;s email on your Mac.');
    const cancelled = renderToStaticMarkup(<TripCard trip={{ ...trip, status: 'cancelled?' }} busy={false} onCalendar={async () => 0} onRemove={() => undefined} />);
    expect(cancelled).toContain('Cancellation email');
  });
  it('offers other dates inside the break and shows what each saves', () => {
    const tryHtml = renderToStaticMarkup(<ul><IdeaRow idea={{ ...flyIdea, watch: 'w1' }} pricesOn onTryDates={() => undefined} onUseDates={() => undefined} /></ul>);
    expect(tryHtml).toContain('Try other dates');
    expect(tryHtml).toContain('(up to 4 searches)');
    const html = renderToStaticMarkup(<DateOptions busy={false} onUse={() => undefined} options={[
      { depart: '2027-04-10', return: '2027-04-16', days: 7, price: 1446, airline: 'JetBlue', stops: 0, cheaper: null, error: '', checked_at: '', current: true, default: true },
      { depart: '2027-04-11', return: '2027-04-17', days: 7, price: 1290, airline: 'JetBlue', stops: 0, cheaper: null, error: '', checked_at: '', current: false, default: false },
      { depart: '2027-04-12', return: '2027-04-18', days: 7, price: 1510, airline: 'United', stops: 0, cheaper: null, error: '', checked_at: '', current: false, default: false },
    ]} />);
    expect(html).toContain('Other dates inside the break');
    expect(html).toContain('Sun, Apr 11 – Sat, Apr 17');
    expect(html).toContain('$156 less');
    expect(html).toContain('$64 more');
    expect(html).toContain('Watching');
    expect(html).toContain('Watch these');
  });
  it('compares miles with cash for United and American', () => {
    const base = { seats: 3, taxes_each: 5.6, noted_at: '', cash_stops: 0 };
    const html = renderToStaticMarkup(<MilesBox busy={false} onNote={() => undefined} rows={[
      { ...base, airline: 'United', program: 'MileagePlus', key: 'united', link: 'https://www.united.com/x', miles_each: 25000, miles: 75000, taxes: 16.8, cash: 1050, cents: 1.38, verdict: 'miles' },
      { ...base, airline: 'American', program: 'AAdvantage', key: 'american', link: 'https://www.aa.com/x', miles_each: null, taxes_each: null, miles: null, taxes: null, cash: 980, cents: null, verdict: '' },
    ]} />);
    expect(html).toContain('Pay with miles?');
    expect(html).toContain('75,000 miles');
    expect(html).toContain('1.4¢ a mile');
    expect(html).toContain('Use miles');
    expect(html).toContain('Search AAdvantage awards');
    expect(html).toContain('Note the miles price');
  });

  it('shows your own dates on a trip card', () => {
    const html = renderToStaticMarkup(<BreakCard plan={{
      key: 'trip:las vegas:2027-03-11', name: 'Las Vegas trip', kind: 'trip:las vegas', start: '2027-03-11', end: '2027-03-17', days: 7,
      estimated: false, days_away: 66, now: false, book_from: '2027-01-10', book_by: '2027-02-18', ideas: [], trip: true, preferred: ['2027-03-12', '2027-03-16'],
    }} today="2027-01-04" pricesOn onAddFor={() => undefined} />);
    expect(html).toContain('Your dates: ');
    expect(html).toContain('Mar 12');
  });
  it('offers a price check now on a watched trip', () => {
    const html = renderToStaticMarkup(<ul><IdeaRow idea={{ ...flyIdea, watch: 'w1' }} pricesOn onCheck={() => undefined} /></ul>);
    expect(html).toContain('Check price now');
    expect(html).toContain('(1 search)');
    const off = renderToStaticMarkup(<ul><IdeaRow idea={{ ...flyIdea, watch: 'w1' }} pricesOn={false} onCheck={() => undefined} /></ul>);
    expect(off).not.toContain('Check price now');
  });
  it('a booked break says so instead of asking for wishlist places', () => {
    const html = renderToStaticMarkup(<BreakCard plan={{
      key: 'february:2027-02-13', name: "Presidents' Day", kind: 'february', start: '2027-02-13', end: '2027-02-16', days: 4,
      estimated: false, days_away: 40, now: false, book_from: '2026-12-15', book_by: '2027-01-14', ideas: [], booked: 'Las Vegas',
    }} today="2027-01-04" pricesOn onAddFor={() => undefined} onSetBooked={() => undefined} />);
    expect(html).toContain('Booked');
    expect(html).toContain('Las Vegas');
    expect(html).toContain('no more price checks for this break');
    expect(html).not.toContain('Nothing on your wishlist');
    expect(html).toContain('Undo');
  });
});

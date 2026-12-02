import { NotebookPen, BellRing, Sunrise } from 'lucide-react';
import { useNavigate } from 'react-router';

/** Put text into the chat box (InputArea listens for this). */
export function prefillChat(text: string) {
  window.dispatchEvent(new CustomEvent('shield-prefill', { detail: text }));
}

const ASSISTANTS = [
  {
    icon: Sunrise,
    title: 'Daily briefing',
    blurb: 'Calendar, birthdays and important mail, read to you at 9:10.',
    examples: ["What's on my calendar today?", 'Any important email this morning?'],
    page: '/briefing',
  },
  {
    icon: NotebookPen,
    title: 'Notes',
    blurb: 'Jot things down by text or voice; search them later.',
    examples: ['Note: call the plumber about the leak', 'What did I note about the plumber?'],
    page: '/notes',
  },
  {
    icon: BellRing,
    title: 'Reminders',
    blurb: 'Apple Reminders, set after you approve them.',
    examples: ['Remind me to call mum tomorrow at 6pm', 'Remind me in 20 minutes to check the oven'],
    page: '/actions',
  },
];

export function AssistantCards() {
  const navigate = useNavigate();
  return (
    <div className="grid gap-3 w-full max-w-2xl mt-2" style={{ gridTemplateColumns: 'repeat(auto-fit, minmax(190px, 1fr))' }}>
      {ASSISTANTS.map(({ icon: Icon, title, blurb, examples, page }) => (
        <div
          key={title}
          className="rounded-xl p-3 flex flex-col gap-2"
          style={{ background: 'var(--color-bg-secondary)', border: '1px solid var(--color-border)' }}
        >
          <button className="flex items-center gap-2 text-left cursor-pointer" onClick={() => navigate(page)}>
            <Icon size={16} style={{ color: 'var(--color-accent)' }} />
            <span className="text-sm font-semibold" style={{ color: 'var(--color-text)' }}>{title}</span>
          </button>
          <p className="text-xs" style={{ color: 'var(--color-text-secondary)' }}>{blurb}</p>
          <div className="flex flex-col gap-1.5 mt-auto">
            {examples.map((example) => (
              <button
                key={example}
                onClick={() => prefillChat(example)}
                className="text-left text-xs rounded-lg px-2.5 py-1.5 cursor-pointer"
                style={{ background: 'var(--color-bg-tertiary)', color: 'var(--color-text)' }}
              >
                “{example}”
              </button>
            ))}
          </div>
        </div>
      ))}
    </div>
  );
}

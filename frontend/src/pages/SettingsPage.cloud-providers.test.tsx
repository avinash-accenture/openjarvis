import { renderToStaticMarkup } from 'react-dom/server';
import { describe, expect, it, vi } from 'vitest';

describe('SHIELD settings', () => {
  it('offers no cloud provider keys (inference stays on the Mac)', async () => {
    vi.stubGlobal('localStorage', { getItem: () => null });
    vi.stubGlobal('window', { __TAURI_INTERNALS__: {} });
    const { SettingsPage } = await import('./SettingsPage');
    const html = renderToStaticMarkup(<SettingsPage />);

    expect(html).not.toMatch(/API key"[^>]*placeholder="[^"]*(Cloud|OpenAI|Anthropic)/);
    expect(html).not.toContain('Atlas Cloud');
    expect(html).toContain('Speech');
    vi.unstubAllGlobals();
  });
});

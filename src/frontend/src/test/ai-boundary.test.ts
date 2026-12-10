import { describe, expect, it } from 'vitest';

const sources = import.meta.glob('../**/*.{ts,tsx}', {
  eager: true,
  query: '?raw',
  import: 'default',
}) as Record<string, string>;

describe('Phase 1 AI boundary', () => {
  it('contains no AI ON string in application source', () => {
    const appSources = Object.entries(sources).filter(
      ([path]) =>
        !path.includes('/test/') &&
        !/\.(test|spec)\.tsx?$/.test(path),
    );

    const offenders = appSources
      .filter(([, content]) => /\bAI ON\b/.test(content))
      .map(([path]) => path);

    expect(offenders).toEqual([]);
  });

  it('hard-codes the AI OFF badge', () => {
    const badgeSource = sources['../components/ui/ModeBadges.tsx'];
    expect(badgeSource).toContain('AI OFF');
  });

  it('never imports an AI provider SDK or contacts a provider host', () => {
    const appSources = Object.entries(sources).filter(
      ([path]) =>
        !path.includes('/test/') &&
        !/\.(test|spec)\.tsx?$/.test(path),
    );

    const forbidden = [
      'google-genai',
      'generativelanguage.googleapis.com',
      'gemini',
      'openai',
      'anthropic',
    ];
    const offenders = appSources
      .filter(([, content]) =>
        forbidden.some((token) => content.toLowerCase().includes(token)),
      )
      .map(([path]) => path);

    expect(offenders).toEqual([]);
  });
});

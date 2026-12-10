import { writeFileSync } from 'node:fs';
import type { Locator, Page } from '@playwright/test';

interface SubtitleCue {
  index: number;
  startMs: number;
  endMs: number;
  chapter: string;
  text: string;
}

const OVERLAY_ROOT_ID = 'demo-subtitle-overlay';
const OVERLAY_CHAPTER_ID = 'demo-subtitle-chapter';
const OVERLAY_TEXT_ID = 'demo-subtitle-text';
const OVERLAY_STYLE_ID = 'demo-subtitle-style';

/**
 * Installs a persistent bottom-center subtitle bar and focus-ring helper across
 * every navigation in this page context. No audio or voice is used.
 */
export async function installSubtitleOverlay(page: Page): Promise<void> {
  await page.addInitScript(
    ({ rootId, chapterId, textId, styleId }) => {
      const state = {
        chapter: '',
        text: '',
        visible: false,
      };
      (window as unknown as { __demoSubtitles?: typeof state }).__demoSubtitles = state;

      function ensureMount() {
        if (!document.head || !document.body) return;

        if (!document.getElementById(styleId)) {
          const style = document.createElement('style');
          style.id = styleId;
          style.textContent = `
            #${rootId} {
              position: fixed;
              left: 50%;
              bottom: 18px;
              transform: translateX(-50%) translateY(6px);
              z-index: 2147483647;
              pointer-events: none;
              max-width: min(940px, 88vw);
              width: max-content;
              padding: 11px 20px 13px;
              border-radius: 12px;
              background: rgba(15, 23, 42, 0.90);
              border: 1px solid rgba(255, 255, 255, 0.16);
              box-shadow: 0 12px 32px rgba(2, 6, 23, 0.45);
              backdrop-filter: blur(8px);
              -webkit-backdrop-filter: blur(8px);
              text-align: center;
              font-family: ui-sans-serif, system-ui, -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
              opacity: 0;
              transition: opacity 180ms ease, transform 180ms ease;
            }
            #${rootId}[data-visible="true"] {
              opacity: 1;
              transform: translateX(-50%) translateY(0);
            }
            #${chapterId} {
              display: block;
              margin-bottom: 3px;
              font-size: 11px;
              font-weight: 700;
              letter-spacing: 0.12em;
              text-transform: uppercase;
              color: #fbbf24;
            }
            #${textId} {
              display: block;
              margin: 0;
              font-size: 18px;
              font-weight: 500;
              line-height: 1.38;
              color: #f8fafc;
              text-shadow: 0 1px 2px rgba(0, 0, 0, 0.45);
            }
            .demo-focus-ring {
              outline: 3px solid #f59e0b !important;
              outline-offset: 3px !important;
              border-radius: 6px !important;
              box-shadow: 0 0 0 6px rgba(245, 158, 11, 0.22) !important;
              transition: box-shadow 180ms ease, outline-color 180ms ease !important;
            }
          `;
          document.head.appendChild(style);
        }

        let root = document.getElementById(rootId);
        if (!root) {
          root = document.createElement('div');
          root.id = rootId;
          root.setAttribute('aria-live', 'off');
          const chapterEl = document.createElement('span');
          chapterEl.id = chapterId;
          const textEl = document.createElement('p');
          textEl.id = textId;
          root.appendChild(chapterEl);
          root.appendChild(textEl);
          document.body.appendChild(root);
        }

        const chapterEl = document.getElementById(chapterId);
        const textEl = document.getElementById(textId);
        if (chapterEl) {
          chapterEl.textContent = state.chapter;
          chapterEl.style.display = state.chapter ? 'block' : 'none';
        }
        if (textEl) {
          textEl.textContent = state.text;
        }
        root.setAttribute('data-visible', state.visible ? 'true' : 'false');
      }

      if (document.readyState === 'loading') {
        document.addEventListener('DOMContentLoaded', ensureMount, { once: true });
      } else {
        ensureMount();
      }

      (window as unknown as {
        __setDemoSubtitle?: (chapter: string, text: string, visible: boolean) => void;
      }).__setDemoSubtitle = (chapter: string, text: string, visible: boolean) => {
        state.chapter = chapter;
        state.text = text;
        state.visible = visible;
        ensureMount();
      };
    },
    {
      rootId: OVERLAY_ROOT_ID,
      chapterId: OVERLAY_CHAPTER_ID,
      textId: OVERLAY_TEXT_ID,
      styleId: OVERLAY_STYLE_ID,
    },
  );
}

function formatSrtTime(ms: number): string {
  const clamped = Math.max(0, Math.round(ms));
  const hours = Math.floor(clamped / 3_600_000);
  const minutes = Math.floor((clamped % 3_600_000) / 60_000);
  const seconds = Math.floor((clamped % 60_000) / 1000);
  const millis = clamped % 1000;
  return (
    String(hours).padStart(2, '0') +
    ':' +
    String(minutes).padStart(2, '0') +
    ':' +
    String(seconds).padStart(2, '0') +
    ',' +
    String(millis).padStart(3, '0')
  );
}

export function readingDurationMs(text: string): number {
  return Math.min(4600, Math.max(2500, Math.round(text.length * 42 + 950)));
}

export class DemoDirector {
  private readonly startedAt = Date.now();
  private readonly cues: SubtitleCue[] = [];
  private activeCueStartMs: number | null = null;
  private activeChapter = '';
  private activeText = '';

  constructor(private readonly page: Page) {}

  private closeActiveCue(): void {
    if (this.activeCueStartMs === null || !this.activeText) return;
    const endMs = Date.now() - this.startedAt;
    if (endMs > this.activeCueStartMs) {
      this.cues.push({
        index: this.cues.length + 1,
        startMs: this.activeCueStartMs,
        endMs,
        chapter: this.activeChapter,
        text: this.activeText,
      });
    }
    this.activeCueStartMs = null;
    this.activeText = '';
  }

  async show(chapter: string, text: string): Promise<void> {
    this.closeActiveCue();
    this.activeCueStartMs = Date.now() - this.startedAt;
    this.activeChapter = chapter;
    this.activeText = text;
    await this.page.evaluate(
      ({ nextChapter, nextText }) => {
        const setter = (
          window as unknown as {
            __setDemoSubtitle?: (c: string, t: string, v: boolean) => void;
          }
        ).__setDemoSubtitle;
        setter?.(nextChapter, nextText, true);
      },
      { nextChapter: chapter, nextText: text },
    );
  }

  /**
   * Re-applies the active subtitle text after a full page reload/navigation
   * without splitting the SRT cue timing.
   */
  async rehydrate(): Promise<void> {
    if (!this.activeText) return;
    await this.page.evaluate(
      ({ nextChapter, nextText }) => {
        const setter = (
          window as unknown as {
            __setDemoSubtitle?: (c: string, t: string, v: boolean) => void;
          }
        ).__setDemoSubtitle;
        setter?.(nextChapter, nextText, true);
      },
      { nextChapter: this.activeChapter, nextText: this.activeText },
    );
  }

  async say(chapter: string, text: string, holdMs = readingDurationMs(text)): Promise<void> {
    await this.show(chapter, text);
    await this.page.waitForTimeout(holdMs);
  }

  async clear(): Promise<void> {
    this.closeActiveCue();
    await this.page.evaluate(() => {
      const setter = (
        window as unknown as {
          __setDemoSubtitle?: (c: string, t: string, v: boolean) => void;
        }
      ).__setDemoSubtitle;
      setter?.('', '', false);
    });
  }

  async scrollTo(locator: Locator, settleMs = 450): Promise<void> {
    await locator.evaluate((el) => {
      el.scrollIntoView({ behavior: 'smooth', block: 'center', inline: 'nearest' });
    });
    await this.page.waitForTimeout(settleMs);
  }

  async highlight(locator: Locator, durationMs = 1400): Promise<void> {
    await locator.evaluate((el) => el.classList.add('demo-focus-ring'));
    await this.page.waitForTimeout(durationMs);
    await locator
      .evaluate((el) => el.classList.remove('demo-focus-ring'))
      .catch(() => undefined);
  }

  async typeSmooth(locator: Locator, value: string, delay = 20): Promise<void> {
    await locator.click();
    await locator.fill('');
    await locator.pressSequentially(value, { delay });
  }

  writeSrt(filePath: string): void {
    this.closeActiveCue();
    const lines = this.cues.map(
      (cue) =>
        `${cue.index}\n${formatSrtTime(cue.startMs)} --> ${formatSrtTime(cue.endMs)}\n[${cue.chapter}] ${cue.text}\n`,
    );
    writeFileSync(filePath, lines.join('\n'), 'utf8');
  }
}

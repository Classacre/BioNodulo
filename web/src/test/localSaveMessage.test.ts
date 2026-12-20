// The message shown when the browser refuses to store the workflows: its
// peek shows three lines, so the step that keeps the person's work comes first.
import { describe, expect, it } from 'vitest';
import en from '../i18n/locales/en';
import es from '../i18n/locales/es';

// How many characters of the message the peek shows in its three lines,
// measured in the browser at 1024 x 700 (the peek's message is 320 px wide):
// 175 in English, 168 in Spanish. The smaller, less 10 %.
const FIRST_SENTENCE_MAX = 151;

const firstSentence = (text: string) => text.match(/^.*?[.!?](?=\s|$)/s)?.[0] ?? text;

describe('the message when the browser refuses to store the workflows', () => {
  for (const [language, strings] of [['en', en], ['es', es]] as const) {
    const message = strings.localSave.failedMessage;

    it(`starts with what keeps the work, inside the peek's three lines (${language})`, () => {
      const first = firstSentence(message);
      expect(first).toContain('Ctrl+S');
      expect(first.length).toBeLessThanOrEqual(FIRST_SENTENCE_MAX);
    });

    it(`still says that Recently closed makes room (${language})`, () => {
      const recentlyClosed = strings.commandPalette.commands.tabs.recentlyClosed.replace(/…$/, '');
      expect(message).toContain(recentlyClosed);
    });
  }
});

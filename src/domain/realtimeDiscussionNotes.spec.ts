import { describe, expect, it } from 'vitest';
import {
  composePlainText,
  explainAddDiscussionNoteDenied,
  formatSessionWallClock,
  hasComposableText,
} from './realtimeDiscussionNotes';

describe('formatSessionWallClock', () => {
  it('formats zero pad and hours', () => {
    expect(formatSessionWallClock(0)).toBe('00:00:00');
    expect(formatSessionWallClock(59_000)).toBe('00:00:59');
    expect(formatSessionWallClock(3_661_000)).toBe('01:01:01');
  });

  it('floors fractional seconds', () => {
    expect(formatSessionWallClock(1999)).toBe('00:00:01');
  });
});

describe('composePlainText', () => {
  it('strips tags and squeezes whitespace', () => {
    expect(composePlainText('<p>Hello <strong>world</strong>.</p>')).toBe('Hello world.');
  });
});

describe('explainAddDiscussionNoteDenied', () => {
  it('blocks when idle', () => {
    expect(explainAddDiscussionNoteDenied({ discussionLive: false, html: '<p>x</p>' })).toBe(
      'not_recording',
    );
  });

  it('blocks when editor empty-ish', () => {
    expect(
      explainAddDiscussionNoteDenied({
        discussionLive: true,
        html: '<p></p>',
      }),
    ).toBe('empty_compose');
    expect(hasComposableText('<p>\n\t</p>')).toBe(false);
  });

  it('allows when session live + text', () => {
    expect(
      explainAddDiscussionNoteDenied({
        discussionLive: true,
        html: '<p>alpha</p>',
      }),
    ).toBeNull();
  });
});

import { act, render } from '@testing-library/react';
import { useRef } from 'react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import {
  isSafari,
  SCROLL_RESYNC_DELAY_MS,
  useSafariScrollResync,
} from '../hooks/useSafariScrollResync';

const SAFARI =
  'Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/26.2 Safari/605.1.15';
const CHROME =
  'Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/149.0.0.0 Safari/537.36';
const EDGE = CHROME + ' Edg/149.0.0.0';
const FIREFOX_IOS =
  'Mozilla/5.0 (iPhone; CPU iPhone OS 18_0 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) FxiOS/140.0 Mobile/15E148 Safari/605.1.15';

describe('isSafari', () => {
  it('recognises Safari only', () => {
    expect(isSafari(SAFARI)).toBe(true);
    expect(isSafari(CHROME)).toBe(false);
    expect(isSafari(EDGE)).toBe(false);
    expect(isSafari(FIREFOX_IOS)).toBe(false);
    expect(isSafari('')).toBe(false);
  });
});

describe('useSafariScrollResync', () => {
  let el: HTMLDivElement;
  let writes: number[];

  function Harness({ enabled }: { enabled: boolean }) {
    const ref = useRef<HTMLDivElement>(null);
    useSafariScrollResync(ref, enabled);
    return <div ref={ref} data-testid="list" />;
  }

  function mount(enabled: boolean) {
    const view = render(<Harness enabled={enabled} />);
    el = view.getByTestId('list') as HTMLDivElement;
    let top = 100;
    writes = [];
    Object.defineProperty(el, 'scrollTop', {
      configurable: true,
      get: () => top,
      set: (v: number) => {
        top = v;
        writes.push(v);
      },
    });
    return view;
  }

  beforeEach(() => {
    vi.useFakeTimers();
  });
  afterEach(() => {
    vi.useRealTimers();
  });

  it('nudges the scroll position and back when the window becomes active', () => {
    mount(true);
    act(() => {
      window.dispatchEvent(new Event('focus'));
    });
    expect(writes).toEqual([99, 100]);
    expect(el.style.willChange).toBe('transform');
    act(() => {
      vi.advanceTimersByTime(50);
    });
    expect(el.style.willChange).toBe('');
  });

  it('re-syncs once scrolling has stopped, not on every scroll event', () => {
    mount(true);
    act(() => {
      el.scrollTop = 120;
      el.dispatchEvent(new Event('scroll'));
      vi.advanceTimersByTime(SCROLL_RESYNC_DELAY_MS - 50);
      el.scrollTop = 140;
      el.dispatchEvent(new Event('scroll'));
    });
    writes = [];
    act(() => {
      vi.advanceTimersByTime(SCROLL_RESYNC_DELAY_MS - 1);
    });
    expect(writes).toEqual([]);
    act(() => {
      vi.advanceTimersByTime(1);
    });
    expect(writes).toEqual([139, 140]);
  });

  it('does not re-sync again for the scroll event its own nudge causes', () => {
    mount(true);
    act(() => {
      window.dispatchEvent(new Event('focus'));
    });
    writes = [];
    act(() => {
      el.dispatchEvent(new Event('scroll'));
      vi.advanceTimersByTime(SCROLL_RESYNC_DELAY_MS * 2);
    });
    expect(writes).toEqual([]);
  });

  it('nudges down at the top of the list', () => {
    mount(true);
    el.scrollTop = 0;
    writes = [];
    act(() => {
      window.dispatchEvent(new Event('focus'));
    });
    expect(writes).toEqual([1, 0]);
  });

  it('does nothing outside Safari', () => {
    mount(false);
    act(() => {
      window.dispatchEvent(new Event('focus'));
      el.scrollTop = 150;
      el.dispatchEvent(new Event('scroll'));
      vi.advanceTimersByTime(SCROLL_RESYNC_DELAY_MS * 2);
    });
    expect(writes).toEqual([150]);
    expect(el.style.willChange).toBe('');
  });

  it('stops listening when unmounted', () => {
    const view = mount(true);
    view.unmount();
    writes = [];
    window.dispatchEvent(new Event('focus'));
    expect(writes).toEqual([]);
  });
});

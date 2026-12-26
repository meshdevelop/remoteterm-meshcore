import { useEffect, type RefObject } from 'react';

/** Desktop or mobile Safari (WebKit without Chrome, Edge or Firefox in the user agent). */
export function isSafari(
  ua: string = typeof navigator !== 'undefined' ? navigator.userAgent : ''
): boolean {
  return /Safari/i.test(ua) && !/Chrome|Chromium|CriOS|Edg|Firefox|FxiOS|Android/i.test(ua);
}

/** Quiet time after the last scroll event before re-syncing (momentum scrolling keeps firing). */
export const SCROLL_RESYNC_DELAY_MS = 250;

/**
 * Safari workaround: in a scroll area, Safari can draw the content a few pixels away from
 * where it hit-tests it (the hover highlight lands rows away from the pointer), and the
 * offset grows with scrolling, typing elsewhere and switching windows until a reload.
 *
 * To snap the drawing back, the scroll position is moved by a pixel and back, and the
 * area is put on its own compositing layer for one frame, which makes Safari rebuild it:
 * when the window becomes active or visible again, and once scrolling has stopped.
 * Does nothing in other browsers.
 */
export function useSafariScrollResync(
  ref: RefObject<HTMLElement | null>,
  enabled: boolean = isSafari()
): void {
  useEffect(() => {
    const el = ref.current;
    if (!enabled || !el) return;

    let frame = 0;
    let timer: ReturnType<typeof setTimeout> | undefined;
    // Scroll position after the last re-sync: a scroll event that ends there came from
    // the re-sync itself, not from the user, and must not schedule another one.
    let syncedTop: number | null = null;

    const resync = () => {
      const top = el.scrollTop;
      syncedTop = top;
      el.scrollTop = top > 0 ? top - 1 : top + 1;
      el.scrollTop = top;
      el.style.willChange = 'transform';
      cancelAnimationFrame(frame);
      frame = requestAnimationFrame(() => {
        el.style.willChange = '';
      });
    };

    const onScroll = () => {
      if (el.scrollTop === syncedTop) return;
      syncedTop = null;
      clearTimeout(timer);
      timer = setTimeout(resync, SCROLL_RESYNC_DELAY_MS);
    };
    const onVisible = () => {
      if (document.visibilityState === 'visible') resync();
    };

    el.addEventListener('scroll', onScroll, { passive: true });
    window.addEventListener('focus', resync);
    document.addEventListener('visibilitychange', onVisible);
    return () => {
      el.removeEventListener('scroll', onScroll);
      window.removeEventListener('focus', resync);
      document.removeEventListener('visibilitychange', onVisible);
      clearTimeout(timer);
      cancelAnimationFrame(frame);
      el.style.willChange = '';
    };
  }, [ref, enabled]);
}

// SPDX-License-Identifier: AGPL-3.0-only
// Copyright 2026-present the Unsloth AI Inc. team. All rights reserved. See /studio/LICENSE.AGPL-3.0

/** Viewport geometry/focus only. No transcript copies or inferred unread counts. */
interface Anchor {
  key: string;
  top: number;
}
export interface ReadingState {
  away: boolean;
  newActivity: boolean;
}
const BOTTOM_SLOP = 48;
const UPWARD_KEYS = ["ArrowUp", "PageUp", "Home"];
/** Bounded live content (a streaming thought) whose tail follows with the transcript. */
const TAIL = "[data-reading-tail]";

export function atTranscriptBottom(
  viewport: Pick<HTMLElement, "scrollHeight" | "scrollTop" | "clientHeight">,
) {
  return (
    viewport.scrollHeight - viewport.scrollTop - viewport.clientHeight <=
    BOTTOM_SLOP
  );
}

export function createTranscriptReader(
  viewport: HTMLElement,
  content: HTMLElement,
  changed: (state: ReadingState) => void,
) {
  let following = true;
  let historicalWindow = false;
  let newActivity = false;
  let activityVersion: number | null = null;
  let anchors: Anchor[] = [];
  let scrollTop = viewport.scrollTop;
  let lastTop = viewport.scrollTop;
  const tailTops = new WeakMap<Element, number>();
  let writtenTop: number | null = null;
  let readerScrollIntent = false;
  let focusKey: string | null = null;
  let lostFocus: Element | null = null;
  let restoringFocus = false;
  let frame = 0;
  let disposed = false;

  function elements() {
    const result = new Map<string, HTMLElement>();
    for (const row of content.querySelectorAll<HTMLElement>(
      "[data-reading-key]",
    )) {
      const key = row.dataset.readingKey;
      if (!key) continue;
      result.set(key, row);
      for (const [index, node] of Array.from(
        row.querySelectorAll<HTMLElement>(
          "summary, pre[tabindex], [data-reading-control]",
        ),
      ).entries()) {
        const owner =
          node.closest<HTMLElement>("[data-reading-owner]")?.dataset
            .readingOwner ?? "message";
        const path =
          node.closest<HTMLElement>("[data-path]")?.dataset.path ?? "";
        const identity =
          node.getAttribute("aria-label") ??
          node.dataset.readingControl ??
          (path || (owner !== "message" ? "control" : index));
        result.set(`${key}/${owner}/${path}/${node.tagName}:${identity}`, node);
      }
    }
    // Stable navigation controls may be outside a message row.
    for (const node of content.querySelectorAll<HTMLElement>(
      "[data-reading-control]",
    ))
      if (!node.closest("[data-reading-key]"))
        result.set(`navigation:${node.dataset.readingControl}`, node);
    return result;
  }
  const topOf = (element: HTMLElement) =>
    element.getBoundingClientRect().top - viewport.getBoundingClientRect().top;
  const emit = () => changed({ away: !following, newActivity });
  function forgetMovedFocus() {
    if (lostFocus?.isConnected && document.activeElement !== lostFocus) {
      focusKey = null;
      lostFocus = null;
    }
  }
  function capture(preferred?: HTMLElement, nodes = elements()) {
    forgetMovedFocus();
    if (!content.querySelector("[data-reading-key]")) return;
    const visible: Anchor[] = [];
    let preferredAnchor: Anchor | null = null;
    for (const [key, node] of nodes) {
      const top = topOf(node);
      if (node === preferred) preferredAnchor = { key, top };
      if (
        node.getClientRects().length &&
        top < viewport.clientHeight &&
        top + node.getBoundingClientRect().height > 0
      )
        visible.push({ key, top });
      if (node === document.activeElement) {
        focusKey = key;
        lostFocus = node;
      }
    }
    // Empty reconstruction must not erase the previous reading anchor/focus.
    if (visible.length) {
      const above = visible.filter((anchor) => anchor.top < 0);
      anchors = preferredAnchor
        ? [preferredAnchor, ...visible]
        : [...visible.filter((anchor) => anchor.top >= 0), ...above.reverse()];
      scrollTop = viewport.scrollTop;
    }
  }
  function write(top: number) {
    const next = Math.max(
      0,
      Math.min(top, viewport.scrollHeight - viewport.clientHeight),
    );
    // Assigning even the current offset interrupts WebKit's native scroll animation.
    if (Math.abs(next - viewport.scrollTop) < 1) return;
    viewport.scrollTop = next;
    writtenTop = viewport.scrollTop;
    lastTop = writtenTop;
  }
  function pinTails() {
    for (const tail of content.querySelectorAll<HTMLElement>(TAIL)) {
      tail.scrollTop = tail.scrollHeight;
      tailTops.set(tail, tail.scrollTop);
    }
  }
  function release() {
    if (!following) return;
    following = false;
    capture();
    emit();
  }
  /** Following only writes the bottom; it never needs the reading anchors. */
  function restore() {
    if (disposed || !content.querySelector("[data-reading-key]")) return;
    if (following) {
      write(viewport.scrollHeight);
      pinTails();
      restoreFocus();
      return;
    }
    const nodes = elements();
    const anchor = anchors.find((anchor) => nodes.has(anchor.key));
    const target = anchor ? nodes.get(anchor.key) : null;
    write(
      anchor && target
        ? viewport.scrollTop + topOf(target) - anchor.top
        : scrollTop,
    );
    // Controls and assistant-ui rows can commit separately. Removing an
    // exhausted paging control can temporarily clamp scrollTop before the
    // prepended rows mount; do not checkpoint that intermediate geometry.
    const anchorRestored =
      !anchor || !target || Math.abs(topOf(target) - anchor.top) < 1;
    restoreFocus(nodes);
    if (anchorRestored) capture(undefined, nodes);
  }
  // Restore only focus that was actually lost with its row, not focus the user
  // moved to the composer, picker, inspector, Settings or another control.
  function restoreFocus(nodes?: Map<string, HTMLElement>) {
    forgetMovedFocus();
    if (
      focusKey &&
      lostFocus &&
      !lostFocus.isConnected &&
      document.activeElement === document.body
    ) {
      const target = (nodes ?? elements()).get(focusKey) ?? viewport;
      restoringFocus = true;
      try {
        target.focus({ preventScroll: true });
      } finally {
        restoringFocus = false;
      }
      lostFocus = target;
    }
  }
  function schedule() {
    if (!frame)
      frame = requestAnimationFrame(() => {
        frame = 0;
        restore();
      });
  }
  function onScroll(event: Event) {
    if (event.target !== viewport) {
      onTailScroll(event.target);
      return;
    }
    const up = viewport.scrollTop < lastTop;
    lastTop = viewport.scrollTop;
    // Empty/temporarily short reconstruction causes browser scroll clamping,
    // not a reader request to resume bottom-follow or clear activity.
    const busy = viewport.getAttribute("aria-busy") === "true";
    if (
      !content.querySelector("[data-reading-key]") ||
      (busy && !readerScrollIntent)
    )
      return;
    if (writtenTop !== null && Math.abs(viewport.scrollTop - writtenTop) < 1) {
      writtenTop = null;
      return;
    }
    writtenTop = null;
    // Reader movement through retained busy content still updates anchors, but
    // temporary loading geometry can never admit following as a side effect.
    // Moving up within the bottom slop is still leaving it; only arriving
    // downward resumes following. Clamps without reader intent are not reading.
    following =
      !busy &&
      !historicalWindow &&
      atTranscriptBottom(viewport) &&
      !(up && readerScrollIntent);
    if (following) newActivity = false;
    capture();
    emit();
  }
  // Only reading up a live tail leaves following; other nested tool/diff
  // scrolling does not change main transcript intent.
  function onTailScroll(target: EventTarget | null) {
    if (!(target instanceof HTMLElement) || !target.matches(TAIL)) return;
    const prior = tailTops.get(target) ?? target.scrollTop;
    tailTops.set(target, target.scrollTop);
    if (readerScrollIntent && target.scrollTop < prior) release();
  }
  // Whether upward input leaves the transcript's tail: the nearest scroller that
  // takes it is a live tail or the transcript itself. Tool output or a diff that
  // can still scroll up, or does not chain at its top, keeps the input.
  function leavesTail(target: EventTarget | null) {
    for (
      let node = target instanceof Element ? target : null;
      node && node !== viewport;
      node = node.parentElement
    ) {
      if (node.scrollHeight <= node.clientHeight) continue;
      const style = getComputedStyle(node);
      if (!/auto|scroll/.test(style.overflowY)) continue;
      if (node.scrollTop > 0) return node.matches(TAIL);
      if (style.overscrollBehaviorY !== "auto") return false;
    }
    return viewport.scrollTop > 0;
  }
  function onClick(event: Event) {
    const target =
      event.target instanceof Element
        ? event.target.closest<HTMLElement>("summary, [data-reading-control]")
        : null;
    if (!target || !viewport.contains(target)) return;
    // Expanding/collapsing is a reading request, not a request to follow growth.
    following = false;
    capture(target);
    emit();
  }
  function onFocus(event: FocusEvent) {
    if (!restoringFocus && event.target instanceof HTMLElement)
      capture(event.target);
  }
  function onIntent(event: Event) {
    if (
      event instanceof KeyboardEvent &&
      (![
        "ArrowUp",
        "ArrowDown",
        "PageUp",
        "PageDown",
        "Home",
        "End",
        " ",
      ].includes(event.key) ||
        (event.target instanceof Element &&
          (event.target.closest("input, textarea, [contenteditable='true']") ||
            (event.key === " " && event.target.closest("button, summary")))))
    )
      return;
    if (
      event.type === "pointerdown" &&
      event.target !== viewport &&
      !(event.target instanceof Element && event.target.matches(TAIL))
    )
      return;
    // Explicit gestures remain reading intent even while a bounded page loads.
    writtenTop = null;
    readerScrollIntent = true;
    // Upward input, over a nested thought too, leaves the tail before its
    // scroll lands, so a restore in between cannot pull the reader back.
    const upward =
      (event instanceof WheelEvent && event.deltaY < 0) ||
      (event instanceof KeyboardEvent &&
        (UPWARD_KEYS.includes(event.key) ||
          (event.key === " " && event.shiftKey)));
    if (upward && leavesTail(event.target)) release();
  }
  function onScrollEnd() {
    readerScrollIntent = false;
  }
  // Capture: nested scroll events do not bubble.
  viewport.addEventListener("scroll", onScroll, true);
  viewport.addEventListener("click", onClick, true);
  viewport.addEventListener("focusin", onFocus);
  viewport.addEventListener("wheel", onIntent, { passive: true });
  viewport.addEventListener("touchstart", onIntent, { passive: true });
  viewport.addEventListener("keydown", onIntent);
  viewport.addEventListener("pointerdown", onIntent);
  viewport.addEventListener("scrollend", onScrollEnd, true);
  const mutations = new MutationObserver(schedule);
  mutations.observe(content, {
    childList: true,
    subtree: true,
    characterData: true,
    attributes: true,
    attributeFilter: ["open"],
  });
  // Folds and arrivals resize after animation callbacks. Pin the live tail
  // before paint, but keep reading-anchor work batched with other mutations.
  const sizes = new ResizeObserver(() => {
    if (following) restore();
    else schedule();
  });
  sizes.observe(content);
  sizes.observe(viewport);
  capture();
  return {
    get following() {
      return following;
    },
    restore,
    replaceAtEnd() {
      // Child history replaces a bounded page rather than prepending to it.
      following = false;
      anchors = [];
      const last = Array.from(
        content.querySelectorAll<HTMLElement>("[data-reading-key]"),
      ).at(-1);
      scrollTop = last
        ? viewport.scrollTop +
          topOf(last) +
          last.getBoundingClientRect().height -
          viewport.clientHeight
        : viewport.scrollHeight;
      restore();
      emit();
    },
    pause() {
      following = false;
      capture();
      emit();
    },
    activity(version: number, viewingEarlier = false) {
      historicalWindow = viewingEarlier;
      if (historicalWindow && following) {
        following = false;
        capture();
      }
      if (activityVersion !== null && version !== activityVersion && !following)
        newActivity = true;
      activityVersion = version;
      emit();
    },
    /** A gesture that ended at the live bottom resumes following where the
     * reader is, without moving focus the way Jump to latest does. */
    follow() {
      if (!atTranscriptBottom(viewport)) return;
      historicalWindow = false;
      following = true;
      newActivity = false;
      // Swapping in the latest rows can clamp upward; the finished gesture is not reading up.
      readerScrollIntent = false;
      emit();
      schedule();
    },
    jump() {
      historicalWindow = false;
      following = true;
      newActivity = false;
      write(viewport.scrollHeight);
      pinTails();
      viewport.focus({ preventScroll: true });
      capture();
      emit();
      schedule();
    },
    dispose() {
      disposed = true;
      if (frame) cancelAnimationFrame(frame);
      mutations.disconnect();
      sizes.disconnect();
      viewport.removeEventListener("scroll", onScroll, true);
      viewport.removeEventListener("click", onClick, true);
      viewport.removeEventListener("focusin", onFocus);
      viewport.removeEventListener("wheel", onIntent);
      viewport.removeEventListener("touchstart", onIntent);
      viewport.removeEventListener("keydown", onIntent);
      viewport.removeEventListener("pointerdown", onIntent);
      viewport.removeEventListener("scrollend", onScrollEnd, true);
    },
  };
}
export type TranscriptReader = ReturnType<typeof createTranscriptReader>;

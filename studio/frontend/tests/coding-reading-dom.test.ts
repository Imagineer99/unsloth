// SPDX-License-Identifier: AGPL-3.0-only
// Copyright 2026-present the Unsloth AI Inc. team. All rights reserved. See /studio/LICENSE.AGPL-3.0
import assert from "node:assert/strict";
import test from "node:test";
import { createTranscriptReader } from "../src/features/coding/transcript-reader.ts";

test("paging preserves prepend anchors and restores lost focus when a child window is replaced", () => {
  // Geometry-only reproduction of the Firefox oldest-page failure. The real
  // rendered reading workload separately checks browser layout, focus and paging.
  let viewport: GeometryNode;
  let content: GeometryNode;
  let rows: GeometryNode[] = [];
  let controls: GeometryNode[] = [];
  const listeners = new Map<string, EventListener>();
  class GeometryNode {
    isConnected = true;
    tagName = "DIV";
    clientHeight = 350;
    scrollHeight = 100000;
    private top = 0;
    offset: number;
    dataset: Record<string, string>;
    constructor(offset = 0, dataset: Record<string, string> = {}) {
      this.offset = offset;
      this.dataset = dataset;
    }
    get scrollTop() {
      return this.top;
    }
    set scrollTop(value: number) {
      this.top = Math.max(
        0,
        Math.min(this.scrollHeight - this.clientHeight, value),
      );
    }
    getBoundingClientRect() {
      return {
        top: this === viewport ? 0 : this.offset - viewport.scrollTop,
        height: 80,
      };
    }
    getClientRects() {
      return this.isConnected ? [this.getBoundingClientRect()] : [];
    }
    querySelector() {
      return rows[0] ?? null;
    }
    querySelectorAll(selector: string) {
      if (this !== content) return [];
      return selector === "[data-reading-key]" ? rows : controls;
    }
    closest() {
      return null;
    }
    getAttribute() {
      return null;
    }
    addEventListener(name: string, listener: EventListener) {
      listeners.set(name, listener);
    }
    removeEventListener(name: string) {
      listeners.delete(name);
    }
    focus() {
      documentState.activeElement = this;
      listeners.get("focusin")?.({ target: this } as unknown as Event);
    }
  }
  class GeometryObserver {
    observe() {}
    disconnect() {}
  }
  viewport = new GeometryNode();
  content = new GeometryNode();
  const body = new GeometryNode();
  const documentState = { body, activeElement: body };
  const prior = new Map<string, PropertyDescriptor | undefined>();
  for (const [name, value] of Object.entries({
    document: documentState,
    Element: GeometryNode,
    HTMLElement: GeometryNode,
    MutationObserver: GeometryObserver,
    ResizeObserver: GeometryObserver,
  })) {
    prior.set(name, Object.getOwnPropertyDescriptor(globalThis, name));
    Object.defineProperty(globalThis, name, {
      configurable: true,
      writable: true,
      value,
    });
  }
  let reader: ReturnType<typeof createTranscriptReader> | undefined;
  try {
    const retained = new GeometryNode(101, { readingKey: "entry-64" });
    const earlier = new GeometryNode(28, { readingControl: "earlier" });
    earlier.tagName = "BUTTON";
    rows = [retained];
    controls = [earlier];
    viewport.scrollTop = 11;
    reader = createTranscriptReader(
      viewport as unknown as HTMLElement,
      content as unknown as HTMLElement,
      () => {},
    );
    earlier.focus();
    reader.pause();
    assert.equal(retained.getBoundingClientRect().top, 90);

    // The surface removes exhausted navigation before assistant-ui commits its
    // new rows. Restoring the old anchor requires negative scrollTop at this
    // intermediate stage; the browser clamps it to zero and focus falls to body.
    controls = [];
    earlier.isConnected = false;
    documentState.activeElement = body;
    retained.offset = 42;
    reader.restore();
    assert.equal(viewport.scrollTop, 0);
    assert.equal(documentState.activeElement, viewport);

    rows = [new GeometryNode(42, { readingKey: "entry-0" }), retained];
    retained.offset = 5876.6666667;
    reader.restore();
    assert.ok(
      Math.abs(retained.getBoundingClientRect().top - 90) < 0.01,
      "Intermediate clamping or owned focus restoration replaced the original visual anchor",
    );
    assert.equal(documentState.activeElement, viewport);

    const retry = new GeometryNode(0, { readingControl: "retry-before" });
    retry.tagName = "BUTTON";
    controls = [retry];
    retry.focus();
    reader.pause();
    retry.isConnected = false;
    retained.isConnected = false;
    controls = [];
    documentState.activeElement = body;
    const replacement = new GeometryNode(2200, {
      readingKey: "older-child-entry",
    });
    rows = [replacement];
    viewport.scrollHeight = 2400;
    reader.replaceAtEnd();
    assert.equal(viewport.scrollTop, 1930);
    assert.equal(replacement.getBoundingClientRect().top, 270);
    assert.equal(reader.following, false);
    assert.equal(documentState.activeElement, viewport);
    replacement.offset += 40;
    viewport.scrollHeight += 40;
    reader.restore();
    assert.equal(replacement.getBoundingClientRect().top, 270);
  } finally {
    reader?.dispose();
    for (const [name, descriptor] of prior) {
      if (descriptor) Object.defineProperty(globalThis, name, descriptor);
      else Reflect.deleteProperty(globalThis, name);
    }
  }
});

test("a thumb released at the live bottom resumes following without taking focus", () => {
  let rows: Box[] = [];
  const listeners = new Map<string, (event: unknown) => void>();
  const frames: FrameRequestCallback[] = [];
  let resize!: () => void;
  class Box {
    isConnected = true;
    clientHeight = 500;
    scrollHeight = 3000;
    private top = 0;
    offset: number;
    dataset: Record<string, string>;
    constructor(offset = 0, dataset: Record<string, string> = {}) {
      this.offset = offset;
      this.dataset = dataset;
    }
    get scrollTop() {
      return this.top;
    }
    set scrollTop(value: number) {
      this.top = Math.max(
        0,
        Math.min(this.scrollHeight - this.clientHeight, value),
      );
    }
    getBoundingClientRect() {
      return {
        top: this === viewport ? 0 : this.offset - viewport.scrollTop,
        height: 80,
      };
    }
    getClientRects() {
      return [this.getBoundingClientRect()];
    }
    querySelector() {
      return rows[0] ?? null;
    }
    querySelectorAll(selector: string) {
      return this === content && selector === "[data-reading-key]" ? rows : [];
    }
    closest() {
      return null;
    }
    getAttribute() {
      return null;
    }
    matches() {
      return false;
    }
    addEventListener(name: string, listener: (event: unknown) => void) {
      listeners.set(name, listener);
    }
    removeEventListener(name: string) {
      listeners.delete(name);
    }
    focus() {
      documentState.activeElement = this;
    }
  }
  const viewport = new Box();
  const content = new Box();
  const composer = new Box();
  const documentState = { body: new Box(), activeElement: composer };
  const send = (type: string) =>
    listeners.get(type)?.({ type, target: viewport });
  const prior = new Map<string, PropertyDescriptor | undefined>();
  for (const [name, value] of Object.entries({
    document: documentState,
    Element: Box,
    HTMLElement: Box,
    KeyboardEvent: class {},
    WheelEvent: class {},
    MutationObserver: class {
      observe() {}
      disconnect() {}
    },
    ResizeObserver: class {
      constructor(callback: () => void) {
        resize = callback;
      }
      observe() {}
      disconnect() {}
    },
    requestAnimationFrame: (callback: FrameRequestCallback) =>
      frames.push(callback),
    cancelAnimationFrame: () => {},
  })) {
    prior.set(name, Object.getOwnPropertyDescriptor(globalThis, name));
    Object.defineProperty(globalThis, name, {
      configurable: true,
      writable: true,
      value,
    });
  }
  let reader: ReturnType<typeof createTranscriptReader> | undefined;
  try {
    rows = [new Box(2400, { readingKey: "last-saved" })];
    viewport.scrollTop = 1000;
    const away: boolean[] = [];
    reader = createTranscriptReader(
      viewport as unknown as HTMLElement,
      content as unknown as HTMLElement,
      (state) => away.push(state.away),
    );
    reader.activity(1, true);
    reader.follow();
    assert.equal(
      reader.following,
      false,
      "a release above the bottom keeps the paragraph",
    );

    send("pointerdown");
    viewport.scrollTop = 2500;
    send("scroll");
    assert.equal(
      reader.following,
      false,
      "the historical bottom is not the live bottom",
    );
    reader.follow();
    assert.equal(reader.following, true);
    assert.equal(away.at(-1), false);
    assert.equal(documentState.activeElement, composer);

    // Swapping the historical window for the latest rows clamps upward first.
    viewport.scrollHeight = 2800;
    viewport.scrollTop = 2500;
    send("scroll");
    assert.equal(reader.following, true);

    reader.activity(2, false);
    viewport.scrollHeight = 3200;
    for (const frame of frames.splice(0)) frame(0);
    assert.equal(viewport.scrollTop, 2700, "the next reply chunk is followed");

    // A tool row starts growing while reasoning folds. ResizeObserver runs
    // after animation callbacks, so deferring to the next frame loses a paint.
    viewport.scrollHeight += 11;
    resize();
    assert.equal(
      viewport.scrollHeight - viewport.scrollTop,
      viewport.clientHeight,
      "follow the resize before paint",
    );
    send("pointerdown");
    viewport.scrollTop -= 12;
    send("scroll");
    const readingTop = viewport.scrollTop;
    viewport.scrollHeight += 11;
    resize();
    assert.equal(viewport.scrollTop, readingTop, "leave a reader scrolling up alone");
    assert.equal(documentState.activeElement, composer);
  } finally {
    reader?.dispose();
    for (const [name, descriptor] of prior) {
      if (descriptor) Object.defineProperty(globalThis, name, descriptor);
      else Reflect.deleteProperty(globalThis, name);
    }
  }
});

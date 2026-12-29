// SPDX-License-Identifier: AGPL-3.0-only
// Copyright 2026-present the Unsloth AI Inc. team. All rights reserved. See /studio/LICENSE.AGPL-3.0

export type ProjectEntry = {
  name: string;
  path: string;
  kind: "file" | "directory" | "symlink" | "other";
};
export type DirectoryPage = {
  path: string;
  entries: ProjectEntry[];
  truncated: boolean;
};
export type SearchPage = { entries: ProjectEntry[]; truncated: boolean };
type FileMetadata = {
  path: string;
  size: number;
  revision: string;
  offset: number;
  next_offset: number | null;
};
export type FileDocument = FileMetadata &
  (
    | { kind: "text"; text: string }
    | { kind: "binary" | "unsupported"; text: null }
  );
export type ReadState<T> =
  | { phase: "loading" }
  | { phase: "ready"; value: T }
  | { phase: "failed"; message: string };
export type FilePosition = { offset: number; firstLine: number };
export type FileTab = {
  path: string;
  position: FilePosition;
  previous: FilePosition[];
  mode: "preview" | "source";
  revision?: string;
};
export interface ProjectFilesApi {
  directory(
    root: string,
    path: string,
    hidden: boolean,
    signal: AbortSignal,
  ): Promise<DirectoryPage>;
  search(
    root: string,
    query: string,
    hidden: boolean,
    signal: AbortSignal,
  ): Promise<SearchPage>;
  file(
    root: string,
    path: string,
    offset: number,
    revision: string | undefined,
    signal: AbortSignal,
  ): Promise<FileDocument>;
}
const message = (error: unknown) =>
  error instanceof Error ? error.message : "Could not read project files.";
const documentKey = (tab: FileTab) => `${tab.path}\0${tab.position.offset}`;
const MAX_CACHED_DOCUMENTS = 4;
type ProjectFilesState = {
  tabs: FileTab[];
  selected: string | null;
  expanded: Set<string>;
  directories: Map<string, ReadState<DirectoryPage>>;
  documents: Map<string, ReadState<FileDocument>>;
  query: string;
  search: ReadState<SearchPage> | null;
  hidden: boolean;
};
export function createProjectFiles(root: string, api: ProjectFilesApi) {
  let state: ProjectFilesState = {
    tabs: [],
    selected: null,
    expanded: new Set<string>([""]),
    directories: new Map<string, ReadState<DirectoryPage>>(),
    documents: new Map<string, ReadState<FileDocument>>(),
    query: "",
    search: null,
    hidden: false,
  };
  const listeners = new Set<() => void>();
  const directories = new Map<string, AbortController>();
  let reading: AbortController | null = null;
  let searching: AbortController | null = null;
  const update = (patch: Partial<typeof state>) => {
    state = { ...state, ...patch };
    for (const listener of listeners) listener();
  };
  const tab = () => state.tabs.find((item) => item.path === state.selected);
  const publishDocument = (key: string, value: ReadState<FileDocument>) => {
    const documents = new Map(state.documents);
    documents.delete(key);
    documents.set(key, value);
    while (documents.size > MAX_CACHED_DOCUMENTS) {
      const first = documents.keys().next().value;
      if (first === undefined) break;
      documents.delete(first);
    }
    update({ documents });
  };
  function cancelRequests() {
    reading?.abort();
    searching?.abort();
    for (const abort of directories.values()) abort.abort();
  }
  const restart = (item: FileTab): FileTab => ({
    ...item,
    position: { offset: 0, firstLine: 1 },
    previous: [],
    revision: undefined,
  });
  async function read(selected: FileTab, refresh = false) {
    reading?.abort();
    const key = documentKey(selected);
    if (!refresh && state.documents.get(key)?.phase === "ready") return true;
    const abort = new AbortController();
    reading = abort;
    publishDocument(key, { phase: "loading" });
    try {
      const value = await api.file(
        root,
        selected.path,
        selected.position.offset,
        selected.revision,
        abort.signal,
      );
      if (abort.signal.aborted) return;
      update({
        tabs: state.tabs.map((item) =>
          item.path === selected.path
            ? { ...item, revision: value.revision }
            : item,
        ),
      });
      publishDocument(key, { phase: "ready", value });
      return true;
    } catch (error) {
      if (!abort.signal.aborted)
        publishDocument(key, { phase: "failed", message: message(error) });
    }
  }
  const publishDirectory = (path: string, value: ReadState<DirectoryPage>) => {
    const cache = new Map(state.directories);
    cache.delete(path);
    cache.set(path, value);
    const expanded = new Set(state.expanded);
    while (cache.size > 64) {
      const oldest = [...cache.keys()].find(
        (key) => key !== "" && key !== path,
      );
      if (oldest === undefined) break;
      cache.delete(oldest);
      expanded.delete(oldest);
    }
    update({ directories: cache, expanded });
  };
  async function directory(path: string, refresh = false) {
    if (!refresh && state.directories.get(path)?.phase === "ready") return;
    directories.get(path)?.abort();
    const abort = new AbortController();
    directories.set(path, abort);
    publishDirectory(path, { phase: "loading" });
    try {
      const value = await api.directory(root, path, state.hidden, abort.signal);
      if (!abort.signal.aborted)
        publishDirectory(path, { phase: "ready", value });
    } catch (error) {
      if (!abort.signal.aborted)
        publishDirectory(path, { phase: "failed", message: message(error) });
    } finally {
      if (directories.get(path) === abort) directories.delete(path);
    }
  }
  async function search(query: string) {
    searching?.abort();
    update({ query, search: query ? { phase: "loading" } : null });
    if (!query) return;
    const abort = new AbortController();
    searching = abort;
    try {
      const value = await api.search(root, query, state.hidden, abort.signal);
      if (!abort.signal.aborted) update({ search: { phase: "ready", value } });
    } catch (error) {
      if (!abort.signal.aborted)
        update({ search: { phase: "failed", message: message(error) } });
    }
  }
  /** The selected tab and its section, once that section reads as text. */
  function shownText() {
    const selected = tab();
    const document = selected && state.documents.get(documentKey(selected));
    return selected &&
      document?.phase === "ready" &&
      document.value.kind === "text"
      ? { selected, value: document.value }
      : null;
  }
  async function next() {
    const shown = shownText();
    const offset = shown?.value.next_offset;
    if (!shown || offset == null) return;
    const { selected, value } = shown;
    const moved = {
      ...selected,
      previous: [...selected.previous, selected.position],
      position: {
        offset,
        firstLine:
          selected.position.firstLine + value.text.split("\n").length - 1,
      },
    };
    update({
      tabs: state.tabs.map((item) =>
        item.path === selected.path ? moved : item,
      ),
    });
    return read(moved);
  }
  /** Opens `path`, paging forward to the section that holds `line`. */
  async function open(path: string, line: number | null = null) {
    let selected = state.tabs.find((item) => item.path === path);
    if (!selected) {
      selected = {
        path,
        position: { offset: 0, firstLine: 1 },
        previous: [],
        mode: line === null ? "preview" : "source",
      };
      update({ tabs: [...state.tabs, selected], selected: path });
    } else if (line !== null) {
      // A link may point back into an earlier page, or into rendered Markdown.
      const tab = line < selected.position.firstLine ? restart(selected) : selected;
      const source: FileTab = { ...tab, mode: "source" };
      selected = source;
      update({
        tabs: state.tabs.map((item) => item.path === path ? source : item),
        selected: path,
      });
    } else update({ selected: path });
    // A cancelled read must not continue a line jump on a newer revision.
    if (!(await read(selected))) return;
    while (line !== null) {
      const shown = shownText();
      if (
        shown?.selected.path !== path ||
        shown.value.next_offset === null ||
        line < shown.selected.position.firstLine + shown.value.text.replace(/\n$/, "").split("\n").length
      )
        return;
      if (!(await next())) return;
    }
  }
  return {
    root,
    subscribe(listener: () => void) {
      listeners.add(listener);
      return () => listeners.delete(listener);
    },
    getSnapshot: () => state,
    directory,
    search,
    open,
    activeTab: tab,
    activeDocument: () => {
      const selected = tab();
      return selected ? state.documents.get(documentKey(selected)) : undefined;
    },
    retainTabs(paths: readonly string[]) {
      const keep = new Set(paths);
      const tabs = state.tabs.filter((item) => keep.has(item.path));
      if (tabs.length === state.tabs.length) return;
      const selected = state.selected && keep.has(state.selected) ? state.selected : null;
      if (!selected) reading?.abort();
      update({ tabs, selected });
    },
    setMode(mode: FileTab["mode"]) {
      update({
        tabs: state.tabs.map((item) =>
          item.path === state.selected ? { ...item, mode } : item,
        ),
      });
    },
    next,
    async previous() {
      const selected = tab();
      const position = selected?.previous.at(-1);
      if (!selected || !position) return;
      const next = {
        ...selected,
        position,
        previous: selected.previous.slice(0, -1),
      };
      update({
        tabs: state.tabs.map((item) =>
          item.path === selected.path ? next : item,
        ),
      });
      await read(next);
    },
    async refresh() {
      const selected = tab();
      if (!selected) return directory("", true);
      const next = restart(selected);
      update({
        tabs: state.tabs.map((item) =>
          item.path === selected.path ? next : item,
        ),
        documents: new Map(
          [...state.documents].filter(
            ([key]) => !key.startsWith(`${selected.path}\0`),
          ),
        ),
      });
      await read(next, true);
    },
    async toggleDirectory(path: string) {
      const expanded = new Set(state.expanded);
      if (expanded.has(path)) {
        expanded.delete(path);
        update({ expanded });
      } else {
        expanded.add(path);
        update({ expanded });
        await directory(path);
      }
    },
    /** A write may have changed any tab, including one hidden by another
     * surface. Keep display preferences, but byte offsets belong to a revision. */
    invalidate() {
      cancelRequests();
      update({
        tabs: state.tabs.map(restart),
        documents: new Map(),
        directories: new Map(),
        search: null,
      });
    },
    async loadTree() {
      await Promise.all([
        ...[...state.expanded].map((path) => directory(path)),
        ...(state.query && !state.search ? [search(state.query)] : []),
      ]);
    },
    collapse() {
      update({ expanded: new Set([""]) });
    },
    async reveal(path: string, kind: "file" | "directory" = "file") {
      const parts = path.split("/");
      const expanded = new Set(state.expanded);
      const parents = [""];
      const depth = parts.length + (kind === "directory" ? 1 : 0);
      for (let index = 1; index < depth; index++)
        parents.push(parts.slice(0, index).join("/"));
      for (const parent of parents) expanded.add(parent);
      update({ expanded });
      await Promise.all(parents.map((parent) => directory(parent)));
    },
    async toggleHidden() {
      for (const abort of directories.values()) abort.abort();
      update({
        hidden: !state.hidden,
        directories: new Map(),
        expanded: new Set([""]),
      });
      await Promise.all([directory(""), search(state.query)]);
    },
    cancelRequests,
  };
}
export type ProjectFiles = ReturnType<typeof createProjectFiles>;

/** A tree of just these file paths: each file under its folders, folders first, by name. */
export function changedTreeRows(
  paths: readonly string[],
): { entry: ProjectEntry; depth: number }[] {
  type Folder = { folders: Map<string, Folder>; files: string[] };
  const root: Folder = { folders: new Map(), files: [] };
  for (const path of paths) {
    const parts = path.split("/");
    let folder = root;
    for (const part of parts.slice(0, -1)) {
      let next = folder.folders.get(part);
      if (!next) {
        next = { folders: new Map(), files: [] };
        folder.folders.set(part, next);
      }
      folder = next;
    }
    folder.files.push(path);
  }
  const rows: { entry: ProjectEntry; depth: number }[] = [];
  const byName = (a: string, b: string) => a.localeCompare(b);
  const visit = (folder: Folder, prefix: string, depth: number) => {
    for (const name of [...folder.folders.keys()].sort(byName)) {
      const path = prefix + name;
      rows.push({ entry: { name, path, kind: "directory" }, depth });
      visit(folder.folders.get(name) as Folder, `${path}/`, depth + 1);
    }
    for (const path of [...folder.files].sort(byName))
      rows.push({
        entry: { name: path.slice(prefix.length), path, kind: "file" },
        depth,
      });
  };
  visit(root, "", 0);
  return rows;
}

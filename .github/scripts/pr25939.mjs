// SPDX-License-Identifier: AGPL-3.0-only
import assert from "node:assert/strict";
import { register } from "node:module";
import { run } from "node:test";
import { pathToFileURL } from "node:url";

const [side, scenario] = process.argv.slice(2);
assert.ok(["before", "after"].includes(side));
const before = side === "before";
const root = pathToFileURL(process.cwd() + "/").href;
const tests = root + "tests/";
const chat = root + "src/features/chat/";

if (scenario === "suite") {
  // Both sides use the four new tests from the pinned PR. Only the known
  // assertion failures qualify as negative evidence on the merge base.
  const expected = [
    "launching into a temporary chat saves nothing, before or after the settings load",
    "Deep Research goes back to its saved choice once the chat is no longer temporary",
    "Deep Research stays off after a temporary chat while Create image is on",
    "a saved temporary chat keeps Deep Research off when the default has it on",
  ];
  const results = new Map();
  for await (const {type, data} of run({
    files: ["tests/temporary-chat-settings.test.ts"],
    testNamePatterns: expected.map(name => new RegExp("^" + name + "$")),
  })) {
    if (!["test:pass", "test:fail"].includes(type) || data.skip) continue;
    const error = data.details.error?.cause;
    console.log(type, data.name, error?.message ?? "");
    if (type === "test:fail") {
      assert.equal(error?.code, "ERR_ASSERTION");
      assert.ok(expected.includes(data.name));
    }
    if (expected.includes(data.name)) results.set(data.name, type);
  }
  for (const name of expected) assert.equal(results.get(name), before ? "test:fail" : "test:pass", name);
  console.log(side, "confirmed all four expected test outcomes");
} else {
  const {installLocalStorageFake} = await import(tests + "helpers/kit.ts");
  const browser = installLocalStorageFake();
  browser.store.set("unsloth_chat_settings_imported_to_studio_db", "true");
  register(tests + "thread-sampling-resolver.mjs", import.meta.url);
  const {settingsHttp: http} = await import(tests + "helpers/store-stubs/settings-http.ts");
  const {recordedToasts} = await import(tests + "helpers/store-stubs/toast.ts");
  const key = "unsloth_chat_deep_research_enabled";
  const initial = scenario !== "edit";
  browser.store.set(key, String(initial));
  http.settings = {deepResearchEnabled: initial};
  const mod = await import(chat + "stores/chat-runtime-store.ts");
  const state = mod.useChatRuntimeStore.getState;
  if (["temporary", "normal", "edit"].includes(scenario)) {
    const {useChatPreferencesStore} = await import(chat + "stores/chat-preferences-store.ts");
    const {applyTemporaryChatDefaultAtLaunch} = await import(chat + "utils/temporary-chat-default.ts");
    const temporary = scenario === "temporary";
    useChatPreferencesStore.getState().setTemporaryChatByDefault(temporary);
    http.putFailures.push({status: 503});
    applyTemporaryChatDefaultAtLaunch("");
    assert.equal(state().incognito, temporary);
    if (scenario === "edit") {
      await state().hydratePersistedSettings();
      state().setDeepResearchEnabled(true);
    }
    assert.ok(browser.fireWindowEvent("pagehide", {}) > 0);
    // Let the immediate HTTP stub settle without triggering a second flush.
    await new Promise(resolve => setImmediate(resolve));
    const warnings = recordedToasts.filter(t => t.kind === "warning").map(t => t.message);
    console.log(side, scenario, JSON.stringify({puts: http.puts, warnings, gets: http.gets}));
    const attempted = (before && temporary) || scenario === "edit";
    assert.equal(http.gets, scenario === "edit" ? 1 : 0);
    assert.equal(http.puts.length, Number(attempted));
    if (attempted) assert.equal(http.puts[0].deepResearchEnabled, scenario === "edit");
    assert.deepEqual(warnings, attempted ? ["Chat settings could not be persisted"] : []);
    if (temporary) assert.equal(state().deepResearchEnabled, false);
    if (temporary && !before) assert.equal(browser.store.get(key), "true");
  } else {
    assert.ok(["fresh", "edited"].includes(scenario));
    const {useCreateImageStore: image} = await import(chat + "stores/create-image-store.ts");
    const {applyActiveModelStatusToStore: apply} = await import(chat + "lib/apply-inference-status-to-store.ts");
    function refresh(model) {
      const previousCheckpoint = state().params.checkpoint;
      state().setCheckpoint(model, "Q4_K_M");
      apply({active_model: model, model_identifier: model, is_gguf: true,
        supports_tools: true, gguf_variant: "Q4_K_M"}, {previousCheckpoint});
      assert.equal(state().supportsTools, true);
      assert.equal(state().params.checkpoint, model);
    }
    await state().hydratePersistedSettings();
    refresh("unsloth/Qwen3-8B-GGUF");
    state().setDeepResearchEnabled(true);
    await mod.flushPendingChatSettings();
    const model = "unsloth/Qwen3-4B-GGUF";
    refresh(model);
    assert.equal(state().deepResearchEnabled, true);
    state().setIncognito(true);
    assert.equal(state().deepResearchEnabled, false);
    image.getState().setEnabled(true);
    if (scenario === "edited") state().setParams({...state().params, systemPrompt: "draft"});
    assert.equal(mod.ownsUnsentTemporaryChat(), scenario === "edited");
    state().setIncognito(false);
    mod.forgetUnsentTemporaryChat();
    state().applyThreadScopedSettings(null, null);
    const onExit = state().deepResearchEnabled;
    refresh(model);
    const afterRefresh = state().deepResearchEnabled;
    console.log(side, scenario, JSON.stringify({onExit, afterRefresh, image: image.getState().enabled,
      savedResearch: browser.store.get(key)}));
    assert.equal(onExit, false);
    assert.equal(image.getState().enabled, true);
    if (!before) assert.equal(browser.store.get(key), "true");
    assert.equal(afterRefresh, false, "Model status refresh armed Research while Create image was on");
  }
}

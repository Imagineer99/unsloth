// SPDX-License-Identifier: AGPL-3.0-only
let posts,
  resumes,
  failures = 0;
const pw = require("playwright"),
  ts = require("typescript"),
  fs = require("fs"),
  http = require("http");
let wire = Buffer.from(
    'data: {"choices":[{"delta":{"content":"a🌍é中"}}]}\r\n\r\ndata: [DONE]\n\n',
  ),
  mode,
  cut,
  offset;
let server = http.createServer((req, res) => {
  if (req.url === "/") {
    res.end("<html></html>");
    return;
  }
  res.setHeader("Content-Type", "text/event-stream");
  if (req.url.includes("resume/")) {
    resumes++;
    offset = Number(
      new URL(req.url, "http://localhost").searchParams.get("offset"),
    );
    if (mode === "old" || mode === "finishOld") {
      res.writeHead(404);
      res.end();
      return;
    }
    res.end(
      mode === "multi" && resumes === 1
        ? wire.subarray(offset, 55)
        : wire.subarray(offset),
    );
    return;
  }
  posts++;
  if (mode === "finishOld") {
    res.end(
      'data: {"choices":[{"delta":{"content":"ok"},"finish_reason":"stop"}]}\n\n',
    );
    return;
  }
  if (mode === "reset") {
    res.write(wire.subarray(0, cut));
    setTimeout(() => res.destroy(), 80);
  } else res.end(wire.subarray(0, cut));
});
server.listen(0, "127.0.0.1", async () => {
  for (let engine of ["chromium", "firefox", "webkit"]) {
    let b;
    try {
      b = await pw[engine].launch();
      let page = await b.newPage();
      await page.goto("http://127.0.0.1:" + server.address().port);
      for (let rev of ["base", "head"]) {
        const read = (p) =>
          fs.readFileSync(rev + "/studio/frontend/src/" + p, "utf8");
        let api = read("features/chat/api/chat-api.ts");
        let js = ts.transpileModule(api, {
          compilerOptions: {
            target: ts.ScriptTarget.ES2022,
            module: ts.ModuleKind.CommonJS,
          },
        }).outputText;
        let framing = ts.transpileModule(read("lib/sse-framing.ts"), {
          compilerOptions: { module: ts.ModuleKind.CommonJS },
        }).outputText;
        await page.evaluate(
          ([js, f]) => {
            let exports = {},
              frame = {};
            new Function("exports", f)(frame);
            new Function("exports", "require", js)(exports, (k) =>
              k.includes("sse-framing")
                ? frame
                : {
                    windowEvidenceCount: () => null,
                    lengthStopCause: () => "unknown",
                    authFetch: fetch.bind(window),
                  },
            );
            window.run = async () => {
              let out = "",
                stop = 0;
              try {
                for await (let c of exports.streamChatCompletions(
                  { model: "m", messages: [], stream: true },
                  new AbortController().signal,
                  null,
                  false,
                  { resumable: { id: "1234567890123456", stop: () => stop++ } },
                ))
                  out += c.choices[0].delta.content;
                return [out, stop];
              } catch (e) {
                return [e.name, e.message, stop];
              }
            };
          },
          [js, framing],
        );
        for (mode of ["clean", "multi", "reset", "old", "finishOld", "full"]) {
          let counts = {};
          for (cut of mode === "full"
            ? [wire.length]
            : mode === "clean"
              ? Array.from({ length: wire.length }, (_, i) => i)
              : [41]) {
            posts = resumes = 0;
            offset = null;
            let result = await page.evaluate(() => window.run());
            let key =
              JSON.stringify(result) +
              " " +
              (offset === cut ? "exact" : offset);
            counts[key] = (counts[key] || 0) + 1;
            const recovery =
              rev === "head" && ["reset", "clean", "multi"].includes(mode);
            const expected =
              mode === "finishOld"
                ? "ok"
                : mode === "full" || recovery
                  ? "a🌍é中"
                  : "StreamInterruptedError";
            const valid =
              result[0] === expected &&
              posts === 1 &&
              (!recovery ||
                (mode === "multi"
                  ? resumes === 2 && offset === 55
                  : resumes === 1 && offset === cut));
            if (!valid) {
              console.error("FAIL", engine, rev, mode, {
                cut,
                expected,
                result,
                posts,
                resumes,
                offset,
              });
              failures++;
            }
          }
          console.log(engine, rev, mode, counts);
        }
      }
    } catch (e) {
      failures++;
      console.log(engine, String(e).slice(0, 500));
    } finally {
      await b?.close();
    }
  }
  server.close();
  if (failures) process.exitCode = 1;
});

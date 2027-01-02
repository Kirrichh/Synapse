// Run with Node after installing the UI's locked development dependencies.
// Compile a disposable component test in memory. No product file is generated or overwritten.
import assert from "node:assert/strict";
import { createRequire } from "node:module";
import { resolve } from "node:path";
import { readFileSync } from "node:fs";

const ui = resolve(process.argv[2] ?? "synapse/ui");
const require = createRequire(resolve(ui, "package.json"));
const { build } = require("esbuild");
const { renderToStaticMarkup } = require("react-dom/server");
const { createElement } = require("react");
const source = readFileSync(resolve(ui, "src/components/InvocationSummary.tsx"), "utf8");

async function exercise(contents) {
  const bundle = await build({ stdin: { contents, loader: "tsx", resolveDir: resolve(ui, "src/components") },
    bundle: true, platform: "node", format: "cjs", jsx: "automatic", external: ["react", "react/jsx-runtime"], write: false });
  const result = {};
  new Function("require", "module", bundle.outputFiles[0].text)(require, result);
  const component = result.exports.InvocationSummary;
  const render = record => renderToStaticMarkup(createElement(component, { invocation: "sample", record }));
  const record = { invocation_id: "sample", schema_version: "synapse.agent.execution-result/v1",
    delivery_evidence: { invocation_id: "sample", transport_name: "test-v1", process_started: false },
    status: "PARTIAL", diagnostics: { private: "<script>private-output</script>" }, evidence_refs: ["a".repeat(64)],
    outputs: [{ schema_version: "synapse.agent.output/v1", output_schema: "new-output/v1",
      byte_length: 15, sha256: "b".repeat(64), payload: "private-output" }] };
  const raw = JSON.stringify(record);
  const summary = render(raw);
  assert.match(summary, /PARTIAL/);
  assert.match(summary, /new-output\/v1/);
  assert.match(summary, /15 bytes/);
  assert.match(summary, /Independent verification.*Unavailable/);
  assert.doesNotMatch(summary, /private-output|script|<pre>/);
  for (const invalid of ["{", '{"status":"PARTIAL",' + raw.slice(1), raw.replace("sample", "foreign"),
    raw.replace("test-v1", "<script>"), raw.replace("15", "-1"), raw.replace("execution-result/v1", "unknown"),
    raw.replace("private-output", "x".repeat(65537)), raw.replace("PARTIAL", "FULL")]) {
    const view = render(invalid);
    assert.match(view, /No supported summary/);
    assert.doesNotMatch(view, /private-output|new-output/);
  }
}

await exercise(source);
console.log("Invocation summary acceptance passed");
for (const [before, after] of [
  ["useState(false)", "useState(true)"],
  ["v.invocation_id !== invocation", "false"],
  ["!statuses.has(v.status)", "false"],
  ["output.byte_length < 0", "false"],
  ["decodeCommandValue(record)", "JSON.parse(record)"],
  ["Unavailable in this record", "Confirmed"],
]) {
  assert.ok(source.includes(before));
  await assert.rejects(() => exercise(source.replace(before, after)), { code: "ERR_ASSERTION" });
  console.log("Rejected mutation", before);
}

import { useState } from "react";
import { decodeCommandValue } from "../contracts/jcs";

const statuses = new Set(["COMPLETED", "PARTIAL", "REFUSED", "ERROR", "TIMEOUT", "CANCELLED"]);
const object = (v: unknown): v is Record<string, unknown> => !!v && typeof v === "object" && !Array.isArray(v);
const identifier = (v: unknown): v is string => typeof v === "string" && /^[A-Za-z0-9][A-Za-z0-9._:/-]{0,191}$/.test(v);
const digest = (v: unknown) => typeof v === "string" && /^[0-9a-f]{64}$/.test(v);

function project(record: string, invocation: string) {
  let v: unknown;
  try { v = decodeCommandValue(record); } catch { return null; }
  if (!object(v) || v.schema_version !== "synapse.agent.execution-result/v1" || v.invocation_id !== invocation
      || typeof v.status !== "string" || !statuses.has(v.status) || !Array.isArray(v.outputs)
      || !Array.isArray(v.evidence_refs) || !v.evidence_refs.every(digest)) return null;
  const delivery = v.delivery_evidence;
  if (!object(delivery) || delivery.invocation_id !== invocation || !identifier(delivery.transport_name)
      || typeof delivery.process_started !== "boolean") return null;
  const outputs: { schema: string; bytes: number }[] = [];
  for (const output of v.outputs) {
    if (!object(output) || output.schema_version !== "synapse.agent.output/v1" || !identifier(output.output_schema)
        || !digest(output.sha256) || typeof output.byte_length !== "number"
        || !Number.isSafeInteger(output.byte_length) || output.byte_length < 0) return null;
    outputs.push({ schema: output.output_schema, bytes: output.byte_length });
  }
  return { status: v.status, transport: delivery.transport_name, started: delivery.process_started,
    outputs, references: v.evidence_refs.length };
}

/** The owner already authorized this delivery. Do not fetch referenced objects or interpret agent diagnostics. */
export function InvocationSummary({ invocation, record }: { invocation: string; record: string }) {
  const [expanded, setExpanded] = useState(false);
  const view = project(record, invocation);
  if (!view) return <p role="status">No supported summary for this record.</p>;
  return <section aria-label="Invocation result">
    <dl>
      <dt>Execution status</dt><dd>{view.status}</dd>
      <dt>Transport</dt><dd>{view.transport}</dd>
      <dt>Process start recorded</dt><dd>{view.started ? "Yes" : "No"}</dd>
      <dt>Evidence references</dt><dd>{view.references}</dd>
      <dt>Independent verification</dt><dd>Unavailable in this record</dd>
    </dl>
    <p>Outputs ({view.outputs.length})</p>
    <ul>{view.outputs.slice(0, 20).map((output, index) =>
      <li key={index}><code>{output.schema}</code> · {output.bytes} bytes</li>)}</ul>
    {view.outputs.length > 20 && <p>Only the first 20 outputs are shown.</p>}
    <details onToggle={event => setExpanded(event.currentTarget.open)}>
      <summary>Retained owner record</summary>
      {expanded && <pre>{record}</pre>}
    </details>
  </section>;
}

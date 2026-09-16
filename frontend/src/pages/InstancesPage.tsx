import { useEffect, useState } from "react";
import {
  ApiError,
  listInstances,
  manualAction,
  type Action,
  type InstanceSummary,
  type TagSelector,
} from "../api/client";

interface TagPair {
  key: string;
  value: string;
}

export default function InstancesPage() {
  const [instances, setInstances] = useState<InstanceSummary[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [status, setStatus] = useState("");
  const [busy, setBusy] = useState(false);
  const [pairs, setPairs] = useState<TagPair[]>([{ key: "", value: "" }]);

  async function refresh() {
    setLoading(true);
    setError("");
    try {
      setInstances(await listInstances());
    } catch {
      setError("Could not load instances.");
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => {
    void refresh();
  }, []);

  function updatePair(index: number, patch: Partial<TagPair>) {
    setPairs((prev) =>
      prev.map((p, i) => (i === index ? { ...p, ...patch } : p)),
    );
  }

  function addPair() {
    setPairs((prev) => [...prev, { key: "", value: "" }]);
  }

  function removePair(index: number) {
    setPairs((prev) => prev.filter((_, i) => i !== index));
  }

  function buildSelector(): TagSelector {
    const selector: TagSelector = {};
    for (const { key, value } of pairs) {
      const k = key.trim();
      if (k) {
        selector[k] = value.trim();
      }
    }
    return selector;
  }

  async function runAction(action: Action) {
    const selector = buildSelector();
    setStatus("");
    setError("");
    if (Object.keys(selector).length === 0) {
      setError("Add at least one tag key to select instances.");
      return;
    }
    setBusy(true);
    try {
      const res = await manualAction(action, selector);
      if (res.status === "no_instances_matched") {
        setStatus("No instances matched the selector.");
      } else {
        const summary = res.affected
          .map((a) => `${a.instance_id}: ${a.result}`)
          .join(", ");
        setStatus(`Action complete — ${summary || "no changes"}.`);
      }
      await refresh();
    } catch (err) {
      if (err instanceof ApiError && err.code === "action_failed") {
        setError("Action failed for one or more instances.");
      } else if (err instanceof ApiError && err.code === "validation_error") {
        const detail =
          typeof err.body.detail === "string"
            ? (err.body.detail as string)
            : "Invalid request.";
        setError(detail);
      } else {
        setError("Action failed. Please try again.");
      }
    } finally {
      setBusy(false);
    }
  }

  return (
    <section>
      <h2>Instances</h2>

      <div className="panel">
        <h3>Manual action</h3>
        <p className="hint">Select instances by tag (all pairs must match).</p>
        {pairs.map((pair, i) => (
          <div className="tag-pair" key={i}>
            <input
              aria-label={`Tag key ${i + 1}`}
              placeholder="Tag key"
              value={pair.key}
              onChange={(e) => updatePair(i, { key: e.target.value })}
            />
            <input
              aria-label={`Tag value ${i + 1}`}
              placeholder="Tag value"
              value={pair.value}
              onChange={(e) => updatePair(i, { value: e.target.value })}
            />
            {pairs.length > 1 && (
              <button
                type="button"
                aria-label={`Remove tag ${i + 1}`}
                onClick={() => removePair(i)}
              >
                ✕
              </button>
            )}
          </div>
        ))}
        <button type="button" className="link" onClick={addPair}>
          + Add tag
        </button>

        <div className="action-row">
          <button type="button" disabled={busy} onClick={() => runAction("start")}>
            Start matching
          </button>
          <button type="button" disabled={busy} onClick={() => runAction("stop")}>
            Stop matching
          </button>
        </div>
        {status && <p className="info">{status}</p>}
        {error && <p className="error" role="alert">{error}</p>}
      </div>

      <div className="panel">
        <h3>Inventory</h3>
        {loading ? (
          <p>Loading…</p>
        ) : instances.length === 0 ? (
          <p>No instances found.</p>
        ) : (
          <table className="data-table">
            <thead>
              <tr>
                <th>Instance</th>
                <th>Name</th>
                <th>State</th>
                <th>Type</th>
                <th>Tags</th>
              </tr>
            </thead>
            <tbody>
              {instances.map((inst) => (
                <tr key={inst.instance_id}>
                  <td>{inst.instance_id}</td>
                  <td>{inst.name ?? "—"}</td>
                  <td>
                    <span className={`state state-${inst.state}`}>
                      {inst.state}
                    </span>
                  </td>
                  <td>{inst.instance_type ?? "—"}</td>
                  <td>
                    {Object.entries(inst.tags ?? {}).map(([k, v]) => (
                      <span className="tag" key={k}>
                        {k}={v}
                      </span>
                    ))}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </div>
    </section>
  );
}

import { useEffect, useState, type FormEvent } from "react";
import {
  ApiError,
  createRule,
  deleteRule,
  listRules,
  updateRule,
  type Action,
  type Rule,
  type TagSelector,
} from "../api/client";
import ScheduleBuilder, {
  buildRulePayload,
  type ScheduleValue,
} from "../components/ScheduleBuilder";

interface TagPair {
  key: string;
  value: string;
}

const emptySchedule: ScheduleValue = {
  schedule_type: "preset",
  preset: "everyday",
  days: [],
  time: "20:00",
  timezone: "UTC",
  exceptions: [],
  cron_expr: null,
};

function tagsToPairs(selector: TagSelector): TagPair[] {
  const pairs = Object.entries(selector).map(([key, value]) => ({
    key,
    value,
  }));
  return pairs.length > 0 ? pairs : [{ key: "", value: "" }];
}

export default function RulesPage() {
  const [rules, setRules] = useState<Rule[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [status, setStatus] = useState("");

  // Form state
  const [editingId, setEditingId] = useState<string | null>(null);
  const [name, setName] = useState("");
  const [action, setAction] = useState<Action>("stop");
  const [enabled, setEnabled] = useState(true);
  const [pairs, setPairs] = useState<TagPair[]>([{ key: "", value: "" }]);
  const [schedule, setSchedule] = useState<ScheduleValue>(emptySchedule);
  const [formOpen, setFormOpen] = useState(false);
  const [saving, setSaving] = useState(false);

  async function refresh() {
    setLoading(true);
    setError("");
    try {
      setRules(await listRules());
    } catch {
      setError("Could not load rules.");
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => {
    void refresh();
  }, []);

  function resetForm() {
    setEditingId(null);
    setName("");
    setAction("stop");
    setEnabled(true);
    setPairs([{ key: "", value: "" }]);
    setSchedule(emptySchedule);
    setFormOpen(false);
  }

  function startCreate() {
    resetForm();
    setFormOpen(true);
  }

  function startEdit(rule: Rule) {
    setEditingId(rule.rule_id);
    setName(rule.name);
    setAction(rule.action);
    setEnabled(rule.enabled);
    setPairs(tagsToPairs(rule.tag_selector));
    setSchedule({
      schedule_type: rule.schedule_type,
      preset: rule.preset,
      days: rule.days ?? [],
      time: rule.time,
      timezone: rule.timezone,
      exceptions: rule.exceptions ?? [],
      cron_expr: rule.cron_expr,
    });
    setFormOpen(true);
    setStatus("");
    setError("");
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

  async function handleSubmit(e: FormEvent) {
    e.preventDefault();
    setError("");
    setStatus("");
    const payload = buildRulePayload(
      { name, action, tag_selector: buildSelector(), enabled },
      schedule,
    );
    setSaving(true);
    try {
      if (editingId) {
        await updateRule(editingId, payload);
        setStatus("Rule updated.");
      } else {
        await createRule(payload);
        setStatus("Rule created.");
      }
      resetForm();
      await refresh();
    } catch (err) {
      if (err instanceof ApiError && err.code === "validation_error") {
        const field =
          typeof err.body.field === "string" ? `${err.body.field}: ` : "";
        const detail =
          typeof err.body.detail === "string"
            ? (err.body.detail as string)
            : "Invalid rule.";
        setError(`${field}${detail}`);
      } else if (
        err instanceof ApiError &&
        err.code === "schedule_provisioning_failed"
      ) {
        setError("Schedule provisioning failed. The rule was not created.");
      } else if (err instanceof ApiError && err.code === "rule_not_found") {
        setError("Rule no longer exists.");
        await refresh();
      } else {
        setError("Could not save the rule.");
      }
    } finally {
      setSaving(false);
    }
  }

  async function handleDelete(rule: Rule) {
    if (!window.confirm(`Delete rule "${rule.name}"?`)) {
      return;
    }
    setError("");
    setStatus("");
    try {
      await deleteRule(rule.rule_id);
      setStatus("Rule deleted.");
      await refresh();
    } catch {
      setError("Could not delete the rule.");
    }
  }

  function updatePair(index: number, patch: Partial<TagPair>) {
    setPairs((prev) =>
      prev.map((p, i) => (i === index ? { ...p, ...patch } : p)),
    );
  }

  return (
    <section>
      <div className="section-head">
        <h2>Rules</h2>
        {!formOpen && (
          <button type="button" onClick={startCreate}>
            New rule
          </button>
        )}
      </div>

      {status && <p className="info">{status}</p>}
      {error && <p className="error" role="alert">{error}</p>}

      {formOpen && (
        <form className="panel" onSubmit={handleSubmit}>
          <h3>{editingId ? "Edit rule" : "New rule"}</h3>

          <div className="field">
            <label htmlFor="rule-name">Name</label>
            <input
              id="rule-name"
              value={name}
              onChange={(e) => setName(e.target.value)}
              required
            />
          </div>

          <div className="field">
            <label htmlFor="rule-action">Action</label>
            <select
              id="rule-action"
              value={action}
              onChange={(e) => setAction(e.target.value as Action)}
            >
              <option value="start">Start</option>
              <option value="stop">Stop</option>
            </select>
          </div>

          <div className="field">
            <span className="field-label">Tag selector</span>
            {pairs.map((pair, i) => (
              <div className="tag-pair" key={i}>
                <input
                  aria-label={`Rule tag key ${i + 1}`}
                  placeholder="Tag key"
                  value={pair.key}
                  onChange={(e) => updatePair(i, { key: e.target.value })}
                />
                <input
                  aria-label={`Rule tag value ${i + 1}`}
                  placeholder="Tag value"
                  value={pair.value}
                  onChange={(e) => updatePair(i, { value: e.target.value })}
                />
                {pairs.length > 1 && (
                  <button
                    type="button"
                    aria-label={`Remove rule tag ${i + 1}`}
                    onClick={() =>
                      setPairs((prev) => prev.filter((_, idx) => idx !== i))
                    }
                  >
                    ✕
                  </button>
                )}
              </div>
            ))}
            <button
              type="button"
              className="link"
              onClick={() => setPairs((prev) => [...prev, { key: "", value: "" }])}
            >
              + Add tag
            </button>
          </div>

          <ScheduleBuilder value={schedule} onChange={setSchedule} />

          <div className="field checkbox">
            <label>
              <input
                type="checkbox"
                checked={enabled}
                onChange={(e) => setEnabled(e.target.checked)}
              />
              Enabled
            </label>
          </div>

          <div className="action-row">
            <button type="submit" disabled={saving}>
              {saving ? "Saving…" : editingId ? "Save changes" : "Create rule"}
            </button>
            <button type="button" className="secondary" onClick={resetForm}>
              Cancel
            </button>
          </div>
        </form>
      )}

      <div className="panel">
        <h3>Existing rules</h3>
        {loading ? (
          <p>Loading…</p>
        ) : rules.length === 0 ? (
          <p>No rules yet.</p>
        ) : (
          <table className="data-table">
            <thead>
              <tr>
                <th>Name</th>
                <th>Action</th>
                <th>Targets</th>
                <th>Schedule</th>
                <th>Timezone</th>
                <th>Enabled</th>
                <th></th>
              </tr>
            </thead>
            <tbody>
              {rules.map((rule) => (
                <tr key={rule.rule_id}>
                  <td>{rule.name}</td>
                  <td>{rule.action}</td>
                  <td>
                    {Object.keys(rule.tag_selector ?? {}).length === 0
                      ? "—"
                      : Object.entries(rule.tag_selector).map(([k, v]) => (
                          <span className="tag" key={k}>
                            {k}={v}
                          </span>
                        ))}
                  </td>
                  <td>
                    {rule.schedule_type === "cron"
                      ? rule.cron_expr
                      : `${rule.preset} @ ${rule.time}`}
                  </td>
                  <td>{rule.timezone}</td>
                  <td>{rule.enabled ? "Yes" : "No"}</td>
                  <td className="row-actions">
                    <button type="button" onClick={() => startEdit(rule)}>
                      Edit
                    </button>
                    <button
                      type="button"
                      className="danger"
                      onClick={() => handleDelete(rule)}
                    >
                      Delete
                    </button>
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

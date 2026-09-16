import { useEffect, useState } from "react";
import { listHistory, type HistoryEvent } from "../api/client";

function formatTimestamp(ts: string): string {
  const d = new Date(ts);
  return Number.isNaN(d.getTime()) ? ts : d.toLocaleString();
}

export default function HistoryPage() {
  const [events, setEvents] = useState<HistoryEvent[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");

  useEffect(() => {
    let active = true;
    (async () => {
      try {
        // The API already returns events most-recent-first.
        const data = await listHistory();
        if (active) {
          setEvents(data);
        }
      } catch {
        if (active) {
          setError("Could not load history.");
        }
      } finally {
        if (active) {
          setLoading(false);
        }
      }
    })();
    return () => {
      active = false;
    };
  }, []);

  return (
    <section>
      <h2>History</h2>
      {error && <p className="error" role="alert">{error}</p>}
      {loading ? (
        <p>Loading…</p>
      ) : events.length === 0 ? (
        <p>No history yet.</p>
      ) : (
        <table className="data-table">
          <thead>
            <tr>
              <th>Time</th>
              <th>Trigger</th>
              <th>Action</th>
              <th>Actor</th>
              <th>Instances</th>
            </tr>
          </thead>
          <tbody>
            {events.map((ev) => (
              <tr key={ev.event_id}>
                <td>{formatTimestamp(ev.timestamp)}</td>
                <td>{ev.trigger}</td>
                <td>{ev.action}</td>
                <td>{ev.actor}</td>
                <td>
                  {ev.instances.length === 0 ? (
                    <span className="muted">none</span>
                  ) : (
                    ev.instances.map((inst) => (
                      <span
                        className={`outcome outcome-${inst.result}`}
                        key={inst.instance_id}
                        title={inst.error ?? undefined}
                      >
                        {inst.instance_id}: {inst.result}
                      </span>
                    ))
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </section>
  );
}

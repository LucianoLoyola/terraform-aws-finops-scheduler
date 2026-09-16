import { useMemo, useState } from "react";
import type {
  Preset,
  RulePayload,
  ScheduleType,
  TagSelector,
} from "../api/client";

// Weekday tokens as accepted by the backend / EventBridge cron day-of-week.
export const WEEKDAYS: { token: string; label: string }[] = [
  { token: "MON", label: "Mon" },
  { token: "TUE", label: "Tue" },
  { token: "WED", label: "Wed" },
  { token: "THU", label: "Thu" },
  { token: "FRI", label: "Fri" },
  { token: "SAT", label: "Sat" },
  { token: "SUN", label: "Sun" },
];

const MONTH_DAYS: number[] = Array.from({ length: 31 }, (_, i) => i + 1);

const DATE_RE = /^\d{4}-\d{2}-\d{2}$/;

// The subset of the rule the builder owns. The parent supplies name / action /
// tag_selector / enabled and merges them with the schedule fields on submit.
export interface ScheduleValue {
  schedule_type: ScheduleType;
  preset: Preset | null;
  days: Array<string | number>;
  time: string;
  timezone: string;
  exceptions: string[];
  cron_expr: string | null;
}

export interface ScheduleBuilderProps {
  value?: Partial<ScheduleValue>;
  onChange?: (value: ScheduleValue) => void;
}

// Best-effort IANA timezone list. Intl.supportedValuesOf is widely available on
// Node 20 / modern browsers; fall back to a small curated list otherwise.
function supportedTimezones(): string[] {
  const intl = Intl as unknown as {
    supportedValuesOf?: (key: string) => string[];
  };
  if (typeof intl.supportedValuesOf === "function") {
    try {
      return intl.supportedValuesOf("timeZone");
    } catch {
      // fall through to fallback
    }
  }
  return [
    "UTC",
    "America/New_York",
    "America/Chicago",
    "America/Denver",
    "America/Los_Angeles",
    "America/Sao_Paulo",
    "Europe/London",
    "Europe/Madrid",
    "Europe/Paris",
    "Europe/Berlin",
    "Asia/Tokyo",
    "Asia/Kolkata",
    "Australia/Sydney",
  ];
}

function localTimezone(): string {
  try {
    return Intl.DateTimeFormat().resolvedOptions().timeZone || "UTC";
  } catch {
    return "UTC";
  }
}

// Build the full rule payload from schedule fields plus parent-owned fields.
// Exposed so tests and the Rules page can assert the exact wire shape.
export function buildRulePayload(
  base: {
    name: string;
    action: RulePayload["action"];
    tag_selector: TagSelector;
    enabled: boolean;
  },
  schedule: ScheduleValue,
): RulePayload {
  const isCron = schedule.schedule_type === "cron";
  const usesDays =
    schedule.preset === "days_of_week" || schedule.preset === "days_of_month";
  return {
    name: base.name,
    action: base.action,
    tag_selector: base.tag_selector,
    enabled: base.enabled,
    schedule_type: schedule.schedule_type,
    preset: isCron ? null : schedule.preset,
    days: isCron || !usesDays ? [] : schedule.days,
    time: schedule.time,
    timezone: schedule.timezone,
    exceptions: schedule.exceptions,
    cron_expr: isCron ? schedule.cron_expr : null,
  };
}

export function ScheduleBuilder({ value, onChange }: ScheduleBuilderProps) {
  const timezones = useMemo(supportedTimezones, []);

  const [scheduleType, setScheduleType] = useState<ScheduleType>(
    value?.schedule_type ?? "preset",
  );
  const [preset, setPreset] = useState<Preset>(
    (value?.preset as Preset) ?? "everyday",
  );
  const [days, setDays] = useState<Array<string | number>>(value?.days ?? []);
  const [time, setTime] = useState<string>(value?.time ?? "20:00");
  const [timezone, setTimezone] = useState<string>(
    value?.timezone ?? localTimezone(),
  );
  const [exceptions, setExceptions] = useState<string[]>(
    value?.exceptions ?? [],
  );
  const [cronExpr, setCronExpr] = useState<string>(value?.cron_expr ?? "");
  const [newException, setNewException] = useState<string>("");
  const [exceptionError, setExceptionError] = useState<string>("");

  // Emit the current normalized schedule to the parent.
  function emit(next: Partial<ScheduleValue>) {
    const merged: ScheduleValue = {
      schedule_type: next.schedule_type ?? scheduleType,
      preset: next.preset !== undefined ? next.preset : preset,
      days: next.days ?? days,
      time: next.time ?? time,
      timezone: next.timezone ?? timezone,
      exceptions: next.exceptions ?? exceptions,
      cron_expr: next.cron_expr !== undefined ? next.cron_expr : cronExpr,
    };
    onChange?.({
      ...merged,
      // Normalize cron_expr to null when empty.
      cron_expr:
        merged.schedule_type === "cron"
          ? merged.cron_expr && merged.cron_expr.length > 0
            ? merged.cron_expr
            : null
          : null,
    });
  }

  function handleScheduleType(next: ScheduleType) {
    setScheduleType(next);
    emit({ schedule_type: next });
  }

  function handlePreset(next: Preset) {
    setPreset(next);
    // Reset day selection when switching to a preset that does not use days.
    const resetDays = next === "days_of_week" || next === "days_of_month";
    const nextDays = resetDays ? days : [];
    if (!resetDays) {
      setDays([]);
    }
    emit({ preset: next, days: nextDays });
  }

  function toggleWeekday(token: string) {
    const has = days.includes(token);
    const next = has
      ? days.filter((d) => d !== token)
      : [...days.filter((d) => typeof d === "string"), token];
    setDays(next);
    emit({ days: next });
  }

  function toggleMonthDay(day: number) {
    const has = days.includes(day);
    const next = has
      ? days.filter((d) => d !== day)
      : [...days.filter((d) => typeof d === "number"), day].sort(
          (a, b) => (a as number) - (b as number),
        );
    setDays(next);
    emit({ days: next });
  }

  function addException() {
    const candidate = newException.trim();
    if (!DATE_RE.test(candidate)) {
      setExceptionError("Use format YYYY-MM-DD");
      return;
    }
    if (exceptions.includes(candidate)) {
      setExceptionError("Date already added");
      return;
    }
    const next = [...exceptions, candidate].sort();
    setExceptions(next);
    setNewException("");
    setExceptionError("");
    emit({ exceptions: next });
  }

  function removeException(date: string) {
    const next = exceptions.filter((d) => d !== date);
    setExceptions(next);
    emit({ exceptions: next });
  }

  return (
    <fieldset className="schedule-builder">
      <legend>Schedule</legend>

      <div className="field">
        <span className="field-label">Mode</span>
        <div className="radio-row" role="radiogroup" aria-label="Schedule mode">
          <label>
            <input
              type="radio"
              name="schedule_type"
              value="preset"
              checked={scheduleType === "preset"}
              onChange={() => handleScheduleType("preset")}
            />
            Preset schedule
          </label>
          <label>
            <input
              type="radio"
              name="schedule_type"
              value="cron"
              checked={scheduleType === "cron"}
              onChange={() => handleScheduleType("cron")}
            />
            Custom cron
          </label>
        </div>
      </div>

      {scheduleType === "preset" ? (
        <>
          <div className="field">
            <label htmlFor="preset-select">Preset</label>
            <select
              id="preset-select"
              value={preset}
              onChange={(e) => handlePreset(e.target.value as Preset)}
            >
              <option value="everyday">Every day</option>
              <option value="weekdays">Weekdays (Mon–Fri)</option>
              <option value="days_of_week">Specific days of week</option>
              <option value="days_of_month">Specific days of month</option>
            </select>
          </div>

          {preset === "days_of_week" && (
            <div className="field">
              <span className="field-label">Days of week</span>
              <div className="chip-row" role="group" aria-label="Days of week">
                {WEEKDAYS.map(({ token, label }) => (
                  <label key={token} className="chip">
                    <input
                      type="checkbox"
                      checked={days.includes(token)}
                      onChange={() => toggleWeekday(token)}
                    />
                    {label}
                  </label>
                ))}
              </div>
            </div>
          )}

          {preset === "days_of_month" && (
            <div className="field">
              <span className="field-label">Days of month</span>
              <div className="chip-row grid" role="group" aria-label="Days of month">
                {MONTH_DAYS.map((day) => (
                  <label key={day} className="chip">
                    <input
                      type="checkbox"
                      checked={days.includes(day)}
                      onChange={() => toggleMonthDay(day)}
                    />
                    {day}
                  </label>
                ))}
              </div>
            </div>
          )}

          <div className="field">
            <label htmlFor="time-input">Time (HH:MM)</label>
            <input
              id="time-input"
              type="time"
              value={time}
              onChange={(e) => {
                setTime(e.target.value);
                emit({ time: e.target.value });
              }}
            />
          </div>
        </>
      ) : (
        <div className="field">
          <label htmlFor="cron-input">Cron expression</label>
          <input
            id="cron-input"
            type="text"
            placeholder="0 20 ? * MON-FRI *"
            value={cronExpr}
            onChange={(e) => {
              setCronExpr(e.target.value);
              emit({ cron_expr: e.target.value });
            }}
          />
          <p className="hint">EventBridge cron syntax, evaluated in the timezone below.</p>
        </div>
      )}

      <div className="field">
        <label htmlFor="timezone-select">Timezone (IANA)</label>
        <select
          id="timezone-select"
          value={timezone}
          onChange={(e) => {
            setTimezone(e.target.value);
            emit({ timezone: e.target.value });
          }}
        >
          {timezones.map((tz) => (
            <option key={tz} value={tz}>
              {tz}
            </option>
          ))}
        </select>
      </div>

      <div className="field">
        <span className="field-label">Exception dates</span>
        <div className="exception-add">
          <input
            type="date"
            aria-label="Exception date"
            value={newException}
            onChange={(e) => {
              setNewException(e.target.value);
              setExceptionError("");
            }}
          />
          <button type="button" onClick={addException}>
            Add exception
          </button>
        </div>
        {exceptionError && <p className="error">{exceptionError}</p>}
        {exceptions.length > 0 && (
          <ul className="exception-list">
            {exceptions.map((date) => (
              <li key={date}>
                <span>{date}</span>
                <button
                  type="button"
                  aria-label={`Remove ${date}`}
                  onClick={() => removeException(date)}
                >
                  ✕
                </button>
              </li>
            ))}
          </ul>
        )}
      </div>
    </fieldset>
  );
}

export default ScheduleBuilder;

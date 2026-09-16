import { describe, it, expect, vi } from "vitest";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import ScheduleBuilder, {
  buildRulePayload,
  type ScheduleValue,
} from "./ScheduleBuilder";

const base = {
  name: "Stop dev nightly",
  action: "stop" as const,
  tag_selector: { env: "dev" },
  enabled: true,
};

describe("buildRulePayload", () => {
  it("nulls cron_expr and empties days for the everyday preset", () => {
    const schedule: ScheduleValue = {
      schedule_type: "preset",
      preset: "everyday",
      days: [],
      time: "20:00",
      timezone: "Europe/Madrid",
      exceptions: ["2025-12-25"],
      cron_expr: null,
    };
    const payload = buildRulePayload(base, schedule);
    expect(payload).toEqual({
      name: "Stop dev nightly",
      action: "stop",
      tag_selector: { env: "dev" },
      enabled: true,
      schedule_type: "preset",
      preset: "everyday",
      days: [],
      time: "20:00",
      timezone: "Europe/Madrid",
      exceptions: ["2025-12-25"],
      cron_expr: null,
    });
  });

  it("keeps day tokens for days_of_week", () => {
    const schedule: ScheduleValue = {
      schedule_type: "preset",
      preset: "days_of_week",
      days: ["MON", "WED", "FRI"],
      time: "08:30",
      timezone: "UTC",
      exceptions: [],
      cron_expr: null,
    };
    const payload = buildRulePayload(base, schedule);
    expect(payload.preset).toBe("days_of_week");
    expect(payload.days).toEqual(["MON", "WED", "FRI"]);
    expect(payload.cron_expr).toBeNull();
  });

  it("in cron mode nulls preset, empties days, and keeps cron_expr", () => {
    const schedule: ScheduleValue = {
      schedule_type: "cron",
      preset: "weekdays",
      days: ["MON"],
      time: "20:00",
      timezone: "UTC",
      exceptions: [],
      cron_expr: "0 20 ? * MON-FRI *",
    };
    const payload = buildRulePayload(base, schedule);
    expect(payload.schedule_type).toBe("cron");
    expect(payload.preset).toBeNull();
    expect(payload.days).toEqual([]);
    expect(payload.cron_expr).toBe("0 20 ? * MON-FRI *");
  });
});

describe("ScheduleBuilder component", () => {
  it("toggles between preset and custom cron mode", async () => {
    const user = userEvent.setup();
    const onChange = vi.fn();
    render(<ScheduleBuilder onChange={onChange} />);

    // Starts in preset mode: preset selector present, no cron input.
    expect(screen.getByLabelText("Preset")).toBeInTheDocument();
    expect(screen.queryByLabelText("Cron expression")).not.toBeInTheDocument();

    await user.click(screen.getByLabelText("Custom cron"));

    // Now cron input is visible and preset selector is gone.
    expect(screen.getByLabelText("Cron expression")).toBeInTheDocument();
    expect(screen.queryByLabelText("Preset")).not.toBeInTheDocument();

    const lastCall = onChange.mock.calls.at(-1)?.[0] as ScheduleValue;
    expect(lastCall.schedule_type).toBe("cron");
  });

  it("emits a cron_expr payload shape in custom mode", async () => {
    const user = userEvent.setup();
    const onChange = vi.fn();
    render(<ScheduleBuilder onChange={onChange} />);

    await user.click(screen.getByLabelText("Custom cron"));
    await user.type(
      screen.getByLabelText("Cron expression"),
      "0 20 ? * MON-FRI *",
    );

    const last = onChange.mock.calls.at(-1)?.[0] as ScheduleValue;
    expect(last.schedule_type).toBe("cron");
    expect(last.cron_expr).toBe("0 20 ? * MON-FRI *");

    // Feeding it through buildRulePayload yields the wire shape.
    const payload = buildRulePayload(base, last);
    expect(payload.cron_expr).toBe("0 20 ? * MON-FRI *");
    expect(payload.preset).toBeNull();
  });

  it("adds and removes exception dates", async () => {
    const user = userEvent.setup();
    const onChange = vi.fn();
    render(<ScheduleBuilder onChange={onChange} />);

    const dateInput = screen.getByLabelText("Exception date");
    await user.type(dateInput, "2025-12-25");
    await user.click(screen.getByRole("button", { name: "Add exception" }));

    expect(screen.getByText("2025-12-25")).toBeInTheDocument();
    let last = onChange.mock.calls.at(-1)?.[0] as ScheduleValue;
    expect(last.exceptions).toContain("2025-12-25");

    await user.click(screen.getByRole("button", { name: "Remove 2025-12-25" }));
    expect(screen.queryByText("2025-12-25")).not.toBeInTheDocument();
    last = onChange.mock.calls.at(-1)?.[0] as ScheduleValue;
    expect(last.exceptions).not.toContain("2025-12-25");
  });

  it("selects specific weekdays in the days_of_week preset", async () => {
    const user = userEvent.setup();
    const onChange = vi.fn();
    render(<ScheduleBuilder onChange={onChange} />);

    await user.selectOptions(screen.getByLabelText("Preset"), "days_of_week");
    await user.click(screen.getByRole("checkbox", { name: "Mon" }));
    await user.click(screen.getByRole("checkbox", { name: "Wed" }));

    const last = onChange.mock.calls.at(-1)?.[0] as ScheduleValue;
    expect(last.preset).toBe("days_of_week");
    expect(last.days).toEqual(["MON", "WED"]);
  });
});

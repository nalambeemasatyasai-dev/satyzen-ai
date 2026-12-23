/* Visual Date, Time, Interval & Repeat Helpers for Workflow Scheduling */

export const WORKFLOW_TIMEZONES = [
  "Asia/Kolkata",
  "UTC",
  "America/New_York",
  "America/Los_Angeles",
  "Europe/London",
  "Europe/Berlin",
  "Asia/Tokyo",
];

export const WEEKDAY_OPTIONS = [
  { value: "mon", label: "Mon" },
  { value: "tue", label: "Tue" },
  { value: "wed", label: "Wed" },
  { value: "thu", label: "Thu" },
  { value: "fri", label: "Fri" },
  { value: "sat", label: "Sat" },
  { value: "sun", label: "Sun" },
];

export const INTERVAL_OPTIONS = [
  { value: "1", label: "Every 1 minute" },
  { value: "5", label: "Every 5 minutes" },
  { value: "10", label: "Every 10 minutes" },
  { value: "15", label: "Every 15 minutes" },
  { value: "20", label: "Every 20 minutes" },
  { value: "30", label: "Every 30 minutes" },
  { value: "60", label: "Every 1 hour" },
];

export const SCHEDULE_PRESETS = [
  { label: "Every 15 min", time: "08:00", repeat: "interval", intervalMinutes: "15", days: ["mon", "tue", "wed", "thu", "fri"] },
  { label: "Daily 8 AM", time: "08:00", repeat: "daily", intervalMinutes: "15", days: ["mon", "tue", "wed", "thu", "fri"] },
  { label: "Weekdays 9 AM", time: "09:00", repeat: "weekdays", intervalMinutes: "15", days: ["mon", "tue", "wed", "thu", "fri"] },
  { label: "Daily 6 PM", time: "18:00", repeat: "daily", intervalMinutes: "15", days: ["mon", "tue", "wed", "thu", "fri"] },
];

const WEEKDAY_LABEL_MAP = Object.fromEntries(WEEKDAY_OPTIONS.map((d) => [d.value, d.label]));
const INTERVAL_LABEL_MAP = Object.fromEntries(INTERVAL_OPTIONS.map((opt) => [opt.value, opt.label]));

export function getTodayIsoDate() {
  const now = new Date();
  const y = now.getFullYear();
  const m = String(now.getMonth() + 1).padStart(2, "0");
  const d = String(now.getDate()).padStart(2, "0");
  return `${y}-${m}-${d}`;
}

export function formatTime12h(time24) {
  const [hStr = "8", mStr = "0"] = String(time24 || "08:00").split(":");
  const h = Number.parseInt(hStr, 10);
  const m = Number.parseInt(mStr, 10);
  if (Number.isNaN(h) || Number.isNaN(m)) return "8:00 AM";
  const period = h >= 12 ? "PM" : "AM";
  const hour12 = h % 12 === 0 ? 12 : h % 12;
  return `${hour12}:${String(m).padStart(2, "0")} ${period}`;
}

export function formatIsoDateShort(isoDate) {
  if (!isoDate) return "";
  const parts = isoDate.split("-");
  if (parts.length !== 3) return isoDate;
  const d = new Date(Number(parts[0]), Number(parts[1]) - 1, Number(parts[2]));
  if (Number.isNaN(d.getTime())) return isoDate;
  return d.toLocaleDateString(undefined, { month: "short", day: "numeric", year: "numeric" });
}

export function parseCronToScheduleDraft(schedule, fallbackTimezone = "Asia/Kolkata") {
  const rawCron = (schedule?.cron_expression || "0 8 * * *").trim();
  const timezone = schedule?.timezone || fallbackTimezone || "Asia/Kolkata";
  const parts = rawCron.split(/\s+/);
  const defaultDraft = {
    time: "08:00",
    repeat: "daily",
    intervalMinutes: "15",
    days: ["mon", "tue", "wed", "thu", "fri"],
    monthDay: "1",
    specificDate: getTodayIsoDate(),
    timezone,
    cron: rawCron,
  };

  if (parts.length !== 5) {
    return defaultDraft;
  }

  const [minPart, hourPart, domPart, monPart, dowPart] = parts;

  // Match repeating intervals: "* * * * *" (1m), "*/15 * * * *" (15m), "0 * * * *" (60m)
  if (hourPart === "*" && domPart === "*" && monPart === "*" && dowPart === "*") {
    if (minPart === "*") {
      return { ...defaultDraft, repeat: "interval", intervalMinutes: "1" };
    }
    const stepMatch = minPart.match(/^\*\/(\d+)$/);
    if (stepMatch) {
      return { ...defaultDraft, repeat: "interval", intervalMinutes: stepMatch[1] };
    }
  }
  if (minPart === "0" && hourPart === "*" && domPart === "*" && monPart === "*" && dowPart === "*") {
    return { ...defaultDraft, repeat: "interval", intervalMinutes: "60" };
  }

  if (!/^\d+$/.test(minPart) || !/^\d+$/.test(hourPart)) {
    return defaultDraft;
  }

  const min = Number.parseInt(minPart, 10);
  const hour = Number.parseInt(hourPart, 10);
  if (min < 0 || min > 59 || hour < 0 || hour > 23) {
    return defaultDraft;
  }

  const time = Number.isNaN(hour) || Number.isNaN(min)
    ? "08:00"
    : `${String(hour).padStart(2, "0")}:${String(min).padStart(2, "0")}`;

  if (domPart === "*" && monPart === "*" && dowPart === "*") {
    return { ...defaultDraft, time, repeat: "daily" };
  }

  if (domPart === "*" && monPart === "*" && (dowPart.toLowerCase() === "mon-fri" || dowPart === "1-5")) {
    return { ...defaultDraft, time, repeat: "weekdays" };
  }

  if (domPart === "*" && monPart === "*") {
    const tokens = dowPart.toLowerCase().split(",").filter(Boolean);
    const validDays = tokens.filter((t) => WEEKDAY_LABEL_MAP[t]);
    if (validDays.length > 0 && validDays.length === tokens.length) {
      return { ...defaultDraft, time, repeat: "weekly", days: validDays };
    }
  }

  if (/^\d+$/.test(domPart) && monPart === "*" && dowPart === "*") {
    return { ...defaultDraft, time, repeat: "monthly", monthDay: domPart };
  }

  if (/^\d+$/.test(domPart) && /^\d+$/.test(monPart) && dowPart === "*") {
    const year = new Date().getFullYear();
    const specificDate = `${year}-${String(monPart).padStart(2, "0")}-${String(domPart).padStart(2, "0")}`;
    return { ...defaultDraft, time, repeat: "specific_date", specificDate };
  }

  return { ...defaultDraft, time };
}

export function buildScheduleFromDraft(draft) {
  const timezone = draft.timezone || "Asia/Kolkata";

  if (draft.repeat === "interval") {
    const mins = Math.max(1, Math.min(60, Number.parseInt(draft.intervalMinutes, 10) || 15));
    if (mins === 60) {
      return { cron_expression: "0 * * * *", human_readable: "Every 1 hour", timezone };
    }
    if (mins === 1) {
      return { cron_expression: "* * * * *", human_readable: "Every 1 minute", timezone };
    }
    return {
      cron_expression: `*/${mins} * * * *`,
      human_readable: INTERVAL_LABEL_MAP[String(mins)] || `Every ${mins} minutes`,
      timezone,
    };
  }

  const [hStr = "08", mStr = "00"] = String(draft.time || "08:00").split(":");
  const hour = Math.min(23, Math.max(0, Number.parseInt(hStr, 10) || 0));
  const min = Math.min(59, Math.max(0, Number.parseInt(mStr, 10) || 0));
  const time12 = formatTime12h(draft.time);

  if (draft.repeat === "daily") {
    const cron = `${min} ${hour} * * *`;
    return { cron_expression: cron, human_readable: `Every day at ${time12}`, timezone };
  }

  if (draft.repeat === "weekdays") {
    const cron = `${min} ${hour} * * mon-fri`;
    return { cron_expression: cron, human_readable: `Weekdays (Mon–Fri) at ${time12}`, timezone };
  }

  if (draft.repeat === "weekly") {
    const selected = (draft.days || []).filter((d) => WEEKDAY_LABEL_MAP[d]);
    const safeDays = selected.length > 0 ? selected : ["mon"];
    const labels = safeDays.map((d) => WEEKDAY_LABEL_MAP[d]).join(", ");
    const cron = `${min} ${hour} * * ${safeDays.join(",")}`;
    return { cron_expression: cron, human_readable: `Every ${labels} at ${time12}`, timezone };
  }

  if (draft.repeat === "monthly") {
    const day = Math.min(31, Math.max(1, Number.parseInt(draft.monthDay, 10) || 1));
    const cron = `${min} ${hour} ${day} * *`;
    return { cron_expression: cron, human_readable: `Monthly on day ${day} at ${time12}`, timezone };
  }

  if (draft.repeat === "specific_date") {
    const dateParts = String(draft.specificDate || getTodayIsoDate()).split("-");
    const mon = Math.min(12, Math.max(1, Number.parseInt(dateParts[1], 10) || 1));
    const day = Math.min(31, Math.max(1, Number.parseInt(dateParts[2], 10) || 1));
    const cron = `${min} ${hour} ${day} ${mon} *`;
    return {
      cron_expression: cron,
      human_readable: `On ${formatIsoDateShort(draft.specificDate)} at ${time12}`,
      timezone,
    };
  }

  const cron = `${min} ${hour} * * *`;
  return { cron_expression: cron, human_readable: `Every day at ${time12}`, timezone };
}

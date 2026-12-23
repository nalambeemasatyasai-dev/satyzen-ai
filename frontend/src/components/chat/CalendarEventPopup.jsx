import React, { useEffect, useMemo, useState } from "react";
import {
  AlertCircle,
  Bell,
  Calendar,
  CalendarCheck2,
  Clock,
  Edit3,
  ExternalLink,
  Globe,
  Loader2,
  MapPin,
  Maximize2,
  Minimize2,
  Plus,
  RefreshCw,
  Repeat,
  Sparkles,
  Trash2,
  Users,
  X,
} from "lucide-react";
import { apiRequest } from "../../lib/api.js";
import { useToast } from "../ui/ToastContext.jsx";
import "./CalendarEventPopup.css";

const COMMON_TIMEZONES = [
  "Asia/Kolkata",
  "UTC",
  "America/New_York",
  "America/Los_Angeles",
  "Europe/London",
  "Europe/Berlin",
  "Asia/Tokyo",
  "Asia/Singapore",
  "Australia/Sydney",
];

const RECURRENCE_PRESETS = [
  { value: "", label: "Does not repeat" },
  { value: "RRULE:FREQ=DAILY", label: "Daily (every day)" },
  { value: "RRULE:FREQ=WEEKLY;BYDAY=MO,TU,WE,TH,FR", label: "Every weekday (Mon–Fri)" },
  { value: "RRULE:FREQ=WEEKLY", label: "Weekly" },
  { value: "RRULE:FREQ=MONTHLY", label: "Monthly" },
];

const DURATION_PRESETS = [
  { minutes: 30, label: "30m" },
  { minutes: 60, label: "1h" },
  { minutes: 90, label: "1.5h" },
  { minutes: 120, label: "2h" },
  { minutes: 180, label: "3h" },
];

const EMAIL_CHECK_RE = /^[^@\s<>]+@[^@\s<>]+\.[^@\s<>]+$/;

function computeEndFromDuration(startDate, startTime, durationMinutes) {
  const [y, m, d] = String(startDate || "").split("-").map(Number);
  const [hh, mm] = String(startTime || "09:00").split(":").map(Number);
  if ([y, m, d, hh, mm].some((n) => Number.isNaN(n))) {
    return { endDate: startDate, endTime: startTime };
  }
  const utcMs = Date.UTC(y, m - 1, d, hh, mm) + durationMinutes * 60_000;
  const end = new Date(utcMs);
  const pad = (v) => String(v).padStart(2, "0");
  return {
    endDate: `${end.getUTCFullYear()}-${pad(end.getUTCMonth() + 1)}-${pad(end.getUTCDate())}`,
    endTime: `${pad(end.getUTCHours())}:${pad(end.getUTCMinutes())}`,
  };
}

function computeDurationMinutes(startDate, startTime, endDate, endTime) {
  const [sy, sm, sd] = String(startDate || "").split("-").map(Number);
  const [sh, smin] = String(startTime || "").split(":").map(Number);
  const [ey, em, ed] = String(endDate || "").split("-").map(Number);
  const [eh, emin] = String(endTime || "").split(":").map(Number);
  if ([sy, sm, sd, sh, smin, ey, em, ed, eh, emin].some((n) => Number.isNaN(n))) {
    return null;
  }
  const diff = (Date.UTC(ey, em - 1, ed, eh, emin) - Date.UTC(sy, sm - 1, sd, sh, smin)) / 60_000;
  return Number.isFinite(diff) ? Math.round(diff) : null;
}

function formatDurationLabel(mins) {
  if (mins <= 0) return "Invalid";
  const hrs = Math.floor(mins / 60);
  const rem = mins % 60;
  if (hrs === 0) return `${rem} min`;
  if (rem === 0) return `${hrs} hr${hrs > 1 ? "s" : ""}`;
  return `${hrs} hr${hrs > 1 ? "s" : ""} ${rem} min`;
}

export function CalendarEventPopup({
  open,
  draft,
  aiBaseline,
  pendingIncomingDraft,
  selectedModel,
  onUpdateDraft,
  onApplyAiDraft,
  onDiscardPendingIncoming,
  onClose,
  onCreated,
}) {
  const { pushToast } = useToast();
  const [minimized, setMinimized] = useState(false);
  const [guestInput, setGuestInput] = useState("");
  const [calendars, setCalendars] = useState([]);
  const [googleConnected, setGoogleConnected] = useState(true);
  const [confirmOverwriteDraft, setConfirmOverwriteDraft] = useState(null);
  const [regenerating, setRegenerating] = useState(false);
  const [creating, setCreating] = useState(false);
  const [createError, setCreateError] = useState(null);
  const [createdResult, setCreatedResult] = useState(null);
  const [idempotencyKey, setIdempotencyKey] = useState(() => crypto.randomUUID());

  useEffect(() => {
    if (!open) return;
    let active = true;
    apiRequest("/calendar/calendars")
      .then((res) => {
        if (!active) return;
        setGoogleConnected(Boolean(res.connected));
        setCalendars(res.calendars || []);
      })
      .catch(() => {
        if (!active) return;
        setGoogleConnected(false);
      });
    return () => {
      active = false;
    };
  }, [open]);

  useEffect(() => {
    if (aiBaseline) {
      setCreateError(null);
      setCreatedResult(null);
      setConfirmOverwriteDraft(null);
      setGuestInput("");
      setIdempotencyKey(crypto.randomUUID());
    }
  }, [aiBaseline]);

  const isUserEdited = useMemo(() => {
    if (!draft || !aiBaseline) return false;
    return (
      draft.title !== aiBaseline.title ||
      draft.start_date !== aiBaseline.start_date ||
      (draft.start_time || "") !== (aiBaseline.start_time || "") ||
      draft.end_date !== aiBaseline.end_date ||
      (draft.end_time || "") !== (aiBaseline.end_time || "") ||
      draft.all_day !== aiBaseline.all_day ||
      draft.timezone !== aiBaseline.timezone ||
      draft.location !== aiBaseline.location ||
      draft.description !== aiBaseline.description ||
      draft.calendar_id !== aiBaseline.calendar_id ||
      (draft.recurrence_rule || "") !== (aiBaseline.recurrence_rule || "") ||
      JSON.stringify(draft.attendees) !== JSON.stringify(aiBaseline.attendees) ||
      JSON.stringify(draft.reminders) !== JSON.stringify(aiBaseline.reminders)
    );
  }, [draft, aiBaseline]);

  const timezoneOptions = useMemo(() => {
    const list = [...COMMON_TIMEZONES];
    if (draft?.timezone && !list.includes(draft.timezone)) {
      list.unshift(draft.timezone);
    }
    return list;
  }, [draft?.timezone]);

  if (!open || !draft) return null;

  const prepareEditMutation = (next) => {
    setCreateError(null);
    if (createdResult) {
      setCreatedResult(null);
      setIdempotencyKey(crypto.randomUUID());
    }
    onUpdateDraft(next);
  };

  const applyAiDraft = (next) => {
    onApplyAiDraft(next);
    setConfirmOverwriteDraft(null);
    setCreateError(null);
    setCreatedResult(null);
    setIdempotencyKey(crypto.randomUUID());
  };

  const handleStartChange = (newDate, newTime) => {
    if (draft.all_day) {
      const endDate = draft.end_date && draft.end_date >= newDate ? draft.end_date : newDate;
      prepareEditMutation({ ...draft, start_date: newDate, end_date: endDate });
      return;
    }
    const sTime = newTime || draft.start_time || "09:00";
    const dur = Math.max(5, draft.duration_minutes || 60);
    const { endDate, endTime } = computeEndFromDuration(newDate, sTime, dur);
    prepareEditMutation({
      ...draft,
      start_date: newDate,
      start_time: sTime,
      end_date: endDate,
      end_time: endTime,
      duration_minutes: dur,
    });
  };

  const handleEndChange = (newEndDate, newEndTime) => {
    if (draft.all_day) {
      prepareEditMutation({ ...draft, end_date: newEndDate });
      return;
    }
    const eTime = newEndTime || draft.end_time || "10:00";
    const computed = draft.start_time
      ? computeDurationMinutes(draft.start_date, draft.start_time, newEndDate, eTime)
      : null;
    prepareEditMutation({
      ...draft,
      end_date: newEndDate,
      end_time: eTime,
      duration_minutes: computed && computed > 0 ? computed : draft.duration_minutes,
    });
  };

  const handleDurationPreset = (minutes) => {
    const sTime = draft.start_time || "09:00";
    const { endDate, endTime } = computeEndFromDuration(draft.start_date, sTime, minutes);
    prepareEditMutation({
      ...draft,
      all_day: false,
      start_time: sTime,
      end_date: endDate,
      end_time: endTime,
      duration_minutes: minutes,
      default_duration_applied: false,
    });
  };

  const handleToggleAllDay = (checked) => {
    if (checked) {
      prepareEditMutation({
        ...draft,
        all_day: true,
        start_time: null,
        end_time: null,
        end_date: draft.end_date || draft.start_date,
      });
    } else {
      const sTime = draft.start_time || "09:00";
      const dur = draft.duration_minutes >= 1440 ? 60 : Math.max(15, draft.duration_minutes || 60);
      const { endDate, endTime } = computeEndFromDuration(draft.start_date, sTime, dur);
      prepareEditMutation({
        ...draft,
        all_day: false,
        start_time: sTime,
        end_date: endDate,
        end_time: endTime,
        duration_minutes: dur,
      });
    }
  };

  const addAttendeesFromInput = () => {
    const raw = guestInput.trim();
    if (!raw) return;
    const candidates = raw
      .split(/[,;\s]+/)
      .map((s) => s.trim())
      .filter(Boolean);
    const validToAdd = [];
    for (const c of candidates) {
      if (!EMAIL_CHECK_RE.test(c)) {
        setCreateError(`Invalid attendee email: "${c}"`);
        return;
      }
      if (!draft.attendees.includes(c) && !validToAdd.includes(c)) {
        validToAdd.push(c);
      }
    }
    if (validToAdd.length) {
      prepareEditMutation({
        ...draft,
        attendees: [...draft.attendees, ...validToAdd],
      });
    }
    setGuestInput("");
  };

  const removeAttendee = (email) => {
    prepareEditMutation({
      ...draft,
      attendees: (draft.attendees || []).filter((a) => a !== email),
    });
  };

  const addReminder = () => {
    if ((draft.reminders || []).length >= 5) return;
    prepareEditMutation({
      ...draft,
      reminders: [...(draft.reminders || []), { method: "popup", minutes: 10 }],
    });
  };

  const updateReminder = (idx, patch) => {
    const updated = (draft.reminders || []).map((r, i) => (i === idx ? { ...r, ...patch } : r));
    prepareEditMutation({ ...draft, reminders: updated });
  };

  const removeReminder = (idx) => {
    prepareEditMutation({
      ...draft,
      reminders: (draft.reminders || []).filter((_, i) => i !== idx),
    });
  };

  const runRegenerate = async (modificationInstruction) => {
    setRegenerating(true);
    setCreateError(null);
    try {
      const next = await apiRequest("/calendar/draft/regenerate", {
        method: "POST",
        body: JSON.stringify({
          existing_draft: draft,
          modification_instruction: modificationInstruction || undefined,
          model: selectedModel || undefined,
        }),
      });
      if (isUserEdited) {
        setConfirmOverwriteDraft(next);
      } else {
        applyAiDraft(next);
        pushToast("Calendar event draft updated.", "info");
      }
    } catch (err) {
      pushToast(err instanceof Error ? err.message : "Failed to regenerate event details", "error");
    } finally {
      setRegenerating(false);
    }
  };

  const handleCreateEvent = async () => {
    if (creating || createdResult) return;

    if (!draft.title.trim()) {
      setCreateError("Please enter an event title.");
      return;
    }
    if (!draft.start_date) {
      setCreateError("Start date is required.");
      return;
    }
    if (guestInput.trim()) {
      setCreateError("Press Enter or click Add to include or clear the typed attendee email first.");
      return;
    }
    for (const addr of draft.attendees || []) {
      if (!EMAIL_CHECK_RE.test(addr)) {
        setCreateError(`Invalid attendee email: "${addr}"`);
        return;
      }
    }

    const effEndDate = draft.end_date || draft.start_date;
    if (draft.all_day) {
      if (effEndDate < draft.start_date) {
        setCreateError("End date cannot be earlier than start date.");
        return;
      }
    } else {
      if (!draft.start_time || !draft.end_time) {
        setCreateError("Start time and end time are required for timed events.");
        return;
      }
      const mins = computeDurationMinutes(
        draft.start_date,
        draft.start_time,
        effEndDate,
        draft.end_time
      );
      if (mins === null || mins <= 0) {
        setCreateError("End date and time must be after the start date and time.");
        return;
      }
    }

    setCreating(true);
    setCreateError(null);
    try {
      const created = await apiRequest("/calendar/events", {
        method: "POST",
        body: JSON.stringify({
          title: draft.title.trim(),
          start_date: draft.start_date,
          start_time: draft.all_day ? null : draft.start_time,
          end_date: effEndDate,
          end_time: draft.all_day ? null : draft.end_time,
          all_day: draft.all_day,
          timezone: draft.timezone,
          location: (draft.location || "").trim(),
          description: draft.description || "",
          attendees: draft.attendees || [],
          calendar_id: draft.calendar_id || "primary",
          reminders: draft.reminders || [],
          recurrence_rule: draft.recurrence_rule || null,
          idempotency_key: idempotencyKey,
        }),
      });
      setCreatedResult(created);
      pushToast(`Created "${created.summary}" in Google Calendar!`, "success");
      onCreated?.(created);
    } catch (err) {
      const msg = err instanceof Error ? err.message : "Failed to create event in Google Calendar.";
      setCreateError(msg);
      pushToast(msg, "error");
    } finally {
      setCreating(false);
    }
  };

  const incomingToApply = pendingIncomingDraft || confirmOverwriteDraft;
  const liveDurationMins =
    !draft.all_day && draft.start_time && draft.end_time
      ? computeDurationMinutes(
          draft.start_date,
          draft.start_time,
          draft.end_date || draft.start_date,
          draft.end_time
        )
      : null;

  return (
    <div className="cal-popup" role="dialog" aria-label="Google Calendar Event Popup">
      <div className="cal-popup__header">
        <div className="gmail-popup__title-row">
          <Calendar size={15} style={{ color: "var(--cal)", flexShrink: 0 }} />
          <span className="gmail-popup__title">
            {minimized ? draft.title || "New Calendar Event" : "Google Calendar Event"}
          </span>
          {isUserEdited ? (
            <span className="composer-origin-pill composer-origin-pill--edited">
              <Edit3 size={10} />
              User Edited
            </span>
          ) : (
            <span className="composer-origin-pill composer-origin-pill--cal">
              <Sparkles size={10} />
              AI Generated
            </span>
          )}
          {!minimized && draft.default_duration_applied && !isUserEdited && (
            <span className="tag" style={{ fontSize: "0.65rem" }}>Default 1 hr</span>
          )}
        </div>

        <div style={{ display: "flex", gap: "4px", flexShrink: 0 }}>
          <button
            type="button"
            onClick={() => setMinimized((m) => !m)}
            className="btn-icon"
            title={minimized ? "Expand event composer" : "Minimize event composer"}
          >
            {minimized ? <Maximize2 size={14} /> : <Minimize2 size={14} />}
          </button>
          <button
            type="button"
            onClick={onClose}
            className="btn-icon btn-icon--danger"
            title="Close calendar popup"
          >
            <X size={15} />
          </button>
        </div>
      </div>

      {!minimized && (
        <div className="cal-popup__scroll">
          {incomingToApply && (
            <div className="composer-overwrite-bar">
              <span>You manually edited this event. Replace your edits with the new AI update?</span>
              <div className="composer-overwrite-actions">
                <button
                  type="button"
                  onClick={() => {
                    if (pendingIncomingDraft) onDiscardPendingIncoming();
                    setConfirmOverwriteDraft(null);
                  }}
                  className="btn btn-secondary btn-sm"
                >
                  Keep My Edits
                </button>
                <button
                  type="button"
                  onClick={() => {
                    if (pendingIncomingDraft) {
                      onApplyAiDraft(pendingIncomingDraft);
                      onDiscardPendingIncoming();
                    } else if (confirmOverwriteDraft) {
                      applyAiDraft(confirmOverwriteDraft);
                    }
                  }}
                  className="btn btn-cal btn-sm"
                >
                  Overwrite Event
                </button>
              </div>
            </div>
          )}

          {draft.missing_info_hint && (
            <div className="composer-hint-bar">{draft.missing_info_hint}</div>
          )}

          {!googleConnected && (
            <div className="composer-overwrite-bar">
              <span>
                Google account is not connected yet. Connect Google in Integrations before creating this event.
              </span>
            </div>
          )}

          <div className="cal-popup__body">
            <input
              type="text"
              value={draft.title}
              onChange={(e) => prepareEditMutation({ ...draft, title: e.target.value })}
              placeholder="Add event title"
              className="cal-popup__title-input"
            />

            <div className="cal-time-card">
              <div className="cal-time-card__top">
                <span className="cal-time-card__heading">
                  <Clock size={14} style={{ color: "var(--cal)" }} />
                  <span>Date & Time</span>
                  {!draft.all_day && liveDurationMins !== null && (
                    <span className="cal-duration-pill">{formatDurationLabel(liveDurationMins)}</span>
                  )}
                </span>

                <label className="cal-allday-toggle">
                  <input
                    type="checkbox"
                    checked={Boolean(draft.all_day)}
                    onChange={(e) => handleToggleAllDay(e.target.checked)}
                  />
                  <span>All day</span>
                </label>
              </div>

              <div className="cal-dt-grid">
                <div className="cal-dt-row">
                  <span className="cal-dt-label">Start</span>
                  <input
                    type="date"
                    value={draft.start_date}
                    onChange={(e) => handleStartChange(e.target.value, draft.start_time)}
                    className="cal-dt-input cal-dt-input--date"
                  />
                  {!draft.all_day && (
                    <input
                      type="time"
                      value={draft.start_time || "09:00"}
                      onChange={(e) => handleStartChange(draft.start_date, e.target.value)}
                      className="cal-dt-input cal-dt-input--time"
                    />
                  )}
                </div>

                <div className="cal-dt-row">
                  <span className="cal-dt-label">End</span>
                  <input
                    type="date"
                    value={draft.end_date || draft.start_date}
                    onChange={(e) => handleEndChange(e.target.value, draft.end_time)}
                    className="cal-dt-input cal-dt-input--date"
                  />
                  {!draft.all_day && (
                    <input
                      type="time"
                      value={draft.end_time || "10:00"}
                      onChange={(e) =>
                        handleEndChange(draft.end_date || draft.start_date, e.target.value)
                      }
                      className="cal-dt-input cal-dt-input--time"
                    />
                  )}
                </div>
              </div>

              <div className="cal-presets-row">
                {!draft.all_day && (
                  <div className="cal-preset-pills">
                    <span style={{ fontSize: "0.7rem", color: "var(--text-muted)", marginRight: "2px" }}>
                      Duration:
                    </span>
                    {DURATION_PRESETS.map((p) => (
                      <button
                        key={p.minutes}
                        type="button"
                        onClick={() => handleDurationPreset(p.minutes)}
                        className={`cal-preset-btn ${
                          liveDurationMins === p.minutes ? "cal-preset-btn--active" : ""
                        }`}
                      >
                        {p.label}
                      </button>
                    ))}
                  </div>
                )}

                <div style={{ display: "inline-flex", alignItems: "center", gap: "6px", marginLeft: "auto" }}>
                  <Globe size={13} className="cal-field-icon" />
                  <select
                    value={draft.timezone}
                    onChange={(e) => prepareEditMutation({ ...draft, timezone: e.target.value })}
                    className="cal-inline-select"
                  >
                    {timezoneOptions.map((tz) => (
                      <option key={tz} value={tz}>
                        {tz}
                      </option>
                    ))}
                  </select>
                </div>
              </div>

              <div className="cal-field-row">
                <Repeat size={14} className="cal-field-icon" />
                <select
                  value={draft.recurrence_rule || ""}
                  onChange={(e) =>
                    prepareEditMutation({
                      ...draft,
                      recurrence_rule: e.target.value || null,
                    })
                  }
                  className="cal-inline-select"
                >
                  {RECURRENCE_PRESETS.map((opt) => (
                    <option key={opt.value || "none"} value={opt.value}>
                      {opt.label}
                    </option>
                  ))}
                  {draft.recurrence_rule &&
                    !RECURRENCE_PRESETS.some((p) => p.value === draft.recurrence_rule) && (
                      <option value={draft.recurrence_rule}>Custom ({draft.recurrence_rule})</option>
                    )}
                </select>
              </div>
            </div>

            <div style={{ display: "flex", flexDirection: "column", gap: "6px" }}>
              <div className="cal-field-row">
                <Users size={15} className="cal-field-icon" />
                <input
                  type="text"
                  value={guestInput}
                  onChange={(e) => setGuestInput(e.target.value)}
                  onKeyDown={(e) => {
                    if (e.key === "Enter" || e.key === ",") {
                      e.preventDefault();
                      addAttendeesFromInput();
                    }
                  }}
                  placeholder="Add guests (e.g. vijay@example.com) and press Enter"
                  className="input"
                  style={{ height: "32px", fontSize: "0.78rem" }}
                />
                <button type="button" onClick={addAttendeesFromInput} className="btn btn-secondary btn-sm">
                  <Plus size={12} />
                  <span>Add</span>
                </button>
              </div>

              {(draft.attendees || []).length > 0 && (
                <div className="cal-guests-chips">
                  {draft.attendees.map((email) => (
                    <span key={email} className="cal-guest-chip">
                      <span>{email}</span>
                      <button
                        type="button"
                        onClick={() => removeAttendee(email)}
                        className="btn-icon btn-icon--danger"
                        style={{ width: "16px", height: "16px" }}
                        title={`Remove ${email}`}
                      >
                        <X size={11} />
                      </button>
                    </span>
                  ))}
                </div>
              )}
            </div>

            <div className="cal-field-row">
              <MapPin size={15} className="cal-field-icon" />
              <input
                type="text"
                value={draft.location || ""}
                onChange={(e) => prepareEditMutation({ ...draft, location: e.target.value })}
                placeholder="Add location or meeting link"
                className="input"
                style={{ height: "32px", fontSize: "0.78rem" }}
              />
            </div>

            <div className="cal-meta-grid">
              <div className="cal-field-row">
                <Calendar size={15} className="cal-field-icon" />
                <select
                  value={draft.calendar_id || "primary"}
                  onChange={(e) => prepareEditMutation({ ...draft, calendar_id: e.target.value })}
                  className="select"
                  style={{ height: "32px", fontSize: "0.78rem" }}
                >
                  {calendars.length > 0 ? (
                    calendars.map((c) => (
                      <option key={c.id} value={c.id}>
                        {c.summary}
                        {c.primary ? " (Primary)" : ""}
                      </option>
                    ))
                  ) : (
                    <option value="primary">Primary Calendar</option>
                  )}
                </select>
              </div>

              <div className="cal-reminders-col">
                {(draft.reminders || []).map((rem, idx) => (
                  <div key={idx} className="cal-reminder-row">
                    <Bell size={14} className="cal-field-icon" />
                    <select
                      value={rem.method}
                      onChange={(e) =>
                        updateReminder(idx, {
                          method: e.target.value === "email" ? "email" : "popup",
                        })
                      }
                      className="cal-inline-select"
                    >
                      <option value="popup">Popup</option>
                      <option value="email">Email</option>
                    </select>
                    <select
                      value={rem.minutes}
                      onChange={(e) => updateReminder(idx, { minutes: Number(e.target.value) })}
                      className="cal-inline-select"
                      style={{ flex: 1 }}
                    >
                      <option value={5}>5 min before</option>
                      <option value={10}>10 min before</option>
                      <option value={15}>15 min before</option>
                      <option value={30}>30 min before</option>
                      <option value={60}>1 hour before</option>
                      <option value={1440}>1 day before</option>
                    </select>
                    <button
                      type="button"
                      onClick={() => removeReminder(idx)}
                      className="btn-icon btn-icon--danger"
                      style={{ width: "24px", height: "24px" }}
                      title="Remove reminder"
                    >
                      <Trash2 size={12} />
                    </button>
                  </div>
                ))}
                {(draft.reminders || []).length < 5 && (
                  <button
                    type="button"
                    onClick={addReminder}
                    className="btn btn-ghost btn-sm"
                    style={{ alignSelf: "flex-start", color: "var(--cal)" }}
                  >
                    <Plus size={12} />
                    <span>Add reminder</span>
                  </button>
                )}
              </div>
            </div>

            <textarea
              rows={3}
              value={draft.description || ""}
              onChange={(e) => prepareEditMutation({ ...draft, description: e.target.value })}
              placeholder="Add description or agenda..."
              className="textarea"
              style={{ fontSize: "0.8rem" }}
            />

            {createError && (
              <div className="alert alert--error">
                <AlertCircle size={15} style={{ flexShrink: 0, marginTop: "1px" }} />
                <span>{createError}</span>
              </div>
            )}

            {createdResult && (
              <div className="alert alert--success" style={{ justifyContent: "space-between", alignItems: "center" }}>
                <span style={{ display: "inline-flex", alignItems: "center", gap: "8px", minWidth: 0 }}>
                  <CalendarCheck2 size={15} style={{ flexShrink: 0 }} />
                  <span style={{ overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>
                    Created in Google Calendar (ID: {createdResult.event_id})
                  </span>
                </span>
                {createdResult.html_link && (
                  <a
                    href={createdResult.html_link}
                    target="_blank"
                    rel="noreferrer"
                    style={{ display: "inline-flex", alignItems: "center", gap: "4px", fontWeight: 600, flexShrink: 0 }}
                  >
                    <span>Open</span>
                    <ExternalLink size={12} />
                  </a>
                )}
              </div>
            )}
          </div>

          <div className="cal-popup__footer">
            <div className="cal-popup__footer-group">
              <button
                type="button"
                disabled={regenerating || creating}
                onClick={() => runRegenerate()}
                className="btn btn-secondary btn-sm"
                title="Regenerate event details while preserving date, time, and attendees"
              >
                <RefreshCw size={12} className={regenerating ? "spin" : ""} />
                <span>Regenerate</span>
              </button>
              <button
                type="button"
                disabled={regenerating || creating}
                onClick={() => runRegenerate("Make this event two hours long.")}
                className="btn btn-secondary btn-sm"
              >
                Make 2 hrs
              </button>
              <button
                type="button"
                disabled={regenerating || creating}
                onClick={() => runRegenerate("Write a concise structured agenda in the description.")}
                className="btn btn-secondary btn-sm"
              >
                Add Agenda
              </button>
            </div>

            <div className="cal-popup__footer-group">
              <button type="button" onClick={onClose} className="btn btn-ghost btn-sm">
                Cancel
              </button>
              <button
                type="button"
                disabled={creating || Boolean(createdResult)}
                onClick={handleCreateEvent}
                className="btn btn-cal"
              >
                {creating ? (
                  <>
                    <Loader2 size={14} className="spin" />
                    <span>Creating...</span>
                  </>
                ) : createdResult ? (
                  <>
                    <CalendarCheck2 size={14} />
                    <span>Created</span>
                  </>
                ) : (
                  <>
                    <Calendar size={14} />
                    <span>Create Event</span>
                  </>
                )}
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}

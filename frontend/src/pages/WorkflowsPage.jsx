import React, { useCallback, useEffect, useState } from "react";
import {
  Calendar,
  Clock,
  Edit3,
  Pause,
  Play,
  Plus,
  RefreshCw,
  ShieldAlert,
  Sparkles,
  Trash2,
  Workflow as WorkflowIcon,
  X,
} from "lucide-react";
import { WorkflowDraftCard } from "../components/chat/WorkflowDraftCard.jsx";
import { ConfirmDialog } from "../components/ui/ConfirmDialog.jsx";
import { EmptyState } from "../components/ui/EmptyState.jsx";
import { SkeletonList } from "../components/ui/Skeleton.jsx";
import { StatusBadge } from "../components/ui/StatusBadge.jsx";
import { useToast } from "../components/ui/ToastContext.jsx";
import { useAuth } from "../context/AuthContext.jsx";
import { apiRequest } from "../lib/api.js";
import {
  INTERVAL_OPTIONS,
  SCHEDULE_PRESETS,
  WEEKDAY_OPTIONS,
  WORKFLOW_TIMEZONES,
  buildScheduleFromDraft,
  parseCronToScheduleDraft,
} from "../lib/workflowSchedule.js";
import "./WorkflowsPage.css";

export function WorkflowsPage({ onActivityChanged }) {
  const { user } = useAuth();
  const { pushToast } = useToast();
  const [workflows, setWorkflows] = useState([]);
  const [loading, setLoading] = useState(true);
  const [instruction, setInstruction] = useState("");
  const [planning, setPlanning] = useState(false);
  const [draft, setDraft] = useState(null);
  const [selectedWorkflow, setSelectedWorkflow] = useState(null);
  const [executions, setExecutions] = useState([]);
  const [runningId, setRunningId] = useState(null);

  const [editingWorkflow, setEditingWorkflow] = useState(null);
  const [editName, setEditName] = useState("");
  const [editDescription, setEditDescription] = useState("");
  const [editTriggerType, setEditTriggerType] = useState("scheduled");
  const [editSched, setEditSched] = useState(() =>
    parseCronToScheduleDraft(null, "Asia/Kolkata")
  );
  const [savingEdit, setSavingEdit] = useState(false);

  const [deleteTarget, setDeleteTarget] = useState(null);
  const [deleting, setDeleting] = useState(false);

  const loadWorkflows = useCallback(async () => {
    try {
      const list = await apiRequest("/workflows");
      setWorkflows(list);
      if (selectedWorkflow) {
        const refreshed = list.find((w) => w.id === selectedWorkflow.id) || null;
        setSelectedWorkflow(refreshed);
      }
    } catch (err) {
      pushToast(err instanceof Error ? err.message : "Failed to load workflows", "error");
    } finally {
      setLoading(false);
    }
  }, [pushToast, selectedWorkflow]);

  useEffect(() => {
    loadWorkflows();
    const timer = setInterval(loadWorkflows, 15000);
    return () => clearInterval(timer);
  }, []); // eslint-disable-line react-hooks/exhaustive-deps

  const loadExecutions = async (wfId) => {
    try {
      const list = await apiRequest(`/workflows/${wfId}/executions`);
      setExecutions(list);
    } catch (err) {
      pushToast(err instanceof Error ? err.message : "Failed to load execution history", "error");
    }
  };

  const handlePlan = async (e) => {
    e.preventDefault();
    if (!instruction.trim()) return;
    setPlanning(true);
    setDraft(null);
    try {
      const planned = await apiRequest("/workflows/plan", {
        method: "POST",
        body: JSON.stringify({ instruction: instruction.trim() }),
      });
      setDraft(planned);
      pushToast("Workflow plan generated. Review and confirm below.", "info");
    } catch (err) {
      pushToast(err instanceof Error ? err.message : "Could not generate workflow plan", "error");
    } finally {
      setPlanning(false);
    }
  };

  const handleRunNow = async (wf) => {
    setRunningId(wf.id);
    try {
      const rec = await apiRequest(`/workflows/${wf.id}/run`, {
        method: "POST",
        headers: { "X-Idempotency-Key": `manual:${wf.id}:${Date.now()}` },
      });
      pushToast(
        rec.status === "completed"
          ? `Workflow "${wf.name}" executed successfully!`
          : rec.status === "waiting_approval"
            ? `Workflow "${wf.name}" paused awaiting your approval in Activity.`
            : `Workflow "${wf.name}" finished with status: ${rec.status}`,
        rec.status === "failed" ? "error" : "info"
      );
      await loadWorkflows();
      if (selectedWorkflow?.id === wf.id) {
        await loadExecutions(wf.id);
      }
      onActivityChanged?.();
    } catch (err) {
      pushToast(err instanceof Error ? err.message : "Execution failed", "error");
    } finally {
      setRunningId(null);
    }
  };

  const handleToggleStatus = async (wf) => {
    const endpoint =
      wf.status === "active" ? `/workflows/${wf.id}/pause` : `/workflows/${wf.id}/activate`;
    try {
      await apiRequest(endpoint, { method: "POST" });
      pushToast(wf.status === "active" ? `Paused "${wf.name}"` : `Activated "${wf.name}"`, "success");
      await loadWorkflows();
    } catch (err) {
      pushToast(err instanceof Error ? err.message : "Failed to update workflow status", "error");
    }
  };

  const confirmDeleteWorkflow = async () => {
    if (!deleteTarget) return;
    setDeleting(true);
    try {
      await apiRequest(`/workflows/${deleteTarget.id}`, { method: "DELETE" });
      if (selectedWorkflow?.id === deleteTarget.id) setSelectedWorkflow(null);
      pushToast(`Deleted "${deleteTarget.name}"`, "info");
      setDeleteTarget(null);
      await loadWorkflows();
    } catch (err) {
      pushToast(err instanceof Error ? err.message : "Delete failed", "error");
    } finally {
      setDeleting(false);
    }
  };

  const openEditModal = (wf) => {
    const parsed = parseCronToScheduleDraft(wf.schedule, user?.timezone || "Asia/Kolkata");
    setEditingWorkflow(wf);
    setEditName(wf.name);
    setEditDescription(wf.description || "");
    setEditTriggerType(wf.trigger_type || "manual");
    setEditSched(parsed);
  };

  const toggleEditWeekday = (dayVal) => {
    setEditSched((prev) => {
      const exists = prev.days.includes(dayVal);
      const nextDays = exists
        ? prev.days.filter((d) => d !== dayVal)
        : [...prev.days, dayVal];
      const ordered = WEEKDAY_OPTIONS.map((w) => w.value).filter((v) => nextDays.includes(v));
      return { ...prev, days: ordered.length > 0 ? ordered : [dayVal] };
    });
  };

  const handleSaveEdit = async (e) => {
    e.preventDefault();
    if (!editingWorkflow || !editName.trim()) return;
    setSavingEdit(true);
    try {
      const payload = {
        name: editName.trim(),
        description: editDescription.trim() || editingWorkflow.description,
        trigger_type: editTriggerType,
      };
      if (editTriggerType === "scheduled") {
        const built = buildScheduleFromDraft(editSched);
        if (!built.cron_expression) {
          pushToast("Please choose a valid schedule.", "error");
          setSavingEdit(false);
          return;
        }
        payload.schedule = {
          cron_expression: built.cron_expression,
          human_readable: built.human_readable,
          timezone: built.timezone,
          enabled: editingWorkflow.status === "active",
        };
      }
      await apiRequest(`/workflows/${editingWorkflow.id}`, {
        method: "PATCH",
        body: JSON.stringify(payload),
      });
      setEditingWorkflow(null);
      pushToast("Workflow schedule & details updated.", "success");
      await loadWorkflows();
    } catch (err) {
      pushToast(err instanceof Error ? err.message : "Update failed", "error");
    } finally {
      setSavingEdit(false);
    }
  };

  return (
    <div className="page-scroll">
      <div className="page-container">
        <div className="page-header">
          <div>
            <h1 className="page-title">Workflows</h1>
            <p className="page-subtitle">
              Turn natural-language instructions into scheduled, audited automations.
            </p>
          </div>
          <button type="button" onClick={loadWorkflows} className="btn btn-secondary btn-sm">
            <RefreshCw size={13} />
            <span>Refresh</span>
          </button>
        </div>

        <form onSubmit={handlePlan} className="card wf-builder">
          <div className="wf-builder__label">
            <Sparkles size={14} />
            <span>Create Workflow from Natural Language</span>
          </div>
          <div className="wf-builder__row">
            <input
              type="text"
              value={instruction}
              onChange={(e) => setInstruction(e.target.value)}
              placeholder="e.g. Every morning at 8 AM, check my important emails, prepare a summary of my calendar and notify me."
              className="input"
              style={{ flex: 1 }}
            />
            <button
              type="submit"
              disabled={planning || !instruction.trim()}
              className="btn btn-primary"
            >
              <Plus size={14} />
              <span>{planning ? "Planning..." : "Generate Workflow"}</span>
            </button>
          </div>
          {draft && (
            <WorkflowDraftCard
              draft={draft}
              onSaved={() => {
                setDraft(null);
                setInstruction("");
                loadWorkflows();
              }}
            />
          )}
        </form>

        {loading ? (
          <SkeletonList count={4} height={92} />
        ) : workflows.length === 0 ? (
          <EmptyState
            icon={WorkflowIcon}
            title="No workflows created yet"
            description="Describe a recurring or manual workflow above or inside AI Assistant to review its steps and activate it."
          />
        ) : (
          <div className="wf-grid">
            <div className="wf-list">
              {workflows.map((wf) => {
                const selected = selectedWorkflow?.id === wf.id;
                return (
                  <div
                    key={wf.id}
                    onClick={() => {
                      setSelectedWorkflow(wf);
                      loadExecutions(wf.id);
                    }}
                    className={`card card-interactive wf-card ${selected ? "card-selected" : ""}`}
                  >
                    <div className="wf-card__head">
                      <div style={{ minWidth: 0, flex: 1 }}>
                        <div className="wf-card__title-row">
                          <h3 className="wf-card__title">{wf.name}</h3>
                          <StatusBadge status={wf.status} />
                        </div>
                        <p className="wf-card__desc">{wf.description}</p>
                      </div>

                      <div className="wf-card__actions" onClick={(e) => e.stopPropagation()}>
                        <button
                          type="button"
                          disabled={runningId === wf.id}
                          onClick={() => handleRunNow(wf)}
                          className="btn btn-primary btn-sm"
                          title="Run workflow manually now"
                        >
                          <Play size={12} />
                          <span>{runningId === wf.id ? "Running..." : "Run Now"}</span>
                        </button>
                        <button
                          type="button"
                          onClick={() => handleToggleStatus(wf)}
                          className="btn-icon"
                          title={wf.status === "active" ? "Pause workflow" : "Activate workflow"}
                        >
                          {wf.status === "active" ? <Pause size={14} /> : <Play size={14} />}
                        </button>
                        <button
                          type="button"
                          onClick={() => openEditModal(wf)}
                          className="btn-icon"
                          title="Edit workflow"
                        >
                          <Edit3 size={14} />
                        </button>
                        <button
                          type="button"
                          onClick={() => setDeleteTarget(wf)}
                          className="btn-icon btn-icon--danger"
                          title="Delete workflow"
                        >
                          <Trash2 size={14} />
                        </button>
                      </div>
                    </div>

                    <div className="wf-card__meta">
                      <span className="wf-card__meta-item" style={{ textTransform: "capitalize" }}>
                        <Calendar size={12} />
                        <span>Trigger: {wf.trigger_type}</span>
                      </span>
                      {wf.schedule && (
                        <span className="wf-card__meta-item">
                          <Clock size={12} style={{ color: "var(--brand)" }} />
                          <span>{wf.schedule.human_readable}</span>
                        </span>
                      )}
                      {wf.schedule?.next_run_at && (
                        <span>Next: {new Date(wf.schedule.next_run_at).toLocaleString()}</span>
                      )}
                      {wf.last_run_at && (
                        <span>
                          Last: {new Date(wf.last_run_at).toLocaleString()} ({wf.last_status || "unknown"})
                        </span>
                      )}
                    </div>
                  </div>
                );
              })}
            </div>

            <div>
              {selectedWorkflow ? (
                <div className="card-elevated wf-inspector">
                  <div>
                    <h3 style={{ margin: 0, fontSize: "0.95rem", fontWeight: 600 }}>
                      {selectedWorkflow.name}
                    </h3>
                    <p style={{ margin: "4px 0 0", fontSize: "0.76rem", color: "var(--text-secondary)" }}>
                      Original prompt: "{selectedWorkflow.original_instruction}"
                    </p>
                  </div>

                  <div>
                    <div className="wf-inspector__eyebrow">
                      Workflow Steps ({selectedWorkflow.steps.length})
                    </div>
                    <div style={{ display: "flex", flexDirection: "column", gap: "6px" }}>
                      {selectedWorkflow.steps.map((s) => (
                        <div key={s.step_order} className="wf-step-item">
                          <div style={{ display: "flex", justifyContent: "space-between", gap: "8px" }}>
                            <span style={{ fontWeight: 600 }}>
                              {s.step_order}. {s.name}
                            </span>
                            {s.requires_confirmation && (
                              <span
                                style={{
                                  display: "inline-flex",
                                  alignItems: "center",
                                  gap: "4px",
                                  fontSize: "0.68rem",
                                  color: "var(--warn)",
                                }}
                              >
                                <ShieldAlert size={11} />
                                Approval
                              </span>
                            )}
                          </div>
                          <div className="mono" style={{ marginTop: "3px", fontSize: "0.7rem", color: "var(--brand)" }}>
                            {s.tool_name}
                          </div>
                        </div>
                      ))}
                    </div>
                  </div>

                  <div>
                    <div className="wf-inspector__eyebrow">Recent Executions</div>
                    {executions.length === 0 ? (
                      <p style={{ margin: 0, fontSize: "0.76rem", color: "var(--text-muted)" }}>
                        No executions recorded yet. Click "Run Now" to test.
                      </p>
                    ) : (
                      <div className="wf-exec-list">
                        {executions.map((ex) => (
                          <div key={ex.id} className="wf-exec-item">
                            <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between" }}>
                              <StatusBadge status={ex.status} />
                              <span style={{ fontSize: "0.69rem", color: "var(--text-muted)" }}>
                                {new Date(ex.started_at).toLocaleString()}
                              </span>
                            </div>
                            {ex.summary_output && (
                              <p style={{ margin: 0, color: "var(--text-secondary)", whiteSpace: "pre-wrap" }}>
                                {ex.summary_output}
                              </p>
                            )}
                            {ex.error_message && (
                              <p style={{ margin: 0, color: "var(--danger)", fontSize: "0.72rem" }}>
                                {ex.error_message}
                              </p>
                            )}
                          </div>
                        ))}
                      </div>
                    )}
                  </div>
                </div>
              ) : (
                <div className="wf-inspector__empty">
                  Select a workflow card to inspect its steps and execution history.
                </div>
              )}
            </div>
          </div>
        )}
      </div>

      {/* Edit Workflow Modal Dialog */}
      {editingWorkflow && (
        <div
          className="modal-backdrop"
          role="dialog"
          aria-modal="true"
          onClick={() => !savingEdit && setEditingWorkflow(null)}
        >
          <form
            className="modal-card modal-card--wide"
            onClick={(e) => e.stopPropagation()}
            onSubmit={handleSaveEdit}
          >
            <div className="modal-header">
              <div className="modal-title-wrap">
                <div className="modal-icon-badge modal-icon-badge--brand">
                  <Edit3 size={15} />
                </div>
                <h3 className="modal-title">Edit Workflow</h3>
              </div>
              <button
                type="button"
                disabled={savingEdit}
                onClick={() => setEditingWorkflow(null)}
                className="btn-icon"
              >
                <X size={16} />
              </button>
            </div>

            <div className="modal-body">
              <div className="field-group">
                <label className="field-label">Workflow Name</label>
                <input
                  required
                  value={editName}
                  onChange={(e) => setEditName(e.target.value)}
                  className="input"
                />
              </div>

              <div className="field-group">
                <label className="field-label">Description</label>
                <textarea
                  rows={2}
                  value={editDescription}
                  onChange={(e) => setEditDescription(e.target.value)}
                  className="textarea"
                />
              </div>

              <div className="field-group">
                <label className="field-label">Trigger Mode</label>
                <div className="wf-mode-toggle" role="group" aria-label="Workflow trigger type">
                  <button
                    type="button"
                    onClick={() => setEditTriggerType("scheduled")}
                    className={`wf-mode-btn ${editTriggerType === "scheduled" ? "wf-mode-btn--active" : ""}`}
                  >
                    <Clock size={13} />
                    <span>Scheduled</span>
                  </button>
                  <button
                    type="button"
                    onClick={() => setEditTriggerType("manual")}
                    className={`wf-mode-btn ${editTriggerType === "manual" ? "wf-mode-btn--active" : ""}`}
                  >
                    <Play size={13} />
                    <span>Manual Only</span>
                  </button>
                </div>
              </div>

              {editTriggerType === "scheduled" && (
                <div className="wf-sched-box">
                  <div className="modal-grid-2">
                    {editSched.repeat === "interval" ? (
                      <div className="field-group">
                        <label className="field-label">Repeat Interval</label>
                        <select
                          value={editSched.intervalMinutes}
                          onChange={(e) =>
                            setEditSched((prev) => ({
                              ...prev,
                              intervalMinutes: e.target.value,
                            }))
                          }
                          className="select"
                        >
                          {!INTERVAL_OPTIONS.some((o) => o.value === editSched.intervalMinutes) && (
                            <option value={editSched.intervalMinutes}>
                              Every {editSched.intervalMinutes} minutes
                            </option>
                          )}
                          {INTERVAL_OPTIONS.map((opt) => (
                            <option key={opt.value} value={opt.value}>
                              {opt.label}
                            </option>
                          ))}
                        </select>
                      </div>
                    ) : (
                      <div className="field-group">
                        <label className="field-label">Time</label>
                        <input
                          type="time"
                          required
                          value={editSched.time}
                          onChange={(e) =>
                            setEditSched((prev) => ({
                              ...prev,
                              time: e.target.value,
                            }))
                          }
                          className="input"
                        />
                      </div>
                    )}

                    <div className="field-group">
                      <label className="field-label">Repeat / Date</label>
                      <select
                        value={editSched.repeat}
                        onChange={(e) =>
                          setEditSched((prev) => ({ ...prev, repeat: e.target.value }))
                        }
                        className="select"
                      >
                        <option value="interval">Every few minutes / hourly</option>
                        <option value="daily">Every day</option>
                        <option value="weekdays">Weekdays (Mon–Fri)</option>
                        <option value="weekly">Specific days of week</option>
                        <option value="monthly">Monthly on day</option>
                        <option value="specific_date">Specific date</option>
                      </select>
                    </div>
                  </div>

                  {editSched.repeat === "specific_date" && (
                    <div className="field-group">
                      <label className="field-label">Run on Date</label>
                      <input
                        type="date"
                        required
                        value={editSched.specificDate}
                        onChange={(e) =>
                          setEditSched((prev) => ({ ...prev, specificDate: e.target.value }))
                        }
                        className="input"
                      />
                    </div>
                  )}

                  {editSched.repeat === "weekly" && (
                    <div className="field-group">
                      <label className="field-label">Select Days</label>
                      <div className="wf-day-pills">
                        {WEEKDAY_OPTIONS.map((d) => {
                          const active = editSched.days.includes(d.value);
                          return (
                            <button
                              key={d.value}
                              type="button"
                              onClick={() => toggleEditWeekday(d.value)}
                              className={`wf-day-pill ${active ? "wf-day-pill--active" : ""}`}
                            >
                              {d.label}
                            </button>
                          );
                        })}
                      </div>
                    </div>
                  )}

                  {editSched.repeat === "monthly" && (
                    <div className="field-group">
                      <label className="field-label">Day of Month (1–31)</label>
                      <input
                        type="number"
                        min={1}
                        max={31}
                        value={editSched.monthDay}
                        onChange={(e) =>
                          setEditSched((prev) => ({ ...prev, monthDay: e.target.value }))
                        }
                        className="input"
                      />
                    </div>
                  )}

                  <div className="field-group">
                    <label className="field-label">Timezone</label>
                    <select
                      value={editSched.timezone}
                      onChange={(e) =>
                        setEditSched((prev) => ({ ...prev, timezone: e.target.value }))
                      }
                      className="select"
                    >
                      {!WORKFLOW_TIMEZONES.includes(editSched.timezone) && (
                        <option value={editSched.timezone}>{editSched.timezone}</option>
                      )}
                      {WORKFLOW_TIMEZONES.map((tz) => (
                        <option key={tz} value={tz}>
                          {tz}
                        </option>
                      ))}
                    </select>
                  </div>

                  <div>
                    <span className="field-label">Quick Presets</span>
                    <div className="wf-cron-presets">
                      {SCHEDULE_PRESETS.map((p) => (
                        <button
                          key={p.label}
                          type="button"
                          onClick={() =>
                            setEditSched((prev) => ({
                              ...prev,
                              time: p.time,
                              repeat: p.repeat,
                              intervalMinutes: p.intervalMinutes || "15",
                              days: p.days,
                            }))
                          }
                          className="btn btn-secondary btn-sm"
                        >
                          {p.label}
                        </button>
                      ))}
                    </div>
                  </div>

                  <div className="wf-sched-preview">
                    <div>
                      <strong>Schedule preview:</strong>{" "}
                      {buildScheduleFromDraft(editSched).human_readable} ({editSched.timezone})
                    </div>
                  </div>
                </div>
              )}
            </div>

            <div className="modal-footer">
              <button
                type="button"
                disabled={savingEdit}
                onClick={() => setEditingWorkflow(null)}
                className="btn btn-secondary"
              >
                Cancel
              </button>
              <button type="submit" disabled={savingEdit} className="btn btn-primary">
                {savingEdit ? "Saving..." : "Save Changes"}
              </button>
            </div>
          </form>
        </div>
      )}

      {/* Delete Workflow Confirmation Modal */}
      <ConfirmDialog
        open={Boolean(deleteTarget)}
        title="Delete workflow?"
        description={`This will permanently remove "${deleteTarget?.name || ""}" and cancel any future scheduled triggers.`}
        confirmLabel="Delete Workflow"
        busy={deleting}
        onConfirm={confirmDeleteWorkflow}
        onCancel={() => !deleting && setDeleteTarget(null)}
      />
    </div>
  );
}

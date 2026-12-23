import React, { useState } from "react";
import { Calendar, CheckCircle2, Clock, Play, ShieldAlert, Sparkles } from "lucide-react";
import { apiRequest } from "../../lib/api.js";
import { useToast } from "../ui/ToastContext.jsx";
import "./WorkflowDraftCard.css";

export function WorkflowDraftCard({ draft, onSaved }) {
  const { pushToast } = useToast();
  const [saving, setSaving] = useState(false);
  const [savedWorkflow, setSavedWorkflow] = useState(null);

  const handleSave = async (activate) => {
    setSaving(true);
    try {
      const created = await apiRequest("/workflows", {
        method: "POST",
        body: JSON.stringify({
          ...draft,
          activate_immediately: activate,
        }),
      });
      setSavedWorkflow(created);
      pushToast(
        activate
          ? `Workflow "${created.name}" activated and scheduled!`
          : `Workflow "${created.name}" saved as draft.`,
        "success"
      );
      onSaved?.(created);
    } catch (err) {
      pushToast(err instanceof Error ? err.message : "Failed to save workflow", "error");
    } finally {
      setSaving(false);
    }
  };

  return (
    <div className="wf-draft-card">
      <div className="wf-draft-card__top">
        <div>
          <div className="wf-draft-card__eyebrow">
            <Sparkles size={13} />
            <span>Proposed Structured Workflow</span>
          </div>
          <h4 className="wf-draft-card__title">{draft.name}</h4>
          <p className="wf-draft-card__desc">{draft.description}</p>
        </div>
        <span className="tag" style={{ textTransform: "capitalize" }}>
          {draft.trigger_type}
        </span>
      </div>

      <div className="wf-draft-card__chips">
        {draft.schedule && (
          <span className="tag">
            <Clock size={12} style={{ color: "var(--brand)" }} />
            <span>{draft.schedule.human_readable}</span>
          </span>
        )}
        {(draft.required_integrations || []).map((integ) => (
          <span key={integ} className="tag">
            <Calendar size={12} />
            {integ.replace(/_/g, " ")}
          </span>
        ))}
      </div>

      <div className="wf-draft-card__steps">
        {(draft.steps || []).map((step) => (
          <div key={step.step_order} className="wf-draft-step">
            <div className="wf-draft-step__left">
              <span className="wf-draft-step__num">{step.step_order}</span>
              <div>
                <div className="wf-draft-step__name">{step.name}</div>
                <div className="wf-draft-step__meta">
                  Tool: <code>{step.tool_name}</code>
                  {step.description ? ` — ${step.description}` : ""}
                </div>
              </div>
            </div>
            {step.requires_confirmation && (
              <span
                className="tag"
                style={{
                  background: "var(--warn-soft)",
                  borderColor: "var(--warn-border)",
                  color: "var(--warn)",
                }}
              >
                <ShieldAlert size={11} />
                Approval gate
              </span>
            )}
          </div>
        ))}
      </div>

      <div className="wf-draft-card__footer">
        {savedWorkflow ? (
          <div style={{ display: "flex", alignItems: "center", gap: "8px", fontSize: "0.78rem", fontWeight: 500, color: "var(--success)" }}>
            <CheckCircle2 size={15} />
            <span>
              Saved as <strong>{savedWorkflow.status}</strong> in PostgreSQL
              {savedWorkflow.schedule?.next_run_at
                ? ` · Next run: ${new Date(savedWorkflow.schedule.next_run_at).toLocaleString()}`
                : ""}
            </span>
          </div>
        ) : (
          <>
            <span style={{ fontSize: "0.75rem", color: "var(--text-secondary)" }}>
              Review steps before activating automation.
            </span>
            <div className="wf-draft-card__actions">
              <button
                type="button"
                disabled={saving}
                onClick={() => handleSave(false)}
                className="btn btn-secondary btn-sm"
              >
                Save as Draft
              </button>
              <button
                type="button"
                disabled={saving}
                onClick={() => handleSave(true)}
                className="btn btn-primary btn-sm"
              >
                <Play size={13} />
                <span>{saving ? "Activating..." : "Confirm & Activate"}</span>
              </button>
            </div>
          </>
        )}
      </div>
    </div>
  );
}

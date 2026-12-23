import React, { useEffect } from "react";
import { AlertTriangle, HelpCircle, X } from "lucide-react";
import "./Modal.css";

export function ConfirmDialog({
  open,
  title,
  description,
  confirmLabel = "Confirm",
  cancelLabel = "Cancel",
  variant = "danger",
  busy = false,
  onConfirm,
  onCancel,
}) {
  useEffect(() => {
    if (!open) return;
    const onKeyDown = (e) => {
      if (e.key === "Escape" && !busy) onCancel();
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [open, busy, onCancel]);

  if (!open) return null;

  return (
    <div
      className="modal-backdrop"
      role="dialog"
      aria-modal="true"
      aria-labelledby="confirm-dialog-title"
      onClick={() => !busy && onCancel()}
    >
      <div className="modal-card" onClick={(e) => e.stopPropagation()}>
        <div className="modal-header">
          <div className="modal-title-wrap">
            <div
              className={`modal-icon-badge ${
                variant === "danger" ? "modal-icon-badge--danger" : "modal-icon-badge--brand"
              }`}
            >
              {variant === "danger" ? <AlertTriangle size={16} /> : <HelpCircle size={16} />}
            </div>
            <h3 id="confirm-dialog-title" className="modal-title">
              {title}
            </h3>
          </div>
          <button
            type="button"
            disabled={busy}
            onClick={onCancel}
            className="btn-icon"
            aria-label="Close dialog"
          >
            <X size={16} />
          </button>
        </div>

        <div className="modal-body">
          <p className="modal-description">{description}</p>
        </div>

        <div className="modal-footer">
          <button type="button" disabled={busy} onClick={onCancel} className="btn btn-secondary">
            {cancelLabel}
          </button>
          <button
            type="button"
            disabled={busy}
            onClick={onConfirm}
            className={`btn ${variant === "danger" ? "btn-danger" : "btn-primary"}`}
          >
            {busy ? "Working..." : confirmLabel}
          </button>
        </div>
      </div>
    </div>
  );
}

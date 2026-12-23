import React from "react";
import "./StatusBadge.css";

const TONE_MAP = {
  active: "success",
  connected: "success",
  completed: "success",
  executed: "success",
  delivered: "success",
  running: "running",
  in_progress: "running",
  paused: "warn",
  waiting_approval: "warn",
  pending: "warn",
  failed: "danger",
  error: "danger",
  rejected: "danger",
  draft: "neutral",
  todo: "neutral",
  disconnected: "neutral",
};

export function StatusBadge({ status, label }) {
  const tone = TONE_MAP[status] || "neutral";
  return (
    <span className={`status-badge status-badge--${tone}`}>
      <span className="status-badge__dot" />
      {(label || status).replace(/_/g, " ")}
    </span>
  );
}

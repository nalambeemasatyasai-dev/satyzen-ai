import React, { useCallback, useEffect, useState } from "react";
import {
  Activity,
  Bell,
  Check,
  CheckCircle2,
  RefreshCw,
  ShieldAlert,
  XCircle,
} from "lucide-react";
import { EmptyState } from "../components/ui/EmptyState.jsx";
import { SkeletonList } from "../components/ui/Skeleton.jsx";
import { StatusBadge } from "../components/ui/StatusBadge.jsx";
import { useToast } from "../components/ui/ToastContext.jsx";
import { apiRequest } from "../lib/api.js";
import "./ActivityPage.css";

export function ActivityPage({ onCountsUpdated }) {
  const { pushToast } = useToast();
  const [executions, setExecutions] = useState([]);
  const [approvals, setApprovals] = useState([]);
  const [notifications, setNotifications] = useState([]);
  const [loading, setLoading] = useState(true);
  const [decidingId, setDecidingId] = useState(null);
  const [execFilter, setExecFilter] = useState("all");

  const loadAll = useCallback(async () => {
    try {
      const [execList, appList, notifList] = await Promise.all([
        apiRequest("/activity/executions"),
        apiRequest("/activity/approvals"),
        apiRequest("/activity/notifications"),
      ]);
      setExecutions(execList);
      setApprovals(appList);
      setNotifications(notifList);
      onCountsUpdated?.();
    } catch (err) {
      pushToast(err instanceof Error ? err.message : "Failed to load activity", "error");
    } finally {
      setLoading(false);
    }
  }, [onCountsUpdated, pushToast]);

  useEffect(() => {
    loadAll();
  }, [loadAll]);

  const handleDecision = async (id, decision) => {
    setDecidingId(id);
    try {
      const res = await apiRequest(`/activity/approvals/${id}/decide`, {
        method: "POST",
        body: JSON.stringify({ decision }),
      });
      pushToast(
        decision === "approve" ? `Action ${res.status}: ${res.title}` : `Rejected: ${res.title}`,
        res.status === "failed" ? "error" : "success"
      );
      await loadAll();
    } catch (err) {
      pushToast(err instanceof Error ? err.message : "Decision failed", "error");
    } finally {
      setDecidingId(null);
    }
  };

  const markAllRead = async () => {
    await apiRequest("/activity/notifications/read-all", { method: "POST" });
    await loadAll();
  };

  const pendingApprovals = approvals.filter((a) => a.status === "pending");
  const filteredExecutions =
    execFilter === "all" ? executions : executions.filter((ex) => ex.status === execFilter);

  return (
    <div className="page-scroll">
      <div className="page-container">
        <div className="page-header">
          <div>
            <h1 className="page-title">Activity & Approvals</h1>
            <p className="page-subtitle">
              Monitor workflow executions, approve sensitive actions, and review notifications.
            </p>
          </div>
          <button type="button" onClick={loadAll} className="btn btn-secondary btn-sm">
            <RefreshCw size={13} />
            <span>Refresh</span>
          </button>
        </div>

        <section>
          <div className="section-heading">
            <h2 className="section-title">
              <ShieldAlert size={15} style={{ color: "var(--warn)" }} />
              <span>Pending Approvals ({pendingApprovals.length})</span>
            </h2>
          </div>

          {loading ? (
            <SkeletonList count={1} height={78} />
          ) : pendingApprovals.length === 0 ? (
            <div className="card" style={{ padding: "14px 16px", fontSize: "0.78rem", color: "var(--text-muted)" }}>
              No sensitive actions awaiting confirmation. Queued email sends or calendar writes requiring explicit consent appear here.
            </div>
          ) : (
            <div className="approval-list">
              {pendingApprovals.map((app) => (
                <div key={app.id} className="approval-card">
                  <div className="approval-card__body">
                    <div style={{ display: "flex", alignItems: "center", gap: "8px", flexWrap: "wrap" }}>
                      <span style={{ fontSize: "0.88rem", fontWeight: 600, color: "var(--text-primary)" }}>
                        {app.title}
                      </span>
                      <StatusBadge status={app.status} />
                    </div>
                    <p style={{ margin: "4px 0 0", fontSize: "0.77rem", color: "var(--text-secondary)" }}>
                      {app.description}
                    </p>
                    <pre className="approval-card__pre">
                      {JSON.stringify(app.payload_json, null, 2)}
                    </pre>
                  </div>

                  <div className="approval-card__actions">
                    <button
                      type="button"
                      disabled={decidingId === app.id}
                      onClick={() => handleDecision(app.id, "reject")}
                      className="btn btn-danger-outline btn-sm"
                    >
                      <XCircle size={13} />
                      <span>Reject</span>
                    </button>
                    <button
                      type="button"
                      disabled={decidingId === app.id}
                      onClick={() => handleDecision(app.id, "approve")}
                      className="btn btn-emerald btn-sm"
                    >
                      <CheckCircle2 size={13} />
                      <span>Approve & Execute</span>
                    </button>
                  </div>
                </div>
              ))}
            </div>
          )}
        </section>

        <div className="activity-grid">
          <section>
            <div className="section-heading">
              <h2 className="section-title">
                <Activity size={15} style={{ color: "var(--brand)" }} />
                <span>Workflow Execution History</span>
              </h2>
              <div style={{ display: "flex", gap: "4px", flexWrap: "wrap" }}>
                {["all", "completed", "waiting_approval", "failed"].map((st) => (
                  <button
                    key={st}
                    type="button"
                    onClick={() => setExecFilter(st)}
                    className={`btn btn-sm ${execFilter === st ? "btn-primary" : "btn-secondary"}`}
                    style={{ height: "25px", fontSize: "0.69rem", textTransform: "capitalize" }}
                  >
                    {st.replace("_", " ")}
                  </button>
                ))}
              </div>
            </div>

            {loading ? (
              <SkeletonList count={3} height={86} />
            ) : filteredExecutions.length === 0 ? (
              <EmptyState
                icon={Activity}
                title="No matching workflow executions"
                description="Run a workflow manually or wait for its scheduled time to inspect execution logs."
              />
            ) : (
              <div className="exec-list">
                {filteredExecutions.map((ex) => (
                  <div key={ex.id} className="card exec-card">
                    <div className="exec-card__top">
                      <div style={{ display: "flex", alignItems: "center", gap: "8px", flexWrap: "wrap" }}>
                        <span style={{ fontSize: "0.88rem", fontWeight: 600 }}>
                          {ex.workflow_name || "Workflow"}
                        </span>
                        <StatusBadge status={ex.status} />
                        <span className="tag" style={{ textTransform: "capitalize" }}>
                          {ex.trigger_source}
                        </span>
                      </div>
                      <span style={{ fontSize: "0.71rem", color: "var(--text-muted)" }}>
                        {new Date(ex.started_at).toLocaleString()}
                      </span>
                    </div>

                    {ex.error_message && (
                      <div className="alert alert--error">{ex.error_message}</div>
                    )}

                    {ex.summary_output && <div className="exec-card__summary">{ex.summary_output}</div>}

                    {(ex.step_results_json || []).length > 0 && (
                      <div style={{ display: "flex", flexDirection: "column", gap: "4px" }}>
                        {ex.step_results_json.map((sr, i) => (
                          <div
                            key={i}
                            style={{
                              display: "flex",
                              justifyContent: "space-between",
                              fontSize: "0.72rem",
                              color: "var(--text-muted)",
                            }}
                          >
                            <span>
                              Step {String(sr.step_order)}: {String(sr.name)} (
                              <code>{String(sr.tool_name)}</code>)
                            </span>
                            <span style={{ textTransform: "capitalize", fontWeight: 600 }}>
                              {String(sr.status)}
                            </span>
                          </div>
                        ))}
                      </div>
                    )}
                  </div>
                ))}
              </div>
            )}
          </section>

          <section>
            <div className="section-heading">
              <h2 className="section-title">
                <Bell size={15} style={{ color: "var(--brand)" }} />
                <span>Notifications</span>
              </h2>
              {notifications.some((n) => !n.is_read) && (
                <button type="button" onClick={markAllRead} className="btn btn-ghost btn-sm">
                  <Check size={13} />
                  <span>Mark all read</span>
                </button>
              )}
            </div>

            {loading ? (
              <SkeletonList count={3} height={68} />
            ) : notifications.length === 0 ? (
              <div className="card" style={{ padding: "24px", textAlign: "center", fontSize: "0.78rem", color: "var(--text-muted)" }}>
                No notifications yet.
              </div>
            ) : (
              <div className="notif-feed">
                {notifications.map((n) => (
                  <div
                    key={n.id}
                    className={`card notif-card ${!n.is_read ? "notif-card--unread" : ""}`}
                  >
                    <div style={{ display: "flex", justifyContent: "space-between", gap: "8px" }}>
                      <span style={{ fontWeight: 600, color: "var(--text-primary)" }}>{n.title}</span>
                      <span className="tag" style={{ textTransform: "uppercase", fontSize: "0.65rem" }}>
                        {n.channel}
                      </span>
                    </div>
                    <p style={{ margin: 0, color: "var(--text-secondary)", whiteSpace: "pre-wrap" }}>
                      {n.message}
                    </p>
                    <div
                      style={{
                        display: "flex",
                        justifyContent: "space-between",
                        fontSize: "0.68rem",
                        color: "var(--text-muted)",
                        marginTop: "2px",
                      }}
                    >
                      <span>{new Date(n.created_at).toLocaleString()}</span>
                      <span>{n.delivery_status}</span>
                    </div>
                    {n.delivery_error && (
                      <div style={{ fontSize: "0.68rem", color: "var(--danger)" }}>
                        {n.delivery_error}
                      </div>
                    )}
                  </div>
                ))}
              </div>
            )}
          </section>
        </div>
      </div>
    </div>
  );
}

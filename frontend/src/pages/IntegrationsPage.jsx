import React, { useCallback, useEffect, useMemo, useState } from "react";
import {
  Calendar,
  ExternalLink,
  Mail,
  Play,
  Plug,
  Search,
  ShieldAlert,
  ShieldCheck,
  Terminal,
  Unlink,
} from "lucide-react";
import { ConfirmDialog } from "../components/ui/ConfirmDialog.jsx";
import { SkeletonList } from "../components/ui/Skeleton.jsx";
import { StatusBadge } from "../components/ui/StatusBadge.jsx";
import { useToast } from "../components/ui/ToastContext.jsx";
import { apiRequest } from "../lib/api.js";
import "./IntegrationsPage.css";

export function IntegrationsPage() {
  const { pushToast } = useToast();
  const [integrations, setIntegrations] = useState([]);
  const [mcpTools, setMcpTools] = useState([]);
  const [loading, setLoading] = useState(true);
  const [toolSearch, setToolSearch] = useState("");
  const [gmailPreview, setGmailPreview] = useState(null);
  const [gmailFirewall, setGmailFirewall] = useState(null);
  const [calendarPreview, setCalendarPreview] = useState(null);
  const [selectedTool, setSelectedTool] = useState(null);
  const [toolArgsText, setToolArgsText] = useState("{}");
  const [toolOutput, setToolOutput] = useState(null);
  const [invoking, setInvoking] = useState(false);

  const [confirmDisconnectOpen, setConfirmDisconnectOpen] = useState(false);
  const [disconnecting, setDisconnecting] = useState(false);

  const loadData = useCallback(async () => {
    try {
      const [integs, tools] = await Promise.all([
        apiRequest("/integrations"),
        apiRequest("/mcp/tools"),
      ]);
      setIntegrations(integs);
      setMcpTools(tools);
      if (tools.length > 0 && !selectedTool) {
        setSelectedTool(tools[0]);
      }
    } catch (err) {
      pushToast(err instanceof Error ? err.message : "Failed to load integrations", "error");
    } finally {
      setLoading(false);
    }
  }, [pushToast, selectedTool]);

  useEffect(() => {
    const params = new URLSearchParams(window.location.search);
    if (params.get("google") === "connected") {
      pushToast("Google account connected successfully!", "success");
      window.history.replaceState({}, "", "/");
    } else if (params.get("google_error")) {
      pushToast(`Google connection error: ${params.get("google_error")}`, "error");
      window.history.replaceState({}, "", "/");
    }
    loadData();
  }, []); // eslint-disable-line react-hooks/exhaustive-deps

  const handleConnectGoogle = async () => {
    try {
      const res = await apiRequest("/integrations/google/start");
      window.location.href = res.authorization_url;
    } catch (err) {
      pushToast(err instanceof Error ? err.message : "Google OAuth unavailable", "error");
    }
  };

  const confirmDisconnectGoogle = async () => {
    setDisconnecting(true);
    try {
      await apiRequest("/integrations/google", { method: "DELETE" });
      setGmailPreview(null);
      setCalendarPreview(null);
      setConfirmDisconnectOpen(false);
      pushToast("Google account disconnected.", "info");
      await loadData();
    } catch (err) {
      pushToast(err instanceof Error ? err.message : "Disconnect failed", "error");
    } finally {
      setDisconnecting(false);
    }
  };

  const handlePreviewGmail = async () => {
    try {
      const res = await apiRequest("/integrations/gmail/preview");
      setGmailPreview(res.emails || []);
      setGmailFirewall(res.firewall_summary || null);
      if (res.firewall_summary?.flagged) {
        pushToast(
          `Email Firewall quarantined prompt-injection text in ${res.firewall_summary.flagged_count} email(s).`,
          "error"
        );
      }
    } catch (err) {
      pushToast(err instanceof Error ? err.message : "Gmail preview failed", "error");
    }
  };

  const handlePreviewCalendar = async () => {
    try {
      const res = await apiRequest("/integrations/calendar/today");
      setCalendarPreview(res.events);
    } catch (err) {
      pushToast(err instanceof Error ? err.message : "Calendar preview failed", "error");
    }
  };

  const handleTestMcpTool = async (confirm = false) => {
    if (!selectedTool) return;
    setInvoking(true);
    setToolOutput(null);
    try {
      const parsedArgs = JSON.parse(toolArgsText || "{}");
      const res = await apiRequest("/mcp/invoke", {
        method: "POST",
        body: JSON.stringify({
          tool_name: selectedTool.name,
          arguments: parsedArgs,
          confirm,
        }),
      });
      setToolOutput(JSON.stringify(res, null, 2));
      pushToast(`MCP tool "${selectedTool.name}" executed.`, "success");
    } catch (err) {
      const msg = err instanceof Error ? err.message : "MCP invocation failed";
      setToolOutput(`Error: ${msg}`);
      pushToast(msg, "error");
    } finally {
      setInvoking(false);
    }
  };

  const filteredTools = useMemo(() => {
    const q = toolSearch.trim().toLowerCase();
    if (!q) return mcpTools;
    return mcpTools.filter(
      (t) =>
        t.name.toLowerCase().includes(q) ||
        t.description.toLowerCase().includes(q) ||
        t.permission_scope.toLowerCase().includes(q)
    );
  }, [mcpTools, toolSearch]);

  return (
    <div className="page-scroll">
      <div className="page-container">
        <div className="page-header">
          <div>
            <h1 className="page-title">Integrations & MCP Tools</h1>
            <p className="page-subtitle">
              Connect Google OAuth 2.0, verify Groq AI credentials, and inspect live MCP tool schemas.
            </p>
          </div>
        </div>

        {loading ? (
          <SkeletonList count={2} height={104} />
        ) : (
          <div className="integ-grid">
            {integrations.map((integ) => (
              <div key={integ.provider} className="card integ-card">
                <div>
                  <div className="integ-card__head">
                    <div className="integ-card__identity">
                      <div className="integ-card__icon">
                        <Plug size={16} />
                      </div>
                      <div style={{ minWidth: 0 }}>
                        <h3 className="integ-card__name">{integ.display_name}</h3>
                        {integ.account_email && (
                          <div className="integ-card__email">{integ.account_email}</div>
                        )}
                      </div>
                    </div>
                    <StatusBadge status={integ.status} />
                  </div>

                  {integ.setup_hint && (
                    <div className="alert alert--warn" style={{ marginTop: "12px", fontSize: "0.74rem" }}>
                      <span>{integ.setup_hint}</span>
                    </div>
                  )}

                  {integ.scopes?.length > 0 && (
                    <div style={{ marginTop: "10px", fontSize: "0.72rem", color: "var(--text-muted)" }}>
                      Granted scopes: {integ.scopes.length} authorized permissions
                    </div>
                  )}
                </div>

                {integ.provider === "google" && (
                  <div className="integ-card__actions">
                    {integ.status === "connected" ? (
                      <>
                        <button type="button" onClick={handlePreviewGmail} className="btn btn-secondary btn-sm">
                          <Mail size={13} />
                          <span>Test Gmail</span>
                        </button>
                        <button
                          type="button"
                          onClick={handlePreviewCalendar}
                          className="btn btn-secondary btn-sm"
                        >
                          <Calendar size={13} />
                          <span>Test Calendar</span>
                        </button>
                        <button
                          type="button"
                          onClick={() => setConfirmDisconnectOpen(true)}
                          className="btn btn-danger-outline btn-sm"
                        >
                          <Unlink size={13} />
                          <span>Disconnect</span>
                        </button>
                      </>
                    ) : (
                      <button type="button" onClick={handleConnectGoogle} className="btn btn-primary">
                        <ExternalLink size={14} />
                        <span>Connect Google Account</span>
                      </button>
                    )}
                  </div>
                )}
              </div>
            ))}
          </div>
        )}

        {(gmailPreview || calendarPreview) && (
          <div className="integ-previews">
            {gmailPreview && (
              <div className="card integ-preview-panel">
                <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: "8px" }}>
                  <h3 style={{ margin: 0, fontSize: "0.86rem", fontWeight: 600 }}>
                    Recent Important / Unread Emails
                  </h3>
                  {gmailFirewall && (
                    <StatusBadge
                      status={gmailFirewall.flagged ? "danger" : "success"}
                      label={
                        gmailFirewall.flagged
                          ? `Firewall: ${gmailFirewall.flagged_count} flagged`
                          : "Firewall: Clean"
                      }
                    />
                  )}
                </div>
                {gmailPreview.length === 0 ? (
                  <p style={{ marginTop: "8px", fontSize: "0.77rem", color: "var(--text-muted)" }}>
                    No matching emails found.
                  </p>
                ) : (
                  <div className="integ-preview-list">
                    {gmailPreview.map((m, idx) => {
                      const flagged = m.firewall?.flagged;
                      return (
                        <div key={idx} className="integ-preview-item">
                          <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: "8px" }}>
                            <span style={{ fontWeight: 600 }}>{String(m.subject || "")}</span>
                            <span
                              style={{
                                display: "inline-flex",
                                alignItems: "center",
                                gap: "4px",
                                fontSize: "0.68rem",
                                fontWeight: 600,
                                color: flagged ? "var(--danger)" : "var(--success)",
                                flexShrink: 0,
                              }}
                            >
                              {flagged ? <ShieldAlert size={12} /> : <ShieldCheck size={12} />}
                              <span>{flagged ? "Injection Blocked" : "Clean"}</span>
                            </span>
                          </div>
                          <div style={{ color: "var(--text-secondary)", fontSize: "0.72rem" }}>
                            {String(m.from || "")}
                          </div>
                          <div style={{ marginTop: "4px", color: "var(--text-muted)" }}>
                            {String(m.snippet || "")}
                          </div>
                        </div>
                      );
                    })}
                  </div>
                )}
              </div>
            )}

            {calendarPreview && (
              <div className="card integ-preview-panel">
                <h3 style={{ margin: 0, fontSize: "0.86rem", fontWeight: 600 }}>
                  Today's Google Calendar
                </h3>
                {calendarPreview.length === 0 ? (
                  <p style={{ marginTop: "8px", fontSize: "0.77rem", color: "var(--text-muted)" }}>
                    No events scheduled today.
                  </p>
                ) : (
                  <div className="integ-preview-list">
                    {calendarPreview.map((ev, idx) => (
                      <div key={idx} className="integ-preview-item">
                        <div style={{ fontWeight: 600 }}>{String(ev.summary || "")}</div>
                        <div style={{ color: "var(--text-secondary)", fontSize: "0.72rem", marginTop: "2px" }}>
                          {String(ev.start || "")} → {String(ev.end || "")}
                        </div>
                      </div>
                    ))}
                  </div>
                )}
              </div>
            )}
          </div>
        )}

        <div className="card mcp-panel">
          <div className="mcp-header">
            <div style={{ display: "flex", alignItems: "center", gap: "8px" }}>
              <Terminal size={16} style={{ color: "var(--brand)" }} />
              <h2 style={{ margin: 0, fontSize: "0.95rem", fontWeight: 600 }}>
                MCP Server Tool Discovery ({mcpTools.length} tools)
              </h2>
            </div>

            <div className="chat-rail__search" style={{ width: "260px", maxWidth: "100%" }}>
              <Search size={13} className="chat-rail__search-icon" />
              <input
                type="text"
                value={toolSearch}
                onChange={(e) => setToolSearch(e.target.value)}
                placeholder="Filter MCP tools or scopes..."
                className="chat-rail__search-input"
              />
            </div>
          </div>

          <div className="mcp-split">
            <div className="mcp-tool-list">
              {filteredTools.map((tool) => (
                <button
                  key={tool.name}
                  type="button"
                  onClick={() => {
                    setSelectedTool(tool);
                    setToolArgsText("{}");
                    setToolOutput(null);
                  }}
                  className={`mcp-tool-btn ${selectedTool?.name === tool.name ? "mcp-tool-btn--active" : ""}`}
                >
                  <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: "8px" }}>
                    <span className="mono" style={{ fontSize: "0.76rem", fontWeight: 600, color: "var(--brand)" }}>
                      {tool.name}
                    </span>
                    <span style={{ fontSize: "0.66rem", color: "var(--text-muted)" }}>
                      {tool.server_name}
                    </span>
                  </div>
                  <div style={{ marginTop: "4px", fontSize: "0.73rem", color: "var(--text-secondary)" }}>
                    {tool.description}
                  </div>
                </button>
              ))}
            </div>

            <div className="mcp-tool-console">
              {selectedTool ? (
                <>
                  <div style={{ display: "flex", flexWrap: "wrap", justifyContent: "space-between", gap: "8px" }}>
                    <div>
                      <h3 className="mono" style={{ margin: 0, fontSize: "0.86rem", fontWeight: 600 }}>
                        {selectedTool.name}
                      </h3>
                      <p style={{ margin: "4px 0 0", fontSize: "0.76rem", color: "var(--text-secondary)" }}>
                        {selectedTool.description}
                      </p>
                    </div>
                    <div style={{ display: "flex", alignItems: "center", gap: "6px" }}>
                      <span className="tag mono">{selectedTool.permission_scope}</span>
                      {selectedTool.requires_confirmation && (
                        <span
                          className="tag"
                          style={{
                            background: "var(--warn-soft)",
                            borderColor: "var(--warn-border)",
                            color: "var(--warn)",
                          }}
                        >
                          <ShieldAlert size={11} />
                          Confirmation Required
                        </span>
                      )}
                    </div>
                  </div>

                  <div className="field-group">
                    <span className="field-label">JSON Input Schema</span>
                    <pre className="mcp-code-pre">
                      {JSON.stringify(selectedTool.input_schema, null, 2)}
                    </pre>
                  </div>

                  <div className="field-group">
                    <label className="field-label">Test Arguments (JSON)</label>
                    <textarea
                      rows={3}
                      value={toolArgsText}
                      onChange={(e) => setToolArgsText(e.target.value)}
                      className="textarea mono"
                      style={{ fontSize: "0.75rem" }}
                    />
                  </div>

                  <div style={{ display: "flex", flexWrap: "wrap", gap: "8px" }}>
                    <button
                      type="button"
                      disabled={invoking}
                      onClick={() => handleTestMcpTool(false)}
                      className="btn btn-primary btn-sm"
                    >
                      <Play size={13} />
                      <span>{invoking ? "Running..." : "Invoke via MCP Client"}</span>
                    </button>
                    {selectedTool.requires_confirmation && (
                      <button
                        type="button"
                        disabled={invoking}
                        onClick={() => handleTestMcpTool(true)}
                        className="btn btn-secondary btn-sm"
                        style={{ borderColor: "var(--warn-border)", color: "var(--warn)" }}
                      >
                        Invoke With Explicit Confirmation
                      </button>
                    )}
                  </div>

                  {toolOutput && (
                    <pre className="mcp-code-pre" style={{ color: "#6ee7b7" }}>
                      {toolOutput}
                    </pre>
                  )}
                </>
              ) : (
                <div style={{ fontSize: "0.78rem", color: "var(--text-muted)" }}>
                  Select an MCP tool to inspect its schema.
                </div>
              )}
            </div>
          </div>
        </div>
      </div>

      <ConfirmDialog
        open={confirmDisconnectOpen}
        title="Disconnect Google account?"
        description="This will revoke Satyzen AI's stored Google OAuth credentials for Gmail and Google Calendar until you reconnect."
        confirmLabel="Disconnect Google"
        busy={disconnecting}
        onConfirm={confirmDisconnectGoogle}
        onCancel={() => !disconnecting && setConfirmDisconnectOpen(false)}
      />
    </div>
  );
}

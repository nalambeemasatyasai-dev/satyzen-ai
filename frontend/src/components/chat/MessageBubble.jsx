import React, { useState } from "react";
import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";
import rehypeHighlight from "rehype-highlight";
import { Bot, Calendar, Check, Copy, Mail, RefreshCw, User as UserIcon, Wrench } from "lucide-react";
import { EmailFirewallAlert } from "./EmailFirewallAlert.jsx";
import { WorkflowDraftCard } from "./WorkflowDraftCard.jsx";
import "./MessageBubble.css";

export function MessageBubble({
  message,
  isLastAssistant,
  onRegenerate,
  onWorkflowSaved,
  onOpenEmailCompose,
  onOpenCalendarComposer,
}) {
  const [copied, setCopied] = useState(false);
  const isUser = message.role === "user";

  const copyContent = async () => {
    await navigator.clipboard.writeText(message.content);
    setCopied(true);
    setTimeout(() => setCopied(false), 1800);
  };

  const allTools = !isUser && Array.isArray(message.tool_calls_json) ? message.tool_calls_json : [];
  const firewallBlockEntry = allTools.find((tc) => tc.tool === "email_firewall" && tc.firewall);
  const cleanGmailTool = allTools.find(
    (tc) => tc.firewall && Number(tc.firewall.flagged_count || 0) === 0 && Number(tc.firewall.scanned_count || 0) > 0
  );
  const displayTools = allTools.filter((tc) => tc.tool !== "email_firewall");
  const firewallDisplay = firewallBlockEntry?.firewall || cleanGmailTool?.firewall || null;

  return (
    <div className={`msg-row ${isUser ? "msg-row--user" : ""}`}>
      {!isUser && (
        <div className="msg-avatar msg-avatar--bot">
          <Bot size={15} />
        </div>
      )}

      <div className={`msg-bubble ${isUser ? "msg-bubble--user" : "msg-bubble--assistant"}`}>
        {displayTools.length > 0 && (
          <div className="msg-tools">
            {displayTools.map((tc, idx) => (
              <span key={`${tc.tool}-${idx}`} className="msg-tool-badge">
                <Wrench size={11} style={{ color: "var(--brand)" }} />
                <span>{tc.tool}</span>
                <span className={`msg-tool-status--${tc.status}`}>({tc.status})</span>
              </span>
            ))}
          </div>
        )}

        <EmailFirewallAlert firewall={firewallDisplay} />

        {isUser ? (
          <div>{message.content}</div>
        ) : (
          <div className="satyzen-prose">
            <ReactMarkdown remarkPlugins={[remarkGfm]} rehypePlugins={[rehypeHighlight]}>
              {message.content}
            </ReactMarkdown>
          </div>
        )}

        {!isUser && message.workflow_draft_json && (
          <WorkflowDraftCard draft={message.workflow_draft_json} onSaved={onWorkflowSaved} />
        )}

        {!isUser && message.email_draft_json && (
          <div className="msg-draft-action msg-draft-action--mail">
            <div className="msg-draft-action__meta">
              <div className="msg-draft-action__title msg-draft-action__title--mail">
                <Mail size={14} />
                <span>Gmail Compose Draft Ready</span>
              </div>
              <div className="msg-draft-action__sub">
                To: {message.email_draft_json.to || "(Needs recipient)"} ·{" "}
                {message.email_draft_json.subject}
              </div>
            </div>
            {onOpenEmailCompose && (
              <button
                type="button"
                onClick={() => onOpenEmailCompose(message.email_draft_json)}
                className="btn btn-primary btn-sm"
              >
                Open Compose
              </button>
            )}
          </div>
        )}

        {!isUser && message.calendar_event_draft_json && (
          <div className="msg-draft-action msg-draft-action--cal">
            <div className="msg-draft-action__meta">
              <div className="msg-draft-action__title msg-draft-action__title--cal">
                <Calendar size={14} />
                <span>Google Calendar Event Ready</span>
              </div>
              <div className="msg-draft-action__sub">
                {message.calendar_event_draft_json.title || "Untitled Event"} ·{" "}
                {message.calendar_event_draft_json.start_date}
                {!message.calendar_event_draft_json.all_day &&
                message.calendar_event_draft_json.start_time
                  ? ` ${message.calendar_event_draft_json.start_time}–${
                      message.calendar_event_draft_json.end_time || ""
                    }`
                  : " (All day)"}{" "}
                ({message.calendar_event_draft_json.timezone})
              </div>
            </div>
            {onOpenCalendarComposer && (
              <button
                type="button"
                onClick={() => onOpenCalendarComposer(message.calendar_event_draft_json)}
                className="btn btn-cal btn-sm"
              >
                Open Event Composer
              </button>
            )}
          </div>
        )}

        {!isUser && (
          <div className="msg-footer">
            <span>{message.model_used || ""}</span>
            <div className="msg-actions">
              <button
                type="button"
                onClick={copyContent}
                className="btn btn-ghost btn-sm"
                title="Copy response"
              >
                {copied ? <Check size={13} style={{ color: "var(--success)" }} /> : <Copy size={13} />}
                <span>{copied ? "Copied" : "Copy"}</span>
              </button>
              {isLastAssistant && onRegenerate && (
                <button
                  type="button"
                  onClick={onRegenerate}
                  className="btn btn-ghost btn-sm"
                  title="Regenerate response"
                >
                  <RefreshCw size={13} />
                  <span>Regenerate</span>
                </button>
              )}
            </div>
          </div>
        )}
      </div>

      {isUser && (
        <div className="msg-avatar msg-avatar--user">
          <UserIcon size={15} />
        </div>
      )}
    </div>
  );
}

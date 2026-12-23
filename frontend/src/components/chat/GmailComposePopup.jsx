import React, { useEffect, useMemo, useRef, useState } from "react";
import {
  AlertCircle,
  CheckCircle2,
  Edit3,
  Loader2,
  Mail,
  Maximize2,
  Minimize2,
  Paperclip,
  RefreshCw,
  Send,
  Sparkles,
  X,
} from "lucide-react";
import { apiRequest } from "../../lib/api.js";
import { useToast } from "../ui/ToastContext.jsx";
import "./GmailComposePopup.css";

const MAX_ATTACHMENT_BYTES = 5 * 1024 * 1024;
const EMAIL_CHECK_RE = /^[^@\s<>]+@[^@\s<>]+\.[^@\s<>]+$/;

function validateEmailCsv(raw) {
  const parts = String(raw || "")
    .split(",")
    .map((p) => p.trim())
    .filter(Boolean);
  if (parts.length === 0) return "Recipient email address is required.";
  for (const part of parts) {
    const m = part.match(/<([^<>]+)>/);
    const addr = m ? m[1].trim() : part;
    if (!EMAIL_CHECK_RE.test(addr)) {
      return `Invalid email address: ${part}`;
    }
  }
  return null;
}

function fileToBase64(file) {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => {
      const result = String(reader.result || "");
      const base64 = result.includes(",") ? result.split(",")[1] : result;
      resolve(base64);
    };
    reader.onerror = () => reject(new Error(`Failed to read ${file.name}`));
    reader.readAsDataURL(file);
  });
}

export function GmailComposePopup({
  open,
  draft,
  aiBaseline,
  pendingIncomingDraft,
  selectedModel,
  onUpdateDraft,
  onApplyAiDraft,
  onDiscardPendingIncoming,
  onClose,
  onSent,
}) {
  const { pushToast } = useToast();
  const [minimized, setMinimized] = useState(false);
  const [showCc, setShowCc] = useState(false);
  const [showBcc, setShowBcc] = useState(false);
  const [attachments, setAttachments] = useState([]);
  const [confirmOverwriteDraft, setConfirmOverwriteDraft] = useState(null);
  const [regenerating, setRegenerating] = useState(false);
  const [sending, setSending] = useState(false);
  const [sendError, setSendError] = useState(null);
  const [sentResult, setSentResult] = useState(null);
  const [sendIdempotencyKey, setSendIdempotencyKey] = useState(() => crypto.randomUUID());

  const fileInputRef = useRef(null);

  useEffect(() => {
    if (aiBaseline) {
      setShowCc(Boolean(aiBaseline.cc));
      setShowBcc(Boolean(aiBaseline.bcc));
      setSentResult(null);
      setSendError(null);
      setConfirmOverwriteDraft(null);
      setSendIdempotencyKey(crypto.randomUUID());
    }
  }, [aiBaseline]);

  const isUserEdited = useMemo(() => {
    if (!draft || !aiBaseline) return false;
    return (
      draft.to !== aiBaseline.to ||
      draft.cc !== aiBaseline.cc ||
      draft.bcc !== aiBaseline.bcc ||
      draft.subject !== aiBaseline.subject ||
      draft.body !== aiBaseline.body
    );
  }, [draft, aiBaseline]);

  if (!open || !draft) return null;

  const updateField = (field, value) => {
    setSendError(null);
    if (sentResult) {
      setSentResult(null);
      setSendIdempotencyKey(crypto.randomUUID());
    }
    onUpdateDraft({
      ...draft,
      [field]: value,
      needs_recipient: field === "to" ? !value.trim() : draft.needs_recipient,
    });
  };

  const applyAiDraft = (next) => {
    onApplyAiDraft(next);
    setConfirmOverwriteDraft(null);
    setSendError(null);
    setSentResult(null);
    setSendIdempotencyKey(crypto.randomUUID());
  };

  const runRegenerate = async (opts) => {
    setRegenerating(true);
    setSendError(null);
    try {
      const generated = await apiRequest("/gmail/compose/regenerate", {
        method: "POST",
        body: JSON.stringify({
          existing_draft: draft,
          tone: opts?.tone || undefined,
          modification_instruction: opts?.modification || undefined,
          model: selectedModel || undefined,
        }),
      });
      if (isUserEdited) {
        setConfirmOverwriteDraft(generated);
      } else {
        applyAiDraft(generated);
        pushToast("Email regenerated.", "info");
      }
    } catch (err) {
      pushToast(err instanceof Error ? err.message : "Failed to regenerate email", "error");
    } finally {
      setRegenerating(false);
    }
  };

  const handleAttachFiles = async (e) => {
    const files = Array.from(e.target.files || []);
    e.target.value = "";
    if (!files.length) return;

    const currentBytes = attachments.reduce((sum, a) => sum + (a.size_bytes || 0), 0);
    let addedBytes = 0;
    const nextItems = [];

    for (const f of files) {
      if (currentBytes + addedBytes + f.size > MAX_ATTACHMENT_BYTES) {
        pushToast("Total attachments cannot exceed 5 MB.", "error");
        break;
      }
      const b64 = await fileToBase64(f);
      addedBytes += f.size;
      nextItems.push({
        filename: f.name,
        content_type: f.type || "application/octet-stream",
        content_base64: b64,
        size_bytes: f.size,
      });
    }
    if (nextItems.length) {
      setAttachments((prev) => [...prev, ...nextItems]);
    }
  };

  const handleSend = async () => {
    if (sending || sentResult) return;

    const toErr = validateEmailCsv(draft.to);
    if (toErr) {
      setSendError(toErr);
      return;
    }
    if (draft.cc.trim()) {
      const ccErr = validateEmailCsv(draft.cc);
      if (ccErr) {
        setSendError(`CC: ${ccErr}`);
        return;
      }
    }
    if (draft.bcc.trim()) {
      const bccErr = validateEmailCsv(draft.bcc);
      if (bccErr) {
        setSendError(`BCC: ${bccErr}`);
        return;
      }
    }
    if (!draft.subject.trim()) {
      setSendError("Please provide an email subject before sending.");
      return;
    }
    if (!draft.body.trim()) {
      setSendError("Email message body cannot be empty.");
      return;
    }

    setSending(true);
    setSendError(null);
    try {
      const res = await apiRequest("/gmail/send", {
        method: "POST",
        body: JSON.stringify({
          to: draft.to.trim(),
          cc: draft.cc.trim(),
          bcc: draft.bcc.trim(),
          subject: draft.subject.trim(),
          body: draft.body,
          thread_id: draft.thread_id || null,
          in_reply_to: draft.in_reply_to || null,
          idempotency_key: sendIdempotencyKey,
          attachments: attachments.map(({ filename, content_type, content_base64 }) => ({
            filename,
            content_type,
            content_base64,
          })),
        }),
      });
      setSentResult(res);
      pushToast(`Email sent to ${res.to} via Gmail!`, "success");
      onSent?.(res);
    } catch (err) {
      const msg = err instanceof Error ? err.message : "Failed to send email via Gmail.";
      setSendError(msg);
      pushToast(msg, "error");
    } finally {
      setSending(false);
    }
  };

  const incomingToApply = pendingIncomingDraft || confirmOverwriteDraft;

  return (
    <div className="gmail-popup" role="dialog" aria-label="Gmail Compose Popup">
      <div className="gmail-popup__header">
        <div className="gmail-popup__title-row">
          <Mail size={15} style={{ color: "var(--mail)", flexShrink: 0 }} />
          <span className="gmail-popup__title">
            {minimized ? draft.subject || "New Message" : draft.thread_id ? "Reply via Gmail" : "New Message"}
          </span>
          {isUserEdited ? (
            <span className="composer-origin-pill composer-origin-pill--edited">
              <Edit3 size={10} />
              User Edited
            </span>
          ) : (
            <span className="composer-origin-pill composer-origin-pill--ai">
              <Sparkles size={10} />
              AI Generated
            </span>
          )}
        </div>

        <div style={{ display: "flex", gap: "4px", flexShrink: 0 }}>
          <button
            type="button"
            onClick={() => setMinimized((m) => !m)}
            className="btn-icon"
            title={minimized ? "Expand compose" : "Minimize compose"}
          >
            {minimized ? <Maximize2 size={14} /> : <Minimize2 size={14} />}
          </button>
          <button type="button" onClick={onClose} className="btn-icon btn-icon--danger" title="Close compose popup">
            <X size={15} />
          </button>
        </div>
      </div>

      {!minimized && (
        <div>
          {incomingToApply && (
            <div className="composer-overwrite-bar">
              <span>You manually edited this email. Replace your changes with the new AI draft?</span>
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
                  className="btn btn-primary btn-sm"
                >
                  Overwrite Draft
                </button>
              </div>
            </div>
          )}

          {draft.needs_recipient && draft.missing_info_hint && (
            <div className="composer-hint-bar">{draft.missing_info_hint}</div>
          )}

          <div className="gmail-popup__row">
            <span className="gmail-popup__row-label">To</span>
            <input
              type="text"
              value={draft.to}
              onChange={(e) => updateField("to", e.target.value)}
              placeholder="recipient@example.com"
              className="gmail-popup__row-input"
            />
            <div className="gmail-popup__cc-actions">
              {!showCc && (
                <button type="button" onClick={() => setShowCc(true)} className="gmail-popup__link-btn">
                  Cc
                </button>
              )}
              {!showBcc && (
                <button type="button" onClick={() => setShowBcc(true)} className="gmail-popup__link-btn">
                  Bcc
                </button>
              )}
            </div>
          </div>

          {showCc && (
            <div className="gmail-popup__row">
              <span className="gmail-popup__row-label">Cc</span>
              <input
                type="text"
                value={draft.cc}
                onChange={(e) => updateField("cc", e.target.value)}
                placeholder="cc@example.com"
                className="gmail-popup__row-input"
              />
            </div>
          )}

          {showBcc && (
            <div className="gmail-popup__row">
              <span className="gmail-popup__row-label">Bcc</span>
              <input
                type="text"
                value={draft.bcc}
                onChange={(e) => updateField("bcc", e.target.value)}
                placeholder="bcc@example.com"
                className="gmail-popup__row-input"
              />
            </div>
          )}

          <div className="gmail-popup__row">
            <span className="gmail-popup__row-label">Subject</span>
            <input
              type="text"
              value={draft.subject}
              onChange={(e) => updateField("subject", e.target.value)}
              placeholder="Subject"
              className="gmail-popup__row-input gmail-popup__row-input--subject"
            />
          </div>

          <div className="gmail-popup__body-wrap">
            <textarea
              rows={8}
              value={draft.body}
              onChange={(e) => updateField("body", e.target.value)}
              placeholder="Write your message..."
              className="gmail-popup__textarea"
            />
            {regenerating && (
              <div className="gmail-popup__overlay">
                <Loader2 size={15} className="spin" />
                <span>Regenerating draft...</span>
              </div>
            )}
          </div>

          {attachments.length > 0 && (
            <div className="gmail-popup__attachments">
              {attachments.map((att, idx) => (
                <span key={`${att.filename}-${idx}`} className="gmail-popup__att-chip">
                  <Paperclip size={12} style={{ color: "var(--brand)" }} />
                  <span style={{ maxWidth: "160px", overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>
                    {att.filename}
                  </span>
                  <button
                    type="button"
                    onClick={() => setAttachments((prev) => prev.filter((_, i) => i !== idx))}
                    className="btn-icon btn-icon--danger"
                    style={{ width: "18px", height: "18px" }}
                  >
                    <X size={11} />
                  </button>
                </span>
              ))}
            </div>
          )}

          {sendError && (
            <div style={{ padding: "0 14px 10px" }}>
              <div className="alert alert--error">
                <AlertCircle size={15} style={{ flexShrink: 0, marginTop: "1px" }} />
                <span>{sendError}</span>
              </div>
            </div>
          )}

          {sentResult && (
            <div style={{ padding: "0 14px 10px" }}>
              <div className="alert alert--success">
                <CheckCircle2 size={15} style={{ flexShrink: 0, marginTop: "1px" }} />
                <span>
                  Delivered via Gmail to <strong>{sentResult.to}</strong> (ID: {sentResult.message_id})
                </span>
              </div>
            </div>
          )}

          <div className="gmail-popup__polish">
            <span style={{ color: "var(--text-muted)", marginRight: "4px" }}>AI Refine:</span>
            {[
              { label: "Shorter", mod: "Make the email concise and shorter while preserving all key info." },
              { label: "More Professional", tone: "professional", mod: "Make the tone more formal and professional." },
              { label: "Friendly", tone: "friendly", mod: "Change the tone to warm and friendly." },
            ].map((chip) => (
              <button
                key={chip.label}
                type="button"
                disabled={regenerating || sending}
                onClick={() => runRegenerate({ tone: chip.tone, modification: chip.mod })}
                className="btn btn-secondary btn-sm"
                style={{ height: "24px", padding: "0 8px", fontSize: "0.69rem" }}
              >
                {chip.label}
              </button>
            ))}
          </div>

          <div className="gmail-popup__footer">
            <div className="gmail-popup__footer-left">
              <button
                type="button"
                disabled={sending || Boolean(sentResult)}
                onClick={handleSend}
                className="btn btn-primary"
              >
                {sending ? (
                  <>
                    <Loader2 size={14} className="spin" />
                    <span>Sending...</span>
                  </>
                ) : sentResult ? (
                  <>
                    <CheckCircle2 size={14} />
                    <span>Sent</span>
                  </>
                ) : (
                  <>
                    <Send size={14} />
                    <span>Send Email</span>
                  </>
                )}
              </button>

              <button
                type="button"
                disabled={regenerating || sending}
                onClick={() => runRegenerate()}
                className="btn btn-secondary"
                title="Regenerate email while keeping recipient and purpose"
              >
                <RefreshCw size={13} className={regenerating ? "spin" : ""} />
                <span>Regenerate</span>
              </button>

              <input
                ref={fileInputRef}
                type="file"
                multiple
                style={{ display: "none" }}
                onChange={handleAttachFiles}
              />
              <button
                type="button"
                disabled={sending}
                onClick={() => fileInputRef.current?.click()}
                className="btn-icon"
                title="Attach files (max 5 MB)"
              >
                <Paperclip size={15} />
              </button>
            </div>

            <button type="button" onClick={onClose} className="btn btn-ghost">
              Close
            </button>
          </div>
        </div>
      )}
    </div>
  );
}

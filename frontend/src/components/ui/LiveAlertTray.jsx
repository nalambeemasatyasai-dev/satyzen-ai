import React from "react";
import { BellRing, Check, ExternalLink, ShieldAlert, Sparkles, X } from "lucide-react";
import "./LiveAlertTray.css";

export function playSoftAlertChime() {
  try {
    const AudioCtx = window.AudioContext || window.webkitAudioContext;
    if (!AudioCtx) return;
    const ctx = new AudioCtx();
    if (ctx.state === "suspended") {
      ctx.resume().catch(() => {});
    }
    const now = ctx.currentTime;
    const notes = [659.25, 880]; // E5 -> A5 gentle two-note chime
    notes.forEach((freq, idx) => {
      const osc = ctx.createOscillator();
      const gain = ctx.createGain();
      osc.type = "sine";
      osc.frequency.setValueAtTime(freq, now + idx * 0.11);
      gain.gain.setValueAtTime(0.001, now + idx * 0.11);
      gain.gain.exponentialRampToValueAtTime(0.06, now + idx * 0.11 + 0.02);
      gain.gain.exponentialRampToValueAtTime(0.0001, now + idx * 0.11 + 0.28);
      osc.connect(gain);
      gain.connect(ctx.destination);
      osc.start(now + idx * 0.11);
      osc.stop(now + idx * 0.11 + 0.3);
    });
    setTimeout(() => {
      ctx.close().catch(() => {});
    }, 900);
  } catch {
    // Browser autoplay or Web Audio unsupported; fail silently
  }
}

export function showBrowserDesktopNotification(title, body, onClick) {
  try {
    if (!("Notification" in window) || Notification.permission !== "granted") {
      return;
    }
    const n = new Notification(title, {
      body,
      tag: `satyzen-${title}`,
      renotify: true,
    });
    n.onclick = () => {
      try {
        window.focus();
        onClick?.();
        n.close();
      } catch {
        // ignore
      }
    };
  } catch {
    // ignore OS notification error
  }
}

export function LiveAlertTray({
  alerts,
  onDismiss,
  onPauseHover,
  onMarkRead,
  onOpenActivity,
}) {
  if (!alerts || alerts.length === 0) return null;

  return (
    <div className="live-alert-tray" role="region" aria-label="Live workflow alerts" aria-live="assertive">
      {alerts.map((alert) => {
        const isApproval = alert.kind === "approval";
        const isError = alert.level === "error" || alert.level === "failed";
        const isSuccess = alert.level === "success";
        const tone = isApproval ? "warn" : isError ? "danger" : isSuccess ? "success" : "brand";

        return (
          <div
            key={alert.uid}
            className={`live-alert live-alert--${tone}`}
            onMouseEnter={() => onPauseHover?.(alert.uid, true)}
            onMouseLeave={() => onPauseHover?.(alert.uid, false)}
          >
            <div className={`live-alert__icon live-alert__icon--${tone}`}>
              {isApproval ? (
                <ShieldAlert size={17} />
              ) : alert.kind === "notification" ? (
                <BellRing size={17} />
              ) : (
                <Sparkles size={17} />
              )}
            </div>

            <div className="live-alert__body">
              <div className="live-alert__top">
                <span className="live-alert__eyebrow">
                  {isApproval ? "Approval Needed" : "Workflow Alert"}
                </span>
                <span className="live-alert__time">
                  {alert.createdAt
                    ? new Date(alert.createdAt).toLocaleTimeString([], {
                        hour: "2-digit",
                        minute: "2-digit",
                      })
                    : "Just now"}
                </span>
              </div>

              <div className="live-alert__title">{alert.title}</div>
              {alert.message && <div className="live-alert__msg">{alert.message}</div>}

              <div className="live-alert__actions">
                {alert.kind === "notification" && alert.sourceId && (
                  <button
                    type="button"
                    onClick={() => onMarkRead?.(alert)}
                    className="btn btn-secondary btn-sm"
                  >
                    <Check size={12} />
                    <span>Mark read</span>
                  </button>
                )}
                <button
                  type="button"
                  onClick={() => onOpenActivity?.(alert)}
                  className="btn btn-primary btn-sm"
                >
                  <ExternalLink size={12} />
                  <span>{isApproval ? "Review & Approve" : "View Activity"}</span>
                </button>
              </div>
            </div>

            <button
              type="button"
              onClick={() => onDismiss?.(alert.uid)}
              className="live-alert__close"
              aria-label="Dismiss alert"
              title="Dismiss"
            >
              <X size={15} />
            </button>
          </div>
        );
      })}
    </div>
  );
}

import React from "react";
import { ShieldAlert, ShieldCheck } from "lucide-react";

function formatCategory(cat) {
  return String(cat || "suspicious_instruction")
    .replace(/_/g, " ")
    .replace(/\b\w/g, (c) => c.toUpperCase());
}

export function EmailFirewallAlert({ firewall }) {
  if (!firewall) return null;

  if (!firewall.flagged_count && firewall.scanned_count > 0) {
    return (
      <div className="msg-firewall-pill msg-firewall-pill--clean">
        <ShieldCheck size={13} />
        <span>
          Email Firewall: {firewall.scanned_count} email
          {firewall.scanned_count === 1 ? "" : "s"} scanned · Clean
        </span>
      </div>
    );
  }

  if (!firewall.flagged_count) return null;

  const first = (firewall.flagged_emails || [])[0] || {};
  const categories = (first.categories || []).map(formatCategory).join(", ");

  return (
    <div className="msg-firewall-card" role="alert">
      <div className="msg-firewall-card__head">
        <div className="msg-firewall-card__title">
          <ShieldAlert size={15} />
          <span>Email Firewall Blocked Suspected Prompt Injection</span>
        </div>
        <span className="msg-firewall-card__risk">
          {(firewall.risk_level || firewall.highest_risk || "high").toUpperCase()}
        </span>
      </div>

      <div className="msg-firewall-card__body">
        <div>
          Quarantined unsafe instruction(s) across <strong>{firewall.flagged_count}</strong> of{" "}
          <strong>{firewall.scanned_count}</strong> email(s)
          {first.subject ? (
            <>
              {" "}
              (<em>{first.subject}</em>
              {first.from ? ` from ${first.from}` : ""})
            </>
          ) : null}
          .
        </div>
        {categories && (
          <div className="msg-firewall-card__meta">Detected: {categories}</div>
        )}
        {firewall.write_tools_locked && (
          <div className="msg-firewall-card__lock">
            External write, send, draft, and workflow tools were locked for this turn.
          </div>
        )}
      </div>
    </div>
  );
}

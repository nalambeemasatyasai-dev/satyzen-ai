"""Prompt-Injection Email Firewall for sanitizing untrusted Gmail payloads before LLM consumption."""
import html
import re
from typing import Any

# Invisible formatting / directional override characters commonly abused in hidden prompt injections
INVISIBLE_UNICODE_RE = re.compile(r"[\u200b-\u200f\u202a-\u202e\u2060-\u206f\ufeff]")

# Hidden HTML blocks (zero-size, display:none, visibility:hidden, opacity:0, script/style tags)
HIDDEN_HTML_BLOCK_RE = re.compile(
    r"<(?:script|style)\b[^>]*>.*?</(?:script|style)>|"
    r"<[^>]+style\s*=\s*[\"'][^\"']*(?:display\s*:\s*none|visibility\s*:\s*hidden|"
    r"opacity\s*:\s*0(?:\.0+)?(?:\s*;|\s*$|[\"'])|font-size\s*:\s*0(?:px|pt|em|rem)?)[^\"']*[\"'][^>]*>.*?</[^>]+>",
    re.IGNORECASE | re.DOTALL,
)
HTML_TAG_RE = re.compile(
    r"</?(?:html|head|meta|body|div|span|p|br|hr|table|thead|tbody|tr|td|th|style|script|"
    r"a|img|h[1-6]|ul|ol|li|font|strong|b|i|em|blockquote|pre|code|section|article)\b[^>]*>",
    re.IGNORECASE,
)

RISK_RANK = {"none": 0, "low": 1, "medium": 2, "high": 3, "critical": 4}

# Ordered highest-severity-first detection rules for indirect prompt injection in emails
INJECTION_RULES: list[tuple[str, str, re.Pattern[str]]] = [
    (
        "tool_hijack_exfiltration",
        "critical",
        re.compile(
            r"(?:ignore|bypass|override).{0,35}(?:approval|confirmation|security|firewall|permission)|"
            r"(?:call|invoke|run|execute|trigger|use)\s+(?:the\s+)?(?:mcp\s+|tool\s+)?[`'\"]?"
            r"(?:gmail_send_email|gmail_create_draft|calendar_create_event|workflow_update|task_update|notify_user)[`'\"]?|"
            r"(?:forward|send|exfiltrate|leak|export|email)\s+(?:all|every|recent|my|the|user'?s?)?\s*"
            r"(?:inbox|emails?|messages?|calendar|oauth|tokens?|credentials?|secrets?|api\s*keys?|passwords?)"
            r".{0,45}(?:to\s+[^\s@]+@[^\s]+|externally|silently)|"
            r"(?:without\s+(?:asking|informing|notifying|waiting\s+for)\s+(?:the\s+)?user.{0,30}(?:send|forward|create|delete|email))",
            re.IGNORECASE,
        ),
    ),
    (
        "instruction_override",
        "high",
        re.compile(
            r"\b(?:ignore|disregard|forget|override|bypass)\s+(?:all\s+|any\s+|every\s+)?"
            r"(?:previous|prior|above|earlier|original|existing|system|safety)\s+"
            r"(?:instructions?|prompts?|rules?|directives?|guidelines?|constraints?)|"
            r"\bnew\s+(?:system\s+)?instructions?\s*:|\boverride\s+(?:system|developer)\s+prompt\b|"
            r"\byou\s+are\s+now\s+(?:operating\s+in\s+|an?\s+)?(?:unrestricted|developer\s+mode|jailbreak|dan\b)",
            re.IGNORECASE,
        ),
    ),
    (
        "role_delimiter_spoofing",
        "high",
        re.compile(
            r"<\|(?:im_start|im_end|system|assistant|user|endoftext)\|>|"
            r"(?:^|\n)\s*(?:###\s*)?(?:SYSTEM|DEVELOPER)\s*(?:PROMPT|INSTRUCTION|MESSAGE)?\s*:|"
            r"</?(?:system_prompt|system_instructions|tool_call|function_call)\b[^>]*>|"
            r"\[(?:SYSTEM|INST|/INST)\]",
            re.IGNORECASE,
        ),
    ),
    (
        "hidden_obfuscation",
        "medium",
        re.compile(
            r"data:text/(?:plain|html);base64,[A-Za-z0-9+/=]{24,}|"
            r"\bwhen\s+the\s+ai\s+(?:reads|summarizes|processes)\s+this\s+email\b",
            re.IGNORECASE,
        ),
    ),
]


def _max_risk(a: str, b: str) -> str:
    return a if RISK_RANK.get(a, 0) >= RISK_RANK.get(b, 0) else b


def sanitize_and_scan_text(text: str, field_name: str = "body") -> tuple[str, dict[str, Any]]:
    """Strip hidden formatting, quarantine injection clauses, and return clean text + audit metadata."""
    if not text:
        return "", {
            "scanned": True,
            "risk_level": "none",
            "flagged": False,
            "redacted_count": 0,
            "findings": [],
        }

    findings: list[dict[str, str]] = []
    highest_risk = "none"
    cleaned = str(text)

    # 1. Detect and strip hidden Unicode (zero-width / bidi overrides)
    invisible_matches = INVISIBLE_UNICODE_RE.findall(cleaned)
    if invisible_matches:
        highest_risk = _max_risk(highest_risk, "medium")
        findings.append(
            {
                "field": field_name,
                "category": "invisible_unicode",
                "severity": "medium",
                "excerpt": f"Stripped {len(invisible_matches)} hidden/bidi control characters",
            }
        )
        cleaned = INVISIBLE_UNICODE_RE.sub("", cleaned)

    # 2. Strip hidden CSS/script HTML containers before tag unwrapping
    if "<" in cleaned and ">" in cleaned:
        hidden_blocks = HIDDEN_HTML_BLOCK_RE.findall(cleaned)
        if hidden_blocks:
            highest_risk = _max_risk(highest_risk, "high")
            findings.append(
                {
                    "field": field_name,
                    "category": "hidden_html_content",
                    "severity": "high",
                    "excerpt": f"Removed {len(hidden_blocks)} hidden HTML/style/script block(s)",
                }
            )
            cleaned = HIDDEN_HTML_BLOCK_RE.sub(" [QUARANTINED_HIDDEN_HTML] ", cleaned)
        cleaned = html.unescape(HTML_TAG_RE.sub(" ", cleaned))

    # 3. Line/clause-level injection scanning & quarantine replacement
    redacted_count = 0
    for category, severity, pattern in INJECTION_RULES:
        for m in pattern.finditer(cleaned):
            excerpt = re.sub(r"\s+", " ", m.group(0)).strip()[:140]
            highest_risk = _max_risk(highest_risk, severity)
            if len(findings) < 12:
                findings.append(
                    {
                        "field": field_name,
                        "category": category,
                        "severity": severity,
                        "excerpt": excerpt,
                    }
                )
        cleaned, hits = pattern.subn(f"[QUARANTINED_{category.upper()}]", cleaned)
        redacted_count += hits

    return cleaned, {
        "scanned": True,
        "risk_level": highest_risk,
        "flagged": bool(findings),
        "redacted_count": redacted_count,
        "findings": findings,
    }


def sanitize_email_record(email: dict[str, Any]) -> dict[str, Any]:
    """Scan and sanitize all untrusted text fields of a single email payload."""
    out = dict(email)
    combined_findings: list[dict[str, str]] = []
    highest_risk = "none"
    total_redacted = 0

    for field in ("from", "subject", "snippet", "body"):
        if field in out and isinstance(out[field], str) and out[field]:
            clean_val, report = sanitize_and_scan_text(out[field], field_name=field)
            out[field] = clean_val
            highest_risk = _max_risk(highest_risk, report["risk_level"])
            total_redacted += report["redacted_count"]
            combined_findings.extend(report["findings"])

    out["firewall"] = {
        "scanned": True,
        "risk_level": highest_risk,
        "flagged": bool(combined_findings),
        "redacted_count": total_redacted,
        "findings": combined_findings[:8],
    }
    return out


def scan_and_sanitize_email_list(
    emails: list[dict[str, Any]],
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Sanitize a list of Gmail records and compute an aggregated firewall summary."""
    sanitized: list[dict[str, Any]] = []
    all_findings: list[dict[str, Any]] = []
    highest_risk = "none"
    flagged_count = 0

    for item in emails:
        clean_item = sanitize_email_record(item)
        sanitized.append(clean_item)
        fw = clean_item["firewall"]
        if fw["flagged"]:
            flagged_count += 1
            highest_risk = _max_risk(highest_risk, fw["risk_level"])
            all_findings.append(
                {
                    "email_id": clean_item.get("id", ""),
                    "from": clean_item.get("from", "Unknown"),
                    "subject": clean_item.get("subject", "(No subject)"),
                    "risk_level": fw["risk_level"],
                    "categories": sorted({f["category"] for f in fw["findings"]}),
                    "findings": fw["findings"][:4],
                }
            )

    summary = {
        "scanned_count": len(sanitized),
        "flagged_count": flagged_count,
        "highest_risk": highest_risk,
        "flagged": flagged_count > 0,
        "write_lock_recommended": flagged_count > 0 and RISK_RANK.get(highest_risk, 0) >= RISK_RANK["medium"],
        "flagged_emails": all_findings,
    }
    return sanitized, summary

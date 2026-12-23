"""AI-powered Gmail email generation and regeneration using conversation context."""
import json
import re
from typing import Any, Optional

from app.schemas.gmail import EmailDraftPayload
from app.services.llm.registry import (
    get_all_models,
    get_llm_provider,
    get_model_capabilities,
)

EMAIL_IN_TEXT_RE = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")


def extract_emails_from_text(text: str) -> list[str]:
    """Extract unique email addresses appearing in natural-language text."""
    seen: list[str] = []
    for match in EMAIL_IN_TEXT_RE.findall(text or ""):
        cleaned = match.strip(".,;:<>()[]\"'")
        if cleaned and cleaned not in seen:
            seen.append(cleaned)
    return seen


async def generate_email_draft(
    instruction: str,
    user_name: str,
    user_email: str,
    conversation_history: Optional[list[dict[str, str]]] = None,
    existing_draft: Optional[EmailDraftPayload] = None,
    extracted_to: Optional[str] = None,
    extracted_cc: Optional[str] = None,
    extracted_bcc: Optional[str] = None,
    requested_tone: Optional[str] = None,
    thread_id: Optional[str] = None,
    in_reply_to: Optional[str] = None,
    model: Optional[str] = None,
) -> EmailDraftPayload:
    """Use the configured LLM provider to generate or refine a complete Gmail compose draft."""
    provider = get_llm_provider()

    chosen_model = model
    caps = await get_model_capabilities(chosen_model)
    if caps and not caps.get("supports_json_mode", True):
        all_models = await get_all_models()
        json_capable = next((m for m in all_models if m.get("supports_json_mode")), None)
        if json_capable:
            chosen_model = json_capable["id"]
    use_json_mode = bool(caps.get("supports_json_mode", True)) if caps else True

    history_snippet = ""
    if conversation_history:
        recent = conversation_history[-10:]
        history_snippet = "\n".join(
            f"{m['role'].upper()}: {m['content'][:1200]}" for m in recent if m.get("content")
        )

    existing_section = ""
    if existing_draft:
        existing_section = (
            "\nExisting Draft to Modify/Regenerate (PRESERVE recipient To/Cc/Bcc and original purpose unless asked to change):\n"
            f"- To: {existing_draft.to}\n"
            f"- Cc: {existing_draft.cc}\n"
            f"- Bcc: {existing_draft.bcc}\n"
            f"- Purpose: {existing_draft.purpose}\n"
            f"- Tone: {existing_draft.tone}\n"
            f"- Subject: {existing_draft.subject}\n"
            f"- Body:\n{existing_draft.body}\n"
        )

    system_prompt = (
        "You are Satyzen AI's Smart Email Composer. Automatically generate a complete, ready-to-send email "
        "(recipient if available, clear subject, and complete well-structured body) from the user's request.\n\n"
        f"Sender Name: {user_name}\n"
        f"Sender Email: {user_email}\n"
        "Output strictly valid JSON with keys:\n"
        "{\n"
        '  "to": "recipient@example.com or empty string if unknown",\n'
        '  "cc": "",\n'
        '  "bcc": "",\n'
        '  "subject": "Clear, natural subject line",\n'
        '  "body": "Complete email body with greeting, clear message, and sign-off",\n'
        '  "tone": "professional | friendly | casual | formal",\n'
        '  "purpose": "Short summary of the email purpose",\n'
        '  "missing_info_hint": "Short note ONLY if recipient email address is missing, else null"\n'
        "}\n\n"
        "Rules:\n"
        "1. NEVER ask the user to write the subject or body—always generate a complete subject and email body.\n"
        "2. Sign off using the sender's name.\n"
        "3. When modifying or regenerating an existing draft (e.g. 'make it shorter', 'more professional', 'friendly tone'), "
        "keep the original recipient and purpose intact.\n"
        "4. Choose an appropriate tone (professional for job/internship/interview/meeting/client emails; warm/friendly for personal invitations unless specified otherwise).\n"
    )

    user_prompt = f"User Request: {instruction}"
    if requested_tone:
        user_prompt += f"\nRequested Tone: {requested_tone}"
    if extracted_to:
        user_prompt += f"\nExtracted Recipient: {extracted_to}"
    if history_snippet:
        user_prompt += f"\n\nRecent Conversation Context:\n{history_snippet}"
    if existing_section:
        user_prompt += f"\n{existing_section}"

    result = await provider.complete(
        messages=[
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ],
        model=chosen_model,
        temperature=0.35,
        json_mode=use_json_mode,
    )

    raw_text = (result.content or "").strip()
    try:
        parsed = json.loads(raw_text)
    except json.JSONDecodeError:
        # Attempt extracting JSON object if model wrapped it in markdown fences
        fenced = re.search(r"\{.*\}", raw_text, re.DOTALL)
        if not fenced:
            raise ValueError("AI did not return structured JSON for the email draft.")
        parsed = json.loads(fenced.group(0))

    # Determine final recipient cleanly without losing existing or explicit addresses
    inline_emails = extract_emails_from_text(instruction)
    final_to = (
        (extracted_to or "").strip()
        or str(parsed.get("to") or "").strip()
        or (existing_draft.to.strip() if existing_draft else "")
        or (", ".join(inline_emails) if inline_emails else "")
    )
    # Preserve existing To if regenerating and LLM left it blank
    if existing_draft and existing_draft.to.strip() and not final_to:
        final_to = existing_draft.to.strip()

    final_cc = (extracted_cc or "").strip() or str(parsed.get("cc") or "").strip() or (
        existing_draft.cc.strip() if existing_draft else ""
    )
    final_bcc = (extracted_bcc or "").strip() or str(parsed.get("bcc") or "").strip() or (
        existing_draft.bcc.strip() if existing_draft else ""
    )
    final_subject = str(parsed.get("subject") or "").strip() or (
        existing_draft.subject if existing_draft else "Follow-up"
    )
    final_body = str(parsed.get("body") or "").strip() or (
        existing_draft.body if existing_draft else ""
    )
    final_purpose = (
        (existing_draft.purpose.strip() if existing_draft and existing_draft.purpose.strip() else "")
        or str(parsed.get("purpose") or "").strip()
        or instruction.strip()
    )
    final_tone = (requested_tone or "").strip() or str(parsed.get("tone") or "professional").strip()
    needs_recipient = not bool(final_to)
    hint = parsed.get("missing_info_hint")
    if needs_recipient and not hint:
        hint = "Enter the recipient's email address in the To field before sending."
    elif not needs_recipient:
        hint = None

    return EmailDraftPayload(
        to=final_to,
        cc=final_cc,
        bcc=final_bcc,
        subject=final_subject,
        body=final_body,
        tone=final_tone,
        purpose=final_purpose,
        thread_id=thread_id or (existing_draft.thread_id if existing_draft else None),
        in_reply_to=in_reply_to or (existing_draft.in_reply_to if existing_draft else None),
        needs_recipient=needs_recipient,
        missing_info_hint=hint,
    )

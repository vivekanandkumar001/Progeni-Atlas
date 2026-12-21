"""
Progeni Atlas — Transactional Email Templates & Dispatchers
=========================================================
Extracted from `core.security` so authentication/JWT logic and HTML email
templates remain cleanly separated.
"""
from __future__ import annotations

import logging
import os
import re
from datetime import datetime
from html import escape as _esc
from html import unescape as _unescape

from core.http_utils import safe_log_tag

BRAND_BLUE = "#1d4ed8"
BRAND_INK = "#0f172a"
MUTED_INK = "#64748b"
LINE = "#e2e8f0"

_SUPPORT_EMAIL = (os.environ.get("SUPPORT_EMAIL") or "support@progeni.live").strip()
_WEBSITE = "https://progeni.live"


def _html_to_text(html_body: str) -> str:
    """Plain-text alternative so every mail is multipart, not HTML-only."""
    text = re.sub(r"<(script|style)[^>]*>.*?</\1>", " ", str(html_body or ""), flags=re.S | re.I)
    text = re.sub(r"<br\s*/?>|</p>|</div>|</tr>|</h[1-6]>", "\n", text, flags=re.I)
    text = re.sub(r"<[^>]+>", " ", text)
    text = _unescape(text)
    text = re.sub(r"[ \t]{2,}", " ", text)
    return re.sub(r"\n{3,}", "\n\n", text).strip()


def _email_shell(*, subject: str, preheader: str, body_html: str, footer_note: str = "") -> str:
    """One branded, light-theme shell shared by transactional emails.

    Tables + inline styles only (email clients strip <style>), no gradients
    (Outlook ignores them), 600px max width, preheader for the inbox preview.
    """
    address = (os.environ.get("EMAIL_COMPANY_ADDRESS") or "").strip()
    footer = [
        "Progeni Atlas · AI interview platform",
        f'Need help? <a href="mailto:{_esc(_SUPPORT_EMAIL)}" style="color:{BRAND_BLUE};text-decoration:none;">{_esc(_SUPPORT_EMAIL)}</a>'
        f' · <a href="{_WEBSITE}" style="color:{BRAND_BLUE};text-decoration:none;">progeni.live</a>',
    ]
    if address:
        footer.append(_esc(address))
    if footer_note:
        footer.append(_esc(footer_note))
    footer_html = "".join(f"<div>{line}</div>" for line in footer)

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8"/>
<meta name="viewport" content="width=device-width, initial-scale=1"/>
<title>{_esc(subject)}</title>
</head>
<body style="margin:0;padding:0;background:#f8fafc;">
<div style="display:none;max-height:0;overflow:hidden;opacity:0;color:#f8fafc;">{_esc(preheader)}</div>
<table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="background:#f8fafc;padding:28px 12px;">
<tr><td align="center">
<table role="presentation" width="600" cellpadding="0" cellspacing="0" style="width:600px;max-width:100%;background:#ffffff;border:1px solid {LINE};border-radius:12px;overflow:hidden;">
<tr><td style="padding:20px 28px;border-bottom:1px solid {LINE};">
  <span style="font-size:18px;font-weight:800;color:{BRAND_INK};letter-spacing:-0.2px;">Progeni <span style="color:{BRAND_BLUE};">Atlas</span></span>
  <span style="font-size:11px;color:{MUTED_INK};margin-left:8px;">AI interview platform</span>
</td></tr>
<tr><td style="height:3px;background:{BRAND_BLUE};line-height:3px;font-size:0;">&nbsp;</td></tr>
<tr><td style="padding:28px;">{body_html}</td></tr>
<tr><td style="padding:16px 28px;background:#f8fafc;border-top:1px solid {LINE};font-size:11px;line-height:1.7;color:{MUTED_INK};">
  {footer_html}
</td></tr>
</table>
</td></tr>
</table>
</body>
</html>"""

logger = logging.getLogger("progeni_atlas.email_templates")


def _dispatch_email(
    *,
    to_email: str,
    subject: str,
    html_body: str,
    label: str = "Transactional message",
    reply_to: str | None = None,
    attachments: list[dict] | None = None,
) -> tuple[bool, str | None]:
    try:
        from core.email import send_transactional_email

        ok, err = send_transactional_email(
            to_email=to_email,
            subject=subject,
            html_body=html_body,
            # Multipart/alternative: HTML-only mail is a spam signal.
            text_body=_html_to_text(html_body),
            reply_to=reply_to,
            attachments=attachments,
        )
        if ok:
            logger.info("[EMAIL] %s delivered to %s", label, safe_log_tag(to_email))
        else:
            logger.warning("[EMAIL] %s delivery failed for %s: %s", label, safe_log_tag(to_email), err)
        return ok, err
    except Exception as err:
        logger.exception("[EMAIL] %s crashed for %s", label, safe_log_tag(to_email))
        return False, f"Failed to deliver email: {str(err)}"


OTP_TEMPLATES: dict[str, dict] = {
    "otp_verify": {
        "label": "Email verification code",
        "subject": "Progeni Atlas — Verify Your Email Address",
        "action": "verify your email address",
        "preheader": "Your Progeni Atlas verification code (valid for 2 minutes)",
    },
    "otp_reset": {
        "label": "Password reset code",
        "subject": "Progeni Atlas — Password Reset Verification Code",
        "action": "reset your password",
        "preheader": "Your Progeni Atlas password reset code (valid for 2 minutes)",
    },
}
OTP_PLACEHOLDERS = ("otp_code", "action")


def _otp_default_body() -> str:
    return f"""
<p style="margin:0 0 12px;font-size:15px;color:{BRAND_INK};">Hi,</p>
<p style="margin:0 0 18px;font-size:13.5px;line-height:1.65;color:#334155;">
  Use this single-use code to {{{{action}}}}. It expires in <strong>2 minutes</strong>.
</p>
<div style="margin:0 0 18px;padding:18px;border:1px solid {LINE};border-radius:10px;background:#f8fafc;text-align:center;">
  <span style="font-family:ui-monospace,Menlo,Consolas,monospace;font-size:30px;font-weight:800;letter-spacing:8px;color:{BRAND_BLUE};">{{{{otp_code}}}}</span>
</div>
<p style="margin:0;font-size:12px;line-height:1.6;color:{MUTED_INK};">
  If you did not request this code, you can safely ignore this email.
</p>
"""


def otp_template(key: str) -> dict:
    """Default merged with the admin override (if any)."""
    from core import template_registry

    spec = OTP_TEMPLATES.get(key) or OTP_TEMPLATES["otp_verify"]
    override = template_registry.get_override(key) or {}
    default_body = _otp_default_body()
    return {
        "key": key if key in OTP_TEMPLATES else "otp_verify",
        "label": spec["label"],
        "subject": override.get("subject") or spec["subject"],
        "html_body": override.get("html_body") or default_body,
        "default_subject": spec["subject"],
        "default_html_body": default_body,
        "action": spec["action"],
        "preheader": spec["preheader"],
        "placeholders": list(OTP_PLACEHOLDERS),
        "is_override": bool(override),
        "updated_at": override.get("updated_at"),
        "updated_by": override.get("updated_by"),
    }


def list_otp_templates() -> list[dict]:
    return [otp_template(key) for key in OTP_TEMPLATES]


def render_otp_template(key: str, *, otp_code: str, action: str | None = None) -> tuple[str, str]:
    """Return (subject, full html) with placeholders substituted."""
    from core import template_registry

    tpl = otp_template(key)
    context = {"otp_code": otp_code, "action": action or tpl["action"]}
    subject = template_registry.render(tpl["subject"], context)
    body = template_registry.render(tpl["html_body"], context)
    html = _email_shell(
        subject=subject,
        preheader=tpl["preheader"],
        body_html=body,
        footer_note="This is a transactional security email.",
    )
    return subject, html


def send_otp_email_smtp(
    to_email: str, otp_code: str, purpose: str = "REGISTRATION_VERIFY"
) -> tuple[bool, str | None]:
    """Dispatch email OTP using the (overridable) template."""
    key = "otp_reset" if purpose == "FORGOT_PASSWORD" else "otp_verify"
    subject, html_content = render_otp_template(key, otp_code=otp_code)
    return _dispatch_email(to_email=to_email, subject=subject, html_body=html_content, label="OTP")


def send_interview_invite_email_smtp(
    to_email: str,
    candidate_name: str,
    role: str,
    company_name: str,
    invite_url: str,
    interview_date: str = "",
    interview_time: str = "",
    recruiter_name: str = "",
    recruiter_email: str = "",
    jd_text: str = "",
    duration_minutes: int = 30,
) -> tuple[bool, str | None]:
    """Send a branded interview invitation with an optional JD PDF attachment."""
    who = _esc((candidate_name or "Candidate").strip() or "Candidate")
    role_esc = _esc(role)
    company = _esc(company_name)
    recruiter_line = (
        f"{_esc(recruiter_name)} · {_esc(recruiter_email)}"
        if recruiter_email
        else _esc(recruiter_name or "Recruiting Team")
    )
    invite = _esc(invite_url)

    schedule_text = "Open — you can start anytime using your personal link"
    if interview_date:
        try:
            d = datetime.strptime(interview_date.strip(), "%Y-%m-%d")
            schedule_text = d.strftime("%A, %d %B %Y")
            if interview_time:
                hh, mm = interview_time.strip().split(":")[:2]
                hour = int(hh)
                minute = mm[:2]
                suffix = "AM" if hour < 12 else "PM"
                disp = hour % 12 or 12
                schedule_text += f"  at  {disp}:{minute} {suffix} IST"
        except Exception:
            schedule_text = f"{interview_date}{(' at ' + interview_time) if interview_time else ''}"

    subject = f"Interview Invitation: {role} at {company_name}"
    html_content = f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8"/>
<meta name="viewport" content="width=device-width, initial-scale=1"/>
<title>{_esc(subject)}</title>
</head>
<body style="margin:0;padding:0;background:#f4f7fb;font-family:Arial,Helvetica,sans-serif;">
<table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="background:#f4f7fb;padding:28px 12px;">
<tr><td align="center">
<table role="presentation" width="600" cellpadding="0" cellspacing="0" style="width:600px;max-width:100%;background:#ffffff;border-radius:14px;overflow:hidden;border:1px solid #e2e8f0;box-shadow:0 4px 18px rgba(15,23,42,0.08);">
  <tr><td style="background:#0f172a;padding:22px 30px;">
    <table role="presentation" width="100%" cellpadding="0" cellspacing="0">
      <tr>
        <td style="vertical-align:middle;">
          <div style="font-size:19px;font-weight:800;color:#ffffff;letter-spacing:0.2px;">Progeni <span style="color:#22d3ee;">Atlas</span></div>
          <div style="font-size:10px;color:#94a3b8;letter-spacing:1.6px;text-transform:uppercase;margin-top:2px;">AI Technical Screening</div>
        </td>
        <td align="right" style="vertical-align:middle;">
          <div style="display:inline-block;border:1px solid #22d3ee;color:#22d3ee;font-size:10px;font-weight:700;letter-spacing:1.4px;text-transform:uppercase;border-radius:999px;padding:5px 12px;">Invitation</div>
        </td>
      </tr>
    </table>
  </td></tr>
  <tr><td style="height:3px;background:linear-gradient(90deg,#22d3ee,#38bdf8,#6366f1);line-height:3px;font-size:0;">&nbsp;</td></tr>
  <tr><td style="padding:28px 30px 8px 30px;">
    <p style="margin:0 0 14px 0;font-size:15px;color:#0f172a;">Hi <strong>{who}</strong>,</p>
    <p style="margin:0 0 18px 0;font-size:13.5px;line-height:1.65;color:#334155;">
      You have been invited to complete an <strong>AI Technical Screening</strong> for the role of
      <strong>{role_esc}</strong> at <strong>{company}</strong>. The assessment is a live, two-way interview conducted
      by Progeni Atlas's AI interviewer — it adapts to your answers and evaluates you on structured rubrics.
    </p>
    <table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="border:1px solid #e2e8f0;border-radius:10px;overflow:hidden;margin:0 0 18px 0;">
      <tr><td style="background:#f8fafc;padding:10px 14px;font-size:11px;color:#64748b;font-weight:700;letter-spacing:0.8px;text-transform:uppercase;width:150px;">Position</td><td style="padding:10px 14px;font-size:13px;color:#0f172a;font-weight:700;">{role_esc}</td></tr>
      <tr><td style="background:#f8fafc;padding:10px 14px;font-size:11px;color:#64748b;font-weight:700;letter-spacing:0.8px;text-transform:uppercase;border-top:1px solid #e2e8f0;">Company</td><td style="padding:10px 14px;font-size:13px;color:#0f172a;border-top:1px solid #e2e8f0;">{company}</td></tr>
      <tr><td style="background:#f8fafc;padding:10px 14px;font-size:11px;color:#64748b;font-weight:700;letter-spacing:0.8px;text-transform:uppercase;border-top:1px solid #e2e8f0;">Schedule</td><td style="padding:10px 14px;font-size:13px;color:#0f172a;font-weight:700;border-top:1px solid #e2e8f0;">{_esc(schedule_text)}</td></tr>
      <tr><td style="background:#f8fafc;padding:10px 14px;font-size:11px;color:#64748b;font-weight:700;letter-spacing:0.8px;text-transform:uppercase;border-top:1px solid #e2e8f0;">Duration</td><td style="padding:10px 14px;font-size:13px;color:#0f172a;border-top:1px solid #e2e8f0;">{int(duration_minutes)} minutes  ·  camera, microphone &amp; a coding environment required</td></tr>
      <tr><td style="background:#f8fafc;padding:10px 14px;font-size:11px;color:#64748b;font-weight:700;letter-spacing:0.8px;text-transform:uppercase;border-top:1px solid #e2e8f0;">Organiser</td><td style="padding:10px 14px;font-size:13px;color:#0f172a;border-top:1px solid #e2e8f0;">{recruiter_line}</td></tr>
    </table>
    <div style="margin:0 0 18px 0;padding:12px 14px;background:#ecfeff;border-left:3px solid #22d3ee;border-radius:6px;font-size:12px;line-height:1.6;color:#155e75;">
      <strong>Attached:</strong> full job description for this role (PDF) with preparation checklist — please review it before your interview.
    </div>
    <table role="presentation" width="100%" cellpadding="0" cellspacing="0"><tr><td align="center" style="padding:6px 0 16px 0;">
      <a href="{invite}" style="display:inline-block;background:linear-gradient(135deg,#0891b2,#0284c7);color:#ffffff;text-decoration:none;font-size:15px;font-weight:800;letter-spacing:0.2px;border-radius:10px;padding:14px 36px;">Start Your Interview</a>
    </td></tr></table>
    <p style="margin:0 0 4px 0;font-size:11.5px;color:#64748b;text-align:center;">Or copy this link into your browser:</p>
    <p style="margin:0 0 16px 0;font-size:11px;color:#0891b2;text-align:center;word-break:break-all;">{invite}</p>
    <p style="margin:0;font-size:11px;line-height:1.6;color:#94a3b8;">This link is personal to you. Do not forward, share, or post it. Interviews are monitored for integrity.</p>
  </td></tr>
  <tr><td style="background:#f8fafc;border-top:1px solid #e2e8f0;padding:16px 30px;">
    <p style="margin:0;font-size:10.5px;line-height:1.6;color:#64748b;">
      You are receiving this email because {company} invited you via <strong>Progeni Atlas</strong>.
      Questions about this role? Reply directly to this email — it reaches {recruiter_line.split(' · ')[0]}.
      <br/>Progeni Atlas  ·  AI-led technical screening  ·  <a href="https://atlas.progeni.live" style="color:#0891b2;text-decoration:none;">atlas.progeni.live</a>
    </p>
  </td></tr>
</table>
</td></tr></table>
</body>
</html>"""

    attachments = []
    if jd_text and jd_text.strip():
        try:
            from core.email_docs import build_jd_pdf

            pdf_bytes, filename = build_jd_pdf(
                company=company_name,
                role=role,
                jd_text=jd_text,
                interview_date=interview_date,
                interview_time=interview_time,
                duration_minutes=duration_minutes,
                invite_url=invite_url,
                recruiter_name=recruiter_name,
            )
            attachments.append(
                {"filename": filename, "content": pdf_bytes, "content_type": "application/pdf"}
            )
        except Exception:
            logger.exception("[INVITE EMAIL] JD PDF generation failed; sending without attachment")

    return _dispatch_email(
        to_email=to_email,
        subject=subject,
        html_body=html_content,
        label="Interview invitation",
        reply_to=recruiter_email or None,
        attachments=attachments,
    )


def send_team_invite_email_smtp(
    to_email: str,
    org_name: str,
    inviter_name: str,
    role: str,
    invite_url: str,
    expires_in_days: int = 7,
) -> tuple[bool, str | None]:
    """Professional org team-workspace invitation email."""
    org = _esc(org_name or "your organization")
    inviter = _esc(inviter_name or "Your workspace admin")
    role_esc = _esc(role)
    url = _esc(invite_url)
    subject = f"You've been invited to join {org_name} on Progeni Atlas"

    html_content = f"""<!DOCTYPE html>
<html lang="en">
<head><meta charset="utf-8"/><meta name="viewport" content="width=device-width, initial-scale=1"/><title>{_esc(subject)}</title></head>
<body style="margin:0;padding:0;background:#f4f7fb;font-family:Arial,Helvetica,sans-serif;">
<table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="background:#f4f7fb;padding:28px 12px;">
<tr><td align="center">
<table role="presentation" width="600" cellpadding="0" cellspacing="0" style="width:600px;max-width:100%;background:#ffffff;border-radius:14px;overflow:hidden;border:1px solid #e2e8f0;box-shadow:0 4px 18px rgba(15,23,42,0.08);">
  <tr><td style="background:#0f172a;padding:22px 30px;">
    <div style="font-size:19px;font-weight:800;color:#ffffff;">Progeni <span style="color:#22d3ee;">Atlas</span></div>
    <div style="font-size:10px;color:#94a3b8;letter-spacing:1.6px;text-transform:uppercase;margin-top:2px;">Team Workspace Invitation</div>
  </td></tr>
  <tr><td style="height:3px;background:linear-gradient(90deg,#22d3ee,#38bdf8,#6366f1);line-height:3px;font-size:0;">&nbsp;</td></tr>
  <tr><td style="padding:28px 30px 10px 30px;">
    <p style="margin:0 0 14px 0;font-size:15px;color:#0f172a;">Hi there,</p>
    <p style="margin:0 0 16px 0;font-size:13.5px;line-height:1.65;color:#334155;">
      <strong>{inviter}</strong> has invited you to join <strong>{org}</strong> on Progeni Atlas as a
      <strong>{role_esc}</strong>. As a member you can review departments, interview dossiers, decision pipelines and team analytics.
    </p>
    <div style="margin:0 0 18px 0;padding:12px 14px;background:#f0f9ff;border-left:3px solid #22d3ee;border-radius:6px;font-size:12px;color:#155e75;">
      Accepting also links your account to <strong>{org}</strong> — no separate org code needed.
    </div>
    <table role="presentation" width="100%" cellpadding="0" cellspacing="0"><tr><td align="center" style="padding:4px 0 14px 0;">
      <a href="{url}" style="display:inline-block;background:linear-gradient(135deg,#0891b2,#0284c7);color:#ffffff;text-decoration:none;font-size:15px;font-weight:800;border-radius:10px;padding:13px 34px;">Accept Invitation</a>
    </td></tr></table>
    <p style="margin:0 0 4px 0;font-size:11.5px;color:#64748b;text-align:center;">Or copy this link:</p>
    <p style="margin:0 0 14px 0;font-size:11px;color:#0891b2;text-align:center;word-break:break-all;">{url}</p>
    <p style="margin:0;font-size:11px;line-height:1.6;color:#94a3b8;">This invitation expires in {int(expires_in_days)} days. If you were not expecting this invitation, you can safely ignore this email — nothing will be changed without your action.</p>
  </td></tr>
  <tr><td style="background:#f8fafc;border-top:1px solid #e2e8f0;padding:14px 30px;">
    <p style="margin:0;font-size:10.5px;line-height:1.6;color:#64748b;">{org} invited you via <strong>Progeni Atlas</strong> · <a href="https://atlas.progeni.live" style="color:#0891b2;text-decoration:none;">atlas.progeni.live</a></p>
  </td></tr>
</table>
</td></tr></table>
</body>
</html>"""
    return _dispatch_email(
        to_email=to_email, subject=subject, html_body=html_content, label="Team invite"
    )


def send_candidate_decision_email_smtp(
    to_email: str,
    candidate_name: str,
    role: str,
    company_name: str,
    decision: str,
    notes: str = "",
) -> tuple[bool, str | None]:
    """Send polite email notification to candidate on hiring decision."""
    decision_norm = str(decision).lower().strip()
    is_positive = decision_norm in (
        "selected",
        "shortlisted",
        "advanced_to_panel",
        "hire",
        "strong_hire",
    )

    if is_positive:
        subject = f"Congratulations! Next Steps for {role} at {company_name}"
        status_badge_bg = "#059669"
        status_badge_text = "SHORTLISTED FOR NEXT ROUND"
        intro_heading = "Congratulations on being shortlisted!"
        main_message = f"""
        We are thrilled to inform you that following your AI technical assessment, our recruiting team at <strong>{_esc(company_name)}</strong> has shortlisted your profile for the <strong>{_esc(role)}</strong> position.
        <br/><br/>
        Your technical depth, problem-solving clarity, and practical approach throughout the interview demonstrated strong alignment with our engineering standards.
        """
        next_steps_block = """
        <div style="background-color: #0f172a; border-left: 4px solid #10b981; padding: 16px; border-radius: 6px; margin: 20px 0;">
          <h4 style="margin: 0 0 6px 0; color: #34d399; font-size: 14px;">Next Steps in the Hiring Process</h4>
          <p style="margin: 0; color: #cbd5e1; font-size: 13px; line-height: 1.5;">
            Our hiring coordinator will contact you shortly with scheduling details for your technical panel interview. Please ensure your contact details remain up to date.
          </p>
        </div>
        """
    else:
        subject = f"Update regarding your application for {role} at {company_name}"
        status_badge_bg = "#475569"
        status_badge_text = "APPLICATION STATUS UPDATE"
        intro_heading = "Thank you for your time and participation"
        main_message = f"""
        Thank you for taking the time to participate in our technical interview screening for the <strong>{_esc(role)}</strong> position at <strong>{_esc(company_name)}</strong>.
        <br/><br/>
        We truly appreciated learning more about your technical background and experience. After careful evaluation of all submissions against our immediate team requirements, we have decided not to advance your application to the next round at this time.
        """
        next_steps_block = """
        <div style="background-color: #0f172a; border-left: 4px solid #64748b; padding: 16px; border-radius: 6px; margin: 20px 0;">
          <h4 style="margin: 0 0 6px 0; color: #94a3b8; font-size: 14px;">Future Opportunities with Us</h4>
          <p style="margin: 0; color: #cbd5e1; font-size: 13px; line-height: 1.5;">
            This was an extremely competitive applicant pool. We will keep your verified technical profile in our active talent pool for future openings that match your skill set.
          </p>
        </div>
        """

    feedback_block = ""
    if notes:
        feedback_block = f"""
        <div style="background-color: #1e293b; border: 1px solid #334155; padding: 14px 18px; border-radius: 8px; margin: 16px 0;">
          <p style="margin: 0 0 4px 0; color: #94a3b8; font-size: 12px; font-weight: bold; text-transform: uppercase; letter-spacing: 0.5px;">Notes from Hiring Team:</p>
          <p style="margin: 0; color: #f1f5f9; font-size: 13px; font-style: italic; line-height: 1.5;">&ldquo;{_esc(notes)}&rdquo;</p>
        </div>
        """

    html_content = f"""
    <div style="font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, Helvetica, Arial, sans-serif; background-color: #090d16; color: #f8fafc; padding: 36px 20px; max-width: 580px; margin: 0 auto; border-radius: 14px; border: 1px solid #1e293b;">
      <div style="display: flex; justify-content: space-between; align-items: center; border-bottom: 1px solid #1e293b; padding-bottom: 18px; margin-bottom: 24px;">
        <div>
          <h2 style="color: #38bdf8; margin: 0; font-size: 20px; font-weight: 700;">{_esc(company_name)}</h2>
          <span style="color: #64748b; font-size: 12px;">Powered by Progeni Atlas</span>
        </div>
        <div style="text-align: right;">
          <span style="background-color: {status_badge_bg}; color: #ffffff; padding: 5px 12px; border-radius: 20px; font-size: 11px; font-weight: 700; letter-spacing: 0.5px;">
            {status_badge_text}
          </span>
        </div>
      </div>
      <h3 style="color: #f1f5f9; font-size: 17px; margin-top: 0; margin-bottom: 12px;">{intro_heading}</h3>
      <p style="color: #e2e8f0; font-size: 14px; line-height: 1.6; margin-top: 0;">
        Hello <strong>{_esc(candidate_name)}</strong>,
      </p>
      <div style="color: #cbd5e1; font-size: 14px; line-height: 1.6;">{main_message}</div>
      <div style="background-color: #0c1322; border: 1px solid #1e293b; border-radius: 10px; padding: 14px 18px; margin: 20px 0;">
        <table style="width: 100%; border-collapse: collapse; font-size: 13px;">
          <tr>
            <td style="color: #64748b; padding: 4px 0;">Position:</td>
            <td style="color: #f1f5f9; font-weight: 600; text-align: right; padding: 4px 0;">{_esc(role)}</td>
          </tr>
          <tr>
            <td style="color: #64748b; padding: 4px 0;">Organization:</td>
            <td style="color: #38bdf8; font-weight: 600; text-align: right; padding: 4px 0;">{_esc(company_name)}</td>
          </tr>
          <tr>
            <td style="color: #64748b; padding: 4px 0;">Decision Status:</td>
            <td style="color: {'#34d399' if is_positive else '#94a3b8'}; font-weight: 700; text-align: right; padding: 4px 0;">
              {'Shortlisted / Selected' if is_positive else 'Not Selected'}
            </td>
          </tr>
        </table>
      </div>
      {feedback_block}
      {next_steps_block}
      <div style="border-top: 1px solid #1e293b; padding-top: 20px; margin-top: 24px; color: #64748b; font-size: 12px; line-height: 1.5;">
        <p style="margin: 0 0 6px 0;">Best regards,</p>
        <p style="margin: 0; font-weight: 600; color: #94a3b8;">The Hiring Team at {_esc(company_name)}</p>
        <p style="margin: 4px 0 0 0; color: #475569; font-size: 11px;">Progeni Atlas Autonomous Screening &bull; Verified Evaluation Notification</p>
      </div>
    </div>
    """
    return _dispatch_email(
        to_email=to_email, subject=subject, html_body=html_content, label="Decision email"
    )


def send_interview_completion_email_smtp(
    to_email: str,
    candidate_name: str,
    role: str,
    company_name: str,
    overall_score: int | float | None = None,
    *,
    strengths: list[str] | None = None,
    coaching_tip: str | None = None,
) -> tuple[bool, str | None]:
    """Send post-interview feedback note to candidate without scores or hiring verdicts."""
    del overall_score  # accepted for backwards compatibility, never rendered
    subject = f"Thank you for interviewing — {role} at {company_name}"

    def _li(items: list[str]) -> str:
        return "".join(
            f'<li style="margin: 6px 0; color: #cbd5e1;">{_esc(str(item))}</li>'
            for item in items[:4]
            if str(item).strip()
        )

    strengths_html = (
        f'<ul style="margin: 8px 0 0 0; padding-left: 20px; font-size: 14px; line-height: 1.6;">{_li(strengths)}</ul>'
        if strengths
        else '<p style="color: #cbd5e1; font-size: 14px; line-height: 1.6;">You stayed engaged throughout the conversation and gave the team a genuine sense of how you think.</p>'
    )
    tip_html = (
        f"""<div style="background-color: #0f172a; border-left: 4px solid #22d3ee; padding: 14px; border-radius: 6px; margin: 20px 0;">
         <p style="margin: 0 0 4px 0; color: #67e8f9; font-size: 11px; font-weight: 700; letter-spacing: 0.08em; text-transform: uppercase;">One thing to sharpen</p>
         <p style="margin: 0; color: #e2e8f0; font-size: 14px; line-height: 1.6;">{_esc(coaching_tip)}</p>
       </div>"""
        if coaching_tip
        else ""
    )

    html_content = f"""
    <div style="font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, Helvetica, Arial, sans-serif; background-color: #090d16; color: #f8fafc; padding: 36px 20px; max-width: 580px; margin: 0 auto; border-radius: 14px; border: 1px solid #1e293b;">
      <div style="border-bottom: 1px solid #1e293b; padding-bottom: 18px; margin-bottom: 24px;">
        <h2 style="color: #38bdf8; margin: 0; font-size: 20px; font-weight: 700;">{_esc(company_name)}</h2>
        <span style="color: #64748b; font-size: 12px;">Interview feedback</span>
      </div>
      <h3 style="color: #f1f5f9; font-size: 17px; margin-top: 0; margin-bottom: 12px;">Thank you for the conversation, {_esc(candidate_name)}.</h3>
      <p style="color: #cbd5e1; font-size: 14px; line-height: 1.6;">
        Thank you for the time you spent with us for the <strong>{_esc(role)}</strong> role at <strong>{_esc(company_name)}</strong>.
        The hiring team will review the full conversation and be in touch about next steps. Here is what stood out to us, whatever the outcome:
      </p>
      <div style="background-color: #0c1322; border: 1px solid #1e293b; border-radius: 10px; padding: 16px 20px; margin: 20px 0;">
        <p style="margin: 0 0 6px 0; color: #67e8f9; font-size: 11px; font-weight: 700; letter-spacing: 0.08em; text-transform: uppercase;">What stood out</p>
        {strengths_html}
      </div>
      {tip_html}
      <p style="color: #cbd5e1; font-size: 14px; line-height: 1.6;">
        If there is anything you would like us to reconsider, or you need an alternative assessment format, just reply to this email. A human reads it.
      </p>
      <div style="background-color: #0f172a; border-left: 4px solid #0ea5e9; padding: 14px; border-radius: 6px; margin: 20px 0;">
        <p style="margin: 0; color: #cbd5e1; font-size: 13px; line-height: 1.5;">
          A human reviews every interview before any decision is made. If the team moves forward, you will hear from them within a few business days. If not, we still wanted you to leave with something useful.
        </p>
      </div>
      <div style="border-top: 1px solid #1e293b; padding-top: 20px; margin-top: 24px; color: #64748b; font-size: 12px; line-height: 1.5;">
        <p style="margin: 0 0 4px 0;">Best regards,</p>
        <p style="margin: 0; font-weight: 600; color: #94a3b8;">Talent Acquisition Team &bull; {_esc(company_name)}</p>
      </div>
    </div>
    """
    return _dispatch_email(
        to_email=to_email, subject=subject, html_body=html_content, label="Completion email"
    )

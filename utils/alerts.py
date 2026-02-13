"""
Send email on critical failure and optional daily summary. SMTP settings from config.
Improves ops; not required for scraping to work. No-op if alerts disabled or SMTP not configured.
"""
import smtplib
from email.mime.base import MIMEBase
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from email import encoders
from pathlib import Path
from typing import Any, Dict, Optional, Union

from utils.config import get_config, get_env_for_key


def _get_alerts_config() -> dict:
    """Return alerts section from config. Call after load_config()."""
    config = get_config()
    return config.get("alerts") or {}


def _is_alerts_enabled() -> bool:
    cfg = _get_alerts_config()
    return bool(cfg.get("enabled", False))


def _smtp_credentials(cfg: dict) -> Optional[tuple]:
    """Return (user, password) or None if not configured."""
    user_var = cfg.get("smtp_user_env_var") or "SMTP_USER"
    pass_var = cfg.get("smtp_pass_env_var") or "SMTP_PASS"
    user = get_env_for_key(user_var)
    password = get_env_for_key(pass_var)
    if user and password:
        return (user, password)
    return None


def send_email(
    subject: str,
    body_plain: str,
    body_html: Optional[str] = None,
    config_override: Optional[dict] = None,
    attachment_path: Optional[Union[str, Path]] = None,
) -> bool:
    """
    Send a single email via SMTP from config. Used by send_critical_alert and send_daily_summary.

    Args:
        subject: Email subject.
        body_plain: Plain-text body.
        body_html: Optional HTML body (multipart/alternative if provided).
        config_override: Optional alerts config dict (default: from get_config()).
        attachment_path: Optional path to file to attach (e.g. backup CSV).

    Returns:
        True if sent, False if skipped (disabled/missing SMTP) or on send error (logged).
    """
    cfg = config_override or _get_alerts_config()
    if not cfg.get("enabled", False):
        return False

    host = (cfg.get("smtp_host") or "").strip()
    if not host:
        return False

    creds = _smtp_credentials(cfg)
    if not creds:
        return False

    # Prefer env vars so secrets stay in .env
    to_env = (cfg.get("email_to_env_var") or "").strip()
    from_env = (cfg.get("email_from_env_var") or "").strip()
    to_addr = (get_env_for_key(to_env) if to_env else None) or (cfg.get("email_to") or "").strip()
    from_addr = (get_env_for_key(from_env) if from_env else None) or (cfg.get("email_from") or creds[0] or "").strip()
    if not to_addr or not from_addr:
        return False

    port = int(cfg.get("smtp_port", 587))
    use_tls = bool(cfg.get("smtp_use_tls", True))

    if attachment_path:
        msg = MIMEMultipart("mixed")
        alt = MIMEMultipart("alternative")
        alt.attach(MIMEText(body_plain, "plain", "utf-8"))
        if body_html:
            alt.attach(MIMEText(body_html, "html", "utf-8"))
        msg.attach(alt)
        path = Path(attachment_path)
        if path.is_file():
            with open(path, "rb") as f:
                part = MIMEBase("application", "octet-stream")
                part.set_payload(f.read())
            encoders.encode_base64(part)
            part.add_header("Content-Disposition", "attachment", filename=path.name)
            msg.attach(part)
    else:
        msg = MIMEMultipart("alternative")
        msg.attach(MIMEText(body_plain, "plain", "utf-8"))
        if body_html:
            msg.attach(MIMEText(body_html, "html", "utf-8"))

    msg["Subject"] = subject
    msg["From"] = from_addr
    msg["To"] = to_addr

    try:
        with smtplib.SMTP(host, port, timeout=30) as smtp:
            if use_tls:
                smtp.starttls()
            smtp.login(creds[0], creds[1])
            smtp.sendmail(from_addr, [to_addr], msg.as_string())
        return True
    except Exception as e:
        import logging
        logging.getLogger("utils.alerts").warning("Failed to send alert email: %s", e)
        return False


def send_critical_alert(
    message: str,
    detail: Optional[str] = None,
    attachment_path: Optional[Union[str, Path]] = None,
) -> bool:
    """
    Send an email on critical failure (e.g. scraper crash, Sheets + backup both failed).

    Args:
        message: Short summary (e.g. "Google Sheets write failed").
        detail: Optional longer detail or traceback.
        attachment_path: Optional path to attach (e.g. backup CSV when Sheets failed but backup succeeded).

    Returns:
        True if email was sent, False otherwise.
    """
    if not _is_alerts_enabled():
        return False
    cfg = _get_alerts_config()
    if not cfg.get("alert_on_critical", True):
        return False

    subject = f"[MoltBot Scraper] Critical: {message}"
    body_plain = f"MoltBot Outreach Platform – critical failure\n\n{message}\n\n"
    if detail:
        body_plain += f"Detail:\n{detail}\n"
    body_plain += "\nCheck logs for full traceback."
    if attachment_path:
        body_plain += f"\nBackup file attached: {Path(attachment_path).name}"

    body_html = None
    if detail:
        body_html = (
            f"<p><b>Critical failure</b>: {message}</p>"
            f"<pre style='white-space:pre-wrap;'>{detail}</pre>"
            "<p>Check logs for full traceback.</p>"
        )
    if attachment_path:
        body_html = (body_html or f"<p><b>Critical failure</b>: {message}</p>") + (
            f"<p>Backup file attached: <b>{Path(attachment_path).name}</b></p>"
        )
    return send_email(subject, body_plain, body_html=body_html, attachment_path=attachment_path)


def send_daily_summary(stats: Dict[str, Any]) -> bool:
    """
    Send optional daily (run) summary email. Call at end of a run when alerts.daily_summary is true.

    Args:
        stats: Dict with keys such as: source, companies_scraped, companies_after_pipeline,
               companies_written, dry_run, errors (list of str), warnings_count (int).

    Returns:
        True if email was sent, False otherwise.
    """
    if not _is_alerts_enabled():
        return False
    cfg = _get_alerts_config()
    if not cfg.get("daily_summary", False):
        return False

    source = stats.get("source", "?")
    scraped = stats.get("companies_scraped", 0)
    after_pipeline = stats.get("companies_after_pipeline", 0)
    written = stats.get("companies_written", 0)
    dry_run = stats.get("dry_run", False)
    errors = stats.get("errors") or []
    warnings_count = stats.get("warnings_count", 0)
    duration_seconds = stats.get("duration_seconds")
    slow_run = stats.get("slow_run", False)

    subject = f"[MoltBot Scraper] Run summary: {source} – {scraped} scraped, {written} written"
    lines = [
        "MoltBot Outreach Platform – run summary",
        "",
        f"Source: {source}",
        f"Companies scraped: {scraped}",
        f"After pipeline: {after_pipeline}",
        f"Written to Sheets: {written}" if not dry_run else "Dry run: no write",
        f"Warnings: {warnings_count}",
    ]
    if duration_seconds is not None:
        lines.append(f"Duration: {duration_seconds:.1f}s")
        if slow_run:
            lines.append("(Run exceeded max duration threshold)")
    if errors:
        lines.append("")
        lines.append("Errors:")
        for e in errors[:20]:
            lines.append(f"  - {e}")
        if len(errors) > 20:
            lines.append(f"  ... and {len(errors) - 20} more")
    body_plain = "\n".join(lines)

    body_html = (
        f"<p><b>Source</b>: {source}</p>"
        f"<p>Companies scraped: <b>{scraped}</b> → after pipeline: <b>{after_pipeline}</b> → written: <b>{written}</b></p>"
        f"<p>Dry run: {dry_run}, Warnings: {warnings_count}</p>"
    )
    if duration_seconds is not None:
        body_html += f"<p>Duration: <b>{duration_seconds:.1f}s</b></p>"
        if slow_run:
            body_html += "<p><i>Run exceeded max duration threshold.</i></p>"
    if errors:
        err_list = "".join(f"<li>{e}</li>" for e in errors[:20])
        body_html += f"<p><b>Errors</b>:</p><ul>{err_list}</ul>"
    return send_email(subject, body_plain, body_html=body_html)

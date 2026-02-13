"""Tests for utils.alerts: send_email, send_critical_alert, send_daily_summary. SMTP mocked."""
from unittest.mock import patch, MagicMock

from utils import alerts as alerts_module
from tests.conftest import make_alerts_config


@patch.object(alerts_module, "get_config")
@patch.object(alerts_module, "get_env_for_key")
def test_send_email_returns_false_when_disabled(mock_env, mock_get_config):
    mock_get_config.return_value = {"alerts": make_alerts_config(enabled=False)}
    mock_env.return_value = "secret"
    assert alerts_module.send_email("Subj", "Body", config_override=make_alerts_config(enabled=False)) is False
    mock_get_config.assert_not_called()


@patch.object(alerts_module, "get_config")
@patch.object(alerts_module, "get_env_for_key")
def test_send_email_returns_false_when_no_smtp_creds(mock_env, mock_get_config):
    mock_env.return_value = None
    assert alerts_module.send_email("Subj", "Body", config_override=make_alerts_config()) is False


@patch("utils.alerts.smtplib.SMTP")
@patch.object(alerts_module, "get_config")
@patch.object(alerts_module, "get_env_for_key")
def test_send_email_sends_when_configured(mock_env, mock_get_config, mock_smtp_class):
    mock_env.side_effect = lambda k: "user" if "USER" in k else "pass"
    mock_smtp = MagicMock()
    mock_smtp_class.return_value.__enter__ = MagicMock(return_value=mock_smtp)
    mock_smtp_class.return_value.__exit__ = MagicMock(return_value=False)

    result = alerts_module.send_email("Test Subject", "Plain body", config_override=make_alerts_config())

    assert result is True
    mock_smtp.starttls.assert_called_once()
    mock_smtp.login.assert_called_once_with("user", "pass")
    mock_smtp.sendmail.assert_called_once()
    call_args = mock_smtp.sendmail.call_args[0]
    assert call_args[0] == "from@example.com"
    assert call_args[1] == ["to@example.com"]
    payload = call_args[2]
    payload_str = payload if isinstance(payload, str) else payload.decode("utf-8")
    assert "Test Subject" in payload_str
    # Body may be base64-encoded in MIME; at least verify message was built
    assert "from@example.com" in payload_str and "to@example.com" in payload_str


@patch("utils.alerts.smtplib.SMTP")
@patch.object(alerts_module, "get_env_for_key")
def test_send_critical_alert_no_op_when_alerts_disabled(mock_env, mock_smtp_class):
    mock_env.side_effect = lambda k: "x"
    with patch.object(alerts_module, "_get_alerts_config") as mock_cfg:
        mock_cfg.return_value = make_alerts_config(enabled=False)
        assert alerts_module.send_critical_alert("Fail", "detail") is False
    mock_smtp_class.assert_not_called()


@patch("utils.alerts.smtplib.SMTP")
@patch.object(alerts_module, "_get_alerts_config")
@patch.object(alerts_module, "_is_alerts_enabled", return_value=True)
@patch.object(alerts_module, "send_email")
def test_send_critical_alert_calls_send_email(mock_send_email, _mock_enabled, mock_cfg, _mock_smtp):
    mock_cfg.return_value = make_alerts_config() | {"alert_on_critical": True}
    mock_send_email.return_value = True

    result = alerts_module.send_critical_alert("Sheets failed", "traceback here")

    assert result is True
    mock_send_email.assert_called_once()
    args = mock_send_email.call_args
    assert "Critical" in args[0][0]
    assert "Sheets failed" in args[0][0]
    assert "Sheets failed" in args[0][1]
    assert "traceback here" in args[0][1]
    assert args[1]["body_html"] is not None


@patch.object(alerts_module, "_get_alerts_config")
@patch.object(alerts_module, "_is_alerts_enabled", return_value=True)
def test_send_critical_alert_skipped_when_alert_on_critical_false(mock_enabled, mock_cfg):
    mock_cfg.return_value = make_alerts_config() | {"alert_on_critical": False}
    with patch.object(alerts_module, "send_email") as mock_send:
        assert alerts_module.send_critical_alert("Fail", "x") is False
    mock_send.assert_not_called()


@patch.object(alerts_module, "_get_alerts_config")
@patch.object(alerts_module, "_is_alerts_enabled", return_value=True)
@patch.object(alerts_module, "send_email", return_value=True)
def test_send_critical_alert_with_attachment_passes_path(mock_send_email, _mock_enabled, mock_cfg):
    mock_cfg.return_value = make_alerts_config() | {"alert_on_critical": True}
    alerts_module.send_critical_alert("Sheets failed", "detail", attachment_path="backups/20260210.csv")
    mock_send_email.assert_called_once()
    assert mock_send_email.call_args[1]["attachment_path"] == "backups/20260210.csv"
    assert "20260210.csv" in mock_send_email.call_args[0][1]


@patch.object(alerts_module, "_get_alerts_config")
@patch.object(alerts_module, "_is_alerts_enabled", return_value=True)
def test_send_daily_summary_no_op_when_daily_summary_false(mock_enabled, mock_cfg):
    mock_cfg.return_value = make_alerts_config() | {"daily_summary": False}
    with patch.object(alerts_module, "send_email") as mock_send:
        assert alerts_module.send_daily_summary({"source": "daily", "companies_scraped": 5}) is False
    mock_send.assert_not_called()


@patch.object(alerts_module, "_get_alerts_config")
@patch.object(alerts_module, "_is_alerts_enabled", return_value=True)
@patch.object(alerts_module, "send_email")
def test_send_daily_summary_calls_send_email(mock_send_email, _mock_enabled, mock_cfg):
    mock_cfg.return_value = make_alerts_config() | {"daily_summary": True}
    mock_send_email.return_value = True

    stats = {
        "source": "daily",
        "companies_scraped": 10,
        "companies_after_pipeline": 8,
        "companies_written": 8,
        "dry_run": False,
        "errors": [],
        "warnings_count": 1,
    }
    result = alerts_module.send_daily_summary(stats)

    assert result is True
    mock_send_email.assert_called_once()
    subj = mock_send_email.call_args[0][0]
    body = mock_send_email.call_args[0][1]
    assert "daily" in subj
    assert "10" in body and "8" in body
    assert "Warnings: 1" in body


@patch.object(alerts_module, "_get_alerts_config")
@patch.object(alerts_module, "_is_alerts_enabled", return_value=True)
@patch.object(alerts_module, "send_email")
def test_send_daily_summary_includes_errors(mock_send_email, _mock_enabled, mock_cfg):
    mock_cfg.return_value = make_alerts_config() | {"daily_summary": True}
    mock_send_email.return_value = True

    alerts_module.send_daily_summary({
        "source": "all",
        "companies_scraped": 0,
        "companies_after_pipeline": 0,
        "companies_written": 0,
        "dry_run": False,
        "errors": ["Sheets write failed: timeout"],
        "warnings_count": 0,
    })

    body = mock_send_email.call_args[0][1]
    assert "Sheets write failed" in body

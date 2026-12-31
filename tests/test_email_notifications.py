import asyncio
import os
import smtplib
import unittest
from unittest.mock import Mock, patch
from uuid import uuid4

from fastapi import HTTPException
from fastapi import FastAPI
import httpx

import assistant_api
import fireguard_notifications as mail
import notifications_api as api
from assistant_api import AuthenticatedUser


VALID_ENV = {
    "SMTP_HOST": "smtp.example.test",
    "SMTP_PORT": "587",
    "SMTP_USERNAME": "fireguard-test",
    "SMTP_PASSWORD": "not-a-real-password",
    "SMTP_FROM_EMAIL": "FireGuard <alerts@example.test>",
    "FIRE_ALERT_EMAIL": "safety@example.test",
    "FIRE_ALERT_COOLDOWN_SECONDS": "300",
}


class SMTPConfigurationTests(unittest.TestCase):
    def test_missing_configuration_is_reported_without_exposing_values(self):
        with self.assertRaisesRegex(ValueError, "SMTP_HOST.*SMTP_PORT"):
            mail.SMTPConfig.from_env({})

    def test_invalid_port_is_rejected(self):
        values = {**VALID_ENV, "SMTP_PORT": "not-a-port"}
        with self.assertRaisesRegex(ValueError, "SMTP_PORT"):
            mail.SMTPConfig.from_env(values)

    @patch("fireguard_notifications.smtplib.SMTP")
    def test_sends_real_mime_message_using_starttls(self, smtp_class):
        config = mail.SMTPConfig.from_env(VALID_ENV)
        message = mail.build_email(
            subject="🚨 FIREGUARD AI — FIRE DETECTED", title="🚨 FIREGUARD AI — FIRE DETECTED",
            source="Image Upload", confidence=0.87, detected_at="2026-12-31T10:00:00Z",
        )
        mail.send_email(config, message)
        server = smtp_class.return_value.__enter__.return_value
        server.starttls.assert_called_once()
        server.login.assert_called_once_with("fireguard-test", "not-a-real-password")
        sent = server.send_message.call_args.args[0]
        self.assertEqual(sent["To"], "safety@example.test")
        self.assertIn("87%", sent.get_body(preferencelist=("plain",)).get_content())
        self.assertIn("text/html", [part.get_content_type() for part in sent.walk()])

    @patch("fireguard_notifications.smtplib.SMTP")
    def test_authentication_failure_is_sanitized(self, smtp_class):
        smtp_class.return_value.__enter__.return_value.login.side_effect = smtplib.SMTPAuthenticationError(535, b"bad credentials")
        config = mail.SMTPConfig.from_env(VALID_ENV)
        message = mail.build_email(subject="test", title="test", source="Test", confidence=None, detected_at="now", test=True)
        with self.assertRaisesRegex(RuntimeError, "Check SMTP_USERNAME and SMTP_PASSWORD"):
            mail.send_email(config, message)

    @patch("fireguard_notifications.smtplib.SMTP")
    def test_unavailable_server_is_reported_without_crashing_caller(self, smtp_class):
        smtp_class.side_effect = OSError("connection refused")
        config = mail.SMTPConfig.from_env(VALID_ENV)
        message = mail.build_email(subject="test", title="test", source="Test", confidence=None, detected_at="now", test=True)
        with self.assertRaisesRegex(RuntimeError, "Check the host, port, sender"):
            mail.send_email(config, message)


class FireNotificationTests(unittest.TestCase):
    def setUp(self):
        self.user = AuthenticatedUser(id=uuid4(), email="user@example.test")
        self.event_id = uuid4()
        self.env_patch = patch.dict(os.environ, VALID_ENV, clear=False)
        self.env_patch.start()
        self.addCleanup(self.env_patch.stop)

    def _db_stub(self, detection_type, existing=None, recent=None):
        async def request(method, table, *, params=None, body=None, **kwargs):
            if table == "detection_events":
                return [{"id": str(self.event_id), "type": detection_type, "source": "Image", "detected_at": "2026-12-31T10:00:00Z", "confidence": 0.91}]
            if table != "fireguard_notifications":
                raise AssertionError(table)
            if method == "GET" and params.get("detection_event_id"):
                return existing or []
            if method == "GET" and params.get("status") == "in.(pending,sent,failed,suppressed)":
                return []
            if method == "GET" and params.get("kind") == "eq.fire":
                return recent or []
            return None
        return request

    def test_smoke_and_cigarette_events_never_send_fire_email(self):
        for label in ("smoke", "smoking"):
            with self.subTest(label=label), patch.object(api, "_db_request", self._db_stub(label)), patch.object(api, "_send") as send:
                with self.assertRaises(HTTPException) as error:
                    asyncio.run(api.send_fire_notification(api.FireNotificationRequest(detection_event_id=self.event_id), self.user))
                self.assertEqual(error.exception.status_code, 404)
                send.assert_not_called()

    def test_new_fire_event_is_sent_and_duplicate_is_not_resent(self):
        calls = []
        async def db(method, table, *, params=None, body=None, **kwargs):
            calls.append((method, table, params, body))
            if table == "detection_events":
                return [{"id": str(self.event_id), "type": "fire", "source": "Camera", "detected_at": "2026-12-31T10:00:00Z", "confidence": 0.8}]
            if method == "GET" and params.get("detection_event_id"):
                return []
            if method == "GET" and params.get("kind") == "eq.fire":
                return []
            return None

        with patch.object(api, "_db_request", db), patch.object(api, "_send") as send:
            result = asyncio.run(api.send_fire_notification(api.FireNotificationRequest(detection_event_id=self.event_id), self.user))
            self.assertEqual(result["status"], "sent")
            self.assertTrue(any(method == "POST" and table == "fireguard_notifications" for method, table, _, _ in calls))
            send.assert_called_once()

        duplicate_db = self._db_stub("fire", existing=[{"id": str(uuid4()), "status": "sent", "created_at": "2026-12-31T10:00:00+00:00"}])
        with patch.object(api, "_db_request", duplicate_db), patch.object(api, "_send") as send:
            result = asyncio.run(api.send_fire_notification(api.FireNotificationRequest(detection_event_id=self.event_id), self.user))
            self.assertTrue(result["duplicate"])
            send.assert_not_called()

    def test_recent_fire_is_cooled_down(self):
        recent_db = self._db_stub("fire", recent=[{"id": str(uuid4()), "sent_at": "2026-12-31T10:00:00+00:00"}])
        with patch.object(api, "_db_request", recent_db), patch.object(api, "_send") as send:
            result = asyncio.run(api.send_fire_notification(api.FireNotificationRequest(detection_event_id=self.event_id), self.user))
            self.assertEqual(result["status"], "cooldown")
            send.assert_not_called()

    def test_fire_inside_same_incident_is_suppressed(self):
        writes = []
        async def db(method, table, *, params=None, body=None, **kwargs):
            if table == "detection_events":
                return [{"id": str(self.event_id), "type": "fire", "source": "Image", "detected_at": "2026-12-31T10:00:00Z", "confidence": 0.91}]
            if method == "GET" and params.get("detection_event_id"):
                return []
            if method == "GET" and params.get("status") == "in.(pending,sent,failed,suppressed)":
                return [{"id": str(uuid4()), "created_at": api._iso(api._now())}]
            if method == "POST":
                writes.append(body)
            return None

        with patch.object(api, "_db_request", db), patch.object(api, "_send") as send:
            result = asyncio.run(api.send_fire_notification(api.FireNotificationRequest(detection_event_id=self.event_id), self.user))
        self.assertEqual(result["reason"], "incident_active")
        self.assertEqual(writes[0]["status"], "suppressed")
        send.assert_not_called()

    def test_notification_history_rejects_unauthenticated_requests(self):
        app = FastAPI()
        app.include_router(api.router)

        async def request_history():
            transport = httpx.ASGITransport(app=app)
            async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
                return await client.get("/api/notifications/history")

        with patch.multiple(assistant_api, SUPABASE_URL="https://supabase.example.test",
                            SUPABASE_PUBLIC_KEY="public-test-key", SUPABASE_SERVICE_ROLE_KEY="service-test-key"):
            response = asyncio.run(request_history())
        self.assertEqual(response.status_code, 401)


if __name__ == "__main__":
    unittest.main()

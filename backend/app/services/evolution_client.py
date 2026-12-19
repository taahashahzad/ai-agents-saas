"""Server-only transport for the Evolution API v2 Baileys integration."""
import re
from urllib.parse import urlsplit

import httpx

from app.core.errors import ServiceUnavailableError

EVENTS = ("QRCODE_UPDATED", "CONNECTION_UPDATE", "MESSAGES_UPSERT")
WEBHOOK_HEADER = "X-WhatsApp-Webhook-Secret"


class EvolutionError(Exception):
    def __init__(self, status=None, *, retryable=False):
        super().__init__("Evolution API request failed")
        self.status = status
        self.retryable = retryable


def configured(settings):
    return all((settings.evolution_api_url, settings.evolution_api_key, settings.evolution_webhook_base_url))


def validate_url(url, *, https=False):
    parsed = urlsplit(url)
    if (parsed.scheme not in ({"https"} if https else {"http", "https"}) or not parsed.hostname
            or parsed.username or parsed.password or parsed.fragment or parsed.query):
        raise ServiceUnavailableError("Check the Evolution API and webhook URL configuration.")
    return url.rstrip("/")


class EvolutionClient:
    def __init__(self, settings, *, transport=None):
        if not configured(settings):
            raise ServiceUnavailableError("WhatsApp integration is not configured on this server.")
        self.url = validate_url(settings.evolution_api_url)
        self.key = settings.evolution_api_key
        self.webhook_base = validate_url(settings.evolution_webhook_base_url, https=settings.is_production)
        self.transport = transport

    def _request(self, method, path, **kwargs):
        try:
            with httpx.Client(base_url=self.url, headers={"apikey": self.key},
                              timeout=httpx.Timeout(12, connect=4), transport=self.transport) as client:
                result = client.request(method, path, **kwargs)
            if not result.is_success:
                raise EvolutionError(result.status_code)
            return result.json() if result.content else {}
        except (httpx.ConnectError, httpx.ConnectTimeout, httpx.PoolTimeout) as exc:
            raise EvolutionError(retryable=True) from exc
        except (httpx.HTTPError, ValueError) as exc:
            raise EvolutionError() from exc

    def create(self, instance):
        return self._request("POST", "/instance/create", json={
            "instanceName": instance, "integration": "WHATSAPP-BAILEYS", "qrcode": False,
            "groupsIgnore": True, "syncFullHistory": False,
        })

    def webhook(self, instance, secret):
        return self._request("POST", f"/webhook/set/{instance}", json={"webhook": {
            "enabled": True, "url": f"{self.webhook_base}/api/v1/public/whatsapp/webhook/{instance}",
            "byEvents": False, "base64": False, "headers": {WEBHOOK_HEADER: secret}, "events": list(EVENTS),
        }})

    def connect(self, instance):
        return self._request("GET", f"/instance/connect/{instance}")

    def state(self, instance):
        payload = self._request("GET", f"/instance/connectionState/{instance}")
        record = payload.get("instance") if isinstance(payload, dict) else None
        state = record.get("state") if isinstance(record, dict) else None
        if state not in {"open", "connecting", "close"}:
            raise EvolutionError()
        return state

    def phone(self, instance):
        payload = self._request("GET", "/instance/fetchInstances", params={"instanceName": instance})
        for row in payload if isinstance(payload, list) else []:
            record = row.get("instance", row) if isinstance(row, dict) else {}
            if isinstance(record, dict) and record.get("name", record.get("instanceName")) == instance:
                owner = record.get("ownerJid", record.get("owner"))
                if isinstance(owner, str) and (match := re.fullmatch(r"([1-9][0-9]{5,14})(?::[0-9]+)?@s\.whatsapp\.net", owner)):
                    return match[1]
        return None

    def logout(self, instance):
        self._request("DELETE", f"/instance/logout/{instance}")

    def delete(self, instance):
        self._request("DELETE", f"/instance/delete/{instance}")

    def send_text(self, instance, number, text):
        result = self._request("POST", f"/message/sendText/{instance}", json={"number": number, "text": text})
        message_id = result.get("key", {}).get("id") if isinstance(result, dict) and isinstance(result.get("key"), dict) else None
        if not isinstance(message_id, str) or not message_id:
            raise EvolutionError()
        return message_id

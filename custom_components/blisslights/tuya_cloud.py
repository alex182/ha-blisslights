"""One-time lookup of local keys through the Smart Life / Tuya Smart app.

Uses the same QR login as Home Assistant's own Tuya integration. Nothing from
the cloud session is stored. All functions block; call them from an executor.
The imports are local because only this setup path needs Tuya's library.
"""

from __future__ import annotations

from typing import Any


class TuyaLoginError(Exception):
    """Tuya refused the login."""


def request_qr_code(user_code: str) -> str:
    """Return the token to show as a QR code."""
    from homeassistant.components.tuya.const import TUYA_CLIENT_ID, TUYA_SCHEMA
    from tuya_sharing import LoginControl

    response = LoginControl().qr_code(TUYA_CLIENT_ID, TUYA_SCHEMA, user_code)
    if not response.get("success"):
        raise TuyaLoginError(response.get("msg") or "Unknown error")
    return response["result"]["qrcode"]


def fetch_devices(user_code: str, qr_code: str) -> list[dict[str, Any]]:
    """Finish the login and return the account's devices."""
    from homeassistant.components.tuya.const import TUYA_CLIENT_ID
    from tuya_sharing import LoginControl, Manager, SharingTokenListener

    class _IgnoreToken(SharingTokenListener):
        def update_token(self, token_info: dict[str, Any]) -> None:
            """Nothing is kept, so there is nothing to update."""

    success, info = LoginControl().login_result(qr_code, TUYA_CLIENT_ID, user_code)
    if not success:
        raise TuyaLoginError(info.get("msg") or "The QR code was not scanned")
    token = {
        key: info[key]
        for key in ("t", "uid", "expire_time", "access_token", "refresh_token")
    }
    manager = Manager(
        TUYA_CLIENT_ID,
        user_code,
        info["terminal_id"],
        info["endpoint"],
        token,
        _IgnoreToken(),
    )
    manager.update_device_cache()
    return [
        {
            "id": device.id,
            "name": device.name,
            "product_id": getattr(device, "product_id", ""),
            "product_name": getattr(device, "product_name", ""),
            "local_key": device.local_key,
        }
        for device in manager.device_map.values()
        if getattr(device, "local_key", None)
    ]

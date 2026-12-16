from urllib.parse import quote
from uuid import UUID

import google.auth
from google.auth.exceptions import DefaultCredentialsError, GoogleAuthError
from google.auth.transport.requests import AuthorizedSession
from google.oauth2.credentials import Credentials
from requests.exceptions import RequestException


class PushDeliveryError(Exception):
    pass


def send_cafe_notification(
    *,
    project_id: str,
    token: str,
    cafe_id: UUID,
    title: str,
    body: str,
    access_token: str | None = None,
) -> None:
    try:
        if access_token:
            credentials = Credentials(token=access_token)
        else:
            credentials, _ = google.auth.default(
                scopes=["https://www.googleapis.com/auth/firebase.messaging"]
            )
        with AuthorizedSession(credentials, refresh_timeout=10) as session:
            response = session.post(
                f"https://fcm.googleapis.com/v1/projects/{quote(project_id, safe='')}/messages:send",
                json={
                    "message": {
                        "token": token,
                        "notification": {"title": title, "body": body},
                        "data": {"type": "cafe_detail", "cafe_id": str(cafe_id)},
                        "android": {
                            "priority": "high",
                            "notification": {"channel_id": "cafe_dashboard_push"},
                        },
                    }
                },
                timeout=12,
            )
    except DefaultCredentialsError:
        raise PushDeliveryError(
            "Kredensial Firebase belum tersedia di backend. Atur Application Default Credentials lalu coba lagi."
        ) from None
    except (GoogleAuthError, RequestException):
        raise PushDeliveryError(
            "Backend belum dapat terhubung ke Firebase. Periksa kredensial dan koneksi, lalu coba lagi."
        ) from None

    if response.ok:
        return
    if response.status_code in (400, 404):
        raise PushDeliveryError(
            "Firebase menolak perangkat atau proyek tujuan. Salin ulang token dari HP dan pastikan proyek Firebase cocok."
        )
    if response.status_code in (401, 403):
        raise PushDeliveryError(
            "Firebase menolak akses pengiriman. Periksa izin Cloud Messaging untuk kredensial backend."
        )
    raise PushDeliveryError("Firebase belum menerima notifikasi. Coba lagi sebentar lagi.")

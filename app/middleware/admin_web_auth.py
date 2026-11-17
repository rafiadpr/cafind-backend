from secrets import compare_digest

from fastapi import HTTPException, Request, Security
from fastapi.security import HTTPBasic, HTTPBasicCredentials

from app.config import get_settings

_admin_login = HTTPBasic(realm="Cafind Admin", auto_error=False)


def require_admin_web(
    request: Request,
    credentials: HTTPBasicCredentials | None = Security(_admin_login),
) -> None:
    api_key = get_settings().ADMIN_API_KEY
    if (
        not credentials
        or credentials.username != "admin"
        or not api_key
        or not compare_digest(credentials.password.encode(), api_key.encode())
    ):
        raise HTTPException(
            status_code=401,
            detail="Admin authentication required.",
            headers={"WWW-Authenticate": 'Basic realm="Cafind Admin"'},
        )

    # Browsers reuse Basic credentials for form submissions.
    if request.method not in {"GET", "HEAD", "OPTIONS"}:
        fetch_site = request.headers.get("Sec-Fetch-Site")
        origin = request.headers.get("Origin")
        expected_origin = f"{request.url.scheme}://{request.url.netloc}"
        if fetch_site not in {None, "none", "same-origin"} or (
            origin is not None and origin != expected_origin
        ):
            raise HTTPException(status_code=403, detail="Same-origin request required.")

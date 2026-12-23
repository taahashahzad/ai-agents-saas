"""Read-only checks for a release environment. Does not contact providers or print secrets."""
from pathlib import Path
from urllib.parse import urlsplit

from app.core.config import get_settings
from app.services import billing


def check():
    settings = get_settings()
    failures = []
    warnings = []

    def require(value, label):
        if not value:
            failures.append(label)

    require(settings.is_production, "APP_ENV must be production for a public release.")
    require(settings.log_level.upper() in {"INFO", "WARNING", "ERROR", "CRITICAL"}, "Disable debug logging.")
    require(settings.check_token_revoked, "Enable Firebase token revocation checks.")
    require(settings.require_verified_email, "Require verified email for invitations.")
    require(len(settings.widget_rate_limit_secret or "") >= 32, "Set a strong widget rate-limit secret.")
    require(settings.cors_origins and all(
        urlsplit(x).scheme == "https" for x in settings.cors_origins
    ), "CORS_ORIGINS must contain the HTTPS frontend origins.")
    if settings.firebase_credentials_path:
        require(Path(settings.firebase_credentials_path).expanduser().is_file(),
                "The mounted Firebase credentials file is missing.")
    else:
        warnings.append("Confirm Google Application Default Credentials on this host.")
    require(settings.rag_configured, "Set OPENAI_API_KEY and QDRANT_URL to enable knowledge answers.")
    require(settings.r2_configured, "Complete R2 credentials and bucket configuration for document uploads.")
    if settings.qdrant_url and urlsplit(settings.qdrant_url).scheme != "https":
        warnings.append("Qdrant uses HTTP. Confirm it is on an isolated private network.")
    if any((settings.evolution_api_url, settings.evolution_api_key, settings.evolution_webhook_base_url)):
        require(settings.evolution_api_url and settings.evolution_api_key,
                "Complete Evolution API server and key settings.")
        require(urlsplit(settings.evolution_webhook_base_url or "").scheme == "https",
                "Use an HTTPS Evolution webhook base URL.")
        if urlsplit(settings.evolution_api_url or "").scheme != "https":
            warnings.append("Confirm Evolution is on a private network reachable from this backend.")
    else:
        warnings.append("WhatsApp is unconfigured.")
    if billing.mode() == "sandbox":
        warnings.append("Polar is in sandbox. Customers cannot make real payments.")
    if not billing.enforcing():
        warnings.append("Subscription limits are disabled.")
    if billing.configured():
        require(billing.origin().removesuffix("/billing") in settings.cors_origins,
                "The Polar return origin must match a configured frontend origin.")
        require(billing.products(), "Configure at least one Polar product.")
    elif billing.mode() == "live":
        failures.append("Live Polar configuration is incomplete.")
    else:
        warnings.append("Sandbox checkout is unconfigured.")
    return failures, warnings


if __name__ == "__main__":
    try:
        errors, notes = check()
    except Exception as exc:
        # Configuration errors may embed credential-bearing URLs.
        print(f"Configuration error ({type(exc).__name__}). Check the backend environment.")
        raise SystemExit(1) from None
    for note in notes:
        print(f"WARN  {note}")
    for error in errors:
        print(f"FAIL  {error}")
    print(f"{len(errors)} blocking checks, {len(notes)} warnings. Provider connections were not tested.")
    raise SystemExit(int(bool(errors)))

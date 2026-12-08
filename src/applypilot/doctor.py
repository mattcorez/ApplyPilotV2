"""Check whether the preparation and review tools are ready to use."""

import os

import httpx

from applypilot import config
from applypilot.llm import _detect_provider


def check_setup() -> list[tuple[str, str, str]]:
    """Return status, component and advice, without creating data or sending prompts."""
    config.load_env()
    checks = []
    try:
        profile = config.load_profile()
        personal = profile.get("personal", {})
        if not personal.get("full_name") or not personal.get("email"):
            raise ValueError
        checks.append(("Ready", "Profile", "Name and email are configured."))
    except (OSError, AttributeError, ValueError):
        checks.append(("Fix", "Profile", "Run applypilot init and enter your name and email."))

    try:
        has_cv = bool(config.RESUME_PATH.read_text(encoding="utf-8").strip())
    except (OSError, UnicodeError):
        has_cv = False
    checks.append(
        ("Ready", "Master CV", "Plain-text CV is available.") if has_cv else
        ("Fix", "Master CV", "Run applypilot init with a plain-text copy of your CV.")
    )

    try:
        url, model, key = _detect_provider()
        if os.getenv("LLM_URL"):
            headers = {"Authorization": f"Bearer {key}"} if key else {}
            response = httpx.get(f"{url}/models", headers=headers, timeout=4.0, trust_env=False)
            response.raise_for_status()
            records = response.json().get("data", [])
            if model not in {record.get("id") for record in records if isinstance(record, dict)}:
                checks.append(("Fix", "Local model", "Load the exact LLM_MODEL from your LM Studio /v1/models list."))
            else:
                checks.append(("Ready", "Local model", "Configured model is listed by the local server."))
        else:
            checks.append(("Configured", "Hosted model", "Credentials are configured. No hosted charges incurred."))
    except httpx.HTTPError:
        checks.append(("Fix", "Local model", "Start the LM Studio server and confirm its port and API key settings."))
    except (RuntimeError, ValueError, AttributeError, TypeError):
        checks.append(("Fix", "Model settings", "Set LLM_URL and LLM_MODEL in your ApplyPilot .env file."))

    try:
        config.get_chrome_path()
        checks.append(("Ready", "Chrome", "Browser is available for form prefill."))
    except FileNotFoundError:
        checks.append(("Optional", "Chrome", "Install Google Chrome if you want isolated review or prefill."))

    if not any(os.getenv(f"APPLYPILOT_PREFILL_{ats}_BOARDS") for ats in ("GREENHOUSE", "LEVER", "ASHBY")):
        checks.append(("Optional", "Prefill", "Add a permitted board slug to an APPLYPILOT_PREFILL_*_BOARDS setting."))
    return checks

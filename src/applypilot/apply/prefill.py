"""Human-reviewed form preparation for explicitly permitted Greenhouse boards."""

from contextlib import contextmanager
from pathlib import Path
import os
import re
import sqlite3
from tempfile import TemporaryDirectory
from urllib.parse import urlsplit

from applypilot import config

_JOB_PATH = re.compile(r"/([a-zA-Z0-9_-]+)/jobs/([0-9]+)/?")
_HOSTS = {"job-boards.greenhouse.io", "boards.greenhouse.io", "job-boards.eu.greenhouse.io"}
_FIELDS = {
    "#first_name": "first_name",
    "#last_name": "last_name",
    "#email": "email",
    "#phone": "phone",
}
_CHALLENGES = (
    'input[type=password], input[autocomplete=one-time-code], '
    'iframe[src*="captcha"], iframe[title*="challenge" i], [data-sitekey]'
)


def greenhouse_job(url: str) -> tuple[str, str, str] | None:
    try:
        parts = urlsplit(url)
        path = _JOB_PATH.fullmatch(parts.path)
        if (
            parts.scheme == "https" and parts.netloc in _HOSTS and path
        ):
            return parts.netloc, path[1], path[2]
    except ValueError:
        pass
    return None


def select_prefill(conn: sqlite3.Connection, target: str | None, doc_format: str) -> tuple[str, Path]:
    if doc_format not in {"docx", "pdf"}:
        raise ValueError("Choose docx or pdf for the tailored CV.")
    allowed = {
        board.strip() for board in os.environ.get("APPLYPILOT_PREFILL_GREENHOUSE_BOARDS", "").split(",")
        if board.strip()
    }
    if not allowed:
        raise ValueError("Configure APPLYPILOT_PREFILL_GREENHOUSE_BOARDS with a board where you have permission.")
    rows = conn.execute(
        """SELECT url, application_url, tailored_resume_path
           FROM jobs WHERE apply_status='needs_human' AND applied_at IS NULL
           AND (eligibility IS NULL OR eligibility='eligible')
           AND (needs_human_reason IS NULL OR needs_human_reason='manual_submission')
           AND (? IS NULL OR url=?)
           ORDER BY fit_score DESC, url""",
        (target, target),
    )
    for row in rows:
        url = row["application_url"] or row["url"]
        key = greenhouse_job(url)
        if key is None or key[1] not in allowed or not row["tailored_resume_path"]:
            continue
        cv = Path(row["tailored_resume_path"]).with_suffix(f".{doc_format}").resolve()
        if cv.is_relative_to(config.TAILORED_DIR.resolve()) and cv.is_file():
            host, board, job_id = key
            return f"https://{host}/{board}/jobs/{job_id}", cv
    raise ValueError("No queued review matches a permitted Greenhouse board and an available tailored CV.")


def fill_greenhouse(page, expected_job: tuple[str, str, str], personal: dict, cv: Path) -> list[str]:
    """Fill supported, empty fields only. Leave navigation and submission to the user."""
    if page.url == "about:blank" or greenhouse_job(page.url) != expected_job:
        return []
    if any(locator.is_visible() for locator in page.locator(_CHALLENGES).all()):
        return []
    form = page.locator("form").filter(has=page.locator("#first_name"))
    if form.count() != 1 or not form.is_visible():
        return []

    values = {key: str(personal.get(key) or "").strip() for key in _FIELDS.values()}
    names = str(personal.get("full_name") or "").split(maxsplit=1)
    if len(names) == 2 and not (values["first_name"] or values["last_name"]):
        values["first_name"], values["last_name"] = names
    filled = []
    for selector, field in _FIELDS.items():
        control = form.locator(f"input{selector}")
        if values[field] and control.count() == 1 and control.is_visible() and control.is_editable():
            if not control.input_value():
                control.fill(values[field], timeout=2000)
                filled.append(field.replace("_", " "))
    attachment = form.locator('input[type="file"]#resume')
    if attachment.count() == 1 and attachment.is_enabled() and not attachment.input_value():
        attachment.set_input_files(str(cv), timeout=2000)
        filled.append("CV selected")
    return filled


@contextmanager
def prefill_review(conn: sqlite3.Connection, target: str | None, doc_format: str):
    """Open a fresh browser and hold it open for manual review."""
    from playwright.sync_api import Error, sync_playwright

    url, cv = select_prefill(conn, target, doc_format)
    personal = config.load_profile().get("personal", {})
    chrome = config.get_chrome_path()
    with TemporaryDirectory(prefix="applypilot-review-") as profile, sync_playwright() as browser:
        context = browser.chromium.launch_persistent_context(
            profile, executable_path=chrome, headless=False, chromium_sandbox=True,
            service_workers="block",
            args=["--disable-sync", "--disable-extensions", "--disable-features=ChromeSignin"],
        )
        try:
            # Loading a permitted form is read-only. Block network during the
            # fill itself so autosaves and uploads wait for the manual handoff.
            phase = "load"

            def guard(route):
                request = route.request
                if phase == "load" and request.method in {"GET", "HEAD"}:
                    if not request.is_navigation_request() or greenhouse_job(request.url) == greenhouse_job(url):
                        route.continue_()
                        return
                route.abort()

            context.route("**/*", guard)
            page = context.pages[0] if context.pages else context.new_page()
            try:
                page.goto(url, wait_until="load", timeout=20000)
                phase = "fill"
                filled = fill_greenhouse(page, greenhouse_job(url), personal, cv)
            except Error:
                filled = []
            finally:
                context.unroute("**/*", guard)
            yield filled
        finally:
            context.close()

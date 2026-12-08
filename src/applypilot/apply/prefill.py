"""Human-reviewed form preparation for explicitly permitted job boards."""

from contextlib import contextmanager
from hashlib import sha256
from pathlib import Path
import os
import re
import sqlite3
from tempfile import TemporaryDirectory
from urllib.parse import urlsplit

from applypilot import config

_JOB_PATH = re.compile(r"/([a-zA-Z0-9_-]+)/jobs/([0-9]+)/?")
_GREENHOUSE_HOSTS = {"job-boards.greenhouse.io", "boards.greenhouse.io", "job-boards.eu.greenhouse.io"}
_FIELDS = {
    "#first_name": "first_name",
    "#last_name": "last_name",
    "#email": "email",
    "#phone": "phone",
}
_LEVER_HOSTS = {"jobs.lever.co", "jobs.eu.lever.co"}
_EXTERNAL_PATH = re.compile(
    r"/([a-zA-Z0-9_-]+)/([0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12})(?:/(apply|application))?/?"
)
# The public Ashby UI uses these two POST queries to read the job and board.
# Pin the reviewed query bodies. A changed operation is left to manual review.
_ASHBY_READS = {
    "ApiJobPosting": "e1e9e81eb52affddbe9e9dd6ed68ccbfe653e59d8a7402f237ac94094c89cff1",
    "ApiOrganizationFromHostedJobsPageName": "90e5a406dbfe8b7f4529188fbbadd4a9f3e85a2c81b5445eab28115f886257a2",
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
            parts.scheme == "https" and parts.netloc in _GREENHOUSE_HOSTS and path
        ):
            return parts.netloc, path[1], path[2]
    except ValueError:
        pass
    return None


def _posting(url: str) -> tuple[str, str, str, str] | None:
    greenhouse = greenhouse_job(url)
    if greenhouse:
        return ("GREENHOUSE", *greenhouse)
    try:
        parts = urlsplit(url)
        path = _EXTERNAL_PATH.fullmatch(parts.path)
        if parts.scheme == "https" and path:
            if parts.netloc in _LEVER_HOSTS and path[3] in {None, "apply"}:
                return "LEVER", parts.netloc, path[1], path[2]
            if parts.netloc == "jobs.ashbyhq.com" and path[3] in {None, "application"}:
                return "ASHBY", parts.netloc, path[1], path[2]
    except ValueError:
        pass
    return None


def _ashby_public_read(request, expected: tuple[str, str, str, str]) -> bool:
    provider, host, board, job_id = expected
    if provider != "ASHBY" or request.method != "POST":
        return False
    operations = {
        "ApiJobPosting": {"organizationHostedJobsPageName": board, "jobPostingId": job_id},
        "ApiOrganizationFromHostedJobsPageName": {
            "organizationHostedJobsPageName": board, "searchContext": "JobPosting",
        },
    }
    for operation, variables in operations.items():
        if request.url != f"https://{host}/api/non-user-graphql?op={operation}":
            continue
        try:
            payload = request.post_data_json
            return (
                set(payload) == {"operationName", "variables", "query"}
                and payload["operationName"] == operation
                and payload["variables"] == variables
                and sha256(payload["query"].encode()).hexdigest() == _ASHBY_READS[operation]
            )
        except (ValueError, TypeError, AttributeError):
            return False
    return False


def select_prefill(conn: sqlite3.Connection, target: str | None, doc_format: str) -> tuple[str, Path, str]:
    if doc_format not in {"docx", "pdf"}:
        raise ValueError("Choose docx or pdf for the tailored CV.")
    allowed = {
        provider: set(os.environ.get(f"APPLYPILOT_PREFILL_{provider}_BOARDS", "").replace(" ", "").split(",")) - {""}
        for provider in ("GREENHOUSE", "LEVER", "ASHBY")
    }
    if not any(allowed.values()):
        raise ValueError("Configure a permitted board in APPLYPILOT_PREFILL_{GREENHOUSE,LEVER,ASHBY}_BOARDS.")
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
        key = _posting(url)
        if key is None or key[2] not in allowed[key[0]] or not row["tailored_resume_path"]:
            continue
        cv = Path(row["tailored_resume_path"]).with_suffix(f".{doc_format}").resolve()
        if cv.is_relative_to(config.TAILORED_DIR.resolve()) and cv.is_file():
            provider, host, board, job_id = key
            path = {
                "GREENHOUSE": f"{board}/jobs/{job_id}",
                "LEVER": f"{board}/{job_id}/apply",
                "ASHBY": f"{board}/{job_id}/application",
            }[provider]
            return f"https://{host}/{path}", cv, row["url"]
    raise ValueError("No queued job has both a permitted board and an available tailored CV.")


def fill_application(page, expected_job: tuple[str, str, str, str], personal: dict, cv: Path) -> list[str]:
    """Fill supported empty fields while leaving screening and submission to the user."""
    if _posting(page.url) != expected_job:
        return []
    if any(locator.is_visible() for locator in page.locator(_CHALLENGES).all()):
        return []

    provider = expected_job[0]
    fields = _FIELDS
    if provider == "LEVER":
        fields = {
            'input[name="name"]': "full_name",
            'input[name="email"]': "email",
            'input[name="phone"]': "phone",
        }
        anchor = page.locator('input[name="name"]')
    elif provider == "ASHBY":
        fields = {"#_systemfield_name": "full_name", "#_systemfield_email": "email", "Phone": "phone"}
        anchor = page.locator("#_systemfield_name")
    else:
        anchor = page.locator("#first_name")

    form = page.locator("form").filter(has=anchor)
    if provider == "ASHBY" and not form.count() and anchor.count() == 1:
        form = page.locator("body")
    if form.count() != 1 or not form.is_visible():
        return []

    values = {key: str(personal.get(key) or "").strip() for key in fields.values()}
    names = str(personal.get("full_name") or "").split(maxsplit=1)
    if len(names) == 2 and provider == "GREENHOUSE" and not (values["first_name"] or values["last_name"]):
        values["first_name"], values["last_name"] = names
    filled = []
    for selector, field in fields.items():
        if provider == "ASHBY" and field == "phone":
            control = form.get_by_label(re.compile(r"^Phone(?: Number)?\s*\*?$", re.I)).and_(
                form.locator('input[type="tel"]')
            )
        elif provider == "LEVER":
            control = form.locator(selector)
        else:
            control = form.locator(f"input{selector}")
        if values[field] and control.count() == 1 and control.is_visible() and control.is_editable():
            if not control.input_value():
                control.fill(values[field], timeout=2000)
                filled.append(field.replace("_", " "))
    attachment = form.locator('input[type="file"]#resume')
    if provider == "LEVER":
        attachment = form.locator('input[type="file"][name="resume"]')
    elif provider == "ASHBY":
        attachment = form.locator('input[type="file"]#_systemfield_resume')
    if attachment.count() == 1 and attachment.is_enabled() and not attachment.input_value():
        attachment.set_input_files(str(cv), timeout=2000)
        filled.append("CV selected")
    return filled


@contextmanager
def prefill_review(conn: sqlite3.Connection, target: str | None, doc_format: str):
    """Open a fresh browser and hold it open for manual review."""
    from playwright.sync_api import Error, sync_playwright

    url, cv, job_url = select_prefill(conn, target, doc_format)
    expected = _posting(url)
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
                    if not request.is_navigation_request() or _posting(request.url) == expected:
                        route.continue_()
                        return
                if phase == "load" and _ashby_public_read(request, expected):
                    route.continue_()
                    return
                route.abort()

            context.route("**/*", guard)
            page = context.pages[0] if context.pages else context.new_page()
            try:
                page.goto(url, wait_until="load", timeout=20000)
                if expected[0] == "ASHBY":
                    page.locator("#_systemfield_name").wait_for(state="visible", timeout=5000)
                phase = "fill"
                filled = fill_application(page, expected, personal, cv)
            except Error:
                filled = []
            finally:
                context.unroute("**/*", guard)
            yield job_url, filled
        finally:
            context.close()

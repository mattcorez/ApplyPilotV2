"""Plan and persist applications for manual completion in the existing queue."""

import sqlite3
from pathlib import Path
from urllib.parse import parse_qsl, urlencode, urlsplit

from applypilot.database import transition_state
from applypilot.discovery.url_normalize import canonicalize_application_url

_TRACKING_PARAMS = {"source", "ref", "referrer", "gh_src", "lever-source", "fbclid", "gclid"}


def _job_key(url: str) -> tuple | None:
    try:
        parts = urlsplit(canonicalize_application_url(url) or url)
        if parts.scheme not in {"http", "https"} or not parts.hostname:
            return None
        if parts.username or parts.password:
            return None
        query = sorted(
            (key, value) for key, value in parse_qsl(parts.query, keep_blank_values=True)
            if not key.lower().startswith("utm_") and key.lower() not in _TRACKING_PARAMS
        )
        port = parts.port
        if port == (443 if parts.scheme == "https" else 80):
            port = None
        hostname = parts.hostname
        if hostname == "boards.greenhouse.io":
            hostname = "job-boards.greenhouse.io"
        return hostname, port, parts.path.rstrip("/"), urlencode(query)
    except ValueError:
        return None


def prepare_review(
    conn: sqlite3.Connection, *, dry_run: bool, limit: int, min_score: int,
    max_score: int | None, max_age_days: int, target_url: str | None,
    locations: tuple[str, ...] = (), excluded_companies: tuple[str, ...] = (),
    doc_format: str = "docx",
) -> list[dict]:
    """Select distinct jobs and optionally park them, without browser or mail access."""
    if doc_format not in {"docx", "pdf"}:
        raise ValueError("Review document format must be docx or pdf")
    if limit < 1 or max_age_days < 0:
        raise ValueError("Review requires a positive limit and nonnegative maximum age")

    accepted_locations = tuple(value.casefold().strip() for value in locations if value.strip())
    excluded = {value.casefold().strip() for value in excluded_companies if value.strip()}
    conn.execute("BEGIN" if dry_run else "BEGIN IMMEDIATE")
    try:
        if not dry_run:
            stale = conn.execute(
                """UPDATE jobs SET apply_status='needs_human', apply_category='needs_human',
                   agent_id=NULL, needs_human_reason='submission_uncertain',
                   needs_human_url=COALESCE(application_url, url),
                   needs_human_instructions='Check for an ATS or email receipt before taking further action.'
                   WHERE apply_status='in_progress' AND applied_at IS NULL
                   AND (julianday(last_attempted_at) IS NULL
                        OR julianday(last_attempted_at) < julianday('now', '-30 minutes'))
                   RETURNING url"""
            ).fetchall()
            for row in stale:
                transition_state(conn, row["url"], "needs_human", reason="interrupted application", force=True)
            restricted = conn.execute(
                """UPDATE jobs SET apply_status='needs_human', apply_category='needs_human',
                   agent_id=NULL, needs_human_reason='manual_submission',
                   needs_human_url=COALESCE(application_url, url),
                   needs_human_instructions='Review site policy and complete any verification yourself.'
                   WHERE applied_at IS NULL AND (
                       apply_status='manual' OR
                       (apply_status='failed' AND apply_error IN ('captcha', 'sso_required', 'login_required'))
                   )
                   RETURNING url"""
            ).fetchall()
            for row in restricted:
                transition_state(conn, row["url"], "needs_human", reason="manual application required", force=True)
        rows = conn.execute(
            """
            SELECT url, application_url, title, tailored_resume_path, apply_status, applied_at,
                   location, company, eligibility,
                   (fit_score >= ? AND (? IS NULL OR fit_score <= ?)
                    AND (? = 0 OR julianday(discovered_at) >= julianday('now', ?))
                    AND (? IS NULL OR url = ? OR application_url = ?)) AS eligible
            FROM jobs
            ORDER BY fit_score DESC, url
            """,
            (min_score, max_score, max_score, max_age_days, f"-{max_age_days} days",
             target_url, target_url, target_url),
        ).fetchall()
        seen = {
            key for row in rows
            if row["applied_at"] or row["apply_status"] in {"applied", "in_progress", "needs_human"}
            for key in (_job_key(row["url"]), _job_key(row["application_url"] or ""))
            if key is not None
        }
        selected = []
        for row in rows:
            if len(selected) == limit:
                break
            if not row["eligible"] or row["applied_at"] or row["apply_status"] is not None:
                continue
            if row["eligibility"] not in (None, "eligible") or (row["company"] or "").casefold().strip() in excluded:
                continue
            if accepted_locations and not any(
                value in (row["location"] or "").casefold() for value in accepted_locations
            ):
                continue
            if not row["tailored_resume_path"] or not _job_key(row["url"]):
                continue
            if not Path(row["tailored_resume_path"]).with_suffix(f".{doc_format}").is_file():
                continue
            destination = row["application_url"] or row["url"]
            if not _job_key(destination):
                continue
            keys = {_job_key(url) for url in (row["url"], destination)}
            if keys & seen:
                continue
            seen.update(keys)
            selected.append(dict(row))
            if not dry_run:
                instructions = (
                    "Check the employer's requirements and the resume and cover letter. "
                    "Confirm whether an application already exists before submitting. "
                    "Complete verification yourself and mark applied after you see a receipt."
                )
                conn.execute(
                    """UPDATE jobs SET apply_status='needs_human', apply_category='needs_human',
                       needs_human_reason='manual_submission', needs_human_url=?,
                       needs_human_instructions=? WHERE url=?""",
                    (destination, instructions, row["url"]),
                )
                transition_state(conn, row["url"], "needs_human", reason="manual submission review", force=True)
        if dry_run:
            conn.rollback()
        else:
            conn.commit()
        return selected
    except BaseException:
        conn.rollback()
        raise


def open_in_isolated_browser(conn: sqlite3.Connection, job_url: str) -> None:
    """Open an explicitly selected review in its own Chrome profile."""
    import hashlib
    import json
    import subprocess

    from applypilot import config

    row = conn.execute(
        "SELECT needs_human_url, application_url FROM jobs WHERE url=? AND apply_status='needs_human'",
        (job_url,),
    ).fetchone()
    if row is None:
        raise ValueError("Choose the exact job URL of a queued manual review")
    destination = row["needs_human_url"] or row["application_url"] or job_url
    if _job_key(destination) is None:
        raise ValueError("The review has no valid web destination")

    chrome = config.get_chrome_path()
    profile_id = hashlib.sha256(job_url.encode("utf-8")).hexdigest()[:24]
    profile = config.APP_DIR / "manual-browser" / profile_id
    default_profile = profile / "Default"
    default_profile.mkdir(parents=True, exist_ok=True, mode=0o700)
    profile.chmod(0o700)
    try:
        with (default_profile / "Preferences").open("x", encoding="utf-8") as preferences:
            json.dump(
                {"credentials_enable_service": False, "profile": {"password_manager_enabled": False}},
                preferences,
            )
    except FileExistsError:
        pass

    subprocess.Popen(
        [chrome, f"--user-data-dir={profile}", "--disable-sync", "--disable-extensions",
         "--disable-features=ChromeSignin", "--no-first-run", "--no-default-browser-check",
         "--new-window", destination],
        stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        start_new_session=True,
    )

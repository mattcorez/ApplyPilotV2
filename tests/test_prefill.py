from pathlib import Path

import pytest

from applypilot import config
from applypilot.apply.prefill import greenhouse_job, select_prefill


@pytest.mark.parametrize("url", [
    "https://job-boards.greenhouse.io.example.test/example/jobs/42",
    "https://job-boards.greenhouse.io@bad.example/example/jobs/42",
    "http://job-boards.greenhouse.io/example/jobs/42",
    "https://jobs.lever.co/example/42",
])
def test_refuses_unapproved_host_or_protocol(url):
    assert greenhouse_job(url) is None


def test_selects_permitted_review_with_own_tailored_document(tmp_db, seed_job, tmp_path, monkeypatch):
    conn = tmp_db()
    monkeypatch.setenv("APPLYPILOT_PREFILL_GREENHOUSE_BOARDS", "approved")
    cv_dir = tmp_path / "cv"
    cv_dir.mkdir()
    cv = cv_dir / "tailored.docx"
    cv.touch()
    monkeypatch.setattr(config, "TAILORED_DIR", cv_dir)

    seed_job(conn, application_url="https://job-boards.greenhouse.io/other/jobs/1",
             apply_status="needs_human", fit_score=10, tailored_resume_path=str(cv))
    seed_job(conn, application_url="https://job-boards.greenhouse.io/approved/jobs/2",
             apply_status="needs_human", fit_score=10, tailored_resume_path=str(Path(tmp_path) / "other.docx"))
    seed_job(conn, application_url="https://job-boards.greenhouse.io/approved/jobs/3",
             apply_status="needs_human", needs_human_reason="submission_uncertain", fit_score=10,
             tailored_resume_path=str(cv))
    job = seed_job(conn, application_url="https://job-boards.greenhouse.io/approved/jobs/4?utm_source=board",
                   apply_status="needs_human", fit_score=9, tailored_resume_path=str(cv))
    assert select_prefill(conn, None, "docx") == ("https://job-boards.greenhouse.io/approved/jobs/4", cv, job["url"])
    assert select_prefill(conn, job["url"], "docx")[1] == cv
    monkeypatch.delenv("APPLYPILOT_PREFILL_GREENHOUSE_BOARDS")
    with pytest.raises(ValueError, match="permitted board"):
        select_prefill(conn, None, "docx")


@pytest.mark.parametrize(("provider", "host", "suffix"), [
    ("LEVER", "jobs.lever.co", "apply"),
    ("LEVER", "jobs.eu.lever.co", "apply"),
    ("ASHBY", "jobs.ashbyhq.com", "application"),
])
def test_external_form_requires_its_own_provider_permission(
    tmp_db, seed_job, tmp_path, monkeypatch, provider, host, suffix,
):
    conn = tmp_db()
    cv = tmp_path / "cv.docx"
    cv.touch()
    monkeypatch.setattr(config, "TAILORED_DIR", tmp_path)
    monkeypatch.setenv("APPLYPILOT_PREFILL_GREENHOUSE_BOARDS", "approved")
    url = f"https://{host}/approved/00000000-0000-0000-0000-000000000001"
    job = seed_job(conn, application_url=url, apply_status="needs_human", tailored_resume_path=str(cv))
    with pytest.raises(ValueError, match="No queued job"):
        select_prefill(conn, None, "docx")
    monkeypatch.setenv(f"APPLYPILOT_PREFILL_{provider}_BOARDS", "approved")
    assert select_prefill(conn, None, "docx") == (f"{url}/{suffix}", cv, job["url"])


def test_ashby_read_is_pinned_and_never_accepts_a_mutation(monkeypatch):
    from hashlib import sha256
    from types import SimpleNamespace

    from applypilot.apply import prefill

    query = "query ApiJobPosting { publicJobPosting { title } }"
    monkeypatch.setitem(prefill._ASHBY_READS, "ApiJobPosting", sha256(query.encode()).hexdigest())
    request = SimpleNamespace(
        url="https://jobs.ashbyhq.com/api/non-user-graphql?op=ApiJobPosting",
        method="POST",
        post_data_json={
            "operationName": "ApiJobPosting",
            "variables": {"organizationHostedJobsPageName": "employer", "jobPostingId": "job-id"},
            "query": query,
        },
    )
    expected = ("ASHBY", "jobs.ashbyhq.com", "employer", "job-id")
    assert prefill._ashby_public_read(request, expected)
    request.post_data_json["query"] = query + " mutation SubmitApplication { submitApplication }"
    assert not prefill._ashby_public_read(request, expected)

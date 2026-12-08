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
    assert select_prefill(conn, None, "docx") == ("https://job-boards.greenhouse.io/approved/jobs/4", cv)
    assert select_prefill(conn, job["url"], "docx")[1] == cv
    monkeypatch.delenv("APPLYPILOT_PREFILL_GREENHOUSE_BOARDS")
    with pytest.raises(ValueError, match="permission"):
        select_prefill(conn, None, "docx")

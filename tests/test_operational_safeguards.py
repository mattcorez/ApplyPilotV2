"""Exercise the local, no-submission workflow and the cloud billing guard."""

import sqlite3
from datetime import datetime, timezone

import httpx
import pytest

from applypilot import config, llm
from applypilot.apply.review import prepare_review
from applypilot.database import current_state, get_all_qa, store_qa
from applypilot.scoring.pdf import convert_to_pdf
from applypilot.scoring.tailor import tailor_resume


def test_review_is_read_only_and_deduplicates_after_restart(tmp_db, seed_job, tmp_path):
    conn = tmp_db()
    master = (
        "Alex Example\nSeattle, WA | alex@example.test\n\nSoftware Engineer\n\n"
        "SUMMARY\nEngineer with production experience.\n\nEXPERIENCE\nExample Co\n"
        "- Maintained internal guides\n- Built Python services\n"
    )
    text = tmp_path / "resume.txt"
    text.write_text(master)
    tailored, report = tailor_resume(master, {"title": "Python Engineer"}, {})
    assert report["status"] == "approved"
    assert sorted(tailored.splitlines()) == sorted(master.splitlines())
    assert tailored.index("Built Python") < tailored.index("Maintained")
    assert text.read_text() == master
    prepared = tmp_path / "prepared.txt"
    prepared.write_text(tailored)
    document = convert_to_pdf(prepared, doc_format="docx")
    assert document.is_file()
    job = seed_job(conn, tailored_resume_path=str(prepared))
    seed_job(conn, application_url=job["application_url"] + "?utm_campaign=test",
             fit_score=8, tailored_resume_path=str(prepared))
    seed_job(conn, location="New York", tailored_resume_path=str(prepared),
             application_url="https://boards.greenhouse.io/acme/jobs/2")
    options = dict(limit=10, min_score=7, max_score=None, max_age_days=14,
                   target_url=None, locations=("Remote",))
    assert [row["url"] for row in prepare_review(conn, dry_run=True, **options)] == [job["url"]]
    assert conn.execute("SELECT count(*) FROM jobs WHERE apply_status IS NOT NULL").fetchone()[0] == 0
    assert [row["url"] for row in prepare_review(conn, dry_run=False, **options)] == [job["url"]]
    with sqlite3.connect(config.DB_PATH) as restarted:
        restarted.row_factory = sqlite3.Row
        assert prepare_review(restarted, dry_run=False, **options) == []
        assert current_state(restarted, job["url"]) == "needs_human"
        assert restarted.execute("SELECT count(*) FROM jobs WHERE applied_at IS NOT NULL").fetchone()[0] == 0


def test_stale_legacy_claim_returns_to_review(tmp_db, seed_job):
    conn = tmp_db()
    job = seed_job(conn, apply_status="in_progress", last_attempted_at="2026-01-01T00:00:00Z")
    assert not prepare_review(
        conn, dry_run=False, limit=1, min_score=7, max_score=None, max_age_days=14, target_url=None,
    )
    row = conn.execute("SELECT apply_status, needs_human_reason FROM jobs WHERE url=?", (job["url"],)).fetchone()
    assert tuple(row) == ("needs_human", "submission_uncertain")


def test_local_inference_and_privacy_guard(tmp_db, monkeypatch):
    tmp_db()
    monkeypatch.setenv("LLM_URL", "http://127.0.0.1:1234/v1")
    monkeypatch.setenv("LLM_MODEL", "local-fixture")
    monkeypatch.setenv("LLM_ALLOW_CLOUD_FALLBACK", "1")
    monkeypatch.setenv("LLM_CLOUD_PROVIDER", "deepseek")
    monkeypatch.setenv("LLM_CLOUD_MODEL", "deepseek-flash")
    monkeypatch.setenv("LLM_CLOUD_MONTHLY_REQUESTS", "1")
    monkeypatch.setenv("DEEPSEEK_API_KEY", "fixture-key")
    requested = []

    def mock_request(request):
        requested.append(request)
        if request.url.host == "127.0.0.1":
            assert "authorization" not in request.headers
            return httpx.Response(404)
        assert request.headers["authorization"] == "Bearer fixture-key"
        return httpx.Response(200, json={"choices": [{"message": {"content": "fixture"}}]})

    client = llm.LLMClient(*llm._detect_provider())
    client._client.close()
    client._client = httpx.Client(transport=httpx.MockTransport(mock_request))
    assert client.ask("synthetic job") == "fixture"
    with pytest.raises(RuntimeError):
        client.ask("synthetic private email", allow_cloud=False)
    with pytest.raises(RuntimeError, match="Monthly cloud"):
        client.ask("synthetic second job")
    assert [req.url.host for req in requested] == ["127.0.0.1", "api.deepseek.com", "127.0.0.1"]
    month = datetime.now(timezone.utc).strftime("%Y-%m")
    assert llm._reserve_cloud_request() is False
    assert tmp_db().execute("SELECT requests FROM llm_cloud_requests WHERE month=?", (month,)).fetchone()[0] == 1
    client.close()


def test_qa_can_promote_existing_answer_without_overwriting_human_provenance(tmp_db):
    conn = tmp_db()
    for source in ("agent", "human", "agent"):
        store_qa("May we contact your references?", "Yes", source=source, conn=conn)
    assert [row["answer_source"] for row in get_all_qa(conn)] == ["human"]


def test_mail_dry_run_uses_metadata_without_model_or_mail_writes(tmp_db, monkeypatch):
    tmp_db()
    from applypilot.tracking import gmail_client, run_tracking

    async def metadata(**_):
        return [{"id": "fixture", "subject": "Recruiter update", "sender": "hr@example.test"}]

    async def forbidden(*_, **__):
        raise AssertionError("dry run accessed mail body or changed Gmail")

    monkeypatch.setattr(gmail_client, "search_application_emails", metadata)
    monkeypatch.setattr(gmail_client, "read_email_bodies", forbidden)
    monkeypatch.setattr(gmail_client, "apply_label_to_emails", forbidden)
    assert run_tracking(dry_run=True)["fetched"] == 1


def test_review_preview_disallows_browser_and_launch_is_isolated(tmp_db, seed_job, monkeypatch):
    import subprocess

    from typer.testing import CliRunner

    from applypilot import cli

    conn = tmp_db()
    job = seed_job(conn, apply_status="needs_human")
    calls = []
    monkeypatch.setattr(cli, "_bootstrap", lambda: None)
    monkeypatch.setattr(config, "get_chrome_path", lambda: "/fixture/chrome")
    monkeypatch.setattr(subprocess, "Popen", lambda args, **kwargs: calls.append(args))
    runner = CliRunner()
    assert runner.invoke(cli.app, ["apply", "--dry-run", "--open-review", job["url"]]).exit_code == 2
    assert not calls
    opened = runner.invoke(cli.app, ["apply", "--open-review", job["url"]])
    assert opened.exit_code == 0, opened.output
    assert calls[0][-1] == job["application_url"]
    assert any(option.startswith(f"--user-data-dir={config.APP_DIR}/manual-browser/") for option in calls[0])
    assert all(not option.startswith("--remote-debugging") for option in calls[0])


def test_local_job_scoring_uses_profile_country_and_rejects_malformed_output(monkeypatch):
    from applypilot.scoring import scorer

    monkeypatch.setenv("APPLYPILOT_US_ONLY", "0")

    class Model:
        def chat(self, messages, **kwargs):
            assert "Candidate country: Canada" in messages[0]["content"]
            return "malformed response"

    monkeypatch.setattr(scorer, "get_client", lambda: Model())
    result = scorer.score_job(
        "Master resume.", {"title": "Developer", "site": "Fixture", "location": "Canada"},
        {"personal": {"country": "Canada"}},
    )
    assert result["score"] is None
    assert "usable SCORE" in result["error"]

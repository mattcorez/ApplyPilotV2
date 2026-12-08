from applypilot.view import render_dashboard


def test_review_handoff_uses_safe_destination(tmp_db, seed_job):
    conn = tmp_db()
    seed_job(
        conn, title="Operations Engineer", company="Example Employer",
        apply_status="needs_human", needs_human_reason="captcha",
        needs_human_url="https://example.test/application/123",
        needs_human_instructions="Complete <verification> in the application window.",
    )
    seed_job(conn, title="Unsafe URL example", url="javascript:alert(1)",
             application_url="javascript:alert(1)", apply_status="needs_human")
    html = render_dashboard(live=True)
    assert 'href="https://example.test/application/123"' in html
    assert "Continue application" in html
    assert "Complete &lt;verification&gt;" in html
    assert "Example Employer" in html
    assert 'href="javascript:' not in html
    assert "Local snapshot" not in html


def test_phone_view_omits_private_artifacts(tmp_db, seed_job, tmp_path):
    conn = tmp_db()
    resume = tmp_path / "resume.txt"
    resume.write_text("Private applicant contact details", encoding="utf-8")
    seed_job(conn, tailored_resume_path=str(resume), apply_status="needs_human")
    assert "Private applicant contact details" in render_dashboard()
    assert "Private applicant contact details" not in render_dashboard(live=True)

import httpx

from applypilot import config, doctor


def test_doctor_uses_only_local_model_listing(tmp_path, monkeypatch):
    cv = tmp_path / "resume.txt"
    cv.write_text("Master CV")
    monkeypatch.setattr(config, "RESUME_PATH", cv)
    monkeypatch.setattr(config, "load_env", lambda: None)
    monkeypatch.setattr(config, "load_profile", lambda: {"personal": {"full_name": "Example", "email": "a@example.test"}})
    monkeypatch.setenv("LLM_URL", "http://127.0.0.1:1234/v1")
    monkeypatch.setenv("LLM_MODEL", "fixture-model")

    def get_local_models(url, **kwargs):
        assert url == "http://127.0.0.1:1234/v1/models"
        assert kwargs["trust_env"] is False
        return httpx.Response(200, json={"data": [{"id": "fixture-model"}]},
                              request=httpx.Request("GET", url))

    monkeypatch.setattr(httpx, "get", get_local_models)
    checks = doctor.check_setup()
    assert ("Ready", "Local model", "Configured model is listed by the local server.") in checks
    monkeypatch.setenv("LLM_MODEL", "different")
    assert any(status == "Fix" and component == "Local model"
               for status, component, _ in doctor.check_setup())

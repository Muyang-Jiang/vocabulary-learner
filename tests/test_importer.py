"""Exercise the Markdown import pipeline using a simulated HTTP response."""

import json
from io import BytesIO

import pytest

import importer
from storage import read_metadata, read_vocabulary

ENTRY = {
    "term": "bereitstellen",
    "source_language": "de",
    "kind": "word",
    "translations": ["provide 交付"],
    "examples": [],
}


@pytest.fixture
def api(monkeypatch):
    """Record submitted sections and return a valid response for each one."""
    monkeypatch.setenv("LLM_API_URL", "https://example.invalid/v1/chat/completions")
    monkeypatch.setenv("LLM_API_KEY", "test-key")
    monkeypatch.setenv("LLM_MODEL", "test-model")
    bodies = []

    def respond(request, timeout):
        payload = json.loads(request.data)
        assert payload["response_format"] == {"type": "json_object"}
        bodies.append(payload["messages"][1]["content"])
        content = json.dumps({"entries": [ENTRY]})
        envelope = {"choices": [{"finish_reason": "stop", "message": {"content": content}}]}
        return BytesIO(json.dumps(envelope).encode())

    monkeypatch.setattr(importer, "urlopen", respond)
    return bodies


def test_project_env_supplies_defaults_without_overriding_process_env(tmp_path, api, monkeypatch):
    """Use the file for missing settings and the process value for the model."""
    env_path = tmp_path / ".env"
    env_path.write_text(
        'LLM_API_URL=https://example.invalid/chat/completions\n'
        'LLM_API_KEY="local-test-key"\n'
        'LLM_MODEL=file-model\n',
        encoding="utf-8-sig",
    )
    monkeypatch.setattr(importer, "ENV_PATH", env_path)
    monkeypatch.delenv("LLM_API_URL")
    monkeypatch.delenv("LLM_API_KEY")
    respond = importer.urlopen

    def check_settings(request, timeout):
        assert request.full_url == "https://example.invalid/chat/completions"
        assert request.get_header("Authorization") == "Bearer local-test-key"
        assert json.loads(request.data)["model"] == "test-model"
        return respond(request, timeout)

    monkeypatch.setattr(importer, "urlopen", check_settings)
    importer.extract_entries("bereitstellen")
    assert api == ["bereitstellen"]


def test_import_preserves_sections_and_skips_unchanged_files(tmp_path, api):
    source = tmp_path / "notes"
    source.mkdir()
    path = source / "Words.md"
    text = "[[Document#Risks]]\nbereitstellen - provide 交付\n\n## Review ##\nbereitstellen\n"
    path.write_text(text, encoding="utf-8-sig")
    original = path.read_bytes()

    assert importer.import_markdown(source, tmp_path) == {"Words.md": "imported"}
    assert importer.import_markdown(source, tmp_path) == {"Words.md": "skipped"}
    entry, = read_vocabulary(tmp_path).values()
    assert entry.sections == ["Document#Risks", "Review"]
    assert entry.translations == ["provide 交付"]
    assert api == ["bereitstellen - provide 交付", "bereitstellen"]
    assert path.read_bytes() == original


@pytest.mark.parametrize("failure", ["timeout", "invalid"])
def test_failed_section_keeps_old_data_and_allows_retry(tmp_path, api, monkeypatch, failure):
    source = tmp_path / "notes"
    source.mkdir()
    path = source / "Words.md"
    path.write_text("# First\noriginal\n", encoding="utf-8")
    importer.import_markdown(source, tmp_path)
    original_metadata = read_metadata(tmp_path)
    original_vocabulary = read_vocabulary(tmp_path)
    path.write_text("# First\nupdated\n# Second\nnew\n", encoding="utf-8")
    respond = importer.urlopen

    def fail_second_section(request, timeout):
        if json.loads(request.data)["messages"][1]["content"] == "new":
            if failure == "timeout":
                raise TimeoutError("API timed out")
            entry = {key: value for key, value in ENTRY.items() if key != "kind"}
            content = json.dumps({"entries": [entry]})
            envelope = {"choices": [{"finish_reason": "stop", "message": {"content": content}}]}
            return BytesIO(json.dumps(envelope).encode())
        return respond(request, timeout)

    with monkeypatch.context() as patch:
        patch.setattr(importer, "urlopen", fail_second_section)
        assert importer.import_markdown(source, tmp_path)["Words.md"].startswith("failed")

    assert read_metadata(tmp_path) == original_metadata
    assert read_vocabulary(tmp_path) == original_vocabulary
    assert importer.import_markdown(source, tmp_path) == {"Words.md": "imported"}
    assert read_metadata(tmp_path) != original_metadata

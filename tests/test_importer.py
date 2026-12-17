"""Exercise the Markdown import pipeline using a simulated HTTP response."""

import hashlib
import json
from io import BytesIO
from urllib.error import HTTPError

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
    """Record each request and return valid results in reverse section order."""
    monkeypatch.setenv("LLM_API_URL", "https://example.invalid/v1/chat/completions")
    monkeypatch.setenv("LLM_API_KEY", "test-key")
    monkeypatch.setenv("LLM_MODEL", "test-model")
    requests = []

    def respond(request, timeout):
        payload = json.loads(request.data)
        assert payload["response_format"] == {"type": "json_object"}
        sections = json.loads(payload["messages"][1]["content"])["sections"]
        requests.append(list(sections.values()))
        return section_response({number: [ENTRY] for number in reversed(sections)})

    monkeypatch.setattr(importer, "urlopen", respond)
    return requests


def section_response(sections):
    """Wrap the section results in a successful Chat Completions response."""
    content = json.dumps({"sections": sections})
    envelope = {"choices": [{"finish_reason": "stop", "message": {"content": content}}]}
    return BytesIO(json.dumps(envelope).encode())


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
    importer.extract_entries([("", "bereitstellen")])
    assert api == [["bereitstellen"]]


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
    assert api == [["bereitstellen - provide 交付", "bereitstellen"]]
    assert path.read_bytes() == original


def test_import_sends_only_new_and_changed_sections(tmp_path, api):
    """Keep cached sections even when they move elsewhere in the file."""
    source = tmp_path / "notes"
    source.mkdir()
    path = source / "Words.md"
    path.write_text("# First\na\n# Second\nb\n# Repeated\nc\n# Repeated\nd\n", encoding="utf-8")
    importer.import_markdown(source, tmp_path)
    api.clear()

    path.write_text(
        "# Second\nb\n# First\na\na new line\n# Repeated\nd\n# Repeated\nc\n# Third\ne\n# Fourth\nf\n",
        encoding="utf-8",
    )
    assert importer.import_markdown(source, tmp_path) == {"Words.md": "imported"}
    assert api == [["a\na new line", "e", "f"]]
    assert importer.import_markdown(source, tmp_path) == {"Words.md": "skipped"}
    assert api == [["a\na new line", "e", "f"]]


def test_unchanged_legacy_file_seeds_section_cache_without_api_calls(tmp_path, api):
    """Upgrade existing file-level metadata before the next document edit."""
    source = tmp_path / "notes"
    source.mkdir()
    path = source / "Words.md"
    path.write_text("# First\n original\n# Second\n stable\n", encoding="utf-8")
    metadata = {"Words.md": {
        "content_hash": hashlib.sha256(path.read_bytes()).hexdigest(),
        "imported_at": "2026-01-01T00:00:00Z",
    }}
    (tmp_path / "metadata.json").write_text(json.dumps(metadata), encoding="utf-8")

    assert importer.import_markdown(source, tmp_path) == {"Words.md": "skipped"}
    assert api == []
    assert set(read_metadata(tmp_path)["Words.md"].section_hashes) == {"First", "Second"}

    path.write_text("# First\n updated\n# Second\n stable\n", encoding="utf-8")
    assert importer.import_markdown(source, tmp_path) == {"Words.md": "imported"}
    assert api == [["updated"]]


def test_http_error_reports_status_and_hint_without_response_body(tmp_path, api, monkeypatch):
    """Keep the HTTP status visible when the provider rejects a request."""
    source = tmp_path / "notes"
    source.mkdir()
    (source / "Words.md").write_text("bereitstellen", encoding="utf-8")

    def reject(request, timeout):
        raise HTTPError(request.full_url, 404, "Not Found", {}, BytesIO(b"private response"))

    monkeypatch.setattr(importer, "urlopen", reject)
    assert importer.import_markdown(source, tmp_path) == {
        "Words.md": "failed (HTTP 404) — check LLM_API_URL and LLM_MODEL",
    }
    assert read_metadata(tmp_path) == {}


@pytest.mark.parametrize("failure", ["timeout", "invalid", "missing"])
def test_failed_batch_keeps_old_data_and_allows_retry(tmp_path, api, monkeypatch, failure):
    source = tmp_path / "notes"
    source.mkdir()
    path = source / "Words.md"
    path.write_text("# First\noriginal\n", encoding="utf-8")
    importer.import_markdown(source, tmp_path)
    original_metadata = read_metadata(tmp_path)
    original_vocabulary = read_vocabulary(tmp_path)
    path.write_text("# First\nupdated\n# Second\nnew\n", encoding="utf-8")
    def fail_batch(request, timeout):
        if failure == "timeout":
            raise TimeoutError("API timed out")
        if failure == "missing":
            return section_response({"1": [ENTRY]})
        entry = {key: value for key, value in ENTRY.items() if key != "kind"}
        return section_response({"1": [ENTRY], "2": [entry]})

    with monkeypatch.context() as patch:
        patch.setattr(importer, "urlopen", fail_batch)
        assert importer.import_markdown(source, tmp_path)["Words.md"].startswith("failed")

    assert read_metadata(tmp_path) == original_metadata
    assert read_vocabulary(tmp_path) == original_vocabulary
    assert importer.import_markdown(source, tmp_path) == {"Words.md": "imported"}
    assert read_metadata(tmp_path) != original_metadata

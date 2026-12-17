"""Verify that the web routes use the existing import and review data."""

import json
import re

from app import create_app
from storage import VocabularyEntry, read_progress, read_vocabulary, save_import


def test_browser_import_and_review_survive_reload(tmp_path, monkeypatch):
    """Import a saved folder and recover review progress when reopening the page."""
    source = tmp_path / "notes"
    source.mkdir()
    (source / "Words.md").write_text("# Greetings\nGuten Morgen", encoding="utf-8")
    data_dir = tmp_path / "data"
    client = create_app(data_dir).test_client()
    term = "Guten Morgen <script>"
    monkeypatch.setattr("importer.extract_entries", lambda sections: [VocabularyEntry(
        term=term, source_language="de", kind="phrase", translations=["早上好"], examples=[],
        sections=[sections[0][0]],
    )])

    assert client.post("/api/import", json={}).status_code == 400
    assert client.post("/api/source", json={"source_directory": str(source)}).status_code == 200
    result = client.post("/api/import", json={}).get_json()
    assert result["results"] == {"Words.md": "imported"}
    card, = result["cards"]
    assert card["sections"] == ["Greetings"]
    assert client.post(f"/api/review/{card['id']}", json={"mastered": True}).status_code == 200

    page = create_app(data_dir).test_client().get("/").get_data(as_text=True)
    assert '<input id="source" name="source_directory" value="' in page
    assert term not in page
    initial = re.search(r'<script id="initial-cards" type="application/json">(.*?)</script>', page)
    restored, = json.loads(initial[1])
    assert restored["term"] == term
    assert restored["progress"]["mastered"] is True
    assert restored["progress"]["review_count"] == 1


def test_web_routes_require_local_host_and_valid_json(tmp_path):
    """Reject requests for other hosts and ordinary cross-site form posts."""
    client = create_app(tmp_path).test_client()
    assert client.get("/", headers={"Host": "example.invalid"}).status_code == 400
    assert client.post("/api/import", data={"anything": "test"}).status_code == 415
    assert client.post("/api/source", json={"source_directory": "relative"}).status_code == 400
    assert client.post("/api/review/missing", json={"mastered": "true"}).status_code == 400
    assert client.post("/api/review/missing", json={"mastered": True}).status_code == 404


def test_edit_card_keeps_progress_and_can_add_first_example(tmp_path):
    """Save edited text under the original card ID and reject duplicate terms."""
    entry = {"term": "Guten Morgen", "source_language": "de", "kind": "phrase",
             "translations": ["Good morning"], "examples": [], "sections": ["Greetings"]}
    save_import(tmp_path, "Words.md", "demo", [entry, {**entry, "term": "Hallo"}])
    card_id = VocabularyEntry.model_validate(entry).id
    client = create_app(tmp_path).test_client()
    client.post(f"/api/review/{card_id}", json={"mastered": True})
    progress = read_progress(tmp_path)
    edit_url = f"/api/cards/{card_id}/edit"
    changes = {"term": "Guten Abend", "translations": ["Good evening", "晚上好"],
               "examples": ["Guten Abend, Frau Klein!\nGood evening, Ms. Klein!"]}

    assert client.post(edit_url, json={**changes, "term": " "}).status_code == 400
    assert client.post(edit_url, json={**changes, "term": "Hallo"}).status_code == 409
    response = client.post(edit_url, json=changes)
    assert response.status_code == 200
    assert response.get_json() == {**entry, **changes}
    assert read_vocabulary(tmp_path)[card_id].model_dump() == {**entry, **changes}
    assert read_progress(tmp_path) == progress

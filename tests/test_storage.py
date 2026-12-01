"""Verify import validation, retry behavior, and concurrent progress updates."""

import hashlib
import json
from concurrent.futures import ThreadPoolExecutor

import pytest
from pydantic import ValidationError

import storage

SOURCE = "greetings.md"
ENTRY = {
    "term": "Guten Morgen",
    "source_language": "de",
    "translations": ["早上好"],
    "examples": ["Guten Morgen, Anna!"],
}


def test_reimport_merges_entries_and_preserves_review(tmp_path):
    storage.save_import(tmp_path, SOURCE, "0" * 64, [ENTRY, ENTRY])
    entry_id, = storage.read_vocabulary(tmp_path)
    review = storage.record_review(tmp_path, entry_id, mastered=True)

    changed = {**ENTRY, "term": "Guten  Morgen", "translations": ["早安", "早上好"]}
    storage.save_import(tmp_path, SOURCE, "1" * 64, [changed])

    vocabulary = storage.read_vocabulary(tmp_path)
    assert list(vocabulary) == [entry_id]
    assert vocabulary[entry_id].translations == ["早上好", "早安"]
    assert vocabulary[entry_id].examples == ENTRY["examples"]
    assert storage.read_progress(tmp_path) == {entry_id: review}
    assert storage.read_metadata(tmp_path)[SOURCE].content_hash == "1" * 64


def test_invalid_payload_leaves_saved_files_untouched(tmp_path):
    storage.save_import(tmp_path, SOURCE, "0" * 64, [ENTRY])
    vocabulary = storage.read_vocabulary(tmp_path)
    metadata = storage.read_metadata(tmp_path)

    with pytest.raises(ValidationError):
        storage.save_import(tmp_path, SOURCE, "1" * 64, [ENTRY, {**ENTRY, "term": "  "}])

    assert storage.read_vocabulary(tmp_path) == vocabulary
    assert storage.read_metadata(tmp_path) == metadata


def test_import_accepts_optional_text_and_ignores_unknown_fields(tmp_path):
    """Keep structural validation while allowing optional text and opaque hashes."""
    payload = {**ENTRY, "translations": ["  早上好  ", ""], "unexpected": "ignored"}
    storage.save_import(tmp_path, SOURCE, "opaque-hash", [payload])

    entry, = storage.read_vocabulary(tmp_path).values()
    assert entry.translations == ["早上好", ""]
    assert "unexpected" not in entry.model_dump()
    assert storage.read_metadata(tmp_path)[SOURCE].content_hash == "opaque-hash"


def test_import_stores_mixed_translations_types_and_sections(tmp_path):
    """A card can appear in multiple chapters and its translations can mix languages."""
    first = "Projektantrag_VADIS#Erhebliche technische Risiken"
    second = "Projektantrag_VADIS#Wirtschaftliche Risiken"
    word = {**ENTRY, "term": "bereitstellen", "translations": ["provide 交付"], "sections": [first]}
    phrase = {**ENTRY, "term": "in der Lage sein", "kind": "phrase"}
    sentence = {
        **ENTRY,
        "term": "Die Leitstellen treffen kurzfristig Entscheidungen.",
        "kind": "sentence",
        "sections": ["Projektantrag_VADIS#Ausgangssituation und Marktbedarf"],
    }
    storage.save_import(tmp_path, SOURCE, "first", [word, phrase, sentence])
    storage.save_import(tmp_path, SOURCE, "second", [{**word, "sections": [first, second]}])

    vocabulary = {entry.term: entry for entry in storage.read_vocabulary(tmp_path).values()}
    assert vocabulary[word["term"]].kind == "word"
    assert vocabulary[word["term"]].translations == ["provide 交付"]
    assert vocabulary[word["term"]].sections == [first, second]
    assert vocabulary[phrase["term"]].kind == "phrase"
    assert vocabulary[sentence["term"]].kind == "sentence"


def test_reimport_reuses_key_from_old_target_language_schema(tmp_path):
    """Keep the stored key and progress when upgrading a legacy vocabulary entry."""
    old_id = hashlib.sha256(json.dumps([ENTRY["term"], "de", "zh"]).encode()).hexdigest()
    old_vocabulary = {old_id: {**ENTRY, "target_language": "zh"}}
    path = tmp_path / "vocabulary.json"
    path.write_text(json.dumps(old_vocabulary), encoding="utf-8")
    review = storage.record_review(tmp_path, old_id, mastered=True)

    storage.save_import(tmp_path, SOURCE, "first", [{**ENTRY, "kind": "phrase"}])
    storage.save_import(tmp_path, SOURCE, "second", [ENTRY])

    vocabulary = json.loads(path.read_text(encoding="utf-8"))
    assert list(vocabulary) == [old_id]
    assert "target_language" not in vocabulary[old_id]
    assert vocabulary[old_id]["kind"] == "phrase"
    assert storage.read_progress(tmp_path) == {old_id: review}


def test_success_hash_can_be_retried_after_failed_metadata_write(tmp_path, monkeypatch):
    storage.save_import(tmp_path, SOURCE, "0" * 64, [ENTRY])
    replace = storage.os.replace

    def fail_metadata(source, target):
        if target.name == "metadata.json":
            raise OSError("metadata write failed")
        replace(source, target)

    changed = {**ENTRY, "translations": ["早安"]}
    with monkeypatch.context() as patch:
        patch.setattr(storage.os, "replace", fail_metadata)
        with pytest.raises(OSError, match="metadata write failed"):
            storage.save_import(tmp_path, SOURCE, "1" * 64, [changed])

    assert storage.read_metadata(tmp_path)[SOURCE].content_hash == "0" * 64
    storage.save_import(tmp_path, SOURCE, "1" * 64, [changed])
    entry, = storage.read_vocabulary(tmp_path).values()
    assert entry.translations == ["早上好", "早安"]
    assert storage.read_metadata(tmp_path)[SOURCE].content_hash == "1" * 64


def test_concurrent_reviews_do_not_lose_updates(tmp_path):
    storage.save_import(tmp_path, SOURCE, "0" * 64, [ENTRY])
    entry_id, = storage.read_vocabulary(tmp_path)

    with ThreadPoolExecutor(max_workers=4) as pool:
        reviews = [pool.submit(storage.record_review, tmp_path, entry_id, False) for _ in range(12)]
        assert sorted(review.result().review_count for review in reviews) == list(range(1, 13))

    assert storage.read_progress(tmp_path)[entry_id].review_count == 12

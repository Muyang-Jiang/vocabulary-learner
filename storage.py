"""Store vocabulary, review progress, and successful imports in local JSON files."""

# JSON data structure
# ├── vocabulary.json
# │   └── <entry_id>
# │       ├── term: string
# │       ├── source_language: string
# │       ├── kind: word | phrase | sentence
# │       ├── translations: list of strings
# │       ├── examples: list of strings
# │       └── sections: list of Markdown section references
# ├── progress.json
# │   └── <entry_id> (same key as in vocabulary.json)
# │       ├── review_count: integer
# │       ├── last_reviewed_at: datetime string or null
# │       └── mastered: boolean
# └── metadata.json
#     └── <relative Markdown path>
#         ├── content_hash: string
#         ├── section_hashes: section title → list of content hashes
#         └── imported_at: datetime string

import hashlib
import json
import os
import unicodedata
from datetime import datetime, timezone
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import Literal

from filelock import FileLock
from pydantic import BaseModel, ConfigDict, Field, TypeAdapter, field_validator


class VocabularyEntry(BaseModel):
    """Store a word, phrase, or sentence with free-text translations and sections."""

    model_config = ConfigDict(str_strip_whitespace=True)

    term: str
    source_language: str
    translations: list[str]
    examples: list[str]
    kind: Literal["word", "phrase", "sentence"] = "word"
    sections: list[str] = Field(default_factory=list)

    @field_validator("term", "source_language")
    @classmethod
    def require_identity_value(cls, value: str) -> str:
        # Blank identity fields can make unrelated entries share an ID.
        if not value:
            raise ValueError("must not be blank")
        return value

    @property
    def id(self) -> str:
        """Derive the ID for a new entry. Existing entries keep their stored keys."""
        # Normalize Unicode and whitespace while preserving case, which can change meaning.
        term = unicodedata.normalize("NFC", " ".join(self.term.split()))
        identity = [term, self.source_language.lower()]
        return hashlib.sha256(json.dumps(identity).encode("utf-8")).hexdigest()


class StudyProgress(BaseModel):
    """Store the review count and latest result for one vocabulary entry."""

    review_count: int
    last_reviewed_at: datetime | None
    mastered: bool


class ImportMetadata(BaseModel):
    """Track the last successful import of a source file for change detection."""

    content_hash: str
    imported_at: datetime
    section_hashes: dict[str, list[str]] | None = None


ENTRIES = TypeAdapter(list[VocabularyEntry])
VOCABULARY = TypeAdapter(dict[str, VocabularyEntry])
PROGRESS = TypeAdapter(dict[str, StudyProgress])
METADATA = TypeAdapter(dict[str, ImportMetadata])


def _lock(data_dir: Path) -> FileLock:
    # Use one lock per data directory to keep read-modify-write operations together.
    return FileLock(data_dir / ".storage.lock")


def _read(path: Path) -> bytes:
    try:
        return path.read_bytes()
    except FileNotFoundError:
        # A missing file represents an empty collection.
        return b"{}"


def _write(path: Path, content: bytes) -> None:
    # Use the same directory so the temporary file and destination share a filesystem.
    temp = NamedTemporaryFile(dir=path.parent, delete=False)
    temp_path = Path(temp.name)
    try:
        with temp:
            temp.write(content + b"\n")
        # Close the temporary file before replacing the destination on Windows.
        os.replace(temp_path, path)
    finally:
        temp_path.unlink(missing_ok=True)


def read_vocabulary(data_dir: Path) -> dict[str, VocabularyEntry]:
    """Load vocabulary keyed by stable entry ID."""
    with _lock(data_dir):
        return VOCABULARY.validate_json(_read(data_dir / "vocabulary.json"))


def read_progress(data_dir: Path) -> dict[str, StudyProgress]:
    """Load review progress keyed by vocabulary entry ID."""
    with _lock(data_dir):
        return PROGRESS.validate_json(_read(data_dir / "progress.json"))


def read_metadata(data_dir: Path) -> dict[str, ImportMetadata]:
    """Load successful import records keyed by relative source path."""
    with _lock(data_dir):
        return METADATA.validate_json(_read(data_dir / "metadata.json"))


def read_source_directory(data_dir: Path) -> str:
    """Read the configured Markdown directory from the local settings file."""
    with _lock(data_dir):
        config = json.loads(_read(data_dir / "config.json"))
        return config.get("source_directory", "")


def save_source_directory(data_dir: Path, source_directory: str) -> None:
    """Save the source directory while preserving other local settings."""
    with _lock(data_dir):
        path = data_dir / "config.json"
        config = json.loads(_read(path))
        config["source_directory"] = source_directory
        _write(path, json.dumps(config, ensure_ascii=False, indent=2).encode("utf-8"))


def save_import(
    data_dir: Path,
    source: str,
    content_hash: str,
    payload: object,
    *,
    section_hashes: dict[str, list[str]] | None = None,
) -> None:
    """Merge validated entries, then save the file and section hashes."""
    entries = ENTRIES.validate_python(payload)
    imported = ImportMetadata(
        content_hash=content_hash,
        imported_at=datetime.now(timezone.utc),
        section_hashes=section_hashes,
    )
    with _lock(data_dir):
        vocabulary_path = data_dir / "vocabulary.json"
        metadata_path = data_dir / "metadata.json"
        vocabulary = VOCABULARY.validate_json(_read(vocabulary_path))
        metadata = METADATA.validate_json(_read(metadata_path))
        previous = metadata.get(source)
        if not entries and previous and previous.content_hash == content_hash:
            imported.imported_at = previous.imported_at
        # Reuse old keys so entries saved with a target language keep their review history.
        saved_ids = {entry.id: key for key, entry in vocabulary.items()}
        for entry in entries:
            new_id = entry.id
            entry_id = saved_ids.get(new_id, new_id)
            current = vocabulary.get(entry_id, entry)
            # Keep the original order and add only new translations, examples, and sections.
            vocabulary[entry_id] = current.model_copy(update={
                "kind": entry.kind if "kind" in entry.model_fields_set else current.kind,
                "translations": list(dict.fromkeys(current.translations + entry.translations)),
                "examples": list(dict.fromkeys(current.examples + entry.examples)),
                "sections": list(dict.fromkeys(current.sections + entry.sections)),
            })
        metadata[source] = imported
        # Save vocabulary first so a failed metadata write leaves the import eligible for retry.
        if entries:
            _write(vocabulary_path, VOCABULARY.dump_json(vocabulary, indent=2))
        _write(metadata_path, METADATA.dump_json(metadata, indent=2))


def edit_entry(data_dir: Path, entry_id: str, changes: dict[str, object]) -> VocabularyEntry:
    """Update the card text while keeping its stored ID and review history."""
    with _lock(data_dir):
        path = data_dir / "vocabulary.json"
        vocabulary = VOCABULARY.validate_json(_read(path))
        current = vocabulary[entry_id]
        updated = VocabularyEntry.model_validate({
            **current.model_dump(),
            "term": changes.get("term", current.term),
            "translations": changes.get("translations", current.translations),
            "examples": changes.get("examples", current.examples),
        })
        identity = updated.id
        if identity != current.id and any(
            key != entry_id and entry.id == identity for key, entry in vocabulary.items()
        ):
            raise ValueError("A card with this term already exists.")
        vocabulary[entry_id] = updated
        _write(path, VOCABULARY.dump_json(vocabulary, indent=2))
        return updated


def set_mastery(data_dir: Path, entry_id: str, mastered: bool) -> StudyProgress:
    """Change mastery without recording a review or changing its timestamp."""
    with _lock(data_dir):
        if entry_id not in VOCABULARY.validate_json(_read(data_dir / "vocabulary.json")):
            raise KeyError(entry_id)
        path = data_dir / "progress.json"
        progress = PROGRESS.validate_json(_read(path))
        current = progress.get(entry_id)
        updated = StudyProgress(
            review_count=current.review_count if current else 0,
            last_reviewed_at=current.last_reviewed_at if current else None,
            mastered=mastered,
        )
        progress[entry_id] = updated
        _write(path, PROGRESS.dump_json(progress, indent=2))
        return updated


def record_review(data_dir: Path, entry_id: str, mastered: bool) -> StudyProgress:
    """Record one review and raise KeyError if the vocabulary entry is missing."""
    with _lock(data_dir):
        vocabulary = VOCABULARY.validate_json(_read(data_dir / "vocabulary.json"))
        if entry_id not in vocabulary:
            raise KeyError(entry_id)
        path = data_dir / "progress.json"
        progress = PROGRESS.validate_json(_read(path))
        previous = progress.get(entry_id)
        review = StudyProgress(
            review_count=previous.review_count + 1 if previous else 1,
            last_reviewed_at=datetime.now(timezone.utc),
            mastered=mastered,
        )
        progress[entry_id] = review
        _write(path, PROGRESS.dump_json(progress, indent=2))
        return review

# Data model

[storage.py](../storage.py) defines the Pydantic models and JSON adapters. [importer.py](../importer.py) converts source text and a model response into entries before handing them to storage.

## Inputs and persistent records

| Data | Key or shape | Fields and meaning |
| --- | --- | --- |
| `data/config.json` | JSON object read by the CLI | `source_directory` is the path to scan. The CLI looks up this field and passes it to `Path()`. |
| LLM response content | JSON object with a `sections` map from request numbers to entry arrays | Each entry supplies an original term, its language, a kind, translations, and examples. The importer uses the request numbers to assign section labels. [Extraction prompt](../prompts/extract.md) |
| `vocabulary.json` | Stored entry key → `VocabularyEntry` | `term` and `source_language` are required nonblank strings. `translations` and `examples` are required string lists. `kind` is `word`, `phrase`, or `sentence`. `sections` is a list of heading or Obsidian reference strings. |
| `progress.json` | Stored entry key → `StudyProgress` | `review_count` is an integer. `last_reviewed_at` is a datetime serialized as a JSON string, or `null` when mastery was set before the first review. `mastered` is the current mastery status. |
| `metadata.json` | Relative source path → `ImportMetadata` | `content_hash` is the SHA-256 digest of the raw file. `section_hashes` maps each heading to the SHA-256 digests of its parsed bodies. An empty heading represents text before the first heading. `imported_at` records the time of the successful import. |

The three stores live under `data_dir`. Missing store files load as empty maps. Invalid JSON or invalid record fields raise validation errors. The review and import writers generate timestamps in UTC. A vocabulary entry may have no progress record until its first review.

## Data flow

```mermaid
flowchart LR
    Raw["Source Markdown bytes"] --> Hash["SHA-256 of raw bytes"]
    Hash --> Check["Compare hash by relative path"]
    Meta["metadata.json"] --> Check
    Check -->|Equal| Skip["Skip file"]
    Check -->|New or changed| Decode["Decode as UTF-8 with optional BOM"]
    Decode --> Split["markdown_sections yields title and body"]
    Split -->|New or changed bodies| LLM["One LLM request returns entries grouped by section number"]
    LLM --> Validate["extract_entries validates section numbers, lists, and explicit kind"]
    Split -->|Title| Tag["Assign sections"]
    Validate --> Tag
    Tag --> Save["save_import validates and merges entire file"]
    Hash -->|New success hash| Save
    Vocab["vocabulary.json"] -->|Existing entries| Save
    Save -->|First replacement| Vocab
    Save -->|Second replacement| Meta
    Vocab -->|Validate stored entry key| Review["record_review"]
    Progress["progress.json"] -->|Previous count| Review
    Review -->|Updated count, UTC timestamp, and mastered flag| Progress
```

## Validation and identity

- `ENTRIES` validates the entry list. `VOCABULARY`, `PROGRESS`, and `METADATA` validate the three persisted maps. `VocabularyEntry` strips surrounding whitespace from strings and rejects blank identity fields. Empty lists and blank strings within the free-text lists are allowed. Extra entry fields are ignored.
- The prompt asks for a lowercase language code and context-appropriate translations. The model schema accepts any nonblank source-language string and validates field types and allowed kinds. Translation quality and language-code conventions are prompt expectations.
- Stored entries and direct `save_import()` payloads may omit `kind` and `sections`. They default to `word` and an empty list. `extract_entries()` requires an explicit `kind` in fresh LLM responses and uses the section number to attach the parsed title. Untitled material receives an empty `sections` list.
- `VocabularyEntry.id` hashes the UTF-8 JSON representation of a two-item list containing the normalized term and lowercased source language. Term normalization collapses whitespace and uses Unicode NFC while preserving case. Translations, examples, kind, and sections do not participate in identity.
- `save_import()` indexes existing entries by computed ID to recover their saved keys. This preserves progress linked to keys from the older target-language schema. If several saved keys compute to the same current identity, the index uses the last one encountered and leaves the other records in place.
- For entries sharing a key, `save_import()` keeps the existing term and language, appends unique translations, examples, and sections in encounter order, and applies the last explicitly supplied `kind`. Uniqueness for the lists uses exact string equality after entry validation. A source metadata record describes the latest successful import of that path. It contains no entry-to-source mapping.

## Persistence boundary

`_write(path, content)` writes to a temporary file beside the destination and replaces the destination with `os.replace()`. Operations through `storage.py` take `.storage.lock` for their reads or updates. Each JSON file is replaced separately. `save_import()` writes vocabulary before the success hash so a metadata write failure leaves the import eligible for retry. `record_review()` replaces only the progress file.

# Execution flows

These sequences follow the current code in [importer.py](../importer.py) and [storage.py](../storage.py). The import runs from the CLI or through `import_markdown(source_dir, data_dir)`. Review operations are currently callable from Python.

## 1. Import a Markdown directory

```mermaid
sequenceDiagram
    actor User
    participant CLI as importer.py __main__
    participant Import as import_markdown
    participant Extract as extract_entries
    participant API as Configured LLM endpoint
    participant Store as storage.py

    User->>CLI: python importer.py
    CLI->>CLI: Read data/config.json and get source_directory
    CLI->>Import: import_markdown(Path(source_directory), data_dir)
    Import->>Import: Check directory and acquire .import.lock
    Import->>Store: read_metadata(data_dir)
    Store-->>Import: Source path to ImportMetadata map
    loop Each sorted Markdown file
        Import->>Import: Read raw bytes and compute SHA-256
        alt Saved file hash matches and section cache exists
            Import->>Import: Set result to skipped
        else New or changed file, or cache upgrade
            Import->>Import: Decode UTF-8 with optional BOM and split sections
            Import->>Import: Collect sections whose title and body hash missed the cache
            opt At least one section needs extraction
                Import->>Extract: extract_entries(changed_sections)
                Extract->>API: POST model, system prompt, and numbered sections
                API-->>Extract: Chat Completions response
                Extract->>Extract: Validate all section results and attach local titles
                Extract-->>Import: list of VocabularyEntry
            end
            Import->>Store: save_import with entries and file and section hashes
            Store-->>Import: None after vocabulary and metadata writes
            Import->>Import: Set result to imported or skipped for a cache upgrade
        end
    end
    Import-->>CLI: dict of relative source paths to results
    CLI-->>User: Print JSON and exit with status 0 or 1
```

- `import_markdown()` recursively scans for `*.md` and skips symlink and non-file candidates. `source` is the path relative to the configured directory, using forward slashes. The input notes are only read.
- `markdown_sections(text)` yields `(title, body)` pairs. It uses a line-based pattern for Markdown headings and standalone Obsidian links such as `[[Note#Heading]]`. Empty bodies are omitted. A body before the first heading gets an empty title, so its entries receive an empty `sections` list. The title is attached locally after extraction.
- `extract_entries(sections)` requests JSON-object mode with a 60-second timeout passed to `urlopen()`. It requires `finish_reason == "stop"`, parses the JSON string at `choices[0].message.content`, and validates the vocabulary list for every requested section number. Each entry needs an explicit `kind`. A section with no entries returns an empty list.
- A per-file `OSError`, `HTTPException`, or `ValueError` produces `failed (ExceptionType)` and scanning continues. This covers timeouts raised as `OSError` and Pydantic validation errors. If extraction fails in any section, `save_import()` is never called for that file. The CLI prints the normal JSON summary with exit status 1 when any file failed, and exits 0 otherwise.
- Failures outside the per-file handler can stop the entire command. For example, invalid configuration, a malformed metadata store at startup, or missing LLM settings when extraction starts produce the CLI's `Import could not start` message. The LLM settings are only checked when a section reaches `extract_entries()`.

## 2. Save a completed import

```mermaid
sequenceDiagram
    participant Caller as importer.py or Python caller
    participant Store as storage.py save_import
    participant Disk as Local JSON files

    Caller->>Store: save_import(data_dir, source, content_hash, payload)
    Store->>Store: Validate entire list and create UTC import record
    Store->>Store: Acquire .storage.lock
    Store->>Disk: Read vocabulary.json and metadata.json
    Disk-->>Store: Stored JSON or empty objects for missing files
    Store->>Store: Validate maps, resolve entry keys, merge entries
    Store->>Disk: Replace vocabulary.json via _write
    alt Vocabulary replacement succeeds
        Store->>Disk: Replace metadata.json via _write
        alt Metadata replacement succeeds
            Store-->>Caller: None
        else Metadata replacement fails
            Store-->>Caller: Propagate error after vocabulary was saved
        end
    else Vocabulary replacement fails
        Store-->>Caller: Propagate error before updating metadata
    end
```

`save_import()` accepts the complete entry list as `payload` and validates it before touching stored data. It reuses matching saved keys and merges list values in original order. If the metadata replacement fails, the old success hash remains. The next CLI run can re-extract that file and merge again. Duplicate strings are suppressed on retry, although a fresh model response can contribute different values. Import saves do not update `progress.json`.

## 3. Read study data and record a review

```mermaid
sequenceDiagram
    participant Caller as Python caller
    participant Store as storage.py
    participant Disk as Local JSON files

    Caller->>Store: read_vocabulary(data_dir)
    Store->>Disk: Read vocabulary.json
    Store-->>Caller: dict of stored keys to VocabularyEntry
    opt Load existing progress
        Caller->>Store: read_progress(data_dir)
        Store->>Disk: Read progress.json
        Store-->>Caller: dict of stored keys to StudyProgress
    end
    Caller->>Store: record_review(data_dir, entry_id, mastered)
    Store->>Store: Acquire .storage.lock
    Store->>Disk: Read and validate vocabulary.json
    alt Entry key is absent
        Store-->>Caller: Raise KeyError(entry_id)
    else Entry exists
        Store->>Disk: Read and validate progress.json
        Store->>Store: Create count 1 or increment prior count
        Store->>Store: Set current UTC timestamp and supplied mastered flag
        Store->>Disk: Replace progress.json via _write
        Store-->>Caller: Updated StudyProgress
    end
```

Use the dictionary key returned by `read_vocabulary()` as `entry_id`. Older entries may have a saved key that differs from their computed `VocabularyEntry.id`. Each read takes its own storage lock. `record_review()` holds one lock through the full update, so overlapping reviews of the same entry build on the saved count. The latest review replaces the previous timestamp and mastered flag.

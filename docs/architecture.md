# Architecture

The current working tree implements a local Markdown import command and a Python API for reading vocabulary and recording reviews. `python importer.py` is the command-line entry point. The Flask app, browser flashcards, and Docker deployment described in [PROJECT.md](../PROJECT.md) and [PLAN.md](../PLAN.md) are plans. This guide describes the working-tree code.

## System boundary

```mermaid
flowchart LR
    User["Developer or CLI user"] --> CLI["python importer.py"]
    User --> Store["storage.py Python API"]
    Notes["Local Markdown directory"] --> CLI
    Config["data/config.json, environment, .env"] --> CLI
    CLI --> Store
    CLI -->|System prompt and section body| LLM["Configured Chat Completions endpoint"]
    LLM -->|Extraction response| CLI
    Store <-->|Reads and writes| Files["Local vocabulary, progress, and metadata JSON"]
```

The command reads `data/config.json` relative to `importer.py`. A relative `source_directory` resolves from the process's working directory. The CLI uses the project's `data/` directory for persistence. Python callers pass an explicit `data_dir` to the import and storage functions.

The LLM endpoint is the only external service called by the current code. `extract_entries()` sends the section body and the system prompt to the configured full URL, using a model name and bearer credential. `LLM_API_URL`, `LLM_API_KEY`, and `LLM_MODEL` come from the process environment with project-root `.env` fallbacks. Review operations use the local filesystem.

## Modules and dependencies

| Path | Responsibility |
| --- | --- |
| [importer.py](../importer.py) | Reads CLI configuration, discovers Markdown files, detects changes, splits sections, calls the endpoint, and attaches section labels. `import_markdown()` is the callable entry point for the same pipeline. |
| [storage.py](../storage.py) | Owns the Pydantic models, stable entry identity, JSON validation, locking, merge rules, and review updates. Its public operations include `read_vocabulary()`, `read_progress()`, `read_metadata()`, `save_import()`, and `record_review()`. |
| [prompts/extract.md](../prompts/extract.md) | Supplies the model's extraction instructions and expected JSON shape. `extract_entries()` reads it at request time. |
| [tests/test_importer.py](../tests/test_importer.py), [tests/test_storage.py](../tests/test_storage.py) | Exercise imports using simulated HTTP responses and exercise persistence with temporary JSON files. |

Arrows point from a module to what it uses. This diagram omits standard-library imports except for the HTTP client.

```mermaid
flowchart TD
    ImporterTests["tests/test_importer.py"] --> Importer["importer.py"]
    ImporterTests --> Storage["storage.py"]
    StorageTests["tests/test_storage.py"] --> Storage
    Importer -->|Models, validation, and persistence| Storage
    Importer --> Prompt["prompts/extract.md"]
    Importer --> Dotenv["python-dotenv"]
    Importer --> HTTP["urllib.request"]
    Importer --> Lock["filelock"]
    Storage --> Lock
    Storage --> Pydantic["Pydantic"]
```

**Verified dependency direction.** The application import graph is acyclic. `importer.py` imports `storage.py`, and `storage.py` has no dependency on the importer or LLM service. Sharing the entry model keeps the importer and persistence layer aligned on field types.

**Potential coupling.** The prompt and Python validation describe the response shape separately. The importer also relies on Pydantic's `model_fields_set` to distinguish explicit `kind` values from defaults. A schema change may therefore require coordinated edits in the prompt, importer, and storage, especially if old saved entries must still load. The importer also owns scanning, parsing, and HTTP orchestration in one module. These roles already have separate function boundaries.

## Decisions and trade-offs

| Verified behavior | Implication or assumption |
| --- | --- |
| Only changed files go through extraction. The cache key is the relative source path plus the hash of raw bytes. | Changing the prompt or model leaves existing cache hits valid. Switching to a directory with identical relative paths and bytes can also reuse the same records. |
| Imports add to existing entries and preserve saved keys. The metadata maps source paths to hashes, while vocabulary entries store section labels. | The saved data cannot attribute individual translations or examples to their original files. Editing, renaming, or deleting notes can leave old vocabulary and section labels behind. |
| The import lock covers the entire scan, including model requests. Storage uses a separate lock for each JSON read or read-modify-write operation. | Concurrent imports wait for one another, including during network delays. Reviews can proceed during extraction and may wait during a storage operation. Callers that read vocabulary and progress separately can observe them at different moments. |
| Storage validates whole JSON collections and replaces each written file in full. | This is straightforward for a small local dataset. Read and write costs grow with collection size. A metadata write failure can leave new vocabulary on disk with the previous success hash. |
| `markdown_sections()` matches individual lines against a heading and link pattern. | The parser assumes those lines mark section boundaries. Heading-like lines inside fenced code blocks can also split a section. |
| The endpoint receives raw section bodies, and local validation checks response structure. | Successful use assumes the endpoint supports the requested Chat Completions response format. The accuracy and completeness of translations and classifications depend on model output. |

The [execution flows](execution-flows.md) show the call order and failure paths. The [data model](data-model.md) describes keys, validation, and merge rules.

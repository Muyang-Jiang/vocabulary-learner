# Architecture

`python app.py` serves the browser flashcards at `127.0.0.1:5000`. The browser and `python importer.py` use the same Markdown import pipeline and local JSON files. The Docker deployment is the next phase in the [development plan](../PLAN.md).

## System boundary

```mermaid
flowchart LR
    User["Learner"] --> Browser["Browser flashcards"]
    Browser --> App["app.py Flask routes"]
    User --> CLI["python importer.py"]
    CLI --> Importer["Markdown import pipeline"]
    App --> Importer
    App --> Store["storage.py Python API"]
    Notes["Local Markdown directory"] --> Importer
    Config["data/config.json, environment, .env"] --> Importer
    Importer --> Store
    Importer -->|System prompt and changed sections| LLM["Configured Chat Completions endpoint"]
    LLM -->|Extraction response| Importer
    Store <-->|Reads and writes| Files["Local vocabulary, progress, and metadata JSON"]
```

The browser saves the full source folder path in `data/config.json`, and both entry points read it from there. Both use the project's `data/` directory by default. Python callers can pass an explicit `data_dir` to the app factory, importer, and storage functions.

The LLM endpoint is the only external service called by the current code. `extract_entries()` sends the system prompt and the numbered, changed sections of one file in a single request, using a model name and bearer credential. The response includes a vocabulary list for each section number. `LLM_API_URL`, `LLM_API_KEY`, and `LLM_MODEL` come from the process environment with project-root `.env` fallbacks. Review operations use the local filesystem.

## Modules and dependencies

| Path | Responsibility |
| --- | --- |
| [app.py](../app.py) | Renders the flashcard page and serves JSON actions for saving a folder, importing Markdown, and recording a review. |
| [templates/index.html](../templates/index.html), [static/study.js](../static/study.js), [static/study.css](../static/study.css) | Render the page, manage card navigation and reveal state, and display import and review results. |
| [importer.py](../importer.py) | Discovers Markdown files, detects changes, splits sections, calls the endpoint, and attaches section labels. `import_markdown()` serves both entry points. |
| [storage.py](../storage.py) | Owns the local folder setting, Pydantic models, stable entry identity, JSON validation, locking, merge rules, and review updates. |
| [prompts/extract.md](../prompts/extract.md) | Supplies the model's extraction instructions and expected JSON shape. `extract_entries()` reads it at request time. |
| [tests/test_importer.py](../tests/test_importer.py), [tests/test_storage.py](../tests/test_storage.py) | Exercise imports using simulated HTTP responses and exercise persistence with temporary JSON files. |

Arrows point from a module to what it uses. This diagram omits standard-library imports except for the HTTP client.

```mermaid
flowchart TD
    App["app.py"] --> Importer["importer.py"]
    App --> Storage["storage.py"]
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
| The importer checks the hash of each file, then checks each section in a changed file by title and body hash. | Changing the prompt or model leaves existing cache hits valid. An unchanged file with legacy metadata can gain section hashes without model calls. |
| Imports add to existing entries and preserve saved keys. The metadata maps source paths to hashes, while vocabulary entries store section labels. | The saved data cannot attribute individual translations or examples to their original files. Editing, renaming, or deleting notes can leave old vocabulary and section labels behind. |
| The import lock covers the entire scan, including model requests. Storage uses a separate lock for each JSON read or read-modify-write operation. | Concurrent imports wait for one another, including during network delays. Reviews can proceed during extraction and may wait during a storage operation. Callers that read vocabulary and progress separately can observe them at different moments. |
| Storage validates whole JSON collections and replaces each written file in full. | This is straightforward for a small local dataset. Read and write costs grow with collection size. A metadata write failure can leave new vocabulary on disk with the previous success hash. |
| `markdown_sections()` matches individual lines against a heading and link pattern. | The parser assumes those lines mark section boundaries. Heading-like lines inside fenced code blocks can also split a section. |
| The endpoint receives raw section bodies, and local validation checks response structure. | Successful use assumes the endpoint supports the requested Chat Completions response format. The accuracy and completeness of translations and classifications depend on model output. |

The [execution flows](execution-flows.md) show the call order and failure paths. The [data model](data-model.md) describes keys, validation, and merge rules.

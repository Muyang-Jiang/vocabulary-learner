"""Import changed Markdown files from the configured directory."""

import hashlib
import json
import os
import re
from collections.abc import Iterator
from http.client import HTTPException
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from dotenv import dotenv_values
from filelock import FileLock

from storage import ENTRIES, VocabularyEntry, read_metadata, read_source_directory, save_import

PROMPT_PATH = Path(__file__).parent / "prompts" / "extract.md"
ENV_PATH = Path(__file__).parent / ".env"
SECTION = re.compile(r" {0,3}(?:#{1,6}[ \t]+(.+?)|\[\[([^\]]+#[^\]]+)\]\])[ \t]*")


def markdown_sections(text: str) -> Iterator[tuple[str, str]]:
    """Yield nonempty sections delimited by Markdown headings or Obsidian links."""
    title = ""
    lines: list[str] = []
    for line in text.splitlines():
        heading = SECTION.fullmatch(line)
        if heading is None:
            lines.append(line)
            continue
        body = "\n".join(lines).strip()
        if body:
            yield title, body
        title = heading[2] or re.sub(r"[ \t]+#+$", "", heading[1]).strip()
        lines.clear()
    body = "\n".join(lines).strip()
    if body:
        yield title, body


def extract_entries(sections: list[tuple[str, str]]) -> list[VocabularyEntry]:
    """Extract vocabulary from the changed sections of one file in one request."""
    # Use the project file as a fallback for LLM settings only.
    settings = dotenv_values(ENV_PATH, encoding="utf-8-sig")
    api_url = os.getenv("LLM_API_URL", settings.get("LLM_API_URL"))
    api_key = os.getenv("LLM_API_KEY", settings.get("LLM_API_KEY"))
    model = os.getenv("LLM_MODEL", settings.get("LLM_MODEL"))
    if not (api_url and api_key and model):
        raise RuntimeError("Set LLM_API_URL, LLM_API_KEY, and LLM_MODEL in .env or the environment.")

    # Use numeric keys so repeated headings can be matched to their own results.
    bodies = {str(number): body for number, (_, body) in enumerate(sections, start=1)}
    payload = {
        "model": model,
        "response_format": {"type": "json_object"},
        "messages": [
            {"role": "system", "content": PROMPT_PATH.read_text(encoding="utf-8")},
            {"role": "user", "content": json.dumps({"sections": bodies}, ensure_ascii=False)},
        ],
    }
    request = Request(api_url, data=json.dumps(payload).encode("utf-8"), headers={
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
    })
    with urlopen(request, timeout=60) as response:
        try:
            choice = json.load(response)["choices"][0]
            if choice["finish_reason"] != "stop":
                raise ValueError("The model did not complete the response.")
            groups = json.loads(choice["message"]["content"])["sections"]
        except (KeyError, IndexError, TypeError) as error:
            raise ValueError("Unexpected response from the LLM API.") from error
    if not isinstance(groups, dict) or groups.keys() != bodies.keys():
        raise ValueError("The response must include all requested section numbers.")
    entries = []
    for number, (title, _) in zip(bodies, sections):
        extracted = ENTRIES.validate_python(groups[number])
        # Old saved entries may omit their kind. New model responses must classify each entry.
        if any("kind" not in entry.model_fields_set for entry in extracted):
            raise ValueError("An extracted entry is missing its kind.")
        for entry in extracted:
            entries.append(entry.model_copy(update={"sections": [title] if title else []}))
    return entries


def import_markdown(source_dir: Path, data_dir: Path) -> dict[str, str]:
    """Return the import result for each Markdown path relative to the source directory."""
    if not source_dir.is_dir():
        raise ValueError("The configured Markdown directory does not exist.")
    results: dict[str, str] = {}
    # Keep hash checks and writes in one import at a time. Reviews use a separate lock.
    with FileLock(data_dir / ".import.lock"):
        metadata = read_metadata(data_dir)
        for path in sorted(source_dir.rglob("*.md")):
            if path.is_symlink() or not path.is_file():
                continue
            source = path.relative_to(source_dir).as_posix()
            try:
                content = path.read_bytes()
                content_hash = hashlib.sha256(content).hexdigest()
                previous = metadata.get(source)
                unchanged = previous is not None and previous.content_hash == content_hash
                saved_sections = previous.section_hashes if previous else None
                if unchanged and saved_sections is not None:
                    results[source] = "skipped"
                    continue
                cached = saved_sections or {}
                section_hashes: dict[str, list[str]] = {}
                changed_sections = []
                for title, body in markdown_sections(content.decode("utf-8-sig")):
                    section_hash = hashlib.sha256(body.encode("utf-8")).hexdigest()
                    hashes = section_hashes.setdefault(title, [])
                    if section_hash in hashes:
                        continue
                    hashes.append(section_hash)
                    # An unchanged file with legacy metadata can seed its section cache locally.
                    if unchanged or section_hash in cached.get(title, []):
                        continue
                    changed_sections.append((title, body))
                entries = extract_entries(changed_sections) if changed_sections else []
                # Commit the cache only after every changed section has passed validation.
                save_import(data_dir, source, content_hash, entries, section_hashes=section_hashes)
                results[source] = "skipped" if unchanged else "imported"
            except HTTPError as error:
                # Report the status without exposing the provider's response body.
                hints = {
                    401: "check LLM_API_KEY",
                    402: "check provider balance",
                    403: "check API access permissions",
                    404: "check LLM_API_URL and LLM_MODEL",
                    429: "check rate limits and quota",
                }
                hint = hints.get(error.code)
                results[source] = f"failed (HTTP {error.code})"
                if hint:
                    results[source] += f" — {hint}"
                error.close()
            except (OSError, HTTPException, ValueError) as error:
                # Keep source text and model output out of the import summary.
                results[source] = f"failed ({type(error).__name__})"
    return results


if __name__ == "__main__":
    data_dir = Path(__file__).parent / "data"
    try:
        source = read_source_directory(data_dir)
        if not source:
            raise ValueError("Set source_directory in data/config.json before importing.")
        results = import_markdown(Path(source), data_dir)
    except (OSError, KeyError, TypeError, ValueError, RuntimeError) as error:
        raise SystemExit(f"Import could not start: {error}") from None
    print(json.dumps(results, ensure_ascii=False, indent=2))
    raise SystemExit(any(result.startswith("failed") for result in results.values()))

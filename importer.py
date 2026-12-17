"""Import changed Markdown files from the configured directory."""

import hashlib
import json
import os
import re
from collections.abc import Iterator
from http.client import HTTPException
from pathlib import Path
from urllib.request import Request, urlopen

from dotenv import dotenv_values
from filelock import FileLock

from storage import ENTRIES, VocabularyEntry, read_metadata, save_import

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


def extract_entries(markdown: str) -> list[VocabularyEntry]:
    """Request and validate a vocabulary list from a Chat Completions endpoint."""
    # Use the project file as a fallback for LLM settings only.
    settings = dotenv_values(ENV_PATH, encoding="utf-8-sig")
    api_url = os.getenv("LLM_API_URL", settings.get("LLM_API_URL"))
    api_key = os.getenv("LLM_API_KEY", settings.get("LLM_API_KEY"))
    model = os.getenv("LLM_MODEL", settings.get("LLM_MODEL"))
    if not (api_url and api_key and model):
        raise RuntimeError("Set LLM_API_URL, LLM_API_KEY, and LLM_MODEL in .env or the environment.")

    payload = {
        "model": model,
        "response_format": {"type": "json_object"},
        "messages": [
            {"role": "system", "content": PROMPT_PATH.read_text(encoding="utf-8")},
            {"role": "user", "content": markdown},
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
            entries = json.loads(choice["message"]["content"])["entries"]
        except (KeyError, IndexError, TypeError) as error:
            raise ValueError("Unexpected response from the LLM API.") from error
    entries = ENTRIES.validate_python(entries)
    # Old saved entries may omit their kind. New model responses must classify each entry.
    if any("kind" not in entry.model_fields_set for entry in entries):
        raise ValueError("An extracted entry is missing its kind.")
    return entries


def import_markdown(source_dir: Path, data_dir: Path) -> dict[str, str]:
    # 通过config中的source_dir确定地址，调用read_metadata和生成和检查hash tag，markdown_sections分段读取文件，通过extract_entries通信LLM并生成entry，最后调用storage中的save_import进行保存。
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
            # source 将作为 metadata 和 results 字典的 key
            source = path.relative_to(source_dir).as_posix()
            try:
                # 读取二级制内容
                content = path.read_bytes()
                content_hash = hashlib.sha256(content).hexdigest()
                previous = metadata.get(source)
                if previous and previous.content_hash == content_hash:
                    results[source] = "skipped"
                    continue
                entries = []
                for title, body in markdown_sections(content.decode("utf-8-sig")):
                    sections = [title] if title else []
                    for entry in extract_entries(body):
                        entries.append(entry.model_copy(update={"sections": sections}))
                # A file is ready to save once all its sections have passed validation.
                save_import(data_dir, source, content_hash, entries)
                results[source] = "imported"
            except (OSError, HTTPException, ValueError) as error:
                # Keep source text and model output out of the import summary.
                results[source] = f"failed ({type(error).__name__})"
    return results


if __name__ == "__main__":
    data_dir = Path(__file__).parent / "data"
    try:
        config = json.loads((data_dir / "config.json").read_text(encoding="utf-8-sig"))
        results = import_markdown(Path(config["source_directory"]), data_dir)
    except (OSError, KeyError, TypeError, ValueError, RuntimeError) as error:
        raise SystemExit(f"Import could not start: {error}") from None
    print(json.dumps(results, ensure_ascii=False, indent=2))
    raise SystemExit(any(result.startswith("failed") for result in results.values()))

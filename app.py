"""Serve the local study views and their JSON actions."""

from pathlib import Path

from flask import Flask, jsonify, render_template, request
from pydantic import ValidationError

from importer import import_markdown
from storage import (
    edit_entry,
    read_progress,
    read_source_directory,
    read_vocabulary,
    record_review,
    save_source_directory,
    set_mastery,
)


def create_app(data_dir: Path | None = None) -> Flask:
    """Create the web app with an optional data directory for tests."""
    app = Flask(__name__)
    app.config["TRUSTED_HOSTS"] = ["localhost", "127.0.0.1", "[::1]"]
    app.json.sort_keys = False
    data_dir = data_dir or Path(__file__).parent / "data"
    data_dir.mkdir(parents=True, exist_ok=True)

    def cards() -> list[dict[str, object]]:
        """Join saved progress to vocabulary using the stored entry IDs."""
        vocabulary = read_vocabulary(data_dir)
        progress = read_progress(data_dir)
        deck = []
        for entry_id, entry in vocabulary.items():
            review = progress.get(entry_id)
            deck.append({
                "id": entry_id,
                **entry.model_dump(),
                "progress": review.model_dump(mode="json") if review else None,
            })
        return deck

    @app.get("/")
    def index():
        """Render the flashcards with the last saved source directory."""
        return render_template("index.html", cards=cards(), source=read_source_directory(data_dir))

    @app.get("/vocabulary")
    def vocabulary_table():
        """Show saved vocabulary and mastery in an editable table."""
        return render_template("vocabulary.html", cards=cards())

    @app.post("/api/source")
    def save_source():
        """Validate and save an absolute folder path from the browser."""
        data = request.get_json()
        source = data.get("source_directory") if isinstance(data, dict) else None
        if not isinstance(source, str) or not source.strip():
            return jsonify(error="Enter the full path to a Markdown folder."), 400
        path = Path(source.strip())
        if not path.is_absolute() or not path.is_dir():
            return jsonify(error="Choose an existing folder using its full path."), 400
        save_source_directory(data_dir, str(path))
        return jsonify(source_directory=str(path))

    @app.post("/api/import")
    def run_import():
        """Import the saved folder and return per-file results and refreshed cards."""
        # JSON requests prevent another site from triggering imports with a plain HTML form.
        request.get_json()
        source = read_source_directory(data_dir)
        if not source:
            return jsonify(error="Save a Markdown folder before importing."), 400
        try:
            results = import_markdown(Path(source), data_dir)
        except (ValueError, RuntimeError) as error:
            return jsonify(error=str(error)), 400
        return jsonify(results=results, cards=cards())

    @app.post("/api/review/<entry_id>")
    def review(entry_id: str):
        """Record the user's mastery decision for one card."""
        data = request.get_json()
        mastered = data.get("mastered") if isinstance(data, dict) else None
        if not isinstance(mastered, bool):
            return jsonify(error="Choose whether the card is mastered."), 400
        try:
            progress = record_review(data_dir, entry_id, mastered)
        except KeyError:
            return jsonify(error="This card could not be found."), 404
        return jsonify(progress.model_dump(mode="json"))

    @app.post("/api/cards/<entry_id>/edit")
    def edit_card(entry_id: str):
        """Save the editable text fields for the current card."""
        data = request.get_json()
        if not isinstance(data, dict) or not {"term", "translations", "examples"}.intersection(data):
            return jsonify(error="Provide a term, translations, or examples to edit."), 400
        try:
            entry = edit_entry(data_dir, entry_id, data)
        except KeyError:
            return jsonify(error="This card could not be found."), 404
        except ValidationError:
            return jsonify(error="Enter a term and provide lists of translations and examples."), 400
        except ValueError as error:
            return jsonify(error=str(error)), 409
        return jsonify(entry.model_dump())

    @app.post("/api/cards/<entry_id>/mastery")
    def update_mastery(entry_id: str):
        """Set the mastery status without counting a review."""
        data = request.get_json()
        mastered = data.get("mastered") if isinstance(data, dict) else None
        if not isinstance(mastered, bool):
            return jsonify(error="Choose whether the card is mastered."), 400
        try:
            progress = set_mastery(data_dir, entry_id, mastered)
        except KeyError:
            return jsonify(error="This card could not be found."), 404
        return jsonify(progress.model_dump(mode="json"))

    return app


if __name__ == "__main__":
    create_app().run(host="127.0.0.1")

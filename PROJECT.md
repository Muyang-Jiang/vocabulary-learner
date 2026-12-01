1. Project Overview

A minimal, local-first vocabulary learning tool that reads unstructured local Markdown files, uses an LLM to transform their contents into standardized vocabulary data, and presents interactive flashcards through a local web browser.

The application is intended for personal use. Prioritize simplicity, usability, data ownership, and maintainability over scalability and unnecessary architectural complexity.

2. Technology Stack

Core language: Python

Web server: Flask

Frontend: Vanilla HTML, CSS, and JavaScript

Input format: Markdown

Data storage: Local JSON files

Data validation: Pydantic

LLM integration: Python SDK or HTTP API

Containerization: Docker and Docker Compose

Testing: pytest

Version control: Git

3. Architecture

Use a lightweight, modular monolithic architecture running inside a single Docker container.

The application consists of four logical components:

File Reader: Reads unstructured Markdown files from a user-configured local directory.

LLM Processor: Extracts and standardizes vocabulary, phrases, translations, and examples into a predefined JSON schema.

Data Manager: Validates, deduplicates, reads, and writes local JSON files while preserving existing learning progress.

Web Interface: Serves interactive flashcards and handles user interactions through a lightweight Flask server.

Keep these responsibilities separated without introducing unnecessary abstraction layers.

4. Data Management

Use the local filesystem as the only persistent storage mechanism.

Maintain separate files for:

vocabulary.json: Standardized vocabulary entries.

progress.json: Learning and review records.

metadata.json: Source file hashes and processing metadata.

Requirements:

Original Markdown files must remain unchanged.

Vocabulary entries must have stable identifiers.

Reprocessing source files must not destroy existing learning progress.

Validate LLM outputs before persistence.

Avoid duplicate vocabulary entries.

Use atomic JSON writes and protect against concurrent write conflicts.

Detect source file changes using content hashes to avoid unnecessary LLM calls.

Store all persistent data outside the container.

5. LLM Integration

LLM api key will be required in a .env file that will not be uploaded to github. Please keep it safe locally

Use the LLM only for tasks that require semantic understanding, including vocabulary extraction, translation, explanation, and standardization.

Use deterministic Python logic for file operations, data validation, deduplication, progress tracking, and other predictable operations.

Define an explicit schema for structured LLM outputs.

Keep prompts version-controlled.

Handle invalid responses, API failures, and timeouts.

Do not overwrite valid existing data when LLM processing fails.

Store API credentials in environment variables.

Treat source Markdown content and LLM responses as untrusted data.

Keep the LLM provider configurable without introducing a complex abstraction framework.

6. Containerization

Run the entire application in a single Docker container.

Use Docker Compose to manage:

Application configuration.

Environment variables.

Local port mapping.

Read-only bind mounts for source Markdown files.

Read-write bind mounts for persistent JSON files.

The application must be accessible through localhost only by default.

The standard startup command should be:

docker compose up -d --build

Rebuilding or removing the container must not cause data loss.

7. Frontend

Build a clean, modern, minimal web interface using native browser technologies.

Prioritize:

Clear visual hierarchy.

Responsive layouts.

Keyboard-friendly interactions.

Fast feedback.

Minimal manual input.

Consistent typography and spacing.

Do not introduce a frontend framework unless a concrete requirement justifies it.

8. Architectural Constraints

Do not introduce:

SQL or NoSQL databases, including SQLite.

ORM frameworks.

React, Vue, or other frontend frameworks.

Node.js or frontend build tools.

Cloud hosting or cloud storage.

User authentication systems.

Microservices or multiple application containers.

Vector databases or RAG pipelines.

Agent orchestration frameworks.

External network access should be limited to explicitly required services, primarily the configured LLM API.

Any significant deviation from this technical framework requires user approval.

9. Implementation Principles

Follow AGENTS.md throughout development.

Build the smallest functional version first. Keep the codebase understandable, testable, and easy to modify.

Before implementation, propose a concise project structure, data schema, and implementation plan consistent with this framework.

Do not introduce additional product features or infrastructure without a demonstrated need.

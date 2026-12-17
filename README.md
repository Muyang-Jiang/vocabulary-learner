# vocabulary-learner
A minimal vocabulary learning tool. Reads local unstrucuted md file, turns it into standard input using LLM, and creates flash cards on local web-browser.

## Import Markdown

Install dependencies with `python -m pip install -r requirements.txt`. Create `data/config.json` with a `source_directory` string pointing to the Markdown folder. Use forward slashes in Windows paths, for example `C:/path/to/notes`. Git ignores the `data` directory.

Create an `.env` file in the project root and set the LLM configuration. Use the full Chat Completions endpoint with JSON mode support. Git ignores `.env`. Values already set in the process environment take precedence.

```dotenv
LLM_API_URL=https://example.com/v1/chat/completions
LLM_API_KEY=your-api-key
LLM_MODEL=your-model
```

Run `python importer.py`. The command sends changed Markdown sections to the configured endpoint and prints the result for each file. Failed files can be retried with the same command.

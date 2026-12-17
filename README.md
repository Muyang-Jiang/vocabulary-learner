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

Run `python importer.py`. Each file's new or changed Markdown sections are sent together in one request to the configured endpoint. The command prints the result for each file. Failed files can be retried with the same command. Existing file-level cache records can be upgraded without model calls when the source file still matches its last imported version.

## Study in the browser

Run `python app.py` and open `http://127.0.0.1:5000`. Under **Markdown source**, enter the full path to a local folder, save it, and select **Import Markdown**. The browser uses the same local settings as the command-line importer.

Use **Show answer** or Space to flip a card. Use **Previous**, **Next**, or the arrow keys to move through the deck. Select **Study again** or **Mastered** to record a review.

Open **Vocabulary** in the header to browse saved words, meanings, examples, and mastery. Search the table by text or filter it by mastery. Click a word, meaning, or example cell to edit it in place. Use the Mastery dropdown to change the status without counting another review.

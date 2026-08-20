# Evidence Resume Matcher

The app has two modes: individual analysis and bulk Batch API processing for up to 50,000 resumes. Bulk processing is asynchronous, so it is designed for large hiring runs rather than immediate results.

## Start the app

In PowerShell, run:

```powershell
$env:OPENAI_API_KEY = "your_api_key_here"
python server.py
```

Open `http://localhost:8000` in your browser.

The API key stays in the local PowerShell session and is never placed in the browser page or source files. You can choose a different model with `$env:OPENAI_MODEL = "model-name"` before starting the server.

## Bulk CSV format

Create a CSV with one resume per row. `resume_text` is required and `candidate_id` is optional:

```csv
candidate_id,resume_text
candidate-001,"Aisha Patel\nData Analyst..."
candidate-002,"Sam Lee\nBusiness Analyst..."
```

Use the **Bulk batch** tab, upload the CSV, paste one job description, and select **Start batch analysis**. Select **Check status** later; once complete, use **Download results CSV**.

The app limits the UI to 50,000 populated resumes and 180 MB uploads. OpenAI Batch input files can contain up to 50,000 requests and be up to 200 MB; a 50,000-resume batch is therefore within the documented request-count limit, provided its generated JSONL remains below the file-size limit. Batch completion can take up to 24 hours. See the official [OpenAI Batch API reference](https://platform.openai.com/docs/api-reference/batch/object?api-mode=responses).

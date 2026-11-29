# Validation results

Validated on 29 November 2026 with Python 3.12.14.

`python -m pytest -q`: **28 passed** in 1.97 seconds.

Coverage includes:

- Groq-compatible streamed tool argument fragments, tool execution, result
  messages and streamed answer tokens.
- Tool round budget and graceful missing-key handling.
- Invalid tool arguments returned to the agent as an error.
- Grouped CSV means and counts, and missing-value reporting.
- Arithmetic correctness and rejection of arbitrary code / exponentiation.
- Invalid file paths, separate session workspaces, report creation/download.
- RAG toggle enforcement and policy passage source/chunk metadata.
- Email drafting, explicit confirmation, attachment preservation, duplicate-send
  prevention and uncertain SMTP outcome handling.
- Tavily request construction and returned source URLs.
- API authentication, GET/HEAD health checks, upload validation/duplicates,
  message-role validation and SSE event formatting.
- Streamlit AppTest interacting with actual FastAPI routes: sample file loading,
  chat submission, CSV analysis, report availability, email draft display and
  disabled Send button before confirmation.

External Groq model behaviour, Tavily search and SMTP delivery were mocked;
live credentials were not supplied. The Streamlit integration test substitutes
agent planning with a deterministic tool sequence, while separate agent tests
exercise the tool loop. No deployment or GitHub repository was changed.

Two dependency warnings were emitted by the environment (AnyIO's pytest plugin
and Starlette's HTTPX test adapter); neither caused a failure.

`python -m compileall -q src tests`: passed before the final UI test was added;
the complete pytest run subsequently imported and executed the final test files.

Direct runtime package versions are recorded in `requirements-tested.txt`.
Use the README's demonstration prompts to validate live integration after
configuring your own keys.

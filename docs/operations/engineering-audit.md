# ApplyPilotV2 engineering audit and Mac runbook

Base revision `e77ec117fa5a9fdbbb1879ace8c780a2ca6378e5`, shared by
`mattcorez/ApplyPilotV2` and `ibarrajo/ApplyPilot`. Audit date December 8, 2026.

## Operating mode

Run discovery, scoring, document preparation, and status tracking as separate
stages against the existing SQLite database. The apply command previews or
queues a bounded batch in the existing dashboard. Use `applypilot apply --open-review JOB_URL` to complete the application in
a per-job Chrome profile with sync, extensions and password storage disabled.
The CLI launches it without CDP or a browser agent.
A login, CAPTCHA, email-only application or unknown automation policy stays
with the operator. A receipt ID or short confirmation note is required to
record a completed application through the CLI.

Automated submission is paused. The legacy browser implementation remains in
the checkout. It needs exact-origin policy enforcement, audited tool isolation
and an ATS receipt adapter before it can be exposed again. Restarting a queue
run leaves existing reviews in place and moves stale legacy claims into review
as uncertain submissions. It never retries those submissions automatically. Legacy manual, login, and CAPTCHA outcomes also move into review.

## Findings by stage

| Stage | Finding and change | Remaining verification |
|---|---|---|
| Discovery | Existing JobSpy and employer adapters use a mix of APIs and website scraping. Documented public Greenhouse, Lever and Ashby endpoints responded to sample GET requests. CLI discovery defaults to those three adapters. The scheduler requires explicit selection from the same adapters and skips browser enrichment. | Review each chosen tenant's terms and rate limits. The other adapters, employer registries, JobSpy and enrichment are available for audit and manual runs. They lack a centralized, enforceable permissions policy. Validate employer coverage and stale/closed listing detection separately. |
| Scoring | Local-only configuration previously constructed a cloud-only cascade and could fail with no API key. Local is now the primary route when configured, and proxy environment variables are ignored by the client. Reject unavailable fallback configuration up front. Replaced deprecated Gemini 2.0 and 2.5 defaults with the documented replacements, corrected the Sonnet 4.5 ID and set current economy defaults for OpenAI and DeepSeek. A sequential score limit and smaller score response budget bound each cycle. | Establish local model quality on representative labeled jobs. Legacy U.S. eligibility heuristics can exclude valid jobs. Set `APPLYPILOT_US_ONLY=0` for a different geography and configure review locations. Rescore old rows with stale eligibility values as needed. |
| Resume tailoring | The previous validator and judge could approve unsupported claims. Tailoring now reorders complete bullets inside their existing blocks by overlap with the job text. It uses the original `resume.txt` as the master, preserves all claims and records its SHA-256 in each report. It never updates the master. | Existing generated resumes predate this guarantee. Regenerate them and review old queue entries. Keep the master files read-only for the scheduled account where practical. The report does not authenticate old files or prevent other programs from editing the master. |
| Documents | Retained native DOCX and Chromium PDF renderers. Queue selection requires an existing resume in the requested format. The cover letter pipeline remains available and generated letters still need review for accuracy. It is outside the default scheduled cycle. | Synthetic DOCX generation passed. Linux PDF rendering stopped at Chromium’s sandbox initialization. Verify PDF rendering on the Mac with the sandbox enabled. Compare employment dates, education, title, contact block and ATS text extraction against the master. Empty or unexpected master layouts need manual correction. |
| Browser and review | Browser prompts previously embedded site passwords and solver keys, granted Gmail tools and encouraged challenge bypass. Removed those prompt paths and the browser Gmail MCP server. Deprecated browser launch options in the ordinary apply command. Redacted passwords from the browser listener's account list. Persistent review deduplication uses the job URL and normalized destination against applied, queued and in-progress records, and serializes selection and queue updates in SQLite. Eligibility supports score, age, location and excluded companies. | The legacy listener still exposes privileged operations and relies on loopback. Treat legacy Chrome/CDP, reused cookies, broad CORS, and arbitrary navigation as release blockers. Deduplication cannot detect all cross-site aliases or applications made outside the tracker. The recorded receipt is an operator attestation. Automatic receipt verification is pending. |
| Screening knowledge | Reuses the persistent Q&A database. A human can promote an identical stored answer without losing provenance. Legacy prompts only reuse non-rejected human/profile answers. | Review employer-specific answer scope, stale answers and conflicting answers before automated use. Keep credential-like answers out of Q&A exports. |
| Email tracking | Keeps metadata-first triage and Gmail message deduplication. Verification subjects are dropped from classification. Ambiguous email body classification is restricted to the local model. Exact score ties no longer match either job. Dry-run reads Gmail metadata only and skips Gmail labels and model requests. | Gmail credentials are still local files and the pinned Node MCP server retains its existing Gmail privileges. Matcher classifications are leads for manual reconciliation. A provider-neutral authenticated receipt matcher, Gmail OAuth smoke test and read-only Gmail client remain pending. |
| Scheduling and restart | Added a single-worker launchd entry point with a file lock and bounded stages. The default scheduled apply step previews the queue. SQLite job and Q&A state persists across restarts. | Install and observe on the Mac. A user LaunchAgent requires the user session, and the Mac and LM Studio must be awake. An asleep Mac cannot provide continuous service. Verify log retention and monitor the queue and failed stages. |

The Python 3.12 regression suite passed 374 tests. Three legacy extension integration tests skipped because their expected CfT test installation was absent. CLI stage and queue dry-runs and plist parsing passed.

Dependency resolution succeeded on Linux with Python 3.12 and compatible
installed Python packages. `pip-audit` found no known vulnerabilities in the
resolved environment. It skipped the editable ApplyPilot package itself. The
repository npm lock audit reported zero advisories. The separately invoked
Playwright and Gmail MCP package versions resolved. That lock audit does not
cover their runtime transitive dependencies. Model availability inside the
user's hosted projects was not tested.

Legacy profile, SQLite, OAuth and log files may still contain passwords or
tokens. Keep those files outside Git and owned by the local user with private
permissions. Rotate secrets previously sent in a prompt. Move retained passwords
to Keychain or a password manager before removing plaintext copies. No legacy
credentials or logs were deleted or inspected from the user's Mac.

## Model and cost decision for a 14-inch M3 MacBook Pro, 18 GB

Start with **Qwen3.5-9B Q4_K_M in LM Studio**, one loaded model and one
ApplyPilot worker. Disable model reasoning in LM Studio for first-pass scoring if its model settings expose that toggle. The GGUF artifact is 5,627,044,256 bytes. Context, KV cache,
runtime and the rest of macOS add memory beyond the artifact. Start at an 8K
context and watch Activity Monitor memory pressure and swap during a batch.
Keep the endpoint bound to loopback and use the exact ID from `/v1/models`.
For a smaller candidate when memory pressure rises, try the same family in
the 4B size. Select the smallest model that passes the quality checks below.
[Qwen 9B model card](https://huggingface.co/Qwen/Qwen3.5-9B) ·
[LM Studio quantization](https://huggingface.co/lmstudio-community/Qwen3.5-9B-GGUF)

Prefer metered **GPT-6 Luna** as the first hosted baseline and optional
fallback, if sending resume data to the provider is acceptable. The published
standard rate is $0.10 per million input tokens and $0.50 per million output
tokens. At 3,000 input and 350 output tokens per call, 1,000 scoring calls
would cost **$0.48**. The same traffic would cost **$0.66–$1.32** on DeepSeek
Flash at the listed off-peak and peak uncached rates. Choose based on
performance on your labeled jobs once both are measured. Prices exclude cover
letters, retries, minimum deposits and taxes. Recalculate from token usage
and invoices. The persistent monthly ApplyPilot cap counts HTTP attempts,
including retries. It is a request limit. A monetary limit belongs in the
provider's account or project controls where available.
[OpenAI model and pricing](https://developers.openai.com/api/docs/models/gpt-6-luna) ·
[DeepSeek pricing](https://api-docs.deepseek.com/quick_start/pricing/)

Local inference has no per-token bill. Cloud charges and third-party submission
charges during this audit were **$0**. Provider responses in tests were mocked.
No Mac watts, token throughput, wall-power cost or live provider invoice were
measured. Public discovery smoke request times were about 0.29–2.16 seconds for
three requests from Linux. This sample does not represent normal throughput.

Before choosing a model permanently, score the same 30 representative postings
with both candidates. Include clear matches, borderline fits and obvious
eligibility failures. Record score agreement against your own labels,
critical eligibility errors, valid response rate, median and p95 latency,
peak memory pressure and hosted token usage. Compare cover letters separately
for approved roles, verify each factual claim and measure how much editing
they take. Keep mail body tests synthetic or local. Try a scheduled cycle
with the lid open and check a second cycle after restarting LM Studio.

## Mac setup and scheduled validation

1. Install the repo in a Python 3.12 virtual environment and run
   `applypilot init`. Verify your master resume and profile, make a backup of
   the database, and keep the data directory private.
2. Start the LM Studio server and configure `~/.applypilot/.env` from
   `.env.example`. For cloud fallback, set
   `LLM_ALLOW_CLOUD_FALLBACK=1`, `LLM_CLOUD_PROVIDER=openai`,
   `LLM_CLOUD_MODEL=gpt-6-luna` and the provider key. Start with fallback
   disabled to benchmark local quality and confirm the privacy behavior.
3. Preview stage and queue plans using
   `applypilot run discover score tailor pdf --source greenhouse --score-limit 40 --dry-run`
   and `applypilot apply --dry-run --limit 10`. The pipeline dry-run previews
   stages. To validate actual generated artifacts without submissions, run
   `python scripts/scheduled_review.py --source greenhouse` using your venv.
   This fetches ads, scores and writes prepared documents while only
   previewing the release to review.
4. Once the preview and generated documents look right, pass
   `--write-review-queue` in the scheduled script or run `applypilot apply`
   directly. Use `--location Remote --exclude-company "Example Corp"` as
   needed on direct review runs. Open the existing `applypilot dashboard` to
   review queued jobs.
5. After manual completion, run
   `applypilot apply --mark-applied 'JOB_URL' --receipt 'CONFIRMATION_ID_OR_NOTE'`.
   Use `applypilot track --dry-run` for a metadata-only Gmail preview after
   OAuth is configured. Real tracking can change Gmail labels and local data.
6. To schedule a 3-hour cycle, copy `docs/operations/com.applypilot.review.plist`
   to `~/Library/LaunchAgents/`. Replace every `/ABSOLUTE/PATH` placeholder.
   Choose the documented ATS sources you are permitted to access. Run
   `plutil -lint ~/Library/LaunchAgents/com.applypilot.review.plist` and
   `launchctl bootstrap gui/"$(id -u)" ~/Library/LaunchAgents/com.applypilot.review.plist`.
   Inspect `launchctl print gui/"$(id -u)"/com.applypilot.review` and the logs
   before enabling queue writes.

Release criteria for any future automated submission include explicit site
permission and exact-host restrictions across redirects, per-job browser
session isolation, no access to credentials or inbox tools, a fixture that
proves a dry run cannot emit application traffic, and idempotent submission
with an ATS receipt plus interrupted-run reconciliation. Enable it only after
a permitted integration can pass those checks.

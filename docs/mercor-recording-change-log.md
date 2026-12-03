# Recording preparation change log

This file tracks changes made while preparing the Mercor recording, so each step can be recreated.
Do not remove unrelated work when reverting these changes. The ESCO indexing pipeline is unchanged.

## Recording preference

During the Mercor video, focus on writing `candidate_profile.py` on camera. Navigate to the other
changed files to explain how the profile is integrated into the workflow, rather than necessarily
rewriting every change on camera. Follow Mercor's applicable recording and starting-input rules.

## Step 1: Full-text baseline, top ten unique active occupations

1. In `src/role_matching/tools/qdrant_role_search.py`, permit an internal limit of ten; expand
   the fetched point pool until there are enough unique parent roles or the active points are
   exhausted, keeping cosine order and closing the client.
2. In `src/role_matching/workflows/nodes/role_retrieval.py`, search for ten roles per existing
   candidate vector, keep the full baseline, and pass only the requested one to five downstream.
3. Add `baseline_role_matches` to `src/role_matching/workflows/state.py` and include it in the
   safe JSON from `scripts/run_query_workflow.py`.
4. Update `docs/role-retrieval-node.md` and add regression tests in `tests/test_baseline_retrieval.py`.

The baseline uses the existing full-text candidate embedding. It is held in workflow memory and
printed by the terminal runner; nothing is automatically written to a results file. A user may
redirect the runner's output to a local JSON file; it includes submission identifiers, so treat it
as sensitive. The `output/` directory is git-ignored. Tests use synthetic in-memory records, not
candidate demo data.

## Step 2: Structured candidate query

1. Add `workflows/nodes/candidate_profile.py` with schema validation, evidence quote checking,
   and deterministic query construction; insert it in `graph.py` and add its state fields.
2. Update `candidate_embedding.py` to keep full-text baseline and structured query vectors in
   memory. Update `role_retrieval.py` to search both and retain each top-ten list separately.
3. Update `llm_client.py`, the terminal and API safe
   outputs, and the profile/embedding, retrieval, and LLM documentation. Add structured-profile
   regression tests.

Extraction now always sends candidate text to the configured LLM provider. Check provider
authorization. Quote validation checks that the quotation
exists in the source; it does not prove that an extracted claim is true or faithfully interpreted.
No skill-aware reranking or evaluation metrics have been implemented yet.

## Step 2 follow-up: Always extract and compare saved submissions

Remove the extraction opt-in and its obsolete test; structured profile extraction now runs on
every workflow invocation. `scripts/compare_saved_baseline.py` takes the exact submission IDs
from a prior runner JSON, retrieves those messages, and writes a new comparison JSON without
overwriting existing results. It does not save raw source text or extracted profiles. The old
baseline has no source fingerprint, so unchanged source content cannot be verified.

## Step 3: Separate command-line runs

The runner supports `--mode baseline` to bypass profile extraction and embed the full text, or
`--mode structured` to extract and embed a validated profile. `--output` saves a new JSON file.
The graph routes baseline directly from text extraction to embedding; state and embedding code
record the selected mode. Default UI behavior remains structured. The separate comparison script
mentioned above was subsequently removed at the user's request.

## Step 4: Readable comparison

Add `scripts/compare_retrieval_results.py` to read the two separately generated JSON files and
write an HTML table. It checks candidate IDs, joins roles by ESCO ID, shows ranks and cosine
scores, and refuses to overwrite an existing report. It does not perform reranking.

## Step 5: Save structured UI results

Update the API to save the structured top-ten role results in a uniquely named JSON under
`output/`. Save only role metadata and submission IDs, never
candidate text, profiles or vectors. Update the UI documentation and add export regression tests.

## Step 6: UI comparison button

The UI hides the JSON path and provides a button to open the HTML comparison for that run
against `output/baseline-results.json`. The backend checks submission IDs and reuses the shared
report generator. The command-line comparison script still works using the same generator.

## Step 7: Reusable latest-result files

On a successful UI run, atomically replace `output/structured-results.json`. The comparison button
reads that file and the preserved `output/baseline-results.json`, then opens the report in a new tab.
The button always uses the latest saved structured result, including on earlier messages.

## Step 8: Save the HTML comparison

Clicking the UI comparison button reads the baseline and structured JSON files, generates the
same styled comparison report, saves it as `output/retrieval-comparison.html` and opens it in
the browser. Existing HTML reports at that path are replaced on each successful click.

## Step 9: Simplify the candidate profile

Remove evidence quotations and their source-text checks from `candidate_profile.py`. The LLM now
returns lists of skill and experience strings, which are schema-validated and used to build the
query. Keep two tests: one for a valid profile and query, and one for invalid profile structure.
Earlier sections of this history describe the previous evidence-based implementation.

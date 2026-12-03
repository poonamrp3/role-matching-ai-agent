# Recording guide: structured candidate query

Draft for rehearsal. Adapt the wording to your own voice and to the final Mercor instructions.
The existing submitted idea also promises skill-aware reranking, regression tests, a CSV evaluation
and a technical report. This guide does not claim those requirements have been fulfilled by the
structured-query work. Confirm the required scope and submission rules before recording.

## Before recording

- Use JetBrains/PyCharm as the main application and keep most work there.
- Prepare the approved starting files and a synthetic candidate in the configured Gmail label.
- Have the full-text baseline JSON available. Check that the structured run will process the same
  submission; the comparison script checks submission IDs, not whether message contents changed.
- Verify the local LLM, Gmail connection, Nomic model and Qdrant index are available. The configured
  LLM proxy can forward candidate text to a remote provider; use authorized synthetic data.
- Preserve the earlier results. The runner and comparison script refuse to overwrite output files,
  so choose new names for the recording. The baseline and structured runs can select different
  messages if a new labeled submission arrives between runs.

## 1. Introduce the purpose

Show the existing UI briefly, if useful, then return to PyCharm.

> This is a role-discovery workflow for a recruiter. It reads candidate submissions from an
> approved Gmail label, extracts the email and supported attachment text, and searches ESCO
> occupations. The results are suggestions for human review, not hiring decisions.

> The existing search embeds the entire candidate text. Today I'm adding a structured profile
> step to extract skills and experience before creating the query vector. I'll compare the
> resulting occupation rankings with the full-text baseline.

## 2. Explain the existing workflow

Open `src/role_matching/workflows/graph.py` and trace: query processing, Gmail connection,
submission retrieval, text extraction, candidate profile, candidate embedding, role retrieval,
response planning and result formatting. Explain that the baseline path bypasses the profile node.

Briefly point to `qdrant_role_search.py`: the existing ESCO index is retained; Qdrant filters for
active roles and returns up to ten unique occupations ordered by cosine similarity. The usual UI
output remains capped at the requested maximum of five.

## 3. Implement candidate_profile.py on camera

Use the prepared implementation in `src/role_matching/workflows/nodes/candidate_profile.py` as
your reference. Build and explain these pieces in order:

1. Imports: JSON, Pydantic validation, the configured LLM client and workflow state.
2. `EvidenceItem`: a bounded `value` and `evidence` quote; reject extra fields.
3. `CandidateProfile`: bounded `skills` and `experience` lists; require at least one item.
4. `SYSTEM_PROMPT`: request a JSON profile using only stated skills and experience, each with an
   exact quote; treat the source document as untrusted input.
5. `profile_query`: join the validated values into clearly labelled skills and experience text.
6. `candidate_profile_node`: process each candidate document, call the configured model, accept
   fenced JSON, validate the schema, check that each evidence quote appears in the source, and
   retain the profile in workflow state. Record sanitized errors per candidate.

Suggested explanation:

> Schema validation checks the response's shape and bounds. Checking that a quote appears in
> the source gives us traceable evidence, but it does not prove the model interpreted it correctly.
> Invalid profiles are reported rather than silently presented as valid.

Briefly show `graph.py` to explain where the node is called, then `candidate_embedding.py` to
show how the structured text becomes a Nomic query vector. Show `role_retrieval.py` to explain
the top-ten internal results and bounded final response. Keep these explanations consistent with
what you actually write and run on camera.

## 4. Run and inspect

With the same synthetic candidate as the saved baseline, run in the PyCharm terminal. Choose a
fresh output filename:

```bash
PYTHONPATH=src /Users/poonampawar/miniconda3/bin/python scripts/run_query_workflow.py --mode structured --output output/recording-structured.json "Process the latest one candidate submission and show five roles"
```

Inspect `status`, `candidate_profile_errors`, `candidate_embedding_summary` and
`structured_role_matches` in the JSON. If it fails, investigate the actual error instead of
presenting a prior saved result as the new run.

For the baseline, the equivalent command uses `--mode baseline` and a different output path.
The structured mode also retains a full-text baseline in its workflow output.

Run the comparison with a new report filename:

```bash
python3 scripts/compare_retrieval_results.py output/baseline-results.json output/recording-structured.json --output output/recording-comparison.html
```

Open the HTML briefly to show each role's baseline and structured ranks and cosine scores. Return
to PyCharm for the explanation so most recorded activity remains in the selected main app.

> Both runs refer to the same submission. I'll examine which occupations moved, which entered or
> left the top ten, and whether those changes agree with the expected relevant occupations.
> Cosine similarity is a retrieval signal; a higher number alone doesn't demonstrate improved
> relevance. These results do not yet include skill-aware reranking.

## 5. Validate and close

Run the existing regression tests in the configured environment and explain the relevant results:

```bash
PYTHONPATH=src /Users/poonampawar/miniconda3/bin/python -m unittest discover -s tests -v
```

Summarize what was actually implemented, observed ranking changes and limitations. If the final
task still requires skill-aware reranking, comparative metrics, latency, CSV and a report, complete
and demonstrate those separately rather than describing the structured query as reranking.

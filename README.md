# Taskwright

Turn expert workflows into reviewed task environments for evaluating AI agents. Taskwright is a local authoring studio and a Python CLI. A task is a prompt and the files available when the work began. A separate grader holds the private reference and evidence-backed pass/fail criteria.

## Start

Requires Python 3.11 or later. The source checkout runs with the standard library.

```sh
mkdir -p cases out
cp -n examples/*.json cases/
python3 -m taskwright studio
```

Open **http://127.0.0.1:8020**. Choose a case, then open **Tasks** to inspect its candidate cuts. Save edits to run QA. Record an expert review to enable the workspace download. You can also create a case from scratch. The included cases are fictional and start as drafts.

| Example | What the agent does | What the rubric checks |
| --- | --- | --- |
| Purchasing | Resolve a partial-delivery invoice | Release and hold amounts, handling of damaged units, evidence for later payment |
| Customer support | Decide a service credit and revisit it after a contradictory record arrives | Eligibility, credit calculation, routing, disclosure |

## Author a task

1. **Capture the work.** Ask an expert to describe a real decision or deliverable, who was involved, the order of events, and the records that existed at each point.
2. **Prepare the records.** Work with synthetic, public, or appropriately sanitized material. Record what each source is and when it became available. Keep raw confidential material outside the authoring workspace. Taskwright checks source labels and provenance fields. Sanitization itself is done before intake.
3. **Try several cuts.** Choose specific days in the story when work was needed. For each cut, select the records available through that date and write the request the practitioner could have received. Write a private reference answer and criteria grounded in those records.
4. **Measure and refine.** Compare blind attempts from two or more model families, review their misses across families, and keep criteria that test consequential mistakes. Score the reference too. Use fresh attempts when choosing which tasks to release.
5. **Review and export.** Have the original expert verify realism, solvability, and the fairness of each criterion. Flag changes or approve the current revision. Taskwright reruns structural checks and invalidates approval whenever the reviewed material changes.

QA catches future or restricted records, missing citations, duplicated criteria, identical pass and fail conditions, and task inputs that contain the full reference answer. Experts still check for subtler leakage, weak criteria, and plausible alternate answers.

## Model attempts and calibration

The optional CLI commands use a Chat Completions–compatible endpoint you configure. Endpoint calls send the chosen cut's prompt and visible files. Critics and judges also receive the rubric and the answer they are reviewing. Calibration sends the reference answer when grading it. Use an endpoint appropriate for the case material.

```sh
export TASKWRIGHT_API_BASE=https://your-endpoint.example/v1
# Set TASKWRIGHT_API_KEY if the endpoint needs authentication.
# Set MODEL_A and MODEL_B to models from distinct model families, and JUDGE to your judge.
case_file=cases/invoice-exception.json
cut=payment-release

python3 -m taskwright attempt "$case_file" "$cut" --model "$MODEL_A" --family family-a --out out/attempt-a.json
python3 -m taskwright attempt "$case_file" "$cut" --model "$MODEL_B" --family family-b --out out/attempt-b.json
python3 -m taskwright critique "$case_file" "$cut" out/attempt-a.json --model "$MODEL_B" --family family-b --out out/critique.json
python3 -m taskwright calibrate "$case_file" "$cut" out/attempt-a.json out/attempt-b.json --judge "$JUDGE" --out out/calibration.json
```

To draft more candidate cuts, make a directory with `mkdir -p out/candidates` and run `python3 -m taskwright suggest cases/invoice-exception.json --model "$MODEL_A" --count 3 --out out/candidates/invoice-exception.json`. The request sends the cleared story and eligible source records. The command writes a case copy with the proposed cuts appended. Open it with `python3 -m taskwright studio --cases out/candidates` or copy the new cuts into your working case after reviewing them.

Critique produces proposals for an author to review and incorporate. The calibration report gives pass/fail judgments, per-answer scores, the best model score, and the gap between it and the reference score. A low reference score calls for investigating the rubric, reference, or judge. Rubric edits can regrade the same attempts. Changes to the prompt or visible files require fresh attempts. The model CLI uses text workspaces and accepts text deliverables, including labeled file contents.

## Export from the CLI

```sh
python3 -m taskwright qa cases/invoice-exception.json payment-release
python3 -m taskwright review cases/invoice-exception.json payment-release approved --reviewer your-handle
python3 -m taskwright export cases/invoice-exception.json payment-release --out out/payment-release.zip
python3 -m taskwright grader cases/invoice-exception.json payment-release --out out/payment-release-grader.json
```

Approve after completing the expert review. The ZIP contains `task.json`, `prompt.md`, and files under `workspace/`. It is the agent-facing artifact. Keep the grader JSON private. It contains the reference and rubric. Both artifacts carry an input fingerprint that can be used to pair them. Use `export --draft` for a QA-passing cut that is still being calibrated.

Cases are portable JSON with a versioned structure. See [the purchasing example](examples/invoice-exception.json) for the full layout. A story can have any number of cuts. Studio is a single-user tool bound to loopback and serves only its configured case directory. Existing agents, eval harnesses, or training runners can consume the exports.

Run the tests with `python3 -m unittest discover -s tests -v`.

## Method

Hatchery's workflow for legal tasks is the starting point. The same process fits support investigations, finance reconciliations, and ML training-run triage when an expert can reconstruct what the worker knew and define observable signs of good work. Its reported difficulty and authoring gains come from its legal project. [Hatchery’s write-up](https://hatchery.build/blog/scaling-experts-to-build-hundreds-of-knowledge-work-environments)

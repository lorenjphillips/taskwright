# Taskwright · AI Agent Evaluation and Training Environments

Taskwright is a Python framework and local studio for building **AI agent evaluation tasks and post-training environments** from expert workflows. Reconstruct what a practitioner knew at a decision point, test how models handle the work, and have a domain expert review the grading rubric.

A task contains a prompt and the source files available at its cutoff date. A separate grader holds the private reference answer and evidence-backed pass/fail criteria. Export both for use in an existing evaluation harness or training pipeline.

- **Build realistic benchmark tasks** from expert stories, dated records, and several candidate decision points.
- **Calibrate rubric-based grading** with blind model attempts, cross-model critique, and an LLM judge.
- **Review and export** reproducible agent workspaces and private graders. Changes to reviewed material require fresh approval.

## Quickstart

From the repository root, run these commands with Python 3.11 or later. Studio runs with the Python standard library.

```sh
mkdir -p cases out
cp -n examples/*.json cases/
python3 -m taskwright studio
```

Open [Taskwright Studio](http://127.0.0.1:8020). Choose a sample case and open **Tasks**, or select **New case** to start from an expert story. Save edits to run quality checks. Record an expert approval to enable the workspace download.

## Example benchmark tasks

The examples use fictional records and start as drafts.

| Case | What the agent does | What the rubric checks |
| --- | --- | --- |
| [Purchasing](examples/invoice-exception.json) | Reconcile an invoice against a purchase order and receiving records | Release and hold amounts, treatment of damaged units, evidence for later payment |
| [Customer support](examples/service-credit.json) | Decide a service credit and revisit it after a contradictory record arrives | Eligibility, credit calculation, escalation, disclosure |

## Authoring workflow

1. **Capture the work.** Ask an expert to describe a real decision or deliverable, who was involved, the order of events, and the records that existed at each point.
2. **Prepare the records.** Work with synthetic, public, or appropriately sanitized material. Record what each source is and when it became available. Keep raw confidential material outside the authoring workspace. Taskwright checks source labels and provenance fields. Sanitization itself is done before intake.
3. **Try several cuts.** A cut is the point in the story when work was needed. Select the records available through its date and write the request the practitioner could have received. Write a private reference answer and criteria grounded in those records.
4. **Measure and refine.** Compare blind attempts from two or more model families, review their misses across families, and keep criteria that test consequential mistakes. Score the reference too. Use fresh attempts when choosing which tasks to release.
5. **Review and export.** Have the original expert verify realism, solvability, and the fairness of each criterion. Flag changes or approve the current revision. Taskwright reruns structural checks and invalidates approval whenever the reviewed material changes.

QA catches future or restricted records, missing citations, duplicated criteria, identical pass and fail conditions, and task inputs that contain the full reference answer. Experts still check for subtler leakage, weak criteria, and plausible alternate answers.

## Blind model attempts and LLM judge calibration

The optional CLI commands use a Chat Completions–compatible endpoint you configure. Blind attempts receive the prompt and visible files. Critics and judges also receive the rubric and the answer they are reviewing. Calibration sends the reference answer when grading it. Use an endpoint appropriate for the case material.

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

## Export agent workspaces and private graders

```sh
python3 -m taskwright qa cases/invoice-exception.json payment-release
python3 -m taskwright review cases/invoice-exception.json payment-release approved --reviewer your-handle
python3 -m taskwright export cases/invoice-exception.json payment-release --out out/payment-release.zip
python3 -m taskwright grader cases/invoice-exception.json payment-release --out out/payment-release-grader.json
```

Approve after completing the expert review.

- **Agent workspace ZIP** contains the `task.json` manifest, `prompt.md`, and the source files available at the cutoff under `workspace/`.
- **Private grader JSON** contains the reference answer and the evidence-backed rubric.

Both artifacts carry the same input fingerprint so an evaluation harness or post-training pipeline can pair them. Use `export --draft` for a cut that passes QA and is still being calibrated.

Cases use versioned JSON and can contain multiple cuts. The [purchasing case file](examples/invoice-exception.json) shows the full schema in use. Studio runs on loopback for a single user and serves only the configured case directory.

## Development

```sh
python3 -m unittest discover -s tests -v
```

## Method

Taskwright draws on Hatchery’s expert-led process for building legal task environments. The method applies to knowledge work such as support investigations, finance reconciliations, and ML training-run triage when an expert can reconstruct what the worker knew and define observable signs of good work. [Hatchery’s write-up](https://hatchery.build/blog/scaling-experts-to-build-hundreds-of-knowledge-work-environments)

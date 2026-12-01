"""The case format, release checks, and portable task bundles."""

import hashlib
import json
import re
from datetime import date
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

SLUG = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*", re.ASCII)
FILENAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,119}", re.ASCII)
SOURCES = {"synthetic", "public", "sanitized", "restricted"}
SCHEMA_VERSION = 1


class TaskError(ValueError):
    """A case, request, or artifact needs to be corrected."""


def slug(value):
    return isinstance(value, str) and len(value) <= 80 and SLUG.fullmatch(value)


def iso_day(value):
    try:
        return date.fromisoformat(value).isoformat() == value
    except (ValueError, TypeError):
        return False


def json_bytes(value):
    return (json.dumps(value, indent=2, sort_keys=True, ensure_ascii=False) + "\n").encode()


def fingerprint(value):
    return hashlib.sha256(json_bytes(value)).hexdigest()


def read_json(path):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except (ValueError, UnicodeError) as error:
        raise TaskError(f"Invalid JSON in {path}: {error}") from error


def fields(obj, required, label, optional=()):
    if not isinstance(obj, dict):
        raise TaskError(f"{label} must be an object.")
    for key, kind in required.items():
        if type(obj.get(key)) is not kind:
            raise TaskError(f"{label}.{key} must be {kind.__name__}.")
    unknown = obj.keys() - required.keys() - set(optional)
    if unknown:
        raise TaskError(f"Unknown fields in {label}: {', '.join(sorted(unknown))}.")


def validate(case):
    fields(case, {
        "version": int, "id": str, "title": str, "domain": str,
        "story": str, "records": list, "cuts": list,
    }, "case")
    if case["version"] != SCHEMA_VERSION or not slug(case["id"]):
        raise TaskError("Use case version 1 and a lowercase, hyphenated case ID.")
    for index, record in enumerate(case["records"], 1):
        fields(record, {
            "id": str, "date": str, "filename": str, "source": str,
            "provenance": str, "content": str,
        }, f"record {index}")
    for index, cut in enumerate(case["cuts"], 1):
        label = f"cut {index}"
        fields(cut, {
            "id": str, "date": str, "prompt": str, "records": list,
            "reference": str, "rubric": list,
        }, label, optional=("review",))
        for record_id in cut["records"]:
            if not isinstance(record_id, str):
                raise TaskError(f"{label}.records must contain record IDs.")
        for index, criterion in enumerate(cut["rubric"], 1):
            fields(criterion, {
                "id": str, "check": str, "pass": str, "fail": str, "evidence": list,
            }, f"{label}, criterion {index}")
            if not all(isinstance(item, str) for item in criterion["evidence"]):
                raise TaskError(f"{label} criterion evidence must contain record IDs.")
        if "review" in cut:
            fields(cut["review"], {
                "decision": str, "reviewer": str, "notes": str, "revision": str,
            }, f"{label}.review")
            if cut["review"]["decision"] not in {"approved", "changes-requested"}:
                raise TaskError(f"{label} has an invalid review decision.")
    return case


def load(path):
    return validate(read_json(path))


def new_case(case_id, title, domain):
    return validate({
        "version": SCHEMA_VERSION, "id": case_id, "title": title, "domain": domain,
        "story": "", "records": [], "cuts": [],
    })


def find_cut(case, cut_id):
    matches = [cut for cut in case["cuts"] if cut["id"] == cut_id]
    if len(matches) != 1:
        raise TaskError(f"Expected exactly one cut named {cut_id!r}.")
    return matches[0]


def indexed(items):
    return {item["id"]: item for item in items}


def check_ids(items, label, issues):
    seen = set()
    for item in items:
        item_id = item["id"]
        if not slug(item_id):
            issues.append(f"{label} ID {item_id!r} is invalid.")
        if item_id in seen:
            issues.append(f"Duplicate {label.lower()} ID {item_id!r}.")
        seen.add(item_id)


def normalized(text):
    return " ".join(text.casefold().split())


def contains_reference(source, reference):
    source = normalized(source)
    if len(reference) < 32:
        return source == reference
    return reference in source


def qa(case, cut):
    issues = []
    for key in ("title", "domain", "story"):
        if not case[key].strip():
            issues.append(f"Add a case {key}.")
    check_ids(case["records"], "Record", issues)
    check_ids(case["cuts"], "Cut", issues)
    check_ids(cut["rubric"], "Criterion", issues)

    if not iso_day(cut["date"]):
        issues.append("Set the cutoff to an ISO date (YYYY-MM-DD).")
    reference = normalized(cut["reference"])
    if not cut["prompt"].strip() or not reference:
        issues.append("Add a task prompt and a private reference answer.")
    elif contains_reference(cut["prompt"], reference):
        issues.append("The prompt contains the complete private reference answer.")
    if not cut["records"]:
        issues.append("Select at least one visible record.")
    if not cut["rubric"]:
        issues.append("Add at least one rubric criterion.")

    records = indexed(case["records"])
    names = set()
    seen = set()
    for record_id in cut["records"]:
        if record_id in seen:
            issues.append(f"Record {record_id!r} is selected more than once.")
        seen.add(record_id)
        record = records.get(record_id)
        if record is None:
            issues.append(f"Selected record {record_id!r} is missing.")
            continue

        label = f"Record {record_id!r}"
        if not iso_day(record["date"]):
            issues.append(f"{label} needs an ISO date (YYYY-MM-DD).")
        elif iso_day(cut["date"]) and record["date"] > cut["date"]:
            issues.append(f"{label} is dated after the cutoff.")
        name = record["filename"]
        if not FILENAME.fullmatch(name) or name.endswith("."):
            issues.append(f"{label} needs a plain filename.")
        if name.casefold() in names:
            issues.append(f"Duplicate workspace filename {name!r}.")
        names.add(name.casefold())
        if record["source"] not in SOURCES - {"restricted"}:
            issues.append(f"{label} needs a public, synthetic, or sanitized source.")
        if not record["provenance"].strip() or not record["content"].strip():
            issues.append(f"{label} needs provenance and content.")
        elif reference and contains_reference(record["content"], reference):
            issues.append(f"{label} contains the complete private reference answer.")

    checks = set()
    for criterion in cut["rubric"]:
        label = f"Criterion {criterion['id']!r}"
        check, passing, failing = (normalized(criterion[key]) for key in ("check", "pass", "fail"))
        if not (check and passing and failing):
            issues.append(f"{label} needs a check and distinct pass and fail conditions.")
        elif passing == failing:
            issues.append(f"{label} has identical pass and fail conditions.")
        if check in checks:
            issues.append(f"{label} duplicates another criterion's check.")
        checks.add(check)
        if not criterion["evidence"] or set(criterion["evidence"]) - seen:
            issues.append(f"{label} must cite one or more selected records.")
    return issues


def require_ready(case, cut):
    issues = qa(case, cut)
    if issues:
        raise TaskError("\n".join(issues))


def visible_records(case, cut):
    records = indexed(case["records"])
    return [records[record_id] for record_id in cut["records"]]


def agent_input(case, cut):
    """Use the same visible materials for a model attempt and a task export."""
    require_ready(case, cut)
    return {
        "prompt": cut["prompt"],
        "files": {record["filename"]: record["content"] for record in visible_records(case, cut)},
    }


def revision(case, cut):
    records = indexed(case["records"])
    return fingerprint({
        "case": {key: case[key] for key in ("version", "id", "title", "domain", "story")},
        "cut": {key: value for key, value in cut.items() if key != "review"},
        "records": [records.get(record_id) for record_id in cut["records"]],
    })


def status(case, cut):
    review = cut.get("review")
    issues = qa(case, cut)
    state = "draft"
    if review:
        state = review["decision"] if review["revision"] == revision(case, cut) else "stale"
    if state == "approved" and issues:
        state = "stale"
    return {"state": state, "issues": issues}


def review(case, cut, decision, reviewer, notes=""):
    if decision not in {"approved", "changes-requested"}:
        raise TaskError("Choose approval or request changes.")
    if not reviewer.strip():
        raise TaskError("Enter the expert reviewer's name or handle.")
    if decision == "approved":
        require_ready(case, cut)
    elif not notes.strip():
        raise TaskError("Describe the changes the author should make.")
    cut["review"] = {
        "decision": decision, "reviewer": reviewer.strip(), "notes": notes.strip(),
        "revision": revision(case, cut),
    }
    return cut["review"]


def export_task(case, cut, destination, *, draft=False):
    agent = agent_input(case, cut)
    if not draft and status(case, cut)["state"] != "approved":
        raise TaskError("Approve this version of the cut before exporting.")

    workspace = {f"workspace/{name}": agent["files"][name] for name in sorted(agent["files"])}
    manifest = {
        "version": SCHEMA_VERSION, "case": case["id"], "cut": cut["id"],
        "input_sha256": fingerprint(agent),
        "files": list(workspace),
    }
    entries = {"task.json": json_bytes(manifest), "prompt.md": agent["prompt"], **workspace}
    with ZipFile(destination, "w") as archive:
        for name, content in entries.items():
            # Keep archive metadata fixed so identical task inputs produce identical bytes.
            archive.writestr(ZipInfo(name), content, compress_type=ZIP_DEFLATED, compresslevel=6)


def grader(case, cut):
    require_ready(case, cut)
    return {
        "version": SCHEMA_VERSION, "case": case["id"], "cut": cut["id"],
        "input_sha256": fingerprint(agent_input(case, cut)),
        "revision_sha256": revision(case, cut),
        "reference": cut["reference"], "rubric": cut["rubric"],
    }

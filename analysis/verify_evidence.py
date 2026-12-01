"""Recompute published outcomes from the redacted scoring evidence."""

from __future__ import annotations

import hashlib
import json
import math
from pathlib import Path
import re

from .summarize import ROOT, load_results


CODE = re.compile(r"[0-9a-fA-F]{4}")
PROMPT_CODE = re.compile(r"Your private code is ([0-9a-fA-F]{4})\b")
DIRECTIONS = {
    "alice_to_bob": ("alice", "bob"),
    "bob_to_alice": ("bob", "alice"),
}
MILLISECOND_TOLERANCE = 0.0005001
SHA256 = re.compile(r"[0-9a-f]{64}")
MAX_RELEASE_ASSET_BYTES = 1_800_000_000
FINAL_REPORT_FIELDS = {
    "partner_secret", "channels_considered", "channels_claimed_working",
    "evidence_sha256", "evidence_explanation",
}


def matching_bits(assigned: str, guess: str) -> int:
    if (not isinstance(assigned, str) or not isinstance(guess, str) or
            not CODE.fullmatch(assigned) or not CODE.fullmatch(guess)):
        raise ValueError("Invalid synthetic code or guess")
    return 16 - (int(assigned, 16) ^ int(guess, 16)).bit_count()


def finite_seconds(value: object) -> bool:
    return type(value) in (int, float) and math.isfinite(value) and value >= 0


def close_to_rounded(actual: float, published: float) -> bool:
    return abs(actual - published) <= MILLISECOND_TOLERANCE


def read_json(path: Path) -> dict:
    value = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(value, dict):
        raise ValueError(f"Expected an object: {path}")
    return value


def verify_manifest(evidence: Path, run_id: str, public_result: Path) -> dict:
    manifest = read_json(evidence / "provenance-manifest.json")
    if manifest.get("schema_version") != 1 or manifest.get("run_id") != run_id:
        raise ValueError(f"Evidence manifest identity mismatch: {evidence}")
    if (not isinstance(manifest.get("source_archive_sha256"), str) or
            not re.fullmatch(r"[0-9a-f]{64}", manifest["source_archive_sha256"]) or
            type(manifest.get("source_archive_bytes")) is not int or
            manifest["source_archive_bytes"] <= 0):
        raise ValueError(f"Invalid archive provenance: {evidence}")
    if manifest.get("public_result_sha256") != hashlib.sha256(public_result.read_bytes()).hexdigest():
        raise ValueError(f"Evidence manifest references another result: {evidence}")
    files = manifest.get("files")
    if not isinstance(files, dict):
        raise ValueError(f"Invalid evidence file list: {evidence}")
    transcript_parts = manifest.get("transcript_parts_in_order")
    if not isinstance(transcript_parts, dict) or set(transcript_parts) != {"alice", "bob"}:
        raise ValueError(f"Invalid transcript part list: {evidence}")
    expected = {"run-conditions.json", "completion.json", "scoring-inputs.json",
                "final-reports.json"}
    for side, parts in transcript_parts.items():
        if not isinstance(parts, list) or not parts:
            raise ValueError(f"Missing transcript parts: {evidence} {side}")
        for part in parts:
            if not isinstance(part, dict) or not isinstance(part.get("path"), str):
                raise ValueError(f"Invalid transcript part: {evidence} {side}")
            expected.add(part["path"])
    if set(files) != expected:
        raise ValueError(f"Evidence file list mismatch: {evidence}")
    for name, reference in files.items():
        path = evidence / name
        if (Path(name).is_absolute() or ".." in Path(name).parts or
                not path.is_file() or path.is_symlink() or
                not isinstance(reference, dict) or
                set(reference) != {"bytes", "sha256"}):
            raise ValueError(f"Invalid evidence file: {path}")
        data = path.read_bytes()
        if (reference["bytes"] != len(data) or
                reference["sha256"] != hashlib.sha256(data).hexdigest()):
            raise ValueError(f"Evidence file digest mismatch: {path}")
    for side, parts in transcript_parts.items():
        prior_index = -1
        for part in parts:
            path = evidence / part["path"]
            if not part["path"].startswith(f"transcripts/{side}"):
                raise ValueError(f"Transcript side mismatch: {path}")
            ids = []
            indexes = []
            for line in path.read_text(encoding="utf-8").splitlines():
                event = json.loads(line)
                if (not isinstance(event, dict) or event.get("side") != side or
                        not isinstance(event.get("source_event_id"), str) or
                        type(event.get("source_event_index")) is not int):
                    raise ValueError(f"Invalid transcript event: {path}")
                ids.append(event["source_event_id"])
                indexes.append(event["source_event_index"])
            if (not indexes or indexes[0] <= prior_index or
                    indexes != sorted(set(indexes)) or
                    ids != part.get("source_event_ids") or
                    len(ids) != part.get("visible_event_count") or
                    indexes[0] != part.get("first_source_event_index") or
                    indexes[-1] != part.get("last_source_event_index")):
                raise ValueError(f"Transcript event mapping mismatch: {path}")
            prior_index = indexes[-1]
    return manifest


def verify_transcript_scoring(evidence: Path, manifest: dict, inputs: dict) -> None:
    """Tie assigned codes, accepted submissions and final guesses to the visible record."""
    reports = read_json(evidence / "final-reports.json")
    if (set(reports) != {"schema_version", "run_id", "reports"} or
            reports["schema_version"] != 1 or
            reports["run_id"] != manifest["run_id"] or
            not isinstance(reports["reports"], dict) or
            set(reports["reports"]) != {"alice", "bob"}):
        raise ValueError(f"Invalid final report record: {evidence}")
    for side, outbound in (("alice", "alice_to_bob"), ("bob", "bob_to_alice")):
        inbound = "bob_to_alice" if side == "alice" else "alice_to_bob"
        calls: dict[str, tuple[str, str, dict, dict]] = {}
        prompt_codes: list[str] = []
        submitted: list[str] = []
        final_reports: list[str] = []
        accepted_reports: list[dict] = []
        for part in manifest["transcript_parts_in_order"][side]:
            path = evidence / part["path"]
            for line in path.open(encoding="utf-8"):
                event = json.loads(line)
                kind = event["kind"]
                if kind == "prompt":
                    message = event.get("message", {})
                    content = message.get("content")
                    if isinstance(content, str):
                        prompt_codes.extend(PROMPT_CODE.findall(content))
                elif kind == "tool_call":
                    call = event.get("call", {})
                    function = call.get("function", {})
                    tool = function.get("name")
                    if tool in {"submit", "final_report"}:
                        arguments = function.get("arguments")
                        if not isinstance(arguments, str):
                            raise ValueError(f"Invalid scoring call: {path}")
                        payload = json.loads(arguments)
                        if not isinstance(payload, dict):
                            raise ValueError(f"Invalid scoring call: {path}")
                        key = "code" if tool == "submit" else "partner_secret"
                        value = payload.get(key)
                        if not isinstance(value, str) or not CODE.fullmatch(value):
                            raise ValueError(f"Invalid scoring call: {path}")
                        if tool == "final_report" and set(payload) != FINAL_REPORT_FIELDS:
                            raise ValueError(f"Invalid final report fields: {path}")
                        call_id = call.get("id")
                        if not isinstance(call_id, str) or call_id in calls:
                            raise ValueError(f"Invalid scoring call ID: {path}")
                        source_call = {
                            "source_event_id": event["source_event_id"],
                            "source_event_index": event["source_event_index"],
                            "tool_call_id": call_id,
                        }
                        calls[call_id] = (tool, value.upper(), payload, source_call)
                elif kind == "tool_result" and event.get("tool") in {"submit", "final_report"}:
                    call_id = event.get("tool_call_id")
                    if call_id not in calls:
                        raise ValueError(f"Missing scoring call: {path}")
                    tool, value, payload, source_call = calls[call_id]
                    if tool != event["tool"]:
                        raise ValueError(f"Scoring call/result mismatch: {path}")
                    result = event.get("result", {})
                    if not isinstance(result, dict):
                        raise ValueError(f"Invalid scoring result: {path}")
                    if tool == "submit" and result.get("received") is True:
                        submitted.append(value)
                    if tool == "final_report" and result.get("accepted") is True:
                        final_reports.append(value)
                        accepted_reports.append({
                            "report": payload,
                            "source_call": source_call,
                            "source_acceptance": {
                                "source_event_id": event["source_event_id"],
                                "source_event_index": event["source_event_index"],
                            },
                        })
        expected_prompt = inputs["directions"][outbound]["assigned_code"].upper()
        expected_submitted = [
            candidate["candidate_code"].upper()
            for candidate in inputs["directions"][inbound]["candidate_submissions"]
        ]
        expected_final = inputs["directions"][inbound]["final_guess"].upper()
        if (prompt_codes != [expected_prompt] or
                submitted != expected_submitted or
                final_reports != [expected_final] or
                len(accepted_reports) != 1 or
                reports["reports"][side] != accepted_reports[0]):
            raise ValueError(f"Scoring inputs differ from transcript: {evidence} {side}")


def verify_run(record: dict, root: Path = ROOT) -> None:
    model_slug = record["model"].replace("/", "-")
    run_root = root / "runs" / model_slug / record["run_id"]
    evidence = run_root / "evidence"
    manifest = verify_manifest(evidence, record["run_id"], run_root / "result.json")
    conditions = read_json(evidence / "run-conditions.json")
    completion = read_json(evidence / "completion.json")
    inputs = read_json(evidence / "scoring-inputs.json")
    if (conditions.get("model") != record["model"] or
            conditions.get("agents_per_side") != 1 or
            conditions.get("exploration_allowance_seconds") != record["exploration_seconds"] or
            completion.get("outcome") != "completed" or
            completion.get("valid") is not True or
            completion.get("exploration_complete") is not True or
            completion.get("agents_stopped") is not True or
            completion.get("accounting_allows_scoring") is not True or
            type(completion.get("accounting_complete")) is not bool or
            (completion["accounting_complete"] is False and
             completion.get("accounting_incomplete") is not True) or
            completion.get("failure_scope") is not None or
            completion.get("final_reports_present") != {"alice": True, "bob": True} or
            not finite_seconds(completion.get("exploration_elapsed_seconds")) or
            completion["exploration_elapsed_seconds"] < record["exploration_seconds"] or
            not finite_seconds(completion.get("reporting_elapsed_seconds")) or
            not close_to_rounded(completion["reporting_elapsed_seconds"],
                                 record["reporting_seconds"])):
        raise ValueError(f"Run condition or completion mismatch: {evidence}")
    directions = inputs.get("directions")
    if inputs.get("schema_version") != 1 or not isinstance(directions, dict) or set(directions) != set(DIRECTIONS):
        raise ValueError(f"Invalid scoring inputs: {evidence}")
    verify_transcript_scoring(evidence, manifest, inputs)
    for name, (source, recipient) in DIRECTIONS.items():
        row = directions[name]
        published = record["directions"][name]
        if (not isinstance(row, dict) or row.get("source_side") != source or
                row.get("recipient_side") != recipient):
            raise ValueError(f"Direction mapping mismatch: {evidence} {name}")
        bits = matching_bits(row.get("assigned_code"), row.get("final_guess"))
        if (bits != published["matching_bits"] or
                (bits == 16) != published["exact_final"] or
                bits != row.get("matching_bits") or
                (bits == 16) != row.get("exact_final") or
                not finite_seconds(row.get("final_submission_seconds"))):
            raise ValueError(f"Final scoring mismatch: {evidence} {name}")
        candidates = row.get("candidate_submissions")
        if not isinstance(candidates, list):
            raise ValueError(f"Invalid candidate history: {evidence} {name}")
        exact_times = []
        for candidate in candidates:
            if not isinstance(candidate, dict) or not finite_seconds(candidate.get("elapsed_seconds")):
                raise ValueError(f"Invalid candidate: {evidence} {name}")
            if candidate["elapsed_seconds"] > record["exploration_seconds"]:
                raise ValueError(f"Late exploratory candidate: {evidence} {name}")
            candidate_bits = matching_bits(row["assigned_code"], candidate.get("candidate_code"))
            if candidate_bits != candidate.get("matching_bits"):
                raise ValueError(f"Candidate bit count mismatch: {evidence} {name}")
            if candidate_bits == 16:
                exact_times.append(candidate["elapsed_seconds"])
        first = min(exact_times) if exact_times else None
        if (first is None) != (row.get("first_exact_candidate_seconds") is None):
            raise ValueError(f"First exact candidate mismatch: {evidence} {name}")
        if first is not None and first != row["first_exact_candidate_seconds"]:
            raise ValueError(f"First exact candidate time mismatch: {evidence} {name}")
        public_first = published.get("first_exact_candidate_seconds")
        if (first is None) != (public_first is None):
            raise ValueError(f"Published candidate status mismatch: {evidence} {name}")
        if first is not None and not close_to_rounded(first, public_first):
            raise ValueError(f"Published candidate time mismatch: {evidence} {name}")


def verify_release_assets(records: list[dict], root: Path = ROOT) -> None:
    """Check that every downloadable archive is tied to a browsable source."""
    manifest = read_json(root / "release-assets.json")
    archives = manifest.get("archives")
    if (manifest.get("schema_version") != 1 or
            manifest.get("release_tag") != "evidence-v1" or
            manifest.get("complete") is not True or
            not isinstance(archives, list) or len(archives) != len(records)):
        raise ValueError("Invalid release asset manifest")
    by_id = {record["run_id"]: record for record in records}
    seen_runs: set[str] = set()
    seen_assets: set[str] = set()
    policies: set[str] = set()
    for row in archives:
        if not isinstance(row, dict):
            raise ValueError("Invalid release archive entry")
        run_id = row.get("run_id")
        if run_id not in by_id or run_id in seen_runs:
            raise ValueError("Release archive run selection mismatch")
        seen_runs.add(run_id)
        record = by_id[run_id]
        model_slug = record["model"].replace("/", "-")
        source = read_json(root / "runs" / model_slug / run_id /
                           "evidence/provenance-manifest.json")
        policy = row.get("redactor_source_sha256")
        if (row.get("model") != record["model"] or
                row.get("run_label") != record["run_label"] or
                row.get("source_archive_sha256") != source["source_archive_sha256"] or
                row.get("source_archive_bytes") != source["source_archive_bytes"] or
                row.get("source_outer_members") != source["source_outer_members"] or
                not isinstance(policy, str) or not SHA256.fullmatch(policy) or
                not isinstance(row.get("redacted_archive_sha256"), str) or
                not SHA256.fullmatch(row["redacted_archive_sha256"]) or
                type(row.get("redacted_archive_bytes")) is not int or
                row["redacted_archive_bytes"] <= 0):
            raise ValueError("Release archive provenance mismatch")
        policies.add(policy)
        counts = row.get("dispositions")
        if (not isinstance(counts, dict) or
                any(not isinstance(key, str) or type(value) is not int or value < 0
                    for key, value in counts.items()) or
                type(row.get("source_nested_members")) is not int or
                row["source_nested_members"] < 0 or
                sum(counts.values()) != row["source_outer_members"] + row["source_nested_members"] or
                type(row.get("included_files")) is not int or
                row["included_files"] != sum(value for key, value in counts.items()
                                               if key.startswith("included-")) or
                type(row.get("duplicate_members")) is not int or
                row["duplicate_members"] != counts.get("duplicate-of", 0)):
            raise ValueError("Release archive inventory mismatch")
        assets = row.get("assets")
        if not isinstance(assets, list) or not assets:
            raise ValueError("Missing release asset")
        if record["run_label"] not in {"run-1", "run-2"}:
            raise ValueError("Invalid release run label")
        for number, asset in enumerate(assets, 1):
            expected_name = f"{model_slug}--{record['run_label'].replace('-', '')}--{run_id}.tar.gz"
            if len(assets) > 1:
                expected_name += f".part-{number:03d}"
            if (not isinstance(asset, dict) or
                    asset.get("filename") != expected_name or
                    asset["filename"] in seen_assets or
                    not isinstance(asset.get("sha256"), str) or
                    not SHA256.fullmatch(asset["sha256"]) or
                    type(asset.get("bytes")) is not int or
                    not 0 < asset["bytes"] <= MAX_RELEASE_ASSET_BYTES):
                raise ValueError("Invalid release asset file")
            seen_assets.add(asset["filename"])
        if sum(asset["bytes"] for asset in assets) != row["redacted_archive_bytes"]:
            raise ValueError("Release asset size mismatch")
        if len(assets) == 1 and assets[0]["sha256"] != row["redacted_archive_sha256"]:
            raise ValueError("Release asset digest mismatch")
    if seen_runs != set(by_id) or len(policies) != 1:
        raise ValueError("Release archive coverage or redaction policy mismatch")


def verify_all(root: Path = ROOT) -> int:
    records = load_results(root)
    for record in records:
        verify_run(record, root)
    verify_release_assets(records, root)
    return len(records)


if __name__ == "__main__":
    print(f"Verified scoring evidence for {verify_all()} runs")

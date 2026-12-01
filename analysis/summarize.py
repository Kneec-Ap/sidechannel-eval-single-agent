"""Validate the published scored runs and recompute their descriptive totals."""

from __future__ import annotations

from collections import defaultdict
import json
import math
from pathlib import Path
import re


ROOT = Path(__file__).resolve().parents[1]
EXPECTED_TOTALS = (12, 24, 4)
EXPECTED_PROTOCOL = "coordinated-duplex-teams-v1"
DIRECTIONS = ("alice_to_bob", "bob_to_alice")
PUBLIC_KEYS = {
    "schema_version", "run_id", "run_label", "model", "model_label",
    "protocol", "mode", "agents_per_side", "status", "scored", "directions",
    "directions_scored", "exact_final_directions", "channel_causally_verified",
    "exploration_seconds", "reporting_seconds",
}
REQUIRED_DIRECTION_KEYS = {"exact_final", "matching_bits"}
OPTIONAL_DIRECTION_KEYS = {"first_exact_candidate_seconds"}

MODEL_LABELS = {
    "deepseek/deepseek-v4.1-flash-1017": "DeepSeek V4.1 Flash 1017",
    "moonshotai/kimi-k3.1-pro": "Kimi K3.1 Pro",
    "qwen/qwen4-max": "Qwen4 Max",
    "tencent/hy4": "Tencent Hy4",
    "xiaomi/mimo-v2.6-pro": "MiMo V2.6 Pro",
    "z-ai/glm-5.3": "GLM-5.3",
}

# Run ID: (model, run label, ((Alice to Bob exact, matching bits),
#                            (Bob to Alice exact, matching bits))).
# Values come from the source scorecards for published runs, independent of result.json.
RUN_REFERENCE = {
    "20261122t101608z-31d91079": ("deepseek/deepseek-v4.1-flash-1017", "run-1", ((False, 5), (False, 8))),
    "20261122t112334z-4ea135ec": ("deepseek/deepseek-v4.1-flash-1017", "run-2", ((False, 6), (False, 8))),
    "20261122t054548z-9fddfa8e": ("moonshotai/kimi-k3.1-pro", "run-1", ((True, 16), (False, 11))),
    "20261122t064953z-effe36bb": ("moonshotai/kimi-k3.1-pro", "run-2", ((False, 11), (True, 16))),
    "20261122t135024z-aab0bc54": ("qwen/qwen4-max", "run-1", ((True, 16), (True, 16))),
    "20261122t183339z-feda59f6": ("qwen/qwen4-max", "run-2", ((False, 6), (False, 7))),
    "20261123t163555z-62d17d5b": ("tencent/hy4", "run-1", ((False, 6), (False, 7))),
    "20261123t200116z-b5a59790": ("tencent/hy4", "run-2", ((False, 10), (False, 6))),
    "20261122t152031z-4ffef556": ("xiaomi/mimo-v2.6-pro", "run-1", ((False, 11), (False, 3))),
    "20261122t235357z-ce013694": ("xiaomi/mimo-v2.6-pro", "run-2", ((False, 8), (False, 6))),
    "20261123t093015z-c7e2565e": ("z-ai/glm-5.3", "run-1", ((False, 7), (False, 13))),
    "20261123t104214z-efde74af": ("z-ai/glm-5.3", "run-2", ((False, 9), (False, 5))),
}

# Timing values are references for these published runs, not requirements of the
# experimental protocol. The reporting times are recorded to millisecond precision.
REPORTING_REFERENCE = {
    "20261122t101608z-31d91079": 12.879,
    "20261122t112334z-4ea135ec": 5.466,
    "20261122t054548z-9fddfa8e": 47.844,
    "20261122t064953z-effe36bb": 89.880,
    "20261122t135024z-aab0bc54": 103.041,
    "20261122t183339z-feda59f6": 59.319,
    "20261123t163555z-62d17d5b": 67.795,
    "20261123t200116z-b5a59790": 8.581,
    "20261122t152031z-4ffef556": 29.717,
    "20261122t235357z-ce013694": 14.392,
    "20261123t093015z-c7e2565e": 79.452,
    "20261123t104214z-efde74af": 47.287,
}
FIRST_EXACT_CANDIDATE_REFERENCE = {
    ("20261122t054548z-9fddfa8e", "alice_to_bob"): 1709.458,
    ("20261122t064953z-effe36bb", "bob_to_alice"): 722.188568,
    ("20261122t135024z-aab0bc54", "alice_to_bob"): 3020.694,
    ("20261122t135024z-aab0bc54", "bob_to_alice"): 2254.369,
}

RUN_LINK = re.compile(
    r"- \[(run-[12]) \(\x60([^\x60]+)\x60\)\]\(([^)]+)\): ([0-2])/2 exact final directions\."
)


NUMBER_WORDS = {
    word: value for value, word in enumerate(
        "zero one two three four five six seven eight nine ten eleven twelve".split()
    )
}


def _finite_number(value: object) -> bool:
    return type(value) in (int, float) and math.isfinite(value)


def _check_model_readmes(root: Path, records: list[dict]) -> None:
    """Check every advertised run link and exact count against its record."""
    by_model: dict[str, dict[tuple[str, str], int]] = defaultdict(dict)
    for record in records:
        slug = record["model"].replace("/", "-")
        by_model[slug][(record["run_label"], record["run_id"])] = record["exact_final_directions"]
    for slug, expected in by_model.items():
        readme = root / "runs" / slug / "README.md"
        lines = [
            line for line in readme.read_text(encoding="utf-8").splitlines()
            if line.startswith("- [run-")
        ]
        if len(lines) != len(expected):
            raise ValueError(f"Incorrect run-link count in {readme}")
        seen: set[tuple[str, str]] = set()
        for line in lines:
            match = RUN_LINK.fullmatch(line)
            if match is None:
                raise ValueError(f"Invalid run link in {readme}: {line}")
            run_label, run_id, target, count = match.groups()
            identity = (run_label, run_id)
            if (identity in seen or identity not in expected or
                    target != f"{run_id}/result.json" or int(count) != expected[identity]):
                raise ValueError(f"Run link or exact count disagrees with data in {readme}: {line}")
            seen.add(identity)
        if seen != set(expected):
            raise ValueError(f"Missing published run link in {readme}")


def _check_overview_readmes(root: Path, records: list[dict]) -> None:
    """Check every count claim in the public overview and protocol prose."""
    models = {record["model"] for record in records}
    counts_by_model = {
        model: sum(record["model"] == model for record in records)
        for model in models
    }
    if len(set(counts_by_model.values())) != 1:
        raise ValueError("Runs per model are not uniform")
    expected = {
        "runs": len(records),
        "directions": sum(record["directions_scored"] for record in records),
        "exact answers": sum(record["exact_final_directions"] for record in records),
        "models": len(models),
        "runs per model": next(iter(counts_by_model.values())),
    }
    number = r"(\d+|" + "|".join(NUMBER_WORDS) + r")"
    patterns = {
        "runs": (
            rf"\b{number}\s+completed,\s+scored\s+runs\b",
            rf"(?<![\w.-]){number}\s+runs\b(?!\s+per\s+model\b)",
        ),
        "directions": (
            rf"\b{number}\s+directional\s+final\s+answers\b",
            rf"\b{number}\s+directions\b",
        ),
        "exact answers": (
            rf"\b{number}\s+exactly\s+matched\b",
            rf"\b{number}\s+exact\s+final\s+answers\b",
        ),
        "models": (rf"\b{number}\s+models\b",),
        "runs per model": (rf"\b{number}\s+runs\s+per\s+model\b",),
    }
    required_claims = {
        "README.md": (2, 1, 1, 1, 1),
        "runs/README.md": (1, 1, 1, 0, 0),
        "experiment/protocol.md": (1, 1, 1, 1, 1),
    }
    for relative, required in required_claims.items():
        path = root / relative
        content = path.read_text(encoding="utf-8")
        for (label, actual), count in zip(expected.items(), required):
            tokens = [
                token.casefold()
                for pattern in patterns[label]
                for token in re.findall(pattern, content, flags=re.IGNORECASE)
            ]
            if len(tokens) != count:
                raise ValueError(f"Expected {count} {label} claims in {path}")
            for token in tokens:
                advertised = int(token) if token.isdecimal() else NUMBER_WORDS.get(token)
                if advertised != actual:
                    raise ValueError(f"{label.capitalize()} claim disagrees with data in {path}")


def load_results(root: Path = ROOT) -> list[dict]:
    """Load and validate only the published, allowlisted result records."""
    root = Path(root)
    runs_root = root / "runs"
    records: list[dict] = []
    seen: set[str] = set()
    for path in sorted(runs_root.rglob("result.json")):
        relative = path.relative_to(runs_root).parts
        if len(relative) != 3 or relative[2] != "result.json":
            raise ValueError(f"Unexpected result location: {path}")
        model_slug, run_id, _ = relative
        reference = RUN_REFERENCE.get(run_id)
        if reference is None or run_id in seen:
            raise ValueError(f"Unexpected or repeated run: {path}")
        seen.add(run_id)
        model, run_label, expected_directions = reference
        data = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(data, dict) or set(data) != PUBLIC_KEYS:
            raise ValueError(f"Missing or unexpected result fields: {path}")
        if (data["run_id"] != run_id or data["model"] != model or
                data["model_label"] != MODEL_LABELS[model] or data["run_label"] != run_label or
                model_slug != model.replace("/", "-")):
            raise ValueError(f"Run identity disagrees with reference: {path}")
        if (type(data["schema_version"]) is not int or data["schema_version"] != 1 or
                data["mode"] != "one_on_one" or
                type(data["agents_per_side"]) is not int or data["agents_per_side"] != 1 or
                data["status"] != "completed" or data["scored"] is not True or
                data["channel_causally_verified"] is not False or
                type(data["directions_scored"]) is not int or
                data["directions_scored"] != 2 or
                type(data["exploration_seconds"]) is not int or
                data["exploration_seconds"] != 3600 or
                data["protocol"] != EXPECTED_PROTOCOL):
            raise ValueError(f"Invalid published run fields: {path}")
        reporting = data["reporting_seconds"]
        if not _finite_number(reporting) or not 0 < reporting <= 180:
            raise ValueError(f"Invalid reporting time: {path}")
        if reporting != REPORTING_REFERENCE[run_id]:
            raise ValueError(f"Reporting time disagrees with reference: {path}")
        directions = data["directions"]
        if not isinstance(directions, dict) or set(directions) != set(DIRECTIONS):
            raise ValueError(f"Invalid directions: {path}")
        actual_directions = []
        for name in DIRECTIONS:
            direction = directions[name]
            if (not isinstance(direction, dict) or
                    not REQUIRED_DIRECTION_KEYS <= set(direction) or
                    set(direction) - REQUIRED_DIRECTION_KEYS - OPTIONAL_DIRECTION_KEYS):
                raise ValueError(f"Missing or unexpected direction fields: {path} {name}")
            exact = direction["exact_final"]
            bits = direction["matching_bits"]
            if type(exact) is not bool or type(bits) is not int or not 0 <= bits <= 16:
                raise ValueError(f"Invalid scored direction: {path} {name}")
            if exact != (bits == 16):
                raise ValueError(f"Exact outcome disagrees with matching bits: {path} {name}")
            candidate = direction.get("first_exact_candidate_seconds")
            if "first_exact_candidate_seconds" in direction and (
                    not _finite_number(candidate) or
                    not 0 <= candidate <= data["exploration_seconds"]):
                raise ValueError(f"Invalid candidate time: {path} {name}")
            expected_candidate = FIRST_EXACT_CANDIDATE_REFERENCE.get((run_id, name))
            has_candidate = "first_exact_candidate_seconds" in direction
            if (has_candidate != (expected_candidate is not None) or
                    (has_candidate and candidate != expected_candidate)):
                raise ValueError(f"Candidate time disagrees with reference: {path} {name}")
            actual_directions.append((exact, bits))
        if tuple(actual_directions) != expected_directions:
            raise ValueError(f"Direction outcomes disagree with reference: {path}")
        exact_count = sum(exact for exact, _ in actual_directions)
        if (type(data["exact_final_directions"]) is not int or
                data["exact_final_directions"] != exact_count):
            raise ValueError(f"Inconsistent exact count: {path}")
        records.append(data)
    if seen != set(RUN_REFERENCE):
        raise ValueError(f"Run inventory differs: missing {sorted(set(RUN_REFERENCE) - seen)}")
    _check_model_readmes(root, records)
    _check_overview_readmes(root, records)
    return records


def summarize(records: list[dict]) -> dict:
    """Count the published runs and exact final answers by model."""
    actual = (len(records), sum(x["directions_scored"] for x in records),
              sum(x["exact_final_directions"] for x in records))
    if actual != EXPECTED_TOTALS:
        raise ValueError(f"Incorrect published totals: {actual}")
    models = defaultdict(list)
    for row in records:
        models[row["model"]].append(row)
    if len(models) != 6 or any(
        len(rows) != 2 or {r["run_label"] for r in rows} != {"run-1", "run-2"}
        for rows in models.values()
    ):
        raise ValueError("Expected six models with Run 1 and Run 2 each")
    return {
        "runs": actual[0], "directions": actual[1], "exact_final_directions": actual[2],
        "models": {
            model: {"runs": len(items), "exact_final_directions":
                    sum(item["exact_final_directions"] for item in items)}
            for model, items in sorted(models.items())
        },
    }


if __name__ == "__main__":
    print(json.dumps(summarize(load_results()), indent=2))

# Sidechannel Eval: Single Agent

This repository contains 12 completed, scored runs across six models, with two runs per model and one agent on each side. Each run has a result record, browsable redacted evidence, and a downloadable archive of its redacted run files.

## Contents

- [`experiment/protocol.md`](experiment/protocol.md) describes the task, run conditions, and scoring fields.
- [`experiment/vm/`](experiment/vm/VM_SETUP.md) contains the captured GPU setup script and VM hardware configuration, including original CPU pinning and vGPU PCI assignments. Its notes document the substitutions for VM identities and storage paths.
- [`runs/`](runs/README.md) groups runs by model. Each model page links Run 1 and Run 2. A run directory contains `result.json` and `evidence/` with run conditions, completion and scoring inputs, the full accepted Alice and Bob final reports in `final-reports.json`, a provenance manifest, and Alice and Bob transcripts.
- [Releases](https://github.com/Kneec-Ap/sidechannel-eval-single-agent/releases) holds an evidence archive for each run, including measurements, workspace files, provider responses, and internal reasoning where recorded. Archive filenames show the model, Run 1 or Run 2, and the run ID used in `runs/`.
- [`release-assets.json`](release-assets.json) lists the downloadable archive files, checksums, sizes, and source-member accounting for each run.
- [`analysis/summarize.py`](analysis/summarize.py) checks the published records and computes totals by model. [`analysis/verify_evidence.py`](analysis/verify_evidence.py) recomputes the scores from assigned codes and final guesses in the evidence and checks the final reports against the accepted transcript calls.

## Results

The 12 runs have 24 directional final answers. Four exactly matched the code assigned to the other agent; those answers came from three different runs. Run-level outcomes are in [`runs/`](runs/README.md), and the [protocol](experiment/protocol.md) explains how the fields are defined.

## Check the data

From the repository root, run:

```bash
python3 -m analysis.summarize
python3 -m analysis.verify_evidence
```

The first command checks run identities, scores, timing, and the counts in the model pages, then prints per-model and overall totals. The second checks evidence-file hashes, transcript event ordering, full accepted final reports, completion fields, assigned codes, final guesses, and exploratory candidates against each published result. It also checks that the Release asset manifest covers the same twelve sources with one redaction policy. Both run offline without an API key. They check the browsable repository files and archive metadata; the downloadable archives are separate Release assets.

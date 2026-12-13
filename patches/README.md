# Camera patch series

The source base is [elegooofficial/CentauriCarbon2 at 5a2ea7f](https://github.com/elegooofficial/CentauriCarbon2/tree/5a2ea7fc03e707552701b1a69f463699cbd39230). The camera changes date from 10 December 2026. This review export was prepared on 12 December 2026. ELEGOO copyright notices and [GPLv3](../LICENSE) apply. Read [provenance](../docs/provenance.md) before distribution.

Use [prepare.py](../scripts/prepare.py) from a checkout of this repository. It creates a new export, masks vendor defaults, substitutes a stub for an unused credential-bearing example, repairs four library links and applies each patch after a dry run. The patches target that sanitized baseline. Applying them to raw vendor sources can fail or retain private values.

| Order | Source checkpoint | Changes |
| --- | --- | --- |
| [01](01-camera-720p.patch) | Pre-V4 archive and checkpoint 16 | Capture, streaming, synchronization, IPC, closing frame and low-memory local encoder work |
| [02](02-queue.patch) | Pre-integration archive | Queue, manifest, build inputs, controller and header preparation |
| [03](03-integration.patch) | V4 immediately before V4.1 | Explicit submission, monitoring and hard-linked frame protection |
| [04](04-auto-offload.patch) | Recovered V4.1 tree | Release the JPEG lock before queueing after successful finalization. Retain the explicit command. |
| [05](05-review.patch) | Review-only change | Reject external inference before acquiring or sending a frame with blank credentials |
| [06](06-storage.patch) | V4.2 alpha 1, 13 December 2026 | Capture reserve, backup receipt and bounded FIFO frame reclamation in audit mode by default |

## Inspect an intermediate state

`--through 0` stops after preparation. Values 1 to 6 stop after the corresponding patch. Use a fresh output directory for each comparison. Only the complete review series is intended for the build script.

The [16 historical patches](history/) are an alternative to **01 only**. They record intermediate work including changes superseded later. The files are incremental. Do not combine them with 01. To compare the two paths from the repository root, use a separate Linux temporary directory.

```sh
set -eu
tools=$PWD
work=$(mktemp -d)
python3 -B scripts/prepare.py "$UPSTREAM" "$work/steps" --through 0
python3 -B scripts/prepare.py "$UPSTREAM" "$work/aggregate" --through 1
for p in "$tools"/patches/history/*.patch; do
    (cd "$work/steps" && git apply --check "$p" && git apply --whitespace=nowarn "$p")
done
diff -qr "$work/steps/elegoo/extras/ai_camera" "$work/aggregate/elegoo/extras/ai_camera"
```

The two recovered [Python integration scripts](../scripts/history/) can replace **03 only** for historical analysis. Run `integrate-camera-v4.py` followed by `integrate-frame-protection.py`, each with the path of a disposable `--through 2` export as its only argument. Each creates a private source backup inside that export. Never apply the scripts to a deployed tree. The normal preparation flow applies 03 directly.

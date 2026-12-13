# Validation record

## V4.2 alpha 1 · 13 December 2026

**38 tests passed, zero skipped. Hardware validation is pending CC2 Control.** Both CI jobs ran on Ubuntu 24.04. All six patches applied, and the camera and helper cross-built as 32-bit ARM EABI5 executables. Neither executable was installed on a printer.

| Offline suite | Result | Coverage |
| --- | --- | --- |
| [Storage policy](../tests/test_storage_policy.py) | 4 passed | Space thresholds, reserve calculations, inode pressure and filesystem query failure |
| [Helper and queue](../tests/test_helper.py) | 17 passed | Backup receipts, notification requirements, FIFO order, hard links, interrupted removal, lock contention, upload recovery and a synthetic FFmpeg round trip |
| [Worker](../tests/test_worker.py) | 17 passed | Candidate reuse, lost upload responses, backup integrity, archive validation and real synthetic media encoding |

These are offline simulations and builds. They do not establish controller behavior when a capture is refused, hard-link accounting on the actual device, recovery from real power loss, long-print reliability, rollback or firmware compatibility. Keep storage maintenance in audit mode and review the [job identity limitation](storage.md#known-risk-when-a-job-name-is-reused).

## V4.1 historical offline review on 12 December 2026

**25 tests passed, zero skipped** in the complete run. The native tests used Ubuntu 24.04 under WSL, Python 3.12.3, a host GCC 13 C++ compiler, OpenSSL 3 development files and FFmpeg/ffprobe 5.1.9 from the locally available worker environment. The test device was a temporary directory. No SSH session, camera executable or real print was started.

| Check | Result and boundary |
| --- | --- |
| [Worker suite](../tests/test_worker.py) | 14 passed. Covers configuration and IDs, malformed archives, size limits, numeric order, hold behavior, media metadata, upload confirmation and preservation on upload failure. Also passed in a local worker 1.3 container with networking disabled and the review code mounted read-only. |
| [Native queue and helper suite](../tests/test_helper.py) | 11 passed. Ten cases exercise the filesystem protocol, including duplicate jobs, missing images, failed staging, corrupted manifests, state checks, command rejection, tar, monotonic progress, retry, notifications, conflicting outputs and upload integrity. The eleventh connects the worker and native helper locally. |
| Integrated media path | Synthetic colored JPEGs went through enqueue, claim, tar, FFmpeg, ffprobe, upload, SHA-256 comparison and notification. Both MP4 copies were byte-identical. Two image frames plus 90 closing frames produced 92 decoded H.264 frames at 1280 × 720, 30 fps, yuv420p. The separate worker suite also covered a missing optional closing frame. |
| Source comparison | Applied and reversed the five patches in a fresh export. The 16 incremental patches reproduce 01. The historical integration scripts reproduce 03. The prepared camera tree matched the recovered snapshot with the documented review changes. |
| Cross-build | Camera and helper linked as 32-bit ARM EABI5 binaries. No RPATH or RUNPATH entries. GCC emitted compatibility notes about parameter passing changes in GCC 7.1. Local binaries were never deployed. |
| Configuration | Compose accepted the example with a reserved placeholder host. No Compose service started. The release image was not rebuilt from current package repositories. |

Reproduce using the [Linux instructions](installation.md#build-on-linux). If `CC2_SOURCE` is unset, the native suite skips. Missing media tools skip media cases. Inspect the final skip count.

## Historical evidence and compatibility

| Environment | What the record supports | What it leaves open |
| --- | --- | --- |
| ELEGOO source commit `5a2ea7f` | Exact comparison and build input | No assertion that this equals any installed binary |
| Community Firmware, temporary V4.1 on 10 December 2026 | Prior logs show a closed capture, a final frame, automatic enqueue, composition events and one completed 2,130,975-byte MP4 with worker 1.3. The observed system banner included `01.02.12.01`. | The banner does not determine the full Community Firmware release. One observed run cannot establish sustained frame rate or reliability. |
| Earlier temporary builds | A V2 memory exhaustion event motivated offload. Slicer and Matrix live view were reported working with V4. The restricted helper rejected an unsupported operation. | Intermittent H.264 acquisition and RTC/uplink warnings still need investigation. No full matrix of cameras, clients or modes. |
| Official `02.02.00.03` after update | The last report indicated unavailable SSH access. The current device was not queried. | No validated installation, compatibility or rollback. The historical setup depends on existing maintenance access. |
| Other firmware, other printers, other camera modules | No supporting device evidence | Untested |

Historical ARM camera SHA-256 was `531a192bed9b93e85e10993d6b2f33a771034ea1bc747a73ce12ff10b53b09a8`. The review camera built locally with SHA-256 `af286f03d78de9aa41482a421435f7ed403d253fcd8cc1c793162b69a5c2805b`. This is a changed build. The helper matched the historical SHA-256 `afaca6761d62293d4c1648f02e997cc5bf60c5394b87e7f06bb9213fb6cf2ccd`. Build paths and toolchain differences can change hashes. No executables are distributed.

## Open tests before a stable release

- Verify host-key pinning and forced-command enforcement on a specific lab firmware. Test interrupted uploads, power loss and a PC that stays offline across a print. The native tests simulate state transitions without an SSH transport.
- Measure USB negotiation, sustained frame rate, memory and disk usage, simultaneous clients and long prints. Exercise incomplete and cancelled captures.
- Test stop, restart, return to the original service and full uninstallation. Persistent installation is outside the current validation scope.
- Review logging, unauthenticated MJPEG and third-party RTC behavior. External AI detection is deliberately disabled in the review build. RTSP code is outside the active camera target.
- Confirm retention and manual recovery for name collisions or missing notifications. Automatic Windows export from a proposed worker 1.4 was never applied.

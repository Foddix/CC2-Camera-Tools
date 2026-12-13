# CC2 Camera Tools

**CC2 TimeLapse Offload V4.2 · Alpha 1 · ELEGOO Centauri Carbon 2**

> [!WARNING]
> **Unstable pre-release.** Use V4.2 for offline evaluation only while hardware validation is pending. Keep the default `audit` mode. The optional `safe` setting can permanently delete JPEGs. Read the [storage risks](docs/storage.md#known-risk-when-a-job-name-is-reused) before testing.

The camera service captures JPEGs on the printer. A Linux worker picks them up, encodes the MP4 on another machine and returns a verified copy. V4.1 queues a completed capture automatically, even when the printer never sends `composite_video`. The project also includes the 720p live-view changes that preceded offload.

**V4.2 adds storage management.** The camera and helper check available space before writing. The worker can recover interrupted uploads and confirm an MP4 backup. By default the maintenance pass counts eligible JPEGs without deleting them.

## Printer prerequisites

The only printer setup documented here requires [Centauri Carbon 2 Community Firmware](https://github.com/Neme77/centauri-carbon-2-community) with **CC2 Control installed and SSH access enabled**. The firmware provides SSH access. A CC2 Control web panel update alone cannot add it to stock ELEGOO firmware.

- **Installation** requires administrator access to run the modified camera service and install the [offload helper](docs/installation.md#experimental-device-setup) on the printer.
- **Time-lapse offload** requires the [Linux worker](worker/README.md) to reach the printer over SSH. It uses a dedicated key restricted to the helper to fetch JPEGs and return the finished MP4. The worker must verify the printer's SSH host key.

Stock ELEGOO firmware, including `02.02.00.03`, is unsupported for deployment. You can [build and test offline](#start-offline) without a printer, CC2 Control or SSH access.

**Validation, 13 December 2026.** All 38 offline tests passed and the ARM camera and helper built successfully. No V4.2 print has been validated on hardware. The release includes source code only.

## What to review first

| Component | Purpose | Evidence |
| --- | --- | --- |
| [Camera patches](patches/README.md) | Request 1280 × 720 at 30 fps, improve UVC buffers, MJPEG clients, IPC and shutdown | Source comparison and ARM cross-build. Sustained frame rate remains unverified. |
| [Queue and helper](docs/protocol.md) | Protect captured JPEGs with hard links, track progress, verify uploads and avoid overwrites | Native tests with temporary files and a simulated command channel |
| [Worker](worker/README.md) | Transfer JPEGs, encode H.264, hold the closing image for three seconds, check output and keep a local copy | Offline tests with real FFmpeg and ffprobe on synthetic frames |
| [Deployment and rollback](docs/installation.md) | Reconstruct the Linux build and review a temporary device setup | Historical device procedure. No persistent deployment validated. |

The full [test record and firmware matrix](docs/validation.md) separates historical observations, results from this checkout and open questions. See the [file-by-file comparison](docs/camera-changes.md) and [change history](CHANGELOG.md) for lower-level details.

## Start offline

Run from the root of this repository on Linux, including Ubuntu under WSL. The first command needs Python 3.11 or newer. The media case skips if FFmpeg or ffprobe is absent.

```sh
python3 -B -m unittest discover -s tests -p test_worker.py -v
```

For the complete source review use Python 3.12, Git, a C++11 compiler, OpenSSL development headers, tar, FFmpeg with libx264 and ffprobe. Supply a local clone of [ELEGOO CentauriCarbon2](https://github.com/elegooofficial/CentauriCarbon2) containing the pinned revision. The preparation step reads Git objects, so uncommitted changes in the clone are ignored.

```sh
work=$(mktemp -d)
python3 -B scripts/prepare.py "$UPSTREAM" "$work/src"
CC2_SOURCE="$work/src" python3 -B -m unittest discover -s tests -v
```

See [build prerequisites](docs/installation.md#build-on-linux) for the ARM toolchain and exact commands. Never put an upstream export, a compiled artifact, keys, logs or captured media in this repository.

## Limits that matter

- Keep MJPEG on a trusted network. The listener has no authentication. Device logs can disclose requests, names and identifiers.
- Use one worker and a unique data directory per printer and queue. After a queue reset, start with a fresh directory. Jobs, MP4s and host files may accumulate. There is no automatic on-printer encoding fallback.
- The review build blanks upstream credential defaults and declines the external AI detection request. RTC and cloud features need separate review.
- A successful build establishes link compatibility against the pinned libraries. It cannot certify a printer firmware or recover a device.

## Source and collaboration

This is an independent project. The camera patches and helper are supplied under [GPL version 3](LICENSE). The independent worker, documentation and example configurations have separate terms. Check the [license scope and attribution](docs/provenance.md#rights-and-obligations) before reuse.

Use the [issue and pull request workflow](CONTRIBUTING.md) for contributions and ChatGPT reviews. Anyone can read public issues, commit metadata and pull requests. Share only synthetic examples and remove device identifiers.

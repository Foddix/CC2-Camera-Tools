# Changelog

## 2026-12-13 · V4.2 storage management (v4.2.0-alpha.1)

- Add a projected free-space and inode guard for JPEG acquisition and MP4 uploads.
- Require completed state, notification and a durable worker backup receipt before reclaiming old JPEGs.
- Count eligible JPEGs in audit mode by default. Optional cleanup processes older captures first.
- Retain MP4s, pending and failed jobs, and queue metadata. Reuse an existing MP4 on interrupted uploads after a matching hash and size check.
- Passed 38 offline tests and built both ARM targets. Hardware validation is pending CC2 Control.
- Keep cleanup disabled. Reusing job names after a queue reset can select a stale local MP4. See the [storage guide](docs/storage.md).

## 2026-12-12 · V4.1 experimental source release

- Recovered the 16 earlier camera checkpoints and the pre-V4, pre-integration, V4 and V4.1 source states. Preserved patch order and restored the ELEGOO header.
- Added a pinned preparation tool, a portable ARM build, a source comparison, protocol and deployment guides, tests and review templates.
- Scrubbed vendor defaults, excluded the credential-bearing sample, disabled external detection with empty credentials and removed the worker's fixed network destination.
- Retained worker 1.3 behavior with explicit destination and job validation, fewer details in logs and startup I/O deferred until execution. Added an example Compose configuration.
- Verified offline only. See [test details](docs/validation.md).

## 2026-12-10 · V4.1 and worker 1.3

- Added automatic submission after closing a complete capture. The observed firmware did not consistently request explicit composition.
- Released the JPEG mutex before queue work. Kept manual composition compatible with an existing job.
- Observed a completed print in temporary staging. The proposed worker 1.4 automatic Windows export was never applied.

## 2026-12-10 · V4

- Moved composition to a separate host. Added the filesystem queue, hard-linked capture protection, the restricted command helper, transfer verification and event polling.

## Earlier 720p work

- Updated UVC handling, buffering, client lifecycle, stream parameters, local IPC, capture finalization and the low-memory local encoder. See [historical patches](patches/history/) for the intermediate steps.

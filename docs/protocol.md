# Offload architecture and protocol

The service, the helper and the worker have separate lifetimes. Only the worker should initiate a network connection for offload. The camera and helper communicate through files on the printer.

```mermaid
sequenceDiagram
    participant C as Camera service
    participant Q as Printer queue
    participant H as Forced SSH helper
    participant W as Linux worker
    C->>Q: Close capture and publish pending job
    W->>H: list, claim
    H->>Q: Switch to processing
    W->>H: fetch
    H-->>W: TAR of linked JPEGs
    W->>W: Encode, probe and save local MP4
    W->>H: upload with length and SHA-256
    H->>H: Verify bytes and publish without overwrite
    H->>Q: Write result, progress and completed state
    H-->>W: Confirm digest and size
    C->>Q: Poll and mark notification after sending
```

## Printer storage

The capture directory under `/opt/usr/picture/` closes before queueing. The camera creates a private staging directory under `/opt/usr/cc2-timelapse-queue/`. It links numbered JPEGs and optional `final.jpeg` into `frames/`, writes a version 1 `job.json`, `state` and `progress`, syncs and renames the directory. Inputs and queue must share a filesystem. Hard links protect against unlinking the original names, never against writes to the same inode.

A job ID is the lowercase 64-digit SHA-256 of the capture directory name. A duplicate submission reads the existing job. It does not compare the image contents. Keep capture names unique. Invalid metadata, wrong permissions, a conflicting MP4 or a full filesystem can prevent submission. Confirm the job exists even after a successful stop response.

## Helper interface

[main.cpp](../helper/main.cpp) reads the original command provided by a restricted SSH server. It accepts a maximum of 256 bytes, splits on whitespace and dispatches a fixed command set. It uses a nonblocking file lock per invocation. Errors go to stderr with nonzero status. Successful output is JSON except for `fetch`.

| Request | Effect |
| --- | --- |
| `list` | Return valid unnotified records ordered by ID. This order does not encode creation time. |
| `status ID` | Read a job by ID even after notification (V4.2). |
| `recover_upload ID BYTES SHA256` | Verify an existing matching MP4 and finish interrupted metadata publication without a second copy (V4.2). |
| `ack_backup ID BYTES SHA256` | Persist a matching completed-result receipt (V4.2). |
| `claim ID` | Move pending to processing, or return an existing processing record. |
| `fetch ID` | Stream an uncompressed tar from the protected frame directory of a processing job. |
| `progress ID PERCENT` | Record a finite value between 0 and 100 without decreasing the current value. |
| `upload ID BYTES SHA256` | Read stdin, verify size and hash, publish an MP4 for a processing job or verify a matching replay. |
| `retry ID` | Reset an interrupted processing job to pending. A terminal failure cannot be retried this way. |
| `fail ID` | Mark a processing job failed. The worker normally retries interrupted jobs itself. |

The claim response includes the ID, video name, state, dimensions, fps, progress, final-frame flag, hold duration, output size, hash and error. The helper limits uploads to 1 GiB. It writes and syncs a temporary file in `/opt/usr/video/` and links it at the intended name. If that path exists, a replay must match both byte length and digest. The helper then writes `result.json`, progress 100 and finally `completed`. Hash verification checks transfer integrity. Media validation happens on the worker.

The published MP4 has mode `0644`. Anyone able to traverse the video directory can potentially read it. The private queue permissions do not extend to the published video.

## Recovery limits

- A worker uses a local lock and reports 5, 20, 30, 75 and 85 percent on a best-effort basis. Polling is every five seconds when idle. Retrying a failed attempt takes at least 60 seconds in the same process. Restarting clears the retry timer. A second host can claim an in-progress job.
- V4.2 reuses a durable, matching local candidate after interrupted upload; earlier failures can still require download and encoding. An existing, different MP4 blocks publication. Reconcile the printer copy with the local hash before any manual recovery.
- The camera emits composition events on its own polling cycle. Terminal jobs get a `notified` marker after the event is accepted by a socket. A missing event, duplicate event or lost acknowledgement is possible. `list` hides notified jobs.
- V4.2 adds reserve checks and opt-in receipt-gated printer JPEG retention; see [storage policy](storage.md). Host storage remains unbounded. Preserve the output, original frames and metadata until an operator has verified both copies. See [worker behavior](../worker/README.md) and [camera edge cases](camera-changes.md).

# V4.2 storage management (alpha 1)

This pre-release is for offline evaluation. The [offline suite and ARM builds](validation.md) passed. Hardware validation is pending CC2 Control. Leave `CC2_STORAGE_MODE` unset for audit mode.

## Known risk when a job name is reused

The job ID comes from the capture directory name. If a queue is recreated or a worker switches printers, the same name can identify different frames. A previously saved MP4 can match its own local hash and be uploaded for the wrong capture. In `safe` mode a matching receipt and notification could then allow deletion of the new JPEGs.

Use unique capture names and a separate worker data directory for each printer. After resetting or restoring the queue, preserve the old data and start with an empty worker directory. Keep cleanup in audit mode. Audit prevents deletion by the maintenance pass, but cannot prevent reuse of a stale video.

## Policy

- Audit mode counts candidates without unlinking frames. The free-space write guard remains active.
- The experimental `CC2_STORAGE_MODE=safe` setting enables deletion. The camera considers the oldest eligible manifest modification time first. A pass handles up to 128 queue JPEGs and may also remove each corresponding original link. It runs at most once per minute while capture is inactive.
- A pass starts at 80% effective usage or when free space or available inodes run low. The target is 70% usage. Effective usage includes blocks unavailable to the process.
- The reserve is 10% of capacity clamped to 64–256 MiB. The camera budgets a further 16 MiB for capture. Projected writes must also leave at least 10% free. A failed filesystem query blocks the write.
- The camera checks the picture and queue filesystems. The helper checks the video filesystem before upload. A failed check can prevent capture or upload even in audit mode. The controller's reaction to a refused capture is unverified.
- Maintenance skips active, pending and failed captures. It leaves MP4s, metadata and unknown files in place. If no eligible frames exist, low space can continue to block new captures.
- The original JPEG must share the queued file's device and inode for both links to be removed. A newer modification time than the manifest protects both links. The camera and helper share a lock. Other processes must leave these directories untouched during maintenance.

## Backup protocol

The worker records the local MP4's size and SHA-256 in a candidate manifest before the first upload. If publication stops after the MP4 appears on the printer, `recover_upload ID BYTES SHA256` can verify an existing matching file and finish writing metadata. This avoids encoding or transferring a second copy. Recovery still requires space for metadata. A conflicting file blocks publication.

After confirming the upload, the worker rechecks the local bytes, syncs the backup and result, and sends `ack_backup ID BYTES SHA256`. The helper checks the completed record and stores the receipt. The worker retries lost receipts and can request `status ID` after a lost response, even for notified jobs.

Reclamation requires both a matching receipt and a notification marker. The receipt only records the backup at acknowledgement time. The camera does not rehash the printer MP4 or verify that the host backup still exists when it removes frames.

Use matching V4.2 components for offline testing. An older worker cannot authorize cleanup. A V4.2 worker can process jobs with a V4.1 helper but must defer receipts. Keep raw diagnostic data out of issues.

## Validation gates

Run the offline suites from a clean prepared source, including the new receipt/GC tests. Build ARM and test storage pressure with synthetic data on an isolated compatible device. Verify controller response when capture is refused, hard-link accounting, power-loss behavior and the lock against concurrent fetch/upload. Test long prints with the PC offline. Do not enable safe mode on a production printer until these pass. Official 02.02.00.03 remains unvalidated.

Future work includes unique capture identities, handling stale partial transfers, bounded downloads, durable retry state and configurable thresholds. Do not delete videos using the current queue contract.

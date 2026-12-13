# CC2 TimeLapse Offload worker (V4.2 alpha 1)

> [!WARNING]
> Use a separate data directory for each printer and start fresh after a queue reset. Reusing a job name can cause an old video to be uploaded for a new capture. Keep the camera in audit mode. See [storage risks](../docs/storage.md#known-risk-when-a-job-name-is-reused).

This Linux process polls the printer queue, converts JPEGs to an MP4 on the host and uploads the result through the matching helper. **Starting it changes remote job state and can write video files to the printer.** The offline tests below use temporary directories and synthetic data.

## Offline check

Use Python 3.11 or newer on Linux. From the repository root, run

```sh
python3 -B -m unittest discover -s tests -p test_worker.py -v
```

The optional media test needs FFmpeg with libx264 and ffprobe on `PATH`. It checks 92 output frames both with a supplied parked frame and with a repeated last frame. All other tests work without these programs. No host configuration, keys or Docker daemon are needed.

## Deployment example

The example uses Docker Compose v2 with Linux containers. The Dockerfile installs Python 3.12, OpenSSH client, FFmpeg and ffprobe. The worker uses only the Python standard library. The base image and Debian package versions can change between builds. Review each new build before deployment.

1. Prepare a printer with a compatible queue and the matching helper. Require a dedicated SSH key restricted to that helper. The worker connects as `root` on the default SSH port with strict host-key checking. Never give it a general-purpose login key.
2. On the host, use a private Linux filesystem with hard links and advisory file locks. Run the following from the repository root on a fresh checkout.

   ```sh
   cd worker
   mkdir -m 700 keys data
   cp -n .env.example .env
   ```

3. In `.env`, set `CC2_PRINTER_HOST` to a hostname or unscoped IP address reachable from the container. Omit protocols, usernames, ports and brackets. There is no default. An exported shell variable can override the file.
4. Put the dedicated private key in `keys/id_ed25519` and an independently verified, matching SSH host key in `keys/known_hosts`. Use a key that works in batch mode. The container runs as UID and GID 1000. Ensure it can read both files, traverse both directories and write to `data/`. Keep the private key readable only by its owner with mode `0600`. Keep all three local paths out of Git and backups shared with other users.
5. The following commands validate the Compose configuration and build the image without starting the worker. Building may download dependencies.

   ```sh
   docker compose config --quiet
   docker compose build
   ```

6. After reviewing compatibility and backups, start one worker per printer with `docker compose up -d`. Check `docker compose logs --tail 50 worker` locally. Treat runtime logs, filenames, JSON, frames and videos as private.

## Queue and storage

- While idle the worker requests `list` every 5 seconds. It processes `pending` and `processing` jobs serially, retries interrupted jobs after 60 seconds and uses a lock file under `/data`. Separate data roots do not share that lock.
- `claim` must return the same 64-character lowercase hex ID. `fetch` streams an uncompressed tar. The worker accepts numeric JPEG files and an optional `final.jpeg`, sorts by numeric stem and builds a hard-linked sequence.
- Each numeric JPEG contributes one frame. A supplied final JPEG adds one frame and 89 repeats. If the manifest declares no final image and the image is absent, the last numeric JPEG gets 90 additional frames. A promised but missing final image interrupts the job.
- FFmpeg writes 1280 × 720 H.264 Baseline level 3.1 at 30 fps with `yuv420p`, CRF 18 and fast start. ffprobe verifies codec, dimensions, average frame rate, pixel format and decoded frame count. The MP4 is copied locally before `upload`. The response must confirm completion, byte count and SHA-256. Progress updates are best effort.
- Limits are 8 MiB per JPEG, 6 GiB per tar and extracted total, and 1 GiB per MP4. The archive size check runs **after download**. Keep extra disk space for temporary files, retained frames and two video copies. Monitor usage or impose a filesystem quota.
- `data/processing/<id>/` retains frames, sequence and metadata. `data/completed/<id>/video.mp4` alone does not prove a successful upload. Check `result.json` and the remote state too. The worker sends a verified backup receipt; the camera may reclaim only eligible JPEGs in explicitly enabled safe mode. A durable candidate allows retries without re-encoding. There is no automatic local cleanup.

## Stop, remove or roll back

From `worker/`, use `docker compose stop` to pause or `docker compose down` to remove the container and its Compose network. Bind-mounted data, keys and configuration stay on the host. A job interrupted during upload can require reconciliation. Check both the queue and local results before retrying.

For rollback, stop the worker, preserve the current data and configuration, and restore the previous worker image and matching helper protocol before restarting. For permanent removal, revoke the dedicated helper key on the printer through the approved maintenance procedure and archive or remove local materials according to your retention needs.

## Review changes

V4.2 retains the V4.1 encoding settings and extends the [protocol](../docs/protocol.md) with backup receipts, status queries and recovery of interrupted uploads. The Docker build context includes only the worker script and Dockerfile. Validate the container, SSH restrictions and device integration separately before use.

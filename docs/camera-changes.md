# Camera service changes against ELEGOO

The comparison uses [ELEGOO CentauriCarbon2 at `5a2ea7f`](https://github.com/elegooofficial/CentauriCarbon2/tree/5a2ea7fc03e707552701b1a69f463699cbd39230/elegoo/extras/ai_camera).
All paths below are relative to `elegoo/extras/ai_camera/` unless stated otherwise.
The recovered working tree changed **26 tracked files** (+985 lines, −358 lines,
including formatting) and added **two queue files**. These counts precede
sanitization and exclude the four build links described below.

This is a source review. It describes the recovered implementation and its
limits. The upstream commit identifies the comparison base. Matching a
specific installed firmware build requires separate evidence.

## What happens at the end of a print

1. The printer sends `time_lapse` commands over the local Unix socket.
   The service writes numbered JPEGs to a temporary directory. On a
   complete run, it tries to capture a fresh closing frame, then renames
   the directory.
2. V4.1 automatically queues a successfully closed directory. An explicit
   `composite_video` request can submit the same directory again. Both
   paths use the same job identifier. The original handler performed
   synchronous encoding through a temporary symlink and removed the
   picture directory afterward. The new handler leaves encoding to a
   separate worker.
3. The worker can pick up the published job and report progress through
   the queue. The camera service polls every five seconds and sends
   composition events to connected printer clients.

**A successful stop confirms directory closure.** Automatic submission
can still fail and only produce a log entry. A successful explicit request
can refer to an existing job. Check the job state and the resulting MP4
before treating either response as proof of completion.

## File inventory

### Startup, control and IPC

| Files | Changes |
| --- | --- |
| `CMakeLists.txt` | Adds the offload include directory and compiles `offload_queue.cpp` into `ai_camera`. The library list is unchanged. |
| `main.cpp` | The signal handler sets a `sig_atomic_t` flag. The event loop handles shutdown and normal exit runs cleanup. |
| `module/base/camera_base.h` | Adds a readiness query that defaults to false. The response callback now returns whether sending succeeded. |
| `module/control.cpp`, `module/control.h` | Starts with the camera absent. Serializes startup, shutdown and command dispatch. The existing 500 ms device check also checks the shutdown flag. Startup attempts are spaced at least five seconds apart. Presence is announced once MJPEG opens. The socket server stops before camera teardown. |
| `module/comm/server_socket.cpp`, `module/comm/server_socket.h` | Buffers fragmented and coalesced messages per connection, splitting at ETX (`0x03`) with a 256 KiB message limit. Removes the accept delay, handles transient failures, synchronizes client updates, replays presence on reconnect and joins both server threads on stop. A short or failed nonblocking send shuts down that connection. Broadcast succeeds if at least one client accepts the full message. |

### Capture and buffering

| Files | Changes |
| --- | --- |
| `module/camera/uvc_config_info.h` | Raises the requested camera mode from 640 × 360 at 20 fps to 1280 × 720 at 30 fps. The time-lapse playback setting remains 30 fps. |
| `module/camera/uvc_camera_without_uart.cpp`, `module/camera/uvc_camera_without_uart.h` | Exposes MJPEG readiness and a way to discard queued frames. Stops both H.264 and MJPEG during destruction. Moves repeated H.264 read diagnostics to the RTC sender. |
| `module/camera/uvc_v4l2.cpp`, `module/camera/uvc_v4l2.h` | Replaces the fixed capture sleep with a 100 ms poll and joins the capture thread before unmapping. Checks negotiated dimensions, pixel format and buffer count. Records each mapping length and checks buffer index, errors, byte count and destination capacity where applicable. Logs the negotiated frame interval. |
| `module/camera/video_list.cpp`, `module/camera/video_list.h` | Raises each ring slot from 100 to 512 KiB. Locks updates to both cursors, skips invalid or oversized frames, resets on append overflow, drops the oldest frame on overrun and supports a pending-frame flush. |
| `module/camera/time_lapse_photo.h` | Raises the still-image buffer from 100 to 512 KiB. |

### Camera commands, time-lapse and queue

| Files | Changes |
| --- | --- |
| `module/camera/ai_camera.cpp`, `module/camera/ai_camera.h` | Starts capture before the timer and stream, checks readiness, guards missing cameras and releases streamers before the camera. Adds queue initialization, automatic submission, explicit composition, progress tracking and terminal notifications. Uses separate JPEG and queue locks. Limits ordinary still and AI frame acquisition to 60 attempts with 20 ms waits on failure. AI capture has its own buffer. Removes explicit RTC parameter logs and redundant success replies. Stops the RTC sender before H.264 capture. |
| `module/util/time_lapse_control.cpp`, `module/util/time_lapse_control.h` | Preserves previous temporary directories on start and incomplete runs on close. Expands the numeric filename buffer, writes the exact JPEG byte count, checks close errors and removes short writes. Updates the last frame index after saving. Adds a completion check and optional `final.jpeg` with a three-second hold. Checks the final directory rename. |
| `module/offload/offload_queue.h` (new) | Defines the job record and operations for initialization, enqueueing, reading, listing and marking notifications. |
| `module/offload/offload_queue.cpp` (new) | Implements the version 1 filesystem protocol, private directories, hard-linked input frames, atomic metadata publication and validation of reported results. |
| `module/util/video_encoder.cpp` | Retains a separate local encoder. Adds 40 MiB startup and 20 MiB running memory checks, numeric basename sorting and final-frame reuse. Requests one thread, 4 Mbit/s, baseline level 3.1, no B-frames and zero lookahead. Converts RGB directly into a writable YUV frame and checks allocations, packet handling, trailer and output close. The V4.1 composition handler does not call this encoder as a fallback. |

### Live video

| Files | Changes |
| --- | --- |
| `module/video_stream/video_streamer.cpp`, `module/video_stream/video_streamer.h` | Raises the MJPEG target from 15 to 30 fps and the buffer from 300 to 512 KiB. A separate capture buffer publishes frames under a lock. Each viewer follows its own sequence number. Serializes restarts, joins the server and capture threads, waits for client cleanup, uses a nonblocking listener, adds three-second socket timeouts and suppresses broken-pipe signals. Port 8080 and the four-client limit remain unchanged. |
| `module/video_stream/rtc_streamer.cpp`, `module/video_stream/rtc_streamer.h` | Sets RTC parameters to 1280 × 720 at 30 fps and uses that rate for outgoing metadata. Raises initial and maximum bandwidth estimates to 2 and 4 Mbit/s. Resets the 1 MiB read capacity on each attempt and summarizes failures at most once per five seconds. |
| `module/video_stream/rtsp_streamer.cpp`, `module/video_stream/rtsp_streamer.h` | Raises the buffer from 300 to 512 KiB and restores its capacity before each read. The supplied CMake target omits this source, so these changes do not enable RTSP. |

## Queue behavior and failure cases

- **Capture.** The completion check uses the last saved index and expected
  total. A missing intermediate frame can go undetected. On completion the
  service waits 250 ms, discards buffered MJPEG frames and makes up to 30
  attempts with 20 ms waits to get the final shot. A missing closing shot
  does not prevent submission. Some existing start, resume and capture
  handlers ignore false return values. Verify the files on disk.
- **Identity.** A job ID is the lowercase SHA-256 of the directory name.
  The service rejects separators, control characters, empty names, dot
  entries, names over 240 bytes and the `.temp` suffix. Reusing the same
  name can return an old job, including a failed one. A new job requires
  at least one numbered JPEG and refuses an existing output path.
- **Storage.** The queue and job directories must belong to the effective
  user with mode `0700`. Under `/opt/usr/cc2-timelapse-queue`, the service
  stages hard links in `frames/`, writes `job.json`, `state` and `progress`,
  syncs and renames the staging directory. Hard links require the same
  filesystem as the pictures. They survive removal of the original names
  but share in-place changes and retain disk space. Plan for retention.
  The upstream constructor still deletes loose JPEGs in the picture root.
- **Events.** Fresh `pending` jobs remain silent. The poller follows one
  announced job at a time, then prefers `processing` over terminal jobs.
  Progress events only report increases. A stalled job can delay others.
  After sending a `completed` or `failed` event it writes `notified`. A send
  confirms socket acceptance by at least one client. A crash before the
  marker is written can cause duplicate events.
- **Results.** The reader bounds metadata files to 64 KiB. For completion
  it checks the expected MP4 path, regular file type, positive matching
  byte count and SHA-256 syntax in `result.json`. The camera service does
  not rehash the MP4. Invalid records can disappear from polling. An MP4
  larger than 4,294,967,295 bytes generates a failure event because the
  printer protocol uses a 32-bit size.

## Review before deployment

- **Camera and network.** The requested mode needs device support and USB
  bandwidth. V4L2 rejects a different resolution or format. The frame
  rate is logged and may differ from the request. An open device can still
  stall. MJPEG listens on all interfaces without authentication. Keep the
  service on a trusted network and treat socket logs as sensitive.
- **External services.** The recovered AI command passes camera data to
  the upstream detection client, which disables TLS certificate checks in
  `SuperDetectionTest`. The review build clears the defaults and patch 05
  stops that request before frame capture. RTC uses the Agora SDK. Keep both paths out of
  offline tests. Review privacy, credentials and transport before enabling
  either on hardware.
- **Build and licensing.** The queue uses nlohmann/json 3.10.5 (MIT) and
  OpenSSL SHA-256. Make the target OpenSSL headers available to the
  compiler. The upstream CMake file links libcrypto without adding its
  include directory. The supplied headers identify [OpenSSL 1.1.1w](https://raw.githubusercontent.com/openssl/openssl/OpenSSL_1_1_1w/LICENSE).
  The upstream ARM libavcodec files contain `--enable-gpl` and
  `--enable-libx264`. Review the [FFmpeg build terms](https://ffmpeg.org/legal.html),
  OpenSSL and SSLeay notices, Agora SDK permissions and corresponding
  source obligations before distributing any linked executable. The
  [ELEGOO source license](https://github.com/elegooofficial/CentauriCarbon2/commit/5a2ea7fc03e707552701b1a69f463699cbd39230)
  alone cannot establish redistribution rights for each bundled dependency.

### Four local build links outside the camera directory

The original checkout also converted four text files under `elegoo/lib/`
to symbolic links (Git mode `100644` to `120000`). Each link target matches
the original text. These are build-environment changes, separate from the
28 camera source paths.

| Path relative to `elegoo/lib/` | Relative target |
| --- | --- |
| `curl/bin/arm/libcurl.so` | `libcurl.so.4.4.0` |
| `curl/bin/arm/libcurl.so.4` | `libcurl.so.4.4.0` |
| `openssl/bin/arm/libcrypto.so` | `libcrypto.so.1.1` |
| `openssl/bin/arm/libssl.so` | `libssl.so.1.1` |

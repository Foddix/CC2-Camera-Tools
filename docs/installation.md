# Build, temporary installation and rollback

**Scope.** The offline section creates files on the build host only. The device section describes a historical lab setup for an owner with existing authorized maintenance access. It changes printer state if performed. No part of it was executed during the repository review. Check the [firmware matrix](validation.md) first.

## Build on Linux

Use a native Linux filesystem, including the Linux side of WSL. Keep exports outside the repository and out of shared or synchronized folders. Select absolute build paths without spaces or commas. Prerequisites are Bash, coreutils, file, Git, Python 3.12, CMake 3.13 or newer, Make and a compatible ARM hard-float cross-toolchain. Native tests also require a Linux C++11 compiler, OpenSSL development files, `/bin/tar`, FFmpeg with libx264 and ffprobe.

Run these commands from the tools repository root. Cloning and obtaining the toolchain require network access. Skip those downloads when using existing trusted copies.

```sh
set -eu
work=$(mktemp -d)
UPSTREAM="$work/CentauriCarbon2"
git clone --no-checkout https://github.com/elegooofficial/CentauriCarbon2.git "$UPSTREAM"
git -C "$UPSTREAM" cat-file -e '5a2ea7fc03e707552701b1a69f463699cbd39230^{commit}'
python3 -B scripts/prepare.py "$UPSTREAM" "$work/src"
CC2_SOURCE="$work/src" python3 -B -m unittest discover -s tests -v
```

Preparation reads the pinned commit regardless of the checked-out branch. It exports the camera sources, license and support libraries, replaces 13 string defaults with empty values, blocks the upstream RTC sample target and reconstructs the four ARM library symlinks. It then applies [the six patches](../patches/README.md). Never redistribute the export or build all the vendor examples.

### Cross-toolchain

The historical toolchain is [OpenCentauri GCC 6.4.1 at f4210c9](https://github.com/OpenCentauri/arm-openwrt-linux-gnueabi-gcc/tree/f4210c9d613a5e1cb4fc07a1b03bc35ab332f596). The saved [source of the toolchain archive](https://codeload.github.com/OpenCentauri/arm-openwrt-linux-gnueabi-gcc/tar.gz/f4210c9d613a5e1cb4fc07a1b03bc35ab332f596) had SHA-256 `57981908b316f4e5a0810d0568f54da90b5d1bad88dc3b6ff3a941deb9fa205a`. This identifies the local input and does not authenticate the publisher. Use an isolated build host and check the origin before running third-party tools.

When preparing that archive, verify the hash, unpack into a fresh directory with one leading component stripped, inspect its `00_repair_symlink` and `01_make_executable` scripts, then follow the toolchain instructions to restore its links and modes. Set `TOOLCHAIN` to the resulting directory containing `bin/arm-openwrt-linux-gnueabi-g++`.

```sh
bash scripts/build-arm.sh "$work/src" "$TOOLCHAIN" "$work/arm"
```

The two local outputs are `$work/arm/camera/ai_camera` and `$work/arm/cc2-offload-helper`. The script prints their hashes and linked libraries. It uses Cortex-A7, NEON VFPv4, hard float, C++11 and the recovered camera flags `-O0 -DNDEBUG`. The helper uses `-Os`. It builds only the camera target and helper and rejects embedded runtime search paths. The original CMake file needs explicit curl and OpenSSL include paths. The script supplies them.

The target must already provide the matching loader and libraries. Check the actual ELF requirements locally. The tested build needs the ARM hard-float loader, libhv, Agora RTC, curl, OpenSSL 1.1, libjpeg, FFmpeg and the platform C/C++ runtime. The helper also needs `/bin/tar` and libcrypto. Never overwrite system libraries to make the executable start.

## Experimental device setup

> [!WARNING]
> The following procedure records the earlier V4.1 test environment. V4.2 is an unvalidated alpha. Wait for CC2 Control hardware checks before any deployment. Keep JPEG cleanup disabled and read the [storage guide](storage.md) first.

Use only a compatible, idle test printer with an independent recovery route. **Stop if the firmware, service manager, ownership, loader or maintenance access differs.** Do not flash, downgrade, enable remote access or change boot scripts for this workflow. The stock update reported in the [matrix](validation.md) does not meet the known prerequisites.

1. Record the active camera binary's checksum, owner, mode, launch environment, process identity and service configuration. Make a private backup of the known-good binary, configuration, SSH key list and pending media. Verify that the backup can be read. Identify how to restart the original service before stopping it.
2. Check space for the retained captures and videos. On the observed layout, `/opt/usr/picture` and `/opt/usr/cc2-timelapse-queue` must support hard links on the same filesystem. The queue belongs to the camera/helper user with mode `0700`. Verify private ownership and permissions on its parents and the real video directory. A writable path controlled by another user is unsafe.
3. For a temporary test, stage the new camera executable under `/tmp/ai_camera-720p-v4.1` with mode `0755`. Leave `/opt/bin/ai_camera` and the launcher untouched. Stage the helper as `/opt/usr/cc2-offload/cc2-offload-helper` with its parent and executable owned by the service account, both mode `0700`. The helper path persists after restart. Check transferred hashes against the local build.
4. Verify library resolution on the lab device using the supported loader and the existing library path. The historical environment used `LD_LIBRARY_PATH=/opt/lib` and `/lib/ld-linux-armhf.so.3 --list` on each executable. Missing or incompatible libraries require stopping here.
5. The historical worker connects to a privileged account. Use a separate key limited to the exact helper command with forwarding, agent, X11, PTY and user startup scripts disabled. The SSH service must support and enforce all those restrictions and supply `SSH_ORIGINAL_COMMAND`. The historical forced command was `LD_LIBRARY_PATH=/opt/lib /opt/usr/cc2-offload/cc2-offload-helper`. Keep the private key on the worker host only. Preserve existing administrative access. Verify the server host key independently and test that the restricted identity permits `list` and rejects an unsupported operation. Do not proceed if it can obtain a shell.
6. Only while idle, use the device's supported service control to stop the identified camera instance. Check that the supervisor does not immediately replace it. The historical test used `/opt/inst` as its working directory, `LD_LIBRARY_PATH=/opt/lib`, an empty `LD_PRELOAD` and the staged executable in the foreground. Keep supervision and diagnostic output private. Never start a second camera instance.
7. Verify device readiness and live view on a trusted network. Follow the [worker instructions](../worker/README.md) to start one worker. Check a short, noncritical capture before any longer test. Confirm a queue entry, increasing progress, matching local and printer copies, and a terminal notification. Stop on memory pressure, missing frames, unexpected restarts or disk pressure.

## Rollback and uninstallation

1. Stop the worker from its Compose directory with `docker compose stop`. Check for active transfers. Record incomplete jobs and preserve both copies of any media. A completed local file alone does not establish a successful upload.
2. On the idle device, stop only the temporary camera process through its supervisor. Restore the original launch environment. Start the unchanged original camera using the recorded service procedure. On the historical layout, the launcher was `/etc/init.d/cc2-camera-launch` and the original program was `/opt/bin/ai_camera`. A controlled restart can restore that path only if persistent startup settings are unchanged. This fallback has not been validated for V4.1.
3. Check the original checksum, single process, camera detection, live view and a short local capture. If any check fails, keep the worker stopped and use the known-good device recovery procedure. Do not attempt an unrelated firmware update as a rollback.
4. For permanent removal, revoke only the dedicated forced-command key entry and verify ordinary maintenance access. Remove only the staged helper and temporary binary after confirming they are unused. A reboot alone leaves the helper, authorized key and queue in persistent storage.
5. Run `docker compose down` from the worker directory. Archive or remove its private configuration and keys according to local policy. Reconcile queue metadata, captures and MP4 files before retiring storage. Removing one set of hard links may leave space allocated. Cleanup is intentionally manual.
6. To undo an offline build, discard only the disposable export and build directories you created. The upstream checkout was never patched in place.

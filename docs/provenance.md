# Provenance, license scope and privacy

## Recovered materials

V4.2 alpha 1 adds [patch 06](../patches/06-storage.patch), helper and worker protocol changes, tests and a CI workflow on 13 December 2026. The patch extends the GPLv3 camera code under the same license. The counts and recovery history below describe the V4.1 baseline.

The camera working branch was `custom-camera-720p`. Its Git base is [elegooofficial/CentauriCarbon2, 5a2ea7fc03e707552701b1a69f463699cbd39230](https://github.com/elegooofficial/CentauriCarbon2/commit/5a2ea7fc03e707552701b1a69f463699cbd39230). The working tree, archived pre-V4, pre-integration and pre-V4.1 camera directories, the separate V4 source backup and 16 earlier cumulative diffs were compared locally. The V4 backup matched the camera implementation in the pre-V4.1 archive. Checkpoint 16 and the pre-V4 diff were identical. The untracked offload queue pair was added explicitly. No original repository was changed.

The [camera inventory](camera-changes.md) counts the original delta. New queue files add 823 lines to the original 985 additions and 358 removals. The export restores a missing ELEGOO copyright header in `ai_camera.h`, reducing removals by nine lines. Relative to the scrubbed baseline, the first four patches total 1,808 additions and 349 removals. Patch 05 adds five lines to disable an external request. The four ARM link repairs are handled separately by the preparation script.

The helper source is preserved. Its former host-specific build command is incorporated into [build-arm.sh](../scripts/build-arm.sh) with explicit arguments. Two historical integration scripts now require a disposable export argument and keep backups there. Earlier ad hoc editing commands are represented by their resulting diffs. The [worker](../worker/README.md) came from the working directory and matched the copy in the local 1.3 image. Earlier image tags 1.0–1.2 did not yield standalone worker scripts. No equivalent history for those versions is claimed. Compose and the environment template were reconstructed for review.

Original firmware packages, unrelated display and spool-management work, compiled checkpoints, archives, SDK files, toolchains, credentials, logs, screenshots, printer media and conversations remain outside the repository. This is a review of the recovered material, not a byte-for-byte reconstruction of every deployed device state.

## Rights and obligations

**ELEGOO camera source and changes.** Copyright (c) 2024-2025 by ELEGOO, as identified in the camera headers. The [upstream license](https://github.com/elegooofficial/CentauriCarbon2/blob/5a2ea7fc03e707552701b1a69f463699cbd39230/LICENSE) is GNU GPL version 3. The copy in [LICENSE](../LICENSE) is byte-for-byte identical. The camera modifications were made on 10 December 2026 and prepared for private review on 12 December 2026. The camera patch series, its historical variants and associated integration/build scripts are provided under GPL version 3, without warranty. Apply the same terms to the helper as distributed with the queue.

Sections 4 and 5 permit conveying the covered source changes. Keep notices and attribution, identify and date modifications, include the license and keep the covered work under GPLv3. Do not remove upstream notices or imply vendor endorsement. Section 6 imposes additional obligations for object code, including corresponding source and, in applicable cases, installation information.

**Independent material.** The standalone Python worker, original documentation and separate example configurations are available for public inspection. Their authors have not granted a separate open-source license. Rights under applicable law, GitHub's terms and the GPL for covered material remain unaffected. Seek permission for reuse beyond those rights.

**Third parties.** A top-level source license does not establish permission to redistribute every linked SDK, package or printer image. The queue includes nlohmann/json headers at build time and uses OpenSSL SHA-256. Review [nlohmann/json licensing](https://github.com/nlohmann/json/blob/v3.10.5/LICENSE.MIT), [OpenSSL 1.1.1w terms](https://github.com/openssl/openssl/blob/OpenSSL_1_1_1w/LICENSE) and [FFmpeg licensing](https://ffmpeg.org/legal.html). Check the actual codec build options, linked libraries, GPL compatibility and Agora RTC SDK permissions before sharing any binary. No binary, firmware image, container image, third-party library or vendor SDK is offered here. The rights analysis covers the identified source patches only.

## Privacy boundary

The normal preparation flow works from a fixed Git revision. It blanks credential, channel and identifier defaults before patching. The historical patches use the same normalized source and omit the original test values even from removed lines and context. Only an upstream checkout is capable of providing the original tree. Its contents and third-party library files must stay private to the build environment.

The reviewed worker requires a runtime destination. Never commit `.env`, real hostnames, keys, job metadata, media or raw diagnostic output. Git ignore patterns reduce accidental additions but cannot protect pasted content, forced additions, earlier commits, issues or commit metadata. Use a GitHub no-reply address for contributions. Review all commits before expanding access.

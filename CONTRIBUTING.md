# Review workflow

Issues and pull requests are public. Keep personal contact details, real printer addresses and authentication data out of reports, screenshots, patches and commit metadata. Use a GitHub no-reply address for both the author and committer.

1. Open a [review issue](https://github.com/Foddix/CC2-Camera-Tools/issues/new/choose) for one question or defect. Record the revision, component, expected result and a synthetic reproducer. Label evidence as offline, historical hardware observation or unvalidated.
2. To request a ChatGPT review, give it the public issue URL, the base commit and the scope of review. Ask for findings and proposed tests first. Writing to GitHub depends on the active account and connector permissions.
3. Create a focused branch such as `review/queue-replay`. Use a no-reply Git identity. Use small commits with a clear subject and explain behavior changes. Keep compatibility work separate from privacy edits.
4. Review the staged diff and run `python3 -B scripts/check-staged.py`. Run the [offline tests](docs/validation.md) and report skipped cases. Camera changes should include the upstream base and a clean patch application. A hardware test requires a separate, explicit decision.
5. Open a draft pull request referencing the issue. Ask ChatGPT to review the branch diff, test coverage, sensitive data and rollback. Have the owner review the result before merge. Publishing or distributing binaries is a separate decision.

Never attach device logs, raw frames, SSH configuration, signed firmware, identifying paths, unredacted IP addresses or environment files. Use synthetic input and the reserved hostname `printer.invalid`. Report suspected credential exposure privately and rotate any affected user credentials before further sharing.

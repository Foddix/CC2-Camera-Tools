"""Conservative review of all files in the Git index. Never print matched values."""
import ipaddress
from pathlib import Path
import re
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
RULES = {
    "private key": r"-----BEGIN (?:[A-Z0-9]+ )*PRIVATE KEY-----",
    "SSH identity": r"\b(?:ssh-(?:rsa|ed25519)|ecdsa-sha2-\S+)\s+[A-Za-z0-9+/]{20}",
    "token": r"\b(?:gh[pousr]_|github_pat_|sk-[A-Za-z]+-|AKIA|elegoo_)[A-Za-z0-9_-]{12,}",
    "fixed secret": r"""(?i)\b(?:passwd|password|token|secret|api_key|appid|printer_id|license)\s*[:=]\s*["'][^"' \r\n]{5,}["']""",
    "authenticated URL": r"https?://[^/\s]+:[^/\s@]+@",
    "personal path": r"(?i)(?:(?<![a-z])[a-z]:[\\/]|/(?:home|Users|mnt/[a-z])/)[^/\s<>]+",
    "email address": r"(?i)\b(?!root[@]printer\.invalid\b)[\w.+-]+@[\w-]+(?:\.[\w-]+)+\b",
    "hardware address": r"(?i)\b(?:[0-9a-f]{2}:){5}[0-9a-f]{2}\b",
    "destination": r"(?i)\broot@(?!(?:printer\.invalid\b|\{host\}))[\w.:-]+",
}
DENIED = re.compile(
    r"(?i)(?:^|/)(?:\.env(?!\.example$)|id_(?:rsa|ed25519)|known_hosts|authorized_keys|"
    r"keys/|ssh/|data/|backups?/|cc2-timelapse-queue/|job\.json|result\.json)|"
    r"\.(?:key|pem|pub|p12|zip|gz|tar|part|bin|sig|mp4|jpe?g|png|log|so|exe)$"
)
IPV4 = re.compile(r"(?<![\d.])(?:\d{1,3}\.){3}\d{1,3}(?![\d.])")
IPV6 = re.compile(r"(?i)(?<![\w:])(?:[a-f0-9]{0,4}:){2,7}[a-f0-9]{0,4}(?![\w:])")


def git(*args):
    return subprocess.check_output(["git", *args], cwd=ROOT)


def findings(text):
    for line_no, line in enumerate(text.splitlines(), 1):
        for label, pattern in RULES.items():
            if re.search(pattern, line):
                yield line_no, label
        for literal in IPV4.findall(line) + IPV6.findall(line):
            try:
                address = ipaddress.ip_address(literal)
            except ValueError:
                continue
            if not address.is_unspecified:
                yield line_no, "IP address"


def main():
    issues = 0
    files = 0
    for entry in git("ls-files", "-s", "-z").split(b"\0"):
        if not entry:
            continue
        info, path_bytes = entry.split(b"\t", 1)
        mode, digest, stage = info.decode().split()
        path = path_bytes.decode()
        files += 1
        if stage != "0" or mode not in ("100644", "100755") or DENIED.search(path):
            print(f"Index item {files} needs path or file type review")
            issues += 1
            continue
        raw = git("cat-file", "blob", digest)
        if b"\0" in raw:
            print(f"{path} contains binary data")
            issues += 1
            continue
        try:
            content = raw.decode("utf-8")
        except UnicodeDecodeError:
            print(f"{path} is not UTF-8")
            issues += 1
            continue
        for line, label in findings(content):
            print(f"{path} line {line} needs review ({label})")
            issues += 1
    print(f"Checked {files} indexed files. Findings: {issues}")
    return int(issues != 0 or files == 0)


if __name__ == "__main__":
    sys.exit(main())

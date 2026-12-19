"""Generate an individual staff password verifier. Never put passwords in arguments."""

from __future__ import annotations

import hashlib
import re
import secrets
from getpass import getpass

ACCOUNT = re.compile(r"[a-z0-9][a-z0-9.@_+-]{1,95}")


def password_hash(password: str, salt: str | None = None) -> str:
    salt = salt or secrets.token_hex(16)
    key = hashlib.scrypt(
        password.encode(), salt=bytes.fromhex(salt), n=2**15, r=8, p=3, maxmem=64 * 1024 * 1024
    )
    return f"s1:{salt}:{key.hex()}"


def matches(password: str, encoded: str) -> bool:
    good = re.fullmatch(r"s1:([0-9a-f]{32}):[0-9a-f]{128}", encoded)
    candidate = password_hash(password, good[1] if good else "0" * 32)
    return secrets.compare_digest(candidate, encoded if good else "")


if __name__ == "__main__":
    name = input("Staff account (lowercase): ").strip()
    if not ACCOUNT.fullmatch(name):
        raise SystemExit("Use 2–96 lowercase letters, digits or . @ _ + -")
    password = getpass("Password (at least 15 characters): ")
    if not 15 <= len(password) <= 256 or password != getpass("Repeat password: "):
        raise SystemExit("Passwords must match and contain 15–256 characters.")
    import json

    print(json.dumps({name: password_hash(password)}))

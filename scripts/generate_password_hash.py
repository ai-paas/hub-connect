#!/usr/bin/env python3
"""
Generate ADMIN_PASSWORD_HASH (bcrypt) for .env.

Usage:
    python scripts/generate_password_hash.py

The password is read from a hidden prompt, not a command-line argument, so it does
not end up in shell history. It does not import app settings, so it works before
.env is complete.
"""

import getpass
import sys

from passlib.context import CryptContext

MIN_LEN = 15  # keep in sync with MIN_ADMIN_PASSWORD_LEN in app/core/config.py
MAX_BYTES = 72  # bcrypt ignores bytes beyond 72


def main():
    password = getpass.getpass(f"Admin password ({MIN_LEN}+ characters): ")
    if len(password) < MIN_LEN:
        sys.exit(f"Password must be at least {MIN_LEN} characters.")
    if len(password.encode()) > MAX_BYTES:
        sys.exit(f"Password must be at most {MAX_BYTES} bytes (bcrypt limit).")
    if getpass.getpass("Repeat: ") != password:
        sys.exit("Passwords do not match.")
    print(f"ADMIN_PASSWORD_HASH={CryptContext(schemes=['bcrypt']).hash(password)}")


if __name__ == "__main__":
    main()

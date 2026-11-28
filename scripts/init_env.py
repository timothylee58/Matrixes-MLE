"""Generate private credentials for a fresh local Matrixes installation."""
import os
import secrets
from pathlib import Path


def main():
    try:
        fd = os.open(".env", os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    except FileExistsError:
        print("Using existing .env")
        return
    with os.fdopen(fd, "w") as config:
        for key in ("POSTGRES_PASSWORD", "RABBITMQ_PASSWORD"):
            config.write(f"{key}={secrets.token_hex(32)}\n")
    print("Created private .env")


if __name__ == "__main__":
    main()

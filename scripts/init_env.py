"""Create a local Docker Compose .env without overwriting existing values."""

import os
from pathlib import Path
from secrets import token_hex

root = Path(__file__).resolve().parents[1]
template = (root / ".env.example").read_text(encoding="utf-8")
for name in ("POSTGRES_PASSWORD", "APP_DB_PASSWORD", "PGADMIN_DEFAULT_PASSWORD"):
    template = template.replace(f"{name}=\n", f"{name}={token_hex(24)}\n")

try:
    fd = os.open(root / ".env", os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
except FileExistsError:
    print("Keeping existing .env")
else:
    with os.fdopen(fd, "w", encoding="utf-8") as env:
        env.write(template)
    print("Created .env")

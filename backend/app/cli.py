"""Admin command line.

    python -m app.cli create-admin admin@oakcraft.in
    python -m app.cli run-job audit          # run a job now in this process
    python -m app.cli backup
    python -m app.cli generate-key           # print a new MASTER_KEY
"""
from __future__ import annotations

import getpass
import sys

from cryptography.fernet import Fernet


def main(argv: list[str]) -> int:
    if not argv:
        print(__doc__)
        return 1
    cmd = argv[0]
    if cmd == "generate-key":
        print(Fernet.generate_key().decode())
        return 0
    from .db import SessionLocal, init_db
    init_db()
    db = SessionLocal()
    try:
        if cmd == "create-admin":
            from .models import User
            from .security import hash_password, validate_password_strength
            email = argv[1].lower() if len(argv) > 1 else input("Email: ").strip().lower()
            pw = getpass.getpass("Password (min 10 chars, mixed): ")
            validate_password_strength(pw)
            u = db.query(User).filter_by(email=email).first()
            if u:
                u.password_hash, u.role, u.is_active = hash_password(pw), "admin", True
                u.token_version += 1
            else:
                db.add(User(email=email, name="Administrator", role="admin", password_hash=hash_password(pw)))
            db.commit()
            print(f"Admin ready: {email}")
        elif cmd == "run-job":
            from .services import automation
            run = automation.queue_job(db, argv[1] if len(argv) > 1 else "audit", requested_by="cli")
            db.close()
            automation.run_pending()
            db = SessionLocal()
            from .models import JobRun
            r = db.get(JobRun, run.id)
            print(automation.run_to_dict(r, True, db))
        elif cmd == "backup":
            from .services.backup import backup_database
            print(backup_database())
        else:
            print(__doc__)
            return 1
    finally:
        db.close()
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

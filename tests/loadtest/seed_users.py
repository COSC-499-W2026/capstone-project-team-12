"""Add students to the demo class for the load test (demo branch only).

Run it inside the api container, so the app's own code creates the accounts (see README.md):

    docker compose exec -T api python - --count 100 < tests/loadtest/seed_users.py > users.csv

Prints a CSV (email,password) of the first --count students, or writes it to --out inside the
container. Running it again adds only the missing students. The class, teacher and locations are
the ones load-demo-data made; if the class is missing, this runs load-demo-data first (needs
LOAD_DEMO_DATA=true, e.g. docker compose exec -e LOAD_DEMO_DATA=true).
"""

import argparse
import csv
import sys
from typing import TextIO

from sqlalchemy.orm import Session

from app.config import get_settings
from app.db import SessionLocal
from app.demo_data import PASSWORD, TEACHER, _account, _demo_class, _find_class, load_demo_data
from app.engagement.interface import is_actively_enrolled
from app.models.enums import UserRole


def seed(count: int, prefix: str, db: Session) -> list[str]:
    """Add the students and enrol them in the demo class; return their emails."""
    teacher = _account(*TEACHER, UserRole.STAFF, db)
    emails = [f"{prefix}{n:03d}@demo.co" for n in range(1, count + 1)]
    students = [_account(email, email.split("@")[0], UserRole.STUDENT, db) for email in emails]
    _demo_class(teacher, students, db)
    school_class = _find_class(db)
    assert school_class is not None
    for student in students:
        if not is_actively_enrolled(student.id, school_class.id, db):
            raise SystemExit(
                f"{student.email} is not enrolled: the class has no active access code"
            )
    return emails


def write_csv(emails: list[str], out: TextIO) -> None:
    writer = csv.writer(out)
    writer.writerow(["email", "password"])
    writer.writerows([email, PASSWORD] for email in emails)


def main() -> int:
    parser = argparse.ArgumentParser(description="Add load-test students to the demo class.")
    parser.add_argument("--count", type=int, default=100, help="number of students (default 100)")
    parser.add_argument("--prefix", default="load", help="email/username prefix (default load)")
    parser.add_argument("--out", default="-", help="CSV path inside the container (default stdout)")
    args = parser.parse_args()
    if get_settings().app_env != "development":
        print("seed_users: only for APP_ENV=development", file=sys.stderr)
        return 1
    with SessionLocal() as db:
        if _find_class(db) is None:
            load_demo_data()
        if _find_class(db) is None:
            print("seed_users: no demo class; set LOAD_DEMO_DATA=true", file=sys.stderr)
            return 1
        emails = seed(args.count, args.prefix, db)
        db.commit()
    if args.out == "-":
        write_csv(emails, sys.stdout)
    else:
        with open(args.out, "w", newline="") as out:
            write_csv(emails, out)
    print(f"seed_users: {len(emails)} students ready", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())

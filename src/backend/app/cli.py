"""Command-line jobs, run by supercronic in the scheduler container (see crontab), and the
create-admin command, run by hand once at setup.

python -m app.cli send-emails
python -m app.cli expire-sessions
python -m app.cli purge-media
python -m app.cli create-admin --email admin@example.com --username admin
python -m app.cli load-demo-data
python -m app.cli play-demo-games
"""

import argparse
import logging
import sys
from collections.abc import Callable
from getpass import getpass

from sqlalchemy.orm import Session

from app.accounts.interface import AdminExistsError, create_first_admin
from app.config import get_settings
from app.db import SessionLocal
from app.demo_data import load_demo_data, play_demo_games
from app.errors import AppError
from app.game.interface import expire_idle_sessions
from app.services.email_sender import SendReport, send_due_emails
from app.services.smtp_mailer import SmtpMailer
from app.verification.interface import clear_old_responses, purge_old_photos

logger = logging.getLogger("app.cli")

# games expired per transaction, so one run never holds thousands of row locks
EXPIRE_BATCH_SIZE = 500
# photo attempts cleared per transaction, for the same reason
PURGE_BATCH_SIZE = 500


def send_emails() -> int:
    with SessionLocal() as db:
        report = send_due_emails(SmtpMailer(get_settings()), db)
    # it runs every minute, so only log when something happened
    if report != SendReport():
        logger.info("send-emails: %s", report)
    return 0


def expire_sessions() -> int:
    max_batches = get_settings().expire_sessions_max_batches
    expired = 0
    with SessionLocal() as db:
        for batch in range(1, max_batches + 1):
            count = expire_idle_sessions(db, batch_size=EXPIRE_BATCH_SIZE)
            db.commit()
            expired += count
            if count:
                logger.info(
                    "expire-sessions: batch %d expired %d, %d in total", batch, count, expired
                )
            # a short batch means nothing else was idle, or the rest is locked until the next run
            if count < EXPIRE_BATCH_SIZE:
                break
        else:
            logger.warning(
                "expire-sessions: stopped after %d full batches, the rest waits for the next run",
                max_batches,
            )
    return 0


def purge_media() -> int:
    """Delete photos past their retention time, then clear the responses kept 24 h after their
    location finished. It runs daily, and right after any restore of a backup (spec, Backups)."""
    with SessionLocal() as db:
        photos = _in_batches(purge_old_photos, db)
        responses = _in_batches(clear_old_responses, db)
    logger.info("purge-media: photos deleted %d, responses cleared %d", photos, responses)
    return 0


def _in_batches(purge: Callable[[int, Session], int], db: Session) -> int:
    """Run `purge` one committed batch at a time and return how many rows it cleared in all."""
    total = 0
    while True:
        count = purge(PURGE_BATCH_SIZE, db)
        db.commit()
        total += count
        # a short batch means nothing else was due, or the rest is locked until the next run
        if count < PURGE_BATCH_SIZE:
            return total


def create_admin(email: str, username: str) -> int:
    """Create the first admin account. The password is asked for twice at a hidden prompt, never
    taken as an argument, so it stays out of the shell history and the process list."""
    password = getpass("Password: ")
    if getpass("Password again: ") != password:
        logger.error("create-admin: the passwords don't match")
        return 1
    with SessionLocal() as db:
        try:
            create_first_admin(email, username, password, db)
        except (AdminExistsError, AppError) as err:
            logger.error("create-admin: %s", err)
            return 1
        db.commit()
    logger.info("create-admin: created the admin account %s", username)
    return 0


# the scheduled jobs; each one takes no arguments
COMMANDS = {
    "send-emails": send_emails,
    "expire-sessions": expire_sessions,
    "purge-media": purge_media,
}
# M1 deliverable branch only: no-ops unless LOAD_DEMO_DATA is true (app/demo_data.py)
DEMO_COMMANDS = {"load-demo-data": load_demo_data, "play-demo-games": play_demo_games}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m app.cli")
    commands = parser.add_subparsers(dest="command", required=True)
    for name in sorted(COMMANDS | DEMO_COMMANDS):
        commands.add_parser(name)
    admin = commands.add_parser("create-admin", help="create the first admin account")
    admin.add_argument("--email", required=True)
    admin.add_argument("--username", required=True)
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    if args.command == "create-admin":
        return create_admin(args.email, args.username)
    return (COMMANDS | DEMO_COMMANDS)[args.command]()


if __name__ == "__main__":
    sys.exit(main())

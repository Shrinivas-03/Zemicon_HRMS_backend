"""Local operator commands for account recovery and role administration."""
import argparse
import getpass
import sys
from datetime import datetime, timezone

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.security import hash_password
from app.db.session import get_engine
from app.models import AuditLog, Profile, Role, UserAccount, UserRole


def set_password(email: str) -> None:
    password = getpass.getpass('New password (12+ characters): ')
    confirmation = getpass.getpass('Confirm password: ')
    if len(password) < 12:
        raise RuntimeError('Password must contain at least 12 characters')
    if password != confirmation:
        raise RuntimeError('Passwords do not match')

    with Session(get_engine()) as db:
        account = db.scalar(select(UserAccount).where(func.lower(UserAccount.email) == email.strip().casefold()))
        if not account:
            raise RuntimeError('No local account exists for that email; apply the local authentication migration first')
        profile = db.get(Profile, account.id)
        if not profile or not profile.is_active or not account.is_active:
            raise RuntimeError('The account is inactive or has no active employee profile')
        account.password_hash = hash_password(password)
        account.password_changed_at = datetime.now(timezone.utc)
        account.token_version += 1
        db.add(AuditLog(
            actor_id=account.id, action='password_changed_by_operator',
            record_type='user', record_id=str(account.id), details=None,
        ))
        db.commit()
    print(f'Local password updated for {email.strip().casefold()}.')


def grant_admin(email: str) -> None:
    normalized_email = email.strip().casefold()
    with Session(get_engine()) as db:
        account = db.scalar(select(UserAccount).where(func.lower(UserAccount.email) == normalized_email))
        if not account:
            raise RuntimeError('No accepted local account exists for that email; invite the user and have them accept first')
        profile = db.scalar(select(Profile).where(Profile.id == account.id).with_for_update())
        if not profile or not profile.is_active or not account.is_active:
            raise RuntimeError('The account is inactive or has no active employee profile')
        admin_role = db.scalar(select(Role).where(func.lower(Role.name) == 'admin'))
        if not admin_role:
            raise RuntimeError('Admin role record is missing; apply database migrations first')
        assignment = db.scalar(select(UserRole).where(
            UserRole.user_id == account.id, UserRole.role_id == admin_role.id,
        ))
        if assignment:
            print(f'{normalized_email} already has the Admin role.')
            return

        db.add(UserRole(user_id=account.id, role_id=admin_role.id))
        profile.role = 'admin'
        db.add(AuditLog(
            actor_id=None, action='admin_role_granted_by_operator',
            record_type='user', record_id=str(account.id),
            details={'role': 'admin', 'source': 'cli'},
        ))
        db.commit()
    print(f'Admin role granted to {normalized_email}.')


def main() -> None:
    parser = argparse.ArgumentParser(prog='zemicon-admin')
    commands = parser.add_subparsers(dest='command', required=True)
    set_password_command = commands.add_parser('set-password', help='Set a local account password interactively')
    set_password_command.add_argument('--email', required=True)
    grant_admin_command = commands.add_parser('grant-admin', help='Grant the Admin role to an accepted active account')
    grant_admin_command.add_argument('--email', required=True)
    args = parser.parse_args()
    if args.command == 'set-password':
        set_password(args.email)
    elif args.command == 'grant-admin':
        grant_admin(args.email)


if __name__ == '__main__':
    try:
        main()
    except RuntimeError as exc:
        print(f'Password update failed: {exc}', file=sys.stderr)
        raise SystemExit(1)

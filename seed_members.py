from __future__ import annotations

import sys
from uuid import uuid4
from sqlalchemy import select
from app.db.session import SessionLocal
from app.models import Profile, Role, UserRole, Team, TeamMembership

EMPLOYEE_DATA = [
    {
        "name": "Shrinivas Nadager",
        "email": "shrinivasnadager03@gmail.com",
        "employee_code": "EMP-001",
        "department": "Engineering",
        "role": "Lead",
        "is_lead": True,
    },
    {
        "name": "Narasareddy",
        "email": "narasareddy8296@gmail.com",
        "employee_code": "EMP-002",
        "department": "Engineering",
        "role": "Lead",
        "is_lead": True,
    },
    {
        "name": "Sripad Jujar",
        "email": "sripadjujar016@gmail.com",
        "employee_code": "EMP-003",
        "department": "Engineering",
        "role": "Employee",
        "is_lead": False,
    },
    {
        "name": "Meenakshi Jajee",
        "email": "meenakshijajee157@gmail.com",
        "employee_code": "EMP-004",
        "department": "Engineering",
        "role": "Employee",
        "is_lead": False,
    },
    {
        "name": "Sushma",
        "email": "sushmajamdi@gmail.com",
        "employee_code": "EMP-005",
        "department": "Engineering",
        "role": "Employee",
        "is_lead": False,
    },
    {
        "name": "Khushi",
        "email": "khushibidap19@gmail.com",
        "employee_code": "EMP-006",
        "department": "Engineering",
        "role": "Employee",
        "is_lead": False,
    },
    {
        "name": "Shrusti",
        "email": "shrusti.janthi@gmail.com",
        "employee_code": "EMP-007",
        "department": "Engineering",
        "role": "Employee",
        "is_lead": False,
    },
]


def seed():
    db = SessionLocal()
    try:
        # Ensure default Team exists
        team = db.scalar(select(Team).where(Team.name == "Engineering"))
        if not team:
            team = Team(id=uuid4(), name="Engineering")
            db.add(team)
            db.flush()

        # Ensure Roles exist
        roles = {r.name.lower(): r for r in db.scalars(select(Role)).all()}

        # Get existing employee codes and profiles
        existing_profiles = db.scalars(select(Profile)).all()
        used_codes = {p.employee_code for p in existing_profiles if p.employee_code}

        # Helper to generate a unique employee code
        code_counter = 100
        def get_unique_code(preferred: str) -> str:
            nonlocal code_counter
            if preferred not in used_codes:
                used_codes.add(preferred)
                return preferred
            while f"EMP-{code_counter:03d}" in used_codes:
                code_counter += 1
            generated = f"EMP-{code_counter:03d}"
            used_codes.add(generated)
            code_counter += 1
            return generated

        for item in EMPLOYEE_DATA:
            email = item["email"].strip().lower()
            profile = db.scalar(select(Profile).where(Profile.email == email))

            if not profile:
                emp_code = get_unique_code(item["employee_code"])
                profile = Profile(
                    id=uuid4(),
                    name=item["name"],
                    email=email,
                    employee_code=emp_code,
                    department=item["department"],
                    is_active=True,
                )
                db.add(profile)
                db.flush()
                print(f"[CREATED] {profile.name} ({profile.email}) - Code: {emp_code}")
            else:
                profile.name = item["name"]
                profile.department = item["department"]
                profile.is_active = True
                db.flush()
                print(f"[EXISTS] {profile.name} ({profile.email}) - Code: {profile.employee_code}")

            # Assign Role
            target_role_name = item["role"].lower()
            role_obj = roles.get(target_role_name)
            if role_obj:
                existing_user_role = db.scalar(
                    select(UserRole).where(
                        UserRole.user_id == profile.id,
                        UserRole.role_id == role_obj.id,
                    )
                )
                if not existing_user_role:
                    db.add(UserRole(id=uuid4(), user_id=profile.id, role_id=role_obj.id))
                    print(f"  -> Assigned role '{item['role']}'")

            # Assign Team Membership
            existing_membership = db.scalar(
                select(TeamMembership).where(
                    TeamMembership.user_id == profile.id,
                    TeamMembership.team_id == team.id,
                )
            )
            if not existing_membership:
                db.add(
                    TeamMembership(
                        team_id=team.id,
                        user_id=profile.id,
                        is_lead=item["is_lead"],
                    )
                )
                print(f"  -> Added to team '{team.name}' (is_lead={item['is_lead']})")
            else:
                existing_membership.is_lead = item["is_lead"]

        db.commit()
        print("\nAll employees and leads seeded successfully!")
    except Exception as exc:
        db.rollback()
        print(f"Error seeding members: {exc}", file=sys.stderr)
        raise
    finally:
        db.close()


if __name__ == "__main__":
    seed()

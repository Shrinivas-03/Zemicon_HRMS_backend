from __future__ import annotations

from email.utils import formataddr
from html import escape

import httpx

from app.core.config import get_settings

RESEND_EMAILS_ENDPOINT = 'https://api.resend.com/emails'


def _send_email(recipient: str, subject: str, text_body: str, html_body: str) -> None:
    settings = get_settings()
    if not settings.resend_api_key:
        raise RuntimeError('RESEND_API_KEY is not configured')
    sender = settings.resend_from_email.strip()
    if '<' not in sender and '>' not in sender:
        sender = formataddr(('Zemicon Workspace', sender))

    try:
        response = httpx.post(
            RESEND_EMAILS_ENDPOINT,
            headers={
                'Authorization': f'Bearer {settings.resend_api_key}',
                'Content-Type': 'application/json',
            },
            json={
                'from': sender,
                'to': [recipient],
                'subject': subject,
                'text': text_body,
                'html': html_body,
            },
            timeout=20,
        )
    except httpx.HTTPError as exc:
        raise RuntimeError('Could not connect to Resend') from exc

    if response.is_error:
        try:
            details = response.json()
            reason = details.get('message') or details.get('name') or 'request rejected'
        except (ValueError, AttributeError):
            reason = 'request rejected'
        raise RuntimeError(f'Resend rejected the email ({response.status_code}): {reason}')


def send_invitation_email(*, recipient: str, full_name: str, role: str, team_name: str,
                          expires_at: str, accept_url: str) -> None:
    name = full_name or 'there'
    safe_name, safe_role, safe_team = escape(name), escape(role.title()), escape(team_name)
    safe_url = escape(accept_url, quote=True)
    text = (
        f'Hello {name},\n\nYou have been invited to Zemicon Workspace as a {role.title()} '
        f'on the {team_name} team. The invitation expires {expires_at}.\n\n'
        f'Complete your account setup: {accept_url}\n'
    )
    html = (
        '<div style="font-family:Arial,sans-serif;max-width:560px;margin:auto;color:#211b35">'
        '<h2>You are invited to Zemicon Workspace</h2>'
        f'<p>Hello {safe_name},</p><p>You have been invited as a <b>{safe_role}</b> '
        f'on the <b>{safe_team}</b> team. The invitation expires {escape(expires_at)}.</p>'
        f'<p><a href="{safe_url}" style="display:inline-block;padding:12px 18px;background:#3025a9;'
        'color:#fff;text-decoration:none;border-radius:8px">Accept invitation</a></p>'
        '<p>If you were not expecting this invitation, you can ignore this email.</p></div>'
    )
    _send_email(recipient, 'Your Zemicon Workspace invitation', text, html)


def send_password_reset_email(*, recipient: str, full_name: str, reset_url: str,
                              expires_minutes: int) -> None:
    name = full_name or 'there'
    safe_name, safe_url = escape(name), escape(reset_url, quote=True)
    text = (
        f'Hello {name},\n\nWe received a request to reset your Zemicon Workspace password. '
        f'This link expires in {expires_minutes} minutes.\n\nSet a new password: {reset_url}\n\n'
        'If you did not request this, ignore this email.'
    )
    html = (
        '<div style="font-family:Arial,sans-serif;max-width:560px;margin:auto;color:#211b35">'
        '<h2>Reset your password</h2>'
        f'<p>Hello {safe_name},</p><p>This link expires in {expires_minutes} minutes.</p>'
        f'<p><a href="{safe_url}" style="display:inline-block;padding:12px 18px;background:#3025a9;'
        'color:#fff;text-decoration:none;border-radius:8px">Set a new password</a></p>'
        '<p>If you did not request this, ignore this email.</p></div>'
    )
    _send_email(recipient, 'Reset your Zemicon Workspace password', text, html)


def send_task_assignment_email(*, recipient: str, full_name: str, task_title: str,
                               due_date: str) -> None:
    name = full_name or 'there'
    safe_name, safe_title, safe_due = escape(name), escape(task_title), escape(due_date)
    text = (
        f'Hello {name},\n\nA task has been assigned to you: {task_title}. '
        f'The due date is {due_date}. Sign in to Zemicon Workspace to review it.\n'
    )
    html = (
        '<div style="font-family:Arial,sans-serif;max-width:560px;margin:auto;color:#211b35">'
        '<h2>A task was assigned to you</h2>'
        f'<p>Hello {safe_name},</p><p><b>{safe_title}</b> is due {safe_due}.</p>'
        '<p>Sign in to Zemicon Workspace to review the task.</p></div>'
    )
    _send_email(recipient, 'A Zemicon Workspace task was assigned to you', text, html)

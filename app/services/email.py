from __future__ import annotations

from email.utils import formataddr
from html import escape

import httpx

from app.core.config import get_settings

RESEND_EMAILS_ENDPOINT = 'https://api.resend.com/emails'


def _send_email(recipient: str, subject: str, text_body: str, html_body: str, *, idempotency_key: str | None = None) -> None:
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
                **({'Idempotency-Key': idempotency_key} if idempotency_key else {}),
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


def send_invitation_email(*, recipient: str, full_name: str, role: str, team_name: str | None,
                          expires_at: str, accept_url: str) -> None:
    name = full_name or 'there'
    safe_name, safe_role = escape(name), escape(role.title())
    team_text = f' on the {team_name} team' if team_name else ''
    safe_team_text = f' on the <b>{escape(team_name)}</b> team' if team_name else ''
    safe_url = escape(accept_url, quote=True)
    text = (
        f'Hello {name},\n\nYou have been invited to Zemicon Workspace as a {role.title()}'
        f'{team_text}. The invitation expires {expires_at}.\n\n'
        f'Complete your account setup: {accept_url}\n'
    )
    html = (
        '<div style="font-family:Arial,sans-serif;max-width:560px;margin:auto;color:#211b35">'
        '<h2>You are invited to Zemicon Workspace</h2>'
        f'<p>Hello {safe_name},</p><p>You have been invited as a <b>{safe_role}</b>'
        f'{safe_team_text}. The invitation expires {escape(expires_at)}.</p>'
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
        f'Hello {name},\n\nA task has been assigned to you: {task_title}.\n'
        f'Due date: {due_date}.\n\n'
        f'Please sign in to Zemicon Workspace to review and complete your task.\n'
    )
    html = (
        '<div style="font-family:Arial,sans-serif;max-width:560px;margin:auto;color:#211b35;padding:20px;border:1px solid #eee;border-radius:12px">'
        '<h2 style="color:#4f46e5;margin-top:0">New Task Assigned</h2>'
        f'<p>Hello <b>{safe_name}</b>,</p>'
        f'<p>A new task has been assigned to you in Zemicon Workspace:</p>'
        f'<div style="background:#f8fafc;padding:14px;border-left:4px solid #4f46e5;margin:16px 0;border-radius:4px">'
        f'<p style="margin:0;font-size:16px;font-weight:bold;color:#1e293b">{safe_title}</p>'
        f'<p style="margin:6px 0 0;font-size:13px;color:#64748b">Due date: <b>{safe_due}</b></p>'
        '</div>'
        '<p>Please sign in to your workspace dashboard to view details and update your progress.</p>'
        '</div>'
    )
    _send_email(recipient, f'Task Assigned: {task_title}', text, html)


def send_task_daily_reminder_email(*, recipient: str, full_name: str, task_title: str,
                                   due_date: str, days_left_str: str) -> None:
    name = full_name or 'there'
    safe_name, safe_title, safe_due = escape(name), escape(task_title), escape(due_date)
    text = (
        f'Good morning {name},\n\n'
        f'This is your daily 9:00 AM reminder for pending task: "{task_title}".\n'
        f'Due date: {due_date} ({days_left_str}).\n\n'
        f'Please sign in to Zemicon Workspace to track your progress and mark it done once finished.\n'
    )
    html = (
        '<div style="font-family:Arial,sans-serif;max-width:560px;margin:auto;color:#211b35;padding:20px;border:1px solid #eee;border-radius:12px">'
        '<h2 style="color:#d97706;margin-top:0">Daily Task Reminder (9:00 AM)</h2>'
        f'<p>Good morning <b>{safe_name}</b>,</p>'
        f'<p>This is a reminder regarding your pending task that is still in progress:</p>'
        f'<div style="background:#fffbeb;padding:14px;border-left:4px solid #d97706;margin:16px 0;border-radius:4px">'
        f'<p style="margin:0;font-size:16px;font-weight:bold;color:#92400e">{safe_title}</p>'
        f'<p style="margin:6px 0 0;font-size:13px;color:#78350f">Due date: <b>{safe_due}</b> ({escape(days_left_str)})</p>'
        '</div>'
        '<p>Please sign in to your workspace dashboard to update status or mark completion.</p>'
        '</div>'
    )
    _send_email(recipient, f'Daily Reminder: "{task_title}" is pending', text, html)


def send_daily_update_reminder_email(*, recipient: str, full_name: str, work_date: str) -> None:
    """Remind an employee to submit an update without including update content."""
    name = full_name or 'there'
    safe_name, safe_date = escape(name), escape(work_date)
    text = (
        f'Hello {name},\n\n'
        f'This is a reminder to submit your Daily Update for {work_date}.\n\n'
        'Sign in to Zemicon Workspace to add your completed work, plans, and blockers.'
    )
    html = (
        '<div style="font-family:Arial,sans-serif;max-width:560px;margin:auto;color:#211b35;padding:20px;'
        'border:1px solid #eee;border-radius:12px">'
        '<h2 style="color:#3025a9;margin-top:0">Daily Update reminder</h2>'
        f'<p>Hello <b>{safe_name}</b>,</p>'
        f'<p>Please submit your Daily Update for <b>{safe_date}</b>.</p>'
        '<p>Sign in to Zemicon Workspace to record your completed work, plans, and blockers.</p>'
        '</div>'
    )
    _send_email(recipient, 'Reminder: Submit your Zemicon Daily Update', text, html)


def send_task_overdue_lead_alert(*, recipient: str, lead_name: str, assignee_name: str,
                                 task_title: str, due_date: str) -> None:
    name = lead_name or 'Lead'
    safe_lead = escape(name)
    safe_assignee = escape(assignee_name)
    safe_title = escape(task_title)
    safe_due = escape(due_date)

    text = (
        f'Hello {name},\n\n'
        f'Attention: The task "{task_title}" assigned to {assignee_name} is now OVERDUE.\n'
        f'Due date was: {due_date}.\n'
        f'Current Status: Not Completed.\n\n'
        f'Please check in with {assignee_name} or view the task in the workspace.\n'
    )
    html = (
        '<div style="font-family:Arial,sans-serif;max-width:560px;margin:auto;color:#211b35;padding:20px;border:1px solid #fee2e2;border-radius:12px">'
        '<h2 style="color:#dc2626;margin-top:0">Overdue Task Alert</h2>'
        f'<p>Hello <b>{safe_lead}</b>,</p>'
        f'<p>A task in your team is currently <b>overdue</b> and has not been marked as completed:</p>'
        f'<div style="background:#fef2f2;padding:14px;border-left:4px solid #dc2626;margin:16px 0;border-radius:4px">'
        f'<p style="margin:0;font-size:16px;font-weight:bold;color:#991b1b">{safe_title}</p>'
        f'<p style="margin:6px 0 0;font-size:13px;color:#7f1d1d">Assigned to: <b>{safe_assignee}</b></p>'
        f'<p style="margin:4px 0 0;font-size:13px;color:#b91c1c">Due Date: <b>{safe_due}</b> (Overdue)</p>'
        '</div>'
        f'<p>Please sign in to Zemicon Workspace to inspect or coordinate with {safe_assignee}.</p>'
        '</div>'
    )
    _send_email(recipient, f'Overdue Task Alert: "{task_title}" ({safe_assignee})', text, html)


def send_leave_application_lead_email(
    *,
    recipient: str,
    lead_name: str,
    employee_name: str,
    employee_email: str,
    leave_type_label: str,
    start_date: str,
    end_date: str,
    reason: str,
) -> None:
    name = lead_name or 'Lead'
    safe_lead = escape(name)
    safe_employee = escape(employee_name)
    safe_email = escape(employee_email)
    safe_type = escape(leave_type_label)
    safe_start = escape(start_date)
    safe_end = escape(end_date)
    safe_reason = escape(reason)

    text = (
        f'Hello {name},\n\n'
        f'{employee_name} ({employee_email}) has submitted a leave request.\n'
        f'Leave Type: {leave_type_label}\n'
        f'Dates: {start_date} to {end_date}\n'
        f'Reason: {reason}\n\n'
        f'Please sign in to Zemicon Workspace to review and approve or reject this request.\n'
    )
    html = (
        '<div style="font-family:Arial,sans-serif;max-width:560px;margin:auto;color:#211b35;padding:20px;border:1px solid #eee;border-radius:12px">'
        '<h2 style="color:#4f46e5;margin-top:0">New Leave Request Submitted</h2>'
        f'<p>Hello <b>{safe_lead}</b>,</p>'
        f'<p><b>{safe_employee}</b> ({safe_email}) has applied for leave:</p>'
        '<div style="background:#f8fafc;padding:14px;border-left:4px solid #4f46e5;margin:16px 0;border-radius:4px">'
        f'<p style="margin:0;font-size:14px;color:#1e293b"><b>Type:</b> {safe_type}</p>'
        f'<p style="margin:6px 0 0;font-size:13px;color:#475569"><b>Dates:</b> {safe_start} to {safe_end}</p>'
        f'<p style="margin:6px 0 0;font-size:13px;color:#475569"><b>Reason:</b> {safe_reason}</p>'
        '</div>'
        '<p>Please sign in to Zemicon Workspace to review this leave request.</p>'
        '</div>'
    )
    _send_email(recipient, f'Leave Request: {employee_name} ({leave_type_label})', text, html)


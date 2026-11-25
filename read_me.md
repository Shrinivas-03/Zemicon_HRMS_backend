Employee Management System
Final Project Requirements and Technical Design
Scope: User access, leave management, attendance, task management, minutes of meeting, notifications and reporting
Initial operating scale: approximately 25 employees

 1 Purpose and scope
The Employee Management System will provide one internal platform for daily attendance, leave and work from home approvals, task coordination, minutes of meeting and employee notifications. It is intended for an initial workforce of approximately 25 employees, with Admin, Lead and Employee roles.
The system must enforce access rules in the FastAPI backend, retain an audit trail for sensitive changes and provide role-based reports. The modules below define the agreed first-release scope.
2 Users and access management
Role	Main capabilities
Admin	System-wide access; create and manage users; assign roles; configure leave rules; view all analytics and audit logs; deactivate accounts.
Lead	Invite employees; approve or reject assigned-team leave requests; monitor team attendance; receive short-hours alerts; create tasks from meeting action points.
Employee	Record attendance; request leave or WFH; create and update tasks; create and view meeting records permitted by visibility rules.

2.1 Multiple roles and permissions
•	A person may hold more than one role, for example Admin and Lead. Role assignments must be stored separately from the user profile.
•	Supabase Auth identifies the signed-in user. FastAPI reads the user identity and enforces roles and permissions from the application database for every protected API action.
•	Only Admins can assign or remove Lead and Admin roles. Leads can invite Employees. This prevents a Lead from granting elevated access.
•	Admins can revoke access by deactivating an account. The system must invalidate the user session and prevent further API access.
•	Do not permanently delete users with attendance, leave, task or meeting history. Deactivate or archive them so historical records retain their owner.

 2.2 Invitation workflow and audit trail
•	The initial Admin account is created through a protected command-line bootstrap process.
•	Admins and Leads can send email invitations. Each invitation uses a one-time link with an expiry date and has a status of Pending, Accepted, Expired or Revoked.
•	Authorized users can resend or revoke invitations. The system must prevent duplicate active accounts for the same email address.
•	Audit-log user creation, invitation actions, role changes, access revocations, account deactivations and changes to leave policy settings.
3 Leave and work from home management
Employees submit leave and work from home requests through the system. A request includes request type, start and end date or time, duration, reason and supporting information where needed. The system validates the current notice rule before accepting the request for approval.
Request type	Advance notice	Approval path
Casual leave	At least 24 hours	Responsible Lead
Work from home	At least 6 hours	Responsible Lead
Half-day leave	At least 6 hours	Responsible Lead
Sick leave	May be requested immediately	Responsible Lead
Emergency leave	May be requested immediately	Responsible Lead

3.1 Workflow and records
•	A request begins as Pending. The responsible Lead can Approve or Reject it and must be able to record a decision reason.
•	Store requester, request type, dates and times, duration, reason, approver, decision reason and decision timestamp.
•	Admins can change notice periods for future requests. Store the policy value used at submission so historic requests remain explainable.
•	The employee receives an in-system notification when the request is approved or rejected. On approval, relevant coworkers receive a dashboard notification that the employee is away or working from home.
•	Employees can view their leave history, approved leave totals and remaining balance after the organization defines leave entitlements.

 4 Attendance and employee analytics
Employees use Entry and Exit buttons to record their attendance. The system records timestamps and calculates daily working time when Exit is submitted. The normal daily requirement is 9 working hours.
4.1 Attendance workflow
•	An employee records one daily entry and one daily exit. The system prevents an exit before entry and records the time zone used for calculation.
•	At daily close, the system finalizes the attendance summary and refreshes employee, team and organization analytics.
•	Employees can view daily working hours, total hours over a selected date range, days below the 9-hour requirement, leave history and leave balance.
•	Leads can view attendance reports and analytics for their teams. Admins can view the same data for all employees.
4.2 Consecutive short-hours alert
When an employee records less than 9 hours on two consecutive working days, the system must create a notification for the responsible Lead. The notification must name the employee and show both dates and their recorded hours. A working day with 9 or more hours resets the sequence.
Approved full-day leave, public holidays and non-working days must not be counted as short working days. The organization should define the policy for half-day leave, missed entry or exit, attendance corrections and break time before implementation.
4.3 Daily processing
Job	Frequency	Outcome
Attendance finalization	Once each working day after the defined close time	Calculate daily hours, update analytics and evaluate the consecutive short-hours rule.
Deadline reminder scan	Scheduled interval, for example hourly	Find tasks approaching their due time and create eligible reminders.
Notification delivery	Triggered by an event or scheduled job	Create dashboard notification and send email only for events configured to use email.


 5 Task management
Any user can create a task for another user. This includes a request for a Lead to perform an action, such as creating an account. Tasks provide a shared view of planned work, progress, blockers, deadlines and completion results.
5.1 Task form
Field group	Required information
Identity and ownership	Title, task details, assigned by, assigned to and visibility setting.
Schedule and priority	Start date, due date and priority.
Progress	Status, progress update and issue or blocker details.
Evidence	Optional links to documents, webpages or other relevant material.
Completion	Mandatory completion note and result when the assignee changes status to Done.

5.2 Status, views and notifications
•	Use the statuses New, In Progress, Blocked and Done. A task marked Done must include what was completed and the resulting outcome.
•	Users can view New tasks, Open tasks, Due Soon tasks, Overdue tasks and Completed tasks.
•	When a task is assigned, the assignee receives an email through Resend and an in-system notification.
•	When a task approaches its deadline, the assignee receives an email and dashboard notification. The reminder interval is configurable by Admins.
5.3 Task visibility
Tasks are visible to all users by default. The task form includes a Hide Task checkbox. When selected, the task is visible only to the task creator, assignee, Leads and Admins. This restriction applies consistently to task lists, search, task details, linked attachments and notifications.

 6 Minutes of meeting
Minutes of Meeting records meeting context, discussion, decisions and follow-up points. They provide an organization-wide record while allowing a restricted record for sensitive meetings.
6.1 Visibility
•	Meeting minutes are visible to all users by default.
•	The meeting form includes a Hide MoM option. When selected, access is limited to the creator, invited attendees, Leads and Admins.
•	The same rule applies to meeting lists, search results, meeting content, linked documents and attachments.
6.2 MoM form
Section	Information captured
Meeting details	Title, meeting type or department, date, start and end time, location or online meeting link, organizer and objective.
Participants	Invited attendees, present attendees, absentees, and optional role or department.
Meeting content	Agenda items, discussion notes per agenda item, decisions made, open questions and follow-up points.
Action points	Clear follow-up point, context or expected outcome, priority, and supporting link or attachment when relevant.
Record control	Draft or Published status, created by and date, last updated by and date, reference links and attachments.

6.3 Action points and tasks
Action points document follow-up work discussed during the meeting. They do not automatically assign work or send notifications. A Lead can create a separate task from an action point through the Task Management module, selecting the assignee, due date and priority. That new task follows the normal task notification rules.
If an action point comes from a hidden MoM, the interface must not expose the hidden meeting content to a task assignee who does not have access to that meeting. The Lead should choose an appropriate task summary and, where necessary, mark the new task as hidden.

 7 Notifications and dashboard
Each user has a personal notification box with read and unread status, creation time and a link to the permitted record. The dashboard provides role-appropriate access to attendance, leave, tasks, meeting records and alerts.
Event	Recipient	Channel
Leave approved or rejected	Requesting employee	Dashboard notification
Leave or WFH approved	Relevant coworkers	Dashboard notification
Two consecutive short-hour days	Responsible Lead	Dashboard notification
Task assigned	Task assignee	Dashboard notification and email
Task approaching due time	Task assignee	Dashboard notification and email

8 Technical architecture
The selected architecture uses managed services to keep the first release simple for approximately 25 employees. It avoids Redis in the initial deployment while leaving a clear path to a dedicated job queue if job volume or workflow complexity grows.
Layer	Selected technology	Responsibility
Web application	Next.js with TypeScript on Vercel	Responsive user interface, dashboards, forms and authenticated application views.
API	FastAPI on Render	Business rules, authorization, reporting, notifications and integration endpoints.
Database	Supabase PostgreSQL with SQLAlchemy and Alembic	Transactional application data, query layer and versioned schema migrations.
Authentication	Supabase Auth	Sign-in, identity tokens and session handling. FastAPI enforces application roles and permissions.
Email	Resend	Invitation emails, task assignment messages and task deadline reminders.
Files	Supabase Storage	Authorized uploads and protected access to MoM attachments and other allowed files.
Hosting	Vercel, Render and Supabase	Managed hosting for frontend, API and data services.


 9 Background jobs and Celery approach
Celery can be used for background jobs such as daily attendance finalization, deadline reminders and email delivery. Celery requires a broker to deliver jobs between the scheduler and worker. Redis is not required, but a production Celery deployment still needs another broker, commonly RabbitMQ.
9.1 Initial implementation
Component	Initial approach without Redis
Scheduled execution	Use a scheduled job to call a protected FastAPI endpoint for daily attendance processing and deadline reminder scans.
Data and idempotency	Record each job run and its result in PostgreSQL. Use unique event keys so retries cannot create duplicate notifications or emails.
Email delivery	FastAPI invokes Resend after creating the notification record. Store delivery outcome and failure details for retry or review.
Operational scale	This is suitable for the present workforce of about 25 employees and the limited number of daily and hourly jobs.

9.2 Future Celery option
When the system needs many asynchronous jobs, retries, queues or long-running work, deploy Celery Worker and Celery Beat alongside the API. Use a proper broker such as RabbitMQ. Celery Beat schedules periodic jobs; Celery Worker processes queued jobs. PostgreSQL remains the source of truth for attendance, notifications and job audit records. Do not use PostgreSQL itself as the primary Celery broker for this employee system.

 10 Core data entities
Entity	Purpose
profiles, roles, user_roles	Employee profile and support for multiple roles per user.
invitations, audit_logs	Invitation lifecycle and security-relevant activity history.
leave_policies, leave_requests	Configurable notice rules and employee leave or WFH requests.
attendance_entries, attendance_daily_summaries	Entry and exit timestamps plus finalized daily working hours.
tasks, task_updates, task_links	Task lifecycle, progress updates, blocker notes, completion result and references.
meetings, meeting_attendees, meeting_agenda_items, action_points	MoM record, discussion structure and follow-up points.
notifications, job_runs	User alerts, delivery state and scheduled-job execution history.

11 Security and operating requirements
•	Enforce role and hidden-record authorization in FastAPI for every API endpoint, including lists, search, details, attachments and notification links.
•	Use HTTPS, secure environment variables, framework-supported password and token handling, and private access controls for stored files.
•	Keep an audit trail for decisions, attendance corrections, policy changes, visibility changes and account access changes.
•	Back up PostgreSQL and important attachments before production use. Review the current Render and Supabase production plan limits, sleep behavior and backup options.
•	Store timestamps in UTC and display them in the organization time zone. Define working days, public holidays and the daily attendance close time.

 12 Final policy decisions before build
•	Leave entitlement and balance rules, including how casual, sick, emergency and half-day leave affect balances.
•	Attendance treatment for breaks, missing punches, manual correction, half-day leave, WFH, public holidays and non-working days.
•	Definition of relevant coworkers who receive approved leave or WFH notifications.
•	Task due-soon reminder intervals and escalation process for overdue tasks.
•	Whether task attachments are included in the first release and the maximum allowed file size.
•	Exact schedule and service used to trigger the initial protected FastAPI background-job endpoints.

import { Task, TaskSummary, TaskFilterView, UserProfile, TaskPriority, TaskStatus, TaskUpdate } from "@/types/task";
import type { Role } from "@/types/roles";

const API_BASE = process.env.NEXT_PUBLIC_API_URL || "http://127.0.0.1:8000";

// Fallback in-memory cache ONLY populated by user actions if backend is down
const liveUsers: UserProfile[] = [];
const liveTasks: Task[] = [];

export async function fetchUsers(): Promise<UserProfile[]> {
  try {
    const res = await fetch(`${API_BASE}/api/v1/users`);
    if (res.ok) return await res.json();
  } catch (err) {
    // fallback
  }
  return liveUsers;
}

export async function createUser(
  userData: {
    name: string;
    email: string;
    role: "admin" | "lead" | "employee";
    department?: string;
  },
  currentRole: Role,
  currentUserId?: string
): Promise<UserProfile> {
  const userId = currentUserId || (currentRole === "admin" ? "admin-1" : "lead-1");
  try {
    const res = await fetch(`${API_BASE}/api/v1/users`, {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        "x-user-id": userId,
        "x-user-role": currentRole,
      },
      body: JSON.stringify(userData),
    });
    if (res.ok) return await res.json();
    const errData = await res.json().catch(() => ({ detail: "Failed to create user" }));
    throw new Error(errData.detail || "Failed to create user");
  } catch (err: any) {
    if (err.message && !err.message.includes("fetch")) {
      throw err;
    }
  }

  // Permission fallback
  if (currentRole === "lead" && userData.role !== "employee") {
    throw new Error("Leads can only invite Employees. Only Admins can add Leads or Admins.");
  }
  const existing = liveUsers.find((u) => u.email.toLowerCase() === userData.email.toLowerCase());
  if (existing) {
    throw new Error(`An account with email ${userData.email} already exists.`);
  }

  const newUser: UserProfile = {
    id: `u-${Date.now()}`,
    name: userData.name,
    email: userData.email,
    role: userData.role,
    department: userData.department || "Engineering",
    is_active: true,
    created_at: new Date().toISOString(),
  };
  liveUsers.push(newUser);
  return newUser;
}

export async function fetchTasks(
  role: Role,
  userId?: string,
  view: TaskFilterView = "all"
): Promise<Task[]> {
  const currentUserId = userId || (role === "admin" ? "admin-1" : role === "lead" ? "lead-1" : "emp-1");
  try {
    const res = await fetch(`${API_BASE}/api/v1/tasks?view=${view}`, {
      headers: {
        "x-user-id": currentUserId,
        "x-user-role": role,
      },
    });
    if (res.ok) return await res.json();
  } catch (err) {
    // fallback
  }

  const today = new Date().toISOString().split("T")[0];
  return liveTasks.filter((task) => {
    if (task.is_hidden) {
      const canSee = role === "admin" || role === "lead" || task.assigned_by_id === currentUserId || task.assigned_to_id === currentUserId;
      if (!canSee) return false;
    }

    if (view === "new") return task.status === "New";
    if (view === "open") return task.status !== "Done";
    if (view === "completed") return task.status === "Done";
    if (view === "my_tasks") return task.assigned_to_id === currentUserId || task.assigned_by_id === currentUserId;
    if (view === "overdue") {
      return task.status !== "Done" && task.due_date && task.due_date < today;
    }
    if (view === "due_soon") {
      if (task.status === "Done" || !task.due_date) return false;
      const diffDays = Math.ceil((new Date(task.due_date).getTime() - new Date(today).getTime()) / (1000 * 3600 * 24));
      return diffDays >= 0 && diffDays <= 2;
    }
    return true;
  });
}

export async function fetchTaskSummary(role: Role, userId?: string): Promise<TaskSummary> {
  const currentUserId = userId || (role === "admin" ? "admin-1" : role === "lead" ? "lead-1" : "emp-1");
  try {
    const res = await fetch(`${API_BASE}/api/v1/tasks/summary`, {
      headers: {
        "x-user-id": currentUserId,
        "x-user-role": role,
      },
    });
    if (res.ok) return await res.json();
  } catch (err) {
    // fallback
  }

  const tasks = await fetchTasks(role, userId, "all");
  const today = new Date().toISOString().split("T")[0];

  let newCount = 0;
  let openCount = 0;
  let completedCount = 0;
  let overdueCount = 0;
  let dueSoonCount = 0;

  for (const t of tasks) {
    if (t.status === "New") newCount++;
    if (t.status !== "Done") openCount++;
    if (t.status === "Done") completedCount++;
    if (t.status !== "Done" && t.due_date) {
      if (t.due_date < today) overdueCount++;
      else {
        const diff = Math.ceil((new Date(t.due_date).getTime() - new Date(today).getTime()) / (1000 * 3600 * 24));
        if (diff >= 0 && diff <= 2) dueSoonCount++;
      }
    }
  }

  return {
    total: tasks.length,
    new: newCount,
    open: openCount,
    due_soon: dueSoonCount,
    overdue: overdueCount,
    completed: completedCount,
  };
}

export async function createTask(
  taskData: {
    title: string;
    description?: string;
    assigned_to_id: string;
    assigned_to_name: string;
    priority: TaskPriority;
    start_date?: string;
    due_date?: string;
    is_hidden: boolean;
    links?: { title: string; url: string }[];
  },
  role: Role,
  userId?: string
): Promise<Task> {
  const currentUserId = userId || (role === "admin" ? "admin-1" : role === "lead" ? "lead-1" : "emp-1");
  try {
    const res = await fetch(`${API_BASE}/api/v1/tasks`, {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        "x-user-id": currentUserId,
        "x-user-role": role,
      },
      body: JSON.stringify(taskData),
    });
    if (res.ok) return await res.json();
  } catch (err) {
    // fallback
  }

  const creator = liveUsers.find((u) => u.id === currentUserId) || {
    id: currentUserId,
    name: role === "admin" ? "Workspace Admin" : "Team Lead",
    email: "user@zemicon.com",
    role,
  };

  const newTask: Task = {
    id: `t-${Date.now()}`,
    title: taskData.title,
    description: taskData.description || "",
    assigned_by_id: creator.id,
    assigned_by_name: creator.name,
    assigned_to_id: taskData.assigned_to_id,
    assigned_to_name: taskData.assigned_to_name,
    priority: taskData.priority,
    status: "New",
    start_date: taskData.start_date,
    due_date: taskData.due_date,
    is_hidden: taskData.is_hidden,
    links: (taskData.links || []).map((l, idx) => ({ id: `l-${Date.now()}-${idx}`, title: l.title, url: l.url, created_at: new Date().toISOString() })),
    updates: [{
      id: `up-${Date.now()}`,
      task_id: `t-${Date.now()}`,
      user_id: creator.id,
      user_name: creator.name,
      update_type: "COMMENT",
      comment: `Task created and assigned to ${taskData.assigned_to_name}.`,
      created_at: new Date().toISOString()
    }],
    created_at: new Date().toISOString(),
    updated_at: new Date().toISOString(),
  };

  liveTasks.unshift(newTask);
  return newTask;
}

export async function updateTaskStatus(
  taskId: string,
  data: {
    status: TaskStatus;
    blocker_reason?: string;
    completion_note?: string;
    completion_result?: string;
  },
  role: Role,
  userId?: string
): Promise<Task> {
  const currentUserId = userId || (role === "admin" ? "admin-1" : role === "lead" ? "lead-1" : "emp-1");
  try {
    const res = await fetch(`${API_BASE}/api/v1/tasks/${taskId}/status`, {
      method: "PATCH",
      headers: {
        "Content-Type": "application/json",
        "x-user-id": currentUserId,
        "x-user-role": role,
      },
      body: JSON.stringify(data),
    });
    if (res.ok) return await res.json();
  } catch (err) {
    // fallback
  }

  const task = liveTasks.find((t) => t.id === taskId);
  if (!task) throw new Error("Task not found");

  const actor = liveUsers.find((u) => u.id === currentUserId) || {
    id: currentUserId,
    name: role === "admin" ? "Workspace Admin" : "Team Lead",
    email: "user@zemicon.com",
    role,
  };
  const oldStatus = task.status;
  task.status = data.status;
  task.updated_at = new Date().toISOString();

  if (data.status === "Blocked") {
    task.blocker_reason = data.blocker_reason;
  } else if (data.status === "Done") {
    task.completion_note = data.completion_note;
    task.completion_result = data.completion_result;
    task.completed_at = new Date().toISOString();
    task.blocker_reason = undefined;
  } else {
    task.blocker_reason = undefined;
  }

  task.updates.push({
    id: `up-${Date.now()}`,
    task_id: task.id,
    user_id: actor.id,
    user_name: actor.name,
    update_type: "STATUS_CHANGE",
    old_status: oldStatus,
    new_status: data.status,
    comment: `Status changed from ${oldStatus} to ${data.status}` + (data.completion_note ? `: ${data.completion_note}` : ""),
    created_at: new Date().toISOString(),
  });

  return task;
}

export async function addTaskComment(
  taskId: string,
  comment: string,
  role: Role,
  userId?: string
): Promise<TaskUpdate> {
  const currentUserId = userId || (role === "admin" ? "admin-1" : role === "lead" ? "lead-1" : "emp-1");
  try {
    const res = await fetch(`${API_BASE}/api/v1/tasks/${taskId}/comments`, {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        "x-user-id": currentUserId,
        "x-user-role": role,
      },
      body: JSON.stringify({ comment }),
    });
    if (res.ok) return await res.json();
  } catch (err) {
    // fallback
  }

  const task = liveTasks.find((t) => t.id === taskId);
  const actor = liveUsers.find((u) => u.id === currentUserId) || {
    id: currentUserId,
    name: role === "admin" ? "Workspace Admin" : "Team Lead",
    email: "user@zemicon.com",
    role,
  };
  const update: TaskUpdate = {
    id: `up-${Date.now()}`,
    task_id: taskId,
    user_id: actor.id,
    user_name: actor.name,
    update_type: "COMMENT",
    comment,
    created_at: new Date().toISOString(),
  };

  if (task) {
    task.updates.push(update);
    task.updated_at = new Date().toISOString();
  }
  return update;
}

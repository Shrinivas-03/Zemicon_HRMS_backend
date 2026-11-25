
export type TaskPriority = "Low" | "Medium" | "High" | "Urgent";

export type TaskStatus = "New" | "In Progress" | "Blocked" | "Done";

export type TaskLink = {
  id: string;
  title: string;
  url: string;
  created_at: string;
};

export type TaskUpdate = {
  id: string;
  task_id: string;
  user_id: string;
  user_name: string;
  update_type: "COMMENT" | "STATUS_CHANGE" | "BLOCKER";
  comment?: string;
  old_status?: TaskStatus;
  new_status?: TaskStatus;
  created_at: string;
};

export type Task = {
  id: string;
  title: string;
  description?: string;
  assigned_by_id: string;
  assigned_by_name: string;
  assigned_to_id: string;
  assigned_to_name: string;
  priority: TaskPriority;
  status: TaskStatus;
  start_date?: string;
  due_date?: string;
  is_hidden: boolean;
  blocker_reason?: string;
  completion_note?: string;
  completion_result?: string;
  completed_at?: string;
  links: TaskLink[];
  updates: TaskUpdate[];
  created_at: string;
  updated_at: string;
};

export type TaskSummary = {
  total: number;
  new: number;
  open: number;
  due_soon: number;
  overdue: number;
  completed: number;
};

export type TaskFilterView = "all" | "open" | "new" | "due_soon" | "overdue" | "completed" | "my_tasks";

export type UserProfile = {
  id: string;
  name: string;
  email: string;
  role: "admin" | "lead" | "employee";
  department?: string;
  is_active?: boolean;
  created_at?: string;
};


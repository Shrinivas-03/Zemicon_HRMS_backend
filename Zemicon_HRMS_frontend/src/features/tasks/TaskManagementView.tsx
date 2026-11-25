"use client";

import { useState, useEffect } from "react";
import {
  Plus, Search, Filter, Calendar, CheckSquare, Clock, AlertCircle,
  EyeOff, ChevronRight, Layers, UserCheck, Shield
} from "lucide-react";
import { Task, TaskFilterView, TaskPriority, TaskStatus, TaskSummary, UserProfile } from "@/types/task";
import type { Role } from "@/types/roles";
import { fetchTasks, fetchTaskSummary, fetchUsers, createTask, updateTaskStatus, addTaskComment } from "./api";
import { PriorityBadge, StatusBadge, HiddenBadge } from "./TaskBadges";
import { CreateTaskModal } from "./CreateTaskModal";
import { StatusTransitionModal } from "./StatusTransitionModal";
import { TaskDetailModal } from "./TaskDetailModal";

type TaskViewProps = {
  role: Role;
  userId?: string;
  defaultView?: TaskFilterView;
};

export function TaskManagementView({ role, userId, defaultView = "all" }: TaskViewProps) {
  const [tasks, setTasks] = useState<Task[]>([]);
  const [summary, setSummary] = useState<TaskSummary | null>(null);
  const [users, setUsers] = useState<UserProfile[]>([]);
  const [currentView, setCurrentView] = useState<TaskFilterView>(defaultView);
  const [searchQuery, setSearchQuery] = useState("");
  const [priorityFilter, setPriorityFilter] = useState<string>("all");
  const [loading, setLoading] = useState(true);

  // Modals state
  const [isCreateOpen, setIsCreateOpen] = useState(false);
  const [selectedTask, setSelectedTask] = useState<Task | null>(null);
  const [isDetailOpen, setIsDetailOpen] = useState(false);
  const [transitionTask, setTransitionTask] = useState<Task | null>(null);
  const [targetStatus, setTargetStatus] = useState<TaskStatus>("In Progress");
  const [isTransitionOpen, setIsTransitionOpen] = useState(false);

  const loadData = async () => {
    try {
      setLoading(true);
      const [fetchedTasks, fetchedSummary, fetchedUsers] = await Promise.all([
        fetchTasks(role, userId, currentView),
        fetchTaskSummary(role, userId),
        fetchUsers(),
      ]);
      setTasks(fetchedTasks);
      setSummary(fetchedSummary);
      setUsers(fetchedUsers);
    } catch (err) {
      console.error("Failed to load tasks data", err);
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    loadData();
  }, [role, currentView]);

  const handleCreateTask = async (taskData: any) => {
    await createTask(taskData, role, userId);
    await loadData();
  };

  const handleInitiateStatusChange = (task: Task, newStatus: TaskStatus) => {
    if (newStatus === task.status) return;
    setTransitionTask(task);
    setTargetStatus(newStatus);
    setIsTransitionOpen(true);
  };

  const handleConfirmStatusChange = async (data: any) => {
    if (!transitionTask) return;
    const updated = await updateTaskStatus(transitionTask.id, data, role, userId);
    setIsTransitionOpen(false);
    if (selectedTask && selectedTask.id === transitionTask.id) {
      setSelectedTask(updated);
    }
    await loadData();
  };

  const handleAddComment = async (comment: string) => {
    if (!selectedTask) return;
    await addTaskComment(selectedTask.id, comment, role, userId);
    const updatedTasks = await fetchTasks(role, userId, currentView);
    setTasks(updatedTasks);
    const updated = updatedTasks.find((t) => t.id === selectedTask.id);
    if (updated) setSelectedTask(updated);
  };

  // Filter tasks locally by search & priority
  const filteredTasks = tasks.filter((t) => {
    const matchesSearch =
      t.title.toLowerCase().includes(searchQuery.toLowerCase()) ||
      t.assigned_to_name.toLowerCase().includes(searchQuery.toLowerCase()) ||
      t.assigned_by_name.toLowerCase().includes(searchQuery.toLowerCase());

    const matchesPriority = priorityFilter === "all" || t.priority === priorityFilter;

    return matchesSearch && matchesPriority;
  });

  const tabFilters: { id: TaskFilterView; label: string; count?: number }[] = [
    { id: "all", label: "All Tasks", count: summary?.total },
    { id: "open", label: "Open", count: summary?.open },
    { id: "new", label: "New", count: summary?.new },
    { id: "due_soon", label: "Due Soon", count: summary?.due_soon },
    { id: "overdue", label: "Overdue", count: summary?.overdue },
    { id: "completed", label: "Completed", count: summary?.completed },
    { id: "my_tasks", label: "My Tasks" },
  ];

  return (
    <div className="space-y-6">
      {/* Header Bar */}
      <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4">
        <div>
          <div className="flex items-center gap-2">
            <span className="text-xs font-semibold uppercase tracking-[0.16em] text-brand-purple">
              Task Coordination
            </span>
            {role === "admin" && (
              <span className="rounded-md bg-purple-100 text-purple-800 px-2 py-0.5 text-[10px] font-bold">
                Admin Control
              </span>
            )}
            {role === "lead" && (
              <span className="rounded-md bg-teal-100 text-teal-800 px-2 py-0.5 text-[10px] font-bold">
                Lead Oversight
              </span>
            )}
          </div>
          <h1 className="text-2xl font-bold tracking-tight text-brand-ink mt-1">
            Task Management
          </h1>
          <p className="text-xs text-brand-muted mt-0.5">
            Coordinate workloads, review progress updates, track blockers, and monitor delivery deadlines.
          </p>
        </div>

        <button
          onClick={() => setIsCreateOpen(true)}
          className="brand-gradient inline-flex items-center gap-2 px-4 py-2.5 rounded-xl text-white text-xs font-semibold shadow-lg shadow-brand-indigo/20 hover:opacity-95 transition"
        >
          <Plus size={16} />
          Create New Task
        </button>
      </div>

      {/* Metric Cards Row */}
      {summary && (
        <div className="grid grid-cols-2 sm:grid-cols-3 xl:grid-cols-6 gap-3">
          <div className="rounded-2xl border border-brand-border bg-white p-4 shadow-sm">
            <p className="text-[11px] font-semibold text-brand-muted uppercase">Total</p>
            <p className="text-2xl font-bold text-brand-ink mt-1">{summary.total}</p>
          </div>
          <div className="rounded-2xl border border-sky-100 bg-sky-50/50 p-4 shadow-sm">
            <p className="text-[11px] font-semibold text-sky-700 uppercase">Open</p>
            <p className="text-2xl font-bold text-sky-900 mt-1">{summary.open}</p>
          </div>
          <div className="rounded-2xl border border-indigo-100 bg-indigo-50/50 p-4 shadow-sm">
            <p className="text-[11px] font-semibold text-indigo-700 uppercase">New</p>
            <p className="text-2xl font-bold text-indigo-900 mt-1">{summary.new}</p>
          </div>
          <div className="rounded-2xl border border-amber-100 bg-amber-50/50 p-4 shadow-sm">
            <p className="text-[11px] font-semibold text-amber-700 uppercase">Due Soon</p>
            <p className="text-2xl font-bold text-amber-900 mt-1">{summary.due_soon}</p>
          </div>
          <div className="rounded-2xl border border-rose-100 bg-rose-50/50 p-4 shadow-sm">
            <p className="text-[11px] font-semibold text-rose-700 uppercase">Overdue</p>
            <p className="text-2xl font-bold text-rose-900 mt-1">{summary.overdue}</p>
          </div>
          <div className="rounded-2xl border border-emerald-100 bg-emerald-50/50 p-4 shadow-sm">
            <p className="text-[11px] font-semibold text-emerald-700 uppercase">Completed</p>
            <p className="text-2xl font-bold text-emerald-900 mt-1">{summary.completed}</p>
          </div>
        </div>
      )}

      {/* Filter Tabs & Search Bar */}
      <div className="rounded-2xl border border-brand-border bg-white p-4 shadow-sm space-y-4">
        {/* Tabs */}
        <div className="flex items-center gap-1.5 overflow-x-auto pb-1 border-b border-brand-border/60">
          {tabFilters.map((tab) => {
            const isActive = currentView === tab.id;
            return (
              <button
                key={tab.id}
                onClick={() => setCurrentView(tab.id)}
                className={`flex items-center gap-2 px-3.5 py-2 rounded-xl text-xs font-semibold whitespace-nowrap transition ${
                  isActive
                    ? "bg-brand-indigo text-white shadow-md shadow-brand-indigo/15"
                    : "text-brand-muted hover:text-brand-ink hover:bg-slate-100"
                }`}
              >
                <span>{tab.label}</span>
                {tab.count !== undefined && (
                  <span
                    className={`px-1.5 py-0.5 rounded-full text-[10px] ${
                      isActive ? "bg-white/20 text-white" : "bg-slate-100 text-slate-600"
                    }`}
                  >
                    {tab.count}
                  </span>
                )}
              </button>
            );
          })}
        </div>

        {/* Search & Priority Controls */}
        <div className="flex flex-col sm:flex-row items-center gap-3">
          <div className="relative flex-1 w-full">
            <Search className="absolute left-3 top-2.5 text-brand-muted" size={15} />
            <input
              type="text"
              placeholder="Search tasks by title, assignee, or creator..."
              value={searchQuery}
              onChange={(e) => setSearchQuery(e.target.value)}
              className="w-full pl-9 pr-3 py-2 rounded-xl border border-brand-border text-xs text-brand-ink placeholder:text-brand-muted focus:outline-none focus:border-brand-indigo"
            />
          </div>

          <div className="flex items-center gap-2 w-full sm:w-auto">
            <Filter size={15} className="text-brand-muted shrink-0" />
            <select
              value={priorityFilter}
              onChange={(e) => setPriorityFilter(e.target.value)}
              className="px-3 py-2 rounded-xl border border-brand-border text-xs text-brand-ink bg-white focus:outline-none focus:border-brand-indigo w-full sm:w-auto"
            >
              <option value="all">All Priorities</option>
              <option value="Low">Low</option>
              <option value="Medium">Medium</option>
              <option value="High">High</option>
              <option value="Urgent">Urgent</option>
            </select>
          </div>
        </div>
      </div>

      {/* Task List / Table */}
      <div className="rounded-2xl border border-brand-border bg-white shadow-sm overflow-hidden">
        {loading ? (
          <div className="p-12 text-center text-xs text-brand-muted">
            Loading tasks...
          </div>
        ) : filteredTasks.length === 0 ? (
          <div className="p-12 text-center space-y-2">
            <CheckSquare size={32} className="mx-auto text-brand-muted opacity-50" />
            <p className="font-semibold text-brand-ink text-sm">No tasks found</p>
            <p className="text-xs text-brand-muted">
              There are no tasks matching your current view and search filters.
            </p>
          </div>
        ) : (
          <div className="divide-y divide-brand-border/80">
            {filteredTasks.map((task) => (
              <div
                key={task.id}
                className="p-4 sm:p-5 hover:bg-slate-50/70 transition flex flex-col sm:flex-row items-start sm:items-center justify-between gap-4 cursor-pointer"
                onClick={() => {
                  setSelectedTask(task);
                  setIsDetailOpen(true);
                }}
              >
                <div className="space-y-1.5 flex-1 min-w-0">
                  <div className="flex items-center gap-2 flex-wrap">
                    <PriorityBadge priority={task.priority} />
                    <StatusBadge status={task.status} />
                    {task.is_hidden && <HiddenBadge />}
                    <span className="text-[11px] text-brand-muted">
                      #{task.id}
                    </span>
                  </div>

                  <h3 className="text-sm font-semibold text-brand-ink hover:text-brand-indigo transition truncate">
                    {task.title}
                  </h3>

                  {task.status === "Blocked" && task.blocker_reason && (
                    <p className="text-[11px] text-rose-600 font-medium line-clamp-1">
                      ⚠️ Blocker: {task.blocker_reason}
                    </p>
                  )}

                  <div className="flex items-center gap-4 text-[11px] text-brand-muted flex-wrap">
                    <span>
                      Assignee: <strong className="text-slate-700 font-semibold">{task.assigned_to_name}</strong>
                    </span>
                    <span>•</span>
                    <span>
                      By: <strong className="text-slate-700 font-medium">{task.assigned_by_name}</strong>
                    </span>
                    {task.due_date && (
                      <>
                        <span>•</span>
                        <span className="flex items-center gap-1 font-medium text-slate-700">
                          <Calendar size={12} /> Due: {task.due_date}
                        </span>
                      </>
                    )}
                  </div>
                </div>

                {/* Right controls */}
                <div
                  className="flex items-center gap-2 w-full sm:w-auto justify-between sm:justify-end shrink-0"
                  onClick={(e) => e.stopPropagation()}
                >
                  <select
                    value={task.status}
                    onChange={(e) => handleInitiateStatusChange(task, e.target.value as TaskStatus)}
                    className="px-2.5 py-1.5 rounded-xl border border-brand-border bg-white text-xs font-semibold text-brand-ink hover:border-brand-indigo cursor-pointer outline-none"
                  >
                    <option value="New">New</option>
                    <option value="In Progress">In Progress</option>
                    <option value="Blocked">Blocked</option>
                    <option value="Done">Done</option>
                  </select>

                  <button
                    onClick={() => {
                      setSelectedTask(task);
                      setIsDetailOpen(true);
                    }}
                    className="p-1.5 rounded-lg text-brand-muted hover:text-brand-ink hover:bg-slate-100 transition"
                  >
                    <ChevronRight size={18} />
                  </button>
                </div>
              </div>
            ))}
          </div>
        )}
      </div>

      {/* Modals */}
      <CreateTaskModal
        isOpen={isCreateOpen}
        onClose={() => setIsCreateOpen(false)}
        onSubmit={handleCreateTask}
        users={users}
        currentRole={role}
      />

      <StatusTransitionModal
        isOpen={isTransitionOpen}
        onClose={() => setIsTransitionOpen(false)}
        task={transitionTask}
        targetStatus={targetStatus}
        onConfirm={handleConfirmStatusChange}
      />

      <TaskDetailModal
        isOpen={isDetailOpen}
        onClose={() => setIsDetailOpen(false)}
        task={selectedTask}
        onStatusClick={(st) => {
          if (selectedTask) handleInitiateStatusChange(selectedTask, st);
        }}
        onAddComment={handleAddComment}
        currentRole={role}
      />
    </div>
  );
}


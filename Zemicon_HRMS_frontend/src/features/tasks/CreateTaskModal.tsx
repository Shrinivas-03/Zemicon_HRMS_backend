"use client";

import { useState, useEffect } from "react";
import { X, Plus, Trash2, Link as LinkIcon, Shield } from "lucide-react";
import { UserProfile, TaskPriority } from "@/types/task";

type CreateTaskModalProps = {
  isOpen: boolean;
  onClose: () => void;
  onSubmit: (taskData: {
    title: string;
    description: string;
    assigned_to_id: string;
    assigned_to_name: string;
    priority: TaskPriority;
    start_date?: string;
    due_date?: string;
    is_hidden: boolean;
    links: { title: string; url: string }[];
  }) => Promise<void>;
  users: UserProfile[];
  currentRole: string;
};

export function CreateTaskModal({
  isOpen,
  onClose,
  onSubmit,
  users,
  currentRole,
}: CreateTaskModalProps) {
  const [title, setTitle] = useState("");
  const [description, setDescription] = useState("");
  const [assignedToId, setAssignedToId] = useState(users[0]?.id || "");
  const [priority, setPriority] = useState<TaskPriority>("Medium");
  const [startDate, setStartDate] = useState("");

  useEffect(() => {
    setStartDate(new Date().toISOString().split("T")[0]);
  }, []);
  const [dueDate, setDueDate] = useState("");
  const [isHidden, setIsHidden] = useState(false);
  const [links, setLinks] = useState<{ title: string; url: string }[]>([]);
  const [newLinkTitle, setNewLinkTitle] = useState("");
  const [newLinkUrl, setNewLinkUrl] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  if (!isOpen) return null;

  const handleAddLink = () => {
    if (!newLinkUrl.trim()) return;
    setLinks([...links, { title: newLinkTitle.trim() || newLinkUrl.trim(), url: newLinkUrl.trim() }]);
    setNewLinkTitle("");
    setNewLinkUrl("");
  };

  const handleRemoveLink = (idx: number) => {
    setLinks(links.filter((_, i) => i !== idx));
  };

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!title.trim()) {
      setError("Task title is required.");
      return;
    }

    const assignedUser = users.find((u) => u.id === assignedToId) || users[0];

    try {
      setSubmitting(true);
      setError(null);
      await onSubmit({
        title: title.trim(),
        description: description.trim(),
        assigned_to_id: assignedUser?.id || "u-emp-1",
        assigned_to_name: assignedUser?.name || "Assigned Colleague",
        priority,
        start_date: startDate || undefined,
        due_date: dueDate || undefined,
        is_hidden: isHidden,
        links,
      });
      onClose();
    } catch (err: any) {
      setError(err?.message || "Failed to create task");
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center p-4 bg-[#15102d]/50 backdrop-blur-sm overflow-y-auto">
      <div className="relative w-full max-w-2xl rounded-2xl bg-white p-6 shadow-2xl my-8 border border-brand-border">
        <div className="flex items-center justify-between pb-4 border-b border-brand-border">
          <div>
            <h3 className="text-lg font-bold text-brand-ink">Create New Task</h3>
            <p className="text-xs text-brand-muted mt-0.5">
              Assign work, define priority & schedule, and attach relevant evidence links.
            </p>
          </div>
          <button
            onClick={onClose}
            className="p-1.5 text-brand-muted hover:text-brand-ink rounded-lg hover:bg-slate-100 transition"
          >
            <X size={18} />
          </button>
        </div>

        {error && (
          <div className="mt-4 p-3 bg-rose-50 border border-rose-200 text-rose-700 text-xs rounded-xl">
            {error}
          </div>
        )}

        <form onSubmit={handleSubmit} className="mt-5 space-y-4 text-xs">
          {/* Title */}
          <div>
            <label className="block font-semibold text-brand-ink mb-1.5">
              Task Title <span className="text-rose-500">*</span>
            </label>
            <input
              type="text"
              value={title}
              onChange={(e) => setTitle(e.target.value)}
              placeholder="e.g., Update attendance report export to CSV"
              className="w-full px-3.5 py-2.5 rounded-xl border border-brand-border text-sm text-brand-ink focus:outline-none focus:border-brand-indigo focus:ring-1 focus:ring-brand-indigo"
              required
            />
          </div>

          {/* Description */}
          <div>
            <label className="block font-semibold text-brand-ink mb-1.5">Task Details</label>
            <textarea
              rows={3}
              value={description}
              onChange={(e) => setDescription(e.target.value)}
              placeholder="Provide background, expectations, and instructions..."
              className="w-full px-3.5 py-2.5 rounded-xl border border-brand-border text-xs text-brand-ink focus:outline-none focus:border-brand-indigo focus:ring-1 focus:ring-brand-indigo"
            />
          </div>

          {/* Assignee & Priority */}
          <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
            <div>
              <label className="block font-semibold text-brand-ink mb-1.5">
                Assign To <span className="text-rose-500">*</span>
              </label>
              <select
                value={assignedToId}
                onChange={(e) => setAssignedToId(e.target.value)}
                className="w-full px-3 py-2 rounded-xl border border-brand-border bg-white text-xs font-medium text-brand-ink focus:outline-none focus:border-brand-indigo"
              >
                {users.map((u) => (
                  <option key={u.id} value={u.id}>
                    {u.name} ({u.role.toUpperCase()} - {u.department})
                  </option>
                ))}
              </select>
            </div>

            <div>
              <label className="block font-semibold text-brand-ink mb-1.5">Priority</label>
              <select
                value={priority}
                onChange={(e) => setPriority(e.target.value as TaskPriority)}
                className="w-full px-3 py-2 rounded-xl border border-brand-border bg-white text-xs font-medium text-brand-ink focus:outline-none focus:border-brand-indigo"
              >
                <option value="Low">Low</option>
                <option value="Medium">Medium</option>
                <option value="High">High</option>
                <option value="Urgent">Urgent</option>
              </select>
            </div>
          </div>

          {/* Dates */}
          <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
            <div>
              <label className="block font-semibold text-brand-ink mb-1.5">Start Date</label>
              <input
                type="date"
                value={startDate}
                onChange={(e) => setStartDate(e.target.value)}
                className="w-full px-3 py-2 rounded-xl border border-brand-border text-xs text-brand-ink focus:outline-none focus:border-brand-indigo"
              />
            </div>
            <div>
              <label className="block font-semibold text-brand-ink mb-1.5">Due Date</label>
              <input
                type="date"
                value={dueDate}
                onChange={(e) => setDueDate(e.target.value)}
                className="w-full px-3 py-2 rounded-xl border border-brand-border text-xs text-brand-ink focus:outline-none focus:border-brand-indigo"
              />
            </div>
          </div>

          {/* Hide Task Checkbox */}
          <div className="rounded-xl border border-purple-200/80 bg-purple-50/50 p-3.5">
            <label className="flex items-start gap-3 cursor-pointer">
              <input
                type="checkbox"
                checked={isHidden}
                onChange={(e) => setIsHidden(e.target.checked)}
                className="mt-0.5 rounded text-brand-purple focus:ring-brand-purple"
              />
              <div>
                <span className="font-semibold text-brand-ink flex items-center gap-1.5">
                  <Shield size={14} className="text-brand-purple" />
                  Hide Task (Restricted Visibility)
                </span>
                <p className="text-[11px] text-brand-muted mt-0.5 leading-relaxed">
                  When selected, this task is visible only to you (creator), the assignee, Leads, and Admins.
                </p>
              </div>
            </label>
          </div>

          {/* Evidence Links */}
          <div className="border-t border-brand-border pt-3">
            <label className="block font-semibold text-brand-ink mb-1.5 flex items-center gap-1.5">
              <LinkIcon size={14} className="text-brand-indigo" />
              Evidence & Reference Links (Optional)
            </label>
            <div className="flex gap-2 mb-2">
              <input
                type="text"
                placeholder="Title (e.g., Pull Request or Spec)"
                value={newLinkTitle}
                onChange={(e) => setNewLinkTitle(e.target.value)}
                className="w-1/3 px-3 py-1.5 rounded-lg border border-brand-border text-xs"
              />
              <input
                type="url"
                placeholder="https://..."
                value={newLinkUrl}
                onChange={(e) => setNewLinkUrl(e.target.value)}
                className="flex-1 px-3 py-1.5 rounded-lg border border-brand-border text-xs"
              />
              <button
                type="button"
                onClick={handleAddLink}
                className="px-3 py-1.5 bg-slate-100 text-brand-ink rounded-lg hover:bg-slate-200 font-semibold flex items-center gap-1"
              >
                <Plus size={14} /> Add
              </button>
            </div>

            {links.length > 0 && (
              <div className="space-y-1.5 mt-2">
                {links.map((link, idx) => (
                  <div key={idx} className="flex items-center justify-between bg-slate-50 px-3 py-1.5 rounded-lg border border-slate-200">
                    <span className="truncate font-medium text-brand-indigo max-w-sm">
                      {link.title}: <span className="text-slate-500 font-normal">{link.url}</span>
                    </span>
                    <button
                      type="button"
                      onClick={() => handleRemoveLink(idx)}
                      className="text-rose-500 hover:text-rose-700 p-1"
                    >
                      <Trash2 size={13} />
                    </button>
                  </div>
                ))}
              </div>
            )}
          </div>

          {/* Action buttons */}
          <div className="flex items-center justify-end gap-3 pt-4 border-t border-brand-border">
            <button
              type="button"
              onClick={onClose}
              className="px-4 py-2 rounded-xl border border-brand-border text-brand-ink font-semibold hover:bg-slate-50 transition"
            >
              Cancel
            </button>
            <button
              type="submit"
              disabled={submitting}
              className="brand-gradient px-5 py-2 rounded-xl text-white font-semibold shadow-md shadow-brand-indigo/20 hover:opacity-95 transition disabled:opacity-50"
            >
              {submitting ? "Creating..." : "Create Task"}
            </button>
          </div>
        </form>
      </div>
    </div>
  );
}

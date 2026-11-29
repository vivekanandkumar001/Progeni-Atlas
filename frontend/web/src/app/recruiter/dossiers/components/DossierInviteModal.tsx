import React, { useState } from 'react';
import { X } from 'lucide-react';
import { apiFetch } from '@/lib/api';
import { useToast } from '@/lib/hooks/useToast';

interface DossierInviteModalProps {
  isOpen: boolean;
  onClose: () => void;
  jobProfiles: Array<{ id: string; title: string }>;
  onSuccess: () => void;
}

export function DossierInviteModal({
  isOpen,
  onClose,
  jobProfiles,
  onSuccess,
}: DossierInviteModalProps) {
  const { showToast } = useToast();
  const [inviteName, setInviteName] = useState('');
  const [inviteEmail, setInviteEmail] = useState('');
  const [inviteJobId, setInviteJobId] = useState('');
  const [inviting, setInviting] = useState(false);

  if (!isOpen) return null;

  const handleInviteSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!inviteEmail || !inviteJobId) return;

    setInviting(true);
    try {
      const res = await apiFetch('/api/recruiter/invite-candidate', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        credentials: 'include',
        body: JSON.stringify({
          candidateEmail: inviteEmail,
          candidateName: inviteName,
          jobProfileId: inviteJobId,
        }),
      });

      if (!res.ok) {
        const body = await res.json().catch(() => ({}));
        throw new Error(body.error || `Invite failed (${res.status})`);
      }
      showToast(`AI Interview screening link dispatched to ${inviteEmail}!`, 'success');
      setInviteName('');
      setInviteEmail('');
      setInviteJobId('');
      onSuccess();
      onClose();
    } catch (err) {
      showToast((err as Error)?.message || 'Invite failed.', 'error');
    } finally {
      setInviting(false);
    }
  };

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center p-4 bg-scrim backdrop-blur-sm animate-fadeIn">
      <div className="w-full max-w-md p-6 rounded-2xl bg-surface border border-line space-y-5 shadow-2xl">
        <div className="flex items-center justify-between border-b border-line pb-3">
          <h3 className="text-base font-bold text-ink">Invite Candidate</h3>
          <button
            type="button"
            onClick={onClose}
            className="text-ink-muted hover:text-ink cursor-pointer"
          >
            <X className="w-5 h-5" />
          </button>
        </div>
        <form onSubmit={handleInviteSubmit} className="space-y-4">
          <div className="space-y-1">
            <label className="text-xs text-ink">Candidate Name</label>
            <input
              type="text"
              required
              value={inviteName}
              onChange={(e) => setInviteName(e.target.value)}
              className="w-full px-3.5 py-2.5 rounded-xl bg-inset border border-line text-sm text-ink focus:outline-none focus:border-indigo-500"
            />
          </div>
          <div className="space-y-1">
            <label className="text-xs text-ink">Candidate Email</label>
            <input
              type="email"
              required
              value={inviteEmail}
              onChange={(e) => setInviteEmail(e.target.value)}
              className="w-full px-3.5 py-2.5 rounded-xl bg-inset border border-line text-sm text-ink focus:outline-none focus:border-indigo-500"
            />
          </div>
          <div className="space-y-1">
            <label className="text-xs text-ink">Job Profile</label>
            <select
              required
              value={inviteJobId}
              onChange={(e) => setInviteJobId(e.target.value)}
              className="w-full px-3.5 py-2.5 rounded-xl bg-inset border border-line text-sm text-ink focus:outline-none focus:border-indigo-500 cursor-pointer"
            >
              <option value="">Select a job profile</option>
              {jobProfiles.map((job, idx) => (
                <option key={`${job.id}-${idx}`} value={job.id}>
                  {job.title}
                </option>
              ))}
            </select>
          </div>
          <button
            type="submit"
            disabled={inviting || !inviteJobId}
            className="w-full py-2.5 rounded-xl bg-indigo-600 hover:bg-indigo-500 text-white font-bold text-xs cursor-pointer disabled:opacity-50 transition-colors"
          >
            {inviting ? 'Sending...' : 'Send Screening Invite'}
          </button>
        </form>
      </div>
    </div>
  );
}

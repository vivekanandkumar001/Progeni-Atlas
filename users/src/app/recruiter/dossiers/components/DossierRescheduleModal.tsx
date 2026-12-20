import React, { useState, useEffect } from 'react';
import { X, Calendar, Clock, RefreshCw, Send } from 'lucide-react';
import { apiFetch } from '@/lib/api';
import { useToast } from '@/lib/hooks/useToast';
import { formatInterviewDateTime } from '@/lib/recruiter-dashboard';
import type { CandidateDossier } from '@/app/recruiter/dashboard/dashboard-types';

interface DossierRescheduleModalProps {
  candidate: CandidateDossier | null;
  onClose: () => void;
  onSuccess: (sessionId: string, newDate: string, newTime: string, updatedIso: string) => void;
}

export function DossierRescheduleModal({
  candidate,
  onClose,
  onSuccess,
}: DossierRescheduleModalProps) {
  const { showToast } = useToast();
  const [rescheduleDate, setRescheduleDate] = useState('');
  const [rescheduleTime, setRescheduleTime] = useState('10:00');
  const [rescheduleMessage, setRescheduleMessage] = useState('');
  const [rescheduleNotify, setRescheduleNotify] = useState(true);
  const [rescheduling, setRescheduling] = useState(false);

  useEffect(() => {
    if (!candidate) return;
    if (candidate.scheduledDate) {
      setRescheduleDate(candidate.scheduledDate);
      setRescheduleTime(candidate.scheduledTime || '10:00');
    } else if (candidate.scheduledAt) {
      try {
        const d = new Date(candidate.scheduledAt);
        setRescheduleDate(d.toISOString().split('T')[0]);
        const hh = String(d.getHours()).padStart(2, '0');
        const mm = String(d.getMinutes()).padStart(2, '0');
        setRescheduleTime(`${hh}:${mm}`);
      } catch {
        setRescheduleDate(new Date().toISOString().split('T')[0]);
        setRescheduleTime('10:00');
      }
    } else {
      setRescheduleDate(new Date().toISOString().split('T')[0]);
      setRescheduleTime('10:00');
    }
    setRescheduleMessage('');
    setRescheduleNotify(true);
  }, [candidate]);

  if (!candidate) return null;

  const curSlot = formatInterviewDateTime(
    candidate.scheduledAt,
    candidate.scheduledDate,
    candidate.scheduledTime
  );

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!candidate?.sessionId || !rescheduleDate) return;
    try {
      setRescheduling(true);
      const res = await apiFetch(`/api/recruiter/sessions/${candidate.sessionId}/reschedule`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        credentials: 'include',
        body: JSON.stringify({
          interviewDate: rescheduleDate,
          interviewTime: rescheduleTime,
          message: rescheduleMessage,
          notify: rescheduleNotify,
        }),
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(data.error || 'Failed to reschedule');
      showToast(
        `Interview rescheduled for ${candidate.name}${rescheduleNotify ? ' and notification sent!' : '.'}`,
        'success'
      );
      const updated = data.scheduledAt || `${rescheduleDate}T${rescheduleTime}:00`;
      onSuccess(candidate.sessionId, rescheduleDate, rescheduleTime, updated);
      onClose();
    } catch (err: any) {
      showToast(err?.message || 'Failed to reschedule', 'error');
    } finally {
      setRescheduling(false);
    }
  };

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/60 backdrop-blur-sm p-4 animate-fadeIn">
      <div className="bg-surface border border-line rounded-2xl max-w-lg w-full p-6 shadow-2xl space-y-6 relative max-h-[90vh] overflow-y-auto">
        <div className="flex items-start justify-between">
          <div className="flex items-center gap-2">
            <div className="p-2 rounded-xl bg-amber-500/10 text-amber-500">
              <Calendar className="w-5 h-5" />
            </div>
            <div>
              <h2 className="text-xl font-bold text-ink">Reschedule Interview</h2>
              <p className="text-xs text-ink-muted">Update slot and notify candidate</p>
            </div>
          </div>
          <button
            type="button"
            onClick={onClose}
            className="p-1.5 rounded-lg text-ink-muted hover:text-ink cursor-pointer"
          >
            <X className="w-5 h-5" />
          </button>
        </div>

        <div className="p-4 rounded-2xl bg-inset space-y-2">
          <p className="font-semibold text-sm text-ink">
            {candidate.name} ({candidate.email})
          </p>
          <p className="text-xs text-ink-muted font-mono">Role: {candidate.targetPosition}</p>
          {curSlot.isScheduled && (
            <p className="text-xs font-mono text-accent-indigo">
              Current Slot: {curSlot.date} {curSlot.time ? `at ${curSlot.time}` : ''}
            </p>
          )}
        </div>

        <form onSubmit={handleSubmit} className="space-y-4">
          <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
            <div className="space-y-1.5">
              <label className="text-xs font-medium text-ink flex items-center gap-1.5">
                <Calendar className="w-3.5 h-3.5 text-accent-indigo" />
                <span>New Date</span>
                <span className="text-accent-rose">*</span>
              </label>
              <input
                type="date"
                required
                value={rescheduleDate}
                onChange={(e) => setRescheduleDate(e.target.value)}
                className="w-full px-3.5 py-2.5 rounded-xl bg-inset border border-line text-ink text-sm focus:outline-none focus:border-indigo-500"
              />
            </div>

            <div className="space-y-1.5">
              <label className="text-xs font-medium text-ink flex items-center gap-1.5">
                <Clock className="w-3.5 h-3.5 text-accent-cyan" />
                <span>New Time (UTC)</span>
                <span className="text-accent-rose">*</span>
              </label>
              <input
                type="time"
                required
                value={rescheduleTime}
                onChange={(e) => setRescheduleTime(e.target.value)}
                className="w-full px-3.5 py-2.5 rounded-xl bg-inset border border-line text-ink text-sm focus:outline-none focus:border-indigo-500"
              />
            </div>
          </div>

          <div className="space-y-1.5">
            <label className="text-xs font-medium text-ink">Note for Candidate (Optional)</label>
            <textarea
              rows={2}
              placeholder="Please enter a note for candidate (e.g., Rescheduled due to hiring team availability)"
              value={rescheduleMessage}
              onChange={(e) => setRescheduleMessage(e.target.value)}
              className="w-full px-3.5 py-2 rounded-xl bg-inset border border-line text-ink text-xs focus:outline-none focus:border-indigo-500 resize-none"
            />
          </div>

          <div className="flex items-center gap-2.5 p-3 rounded-xl bg-indigo-500/5">
            <input
              type="checkbox"
              id="notifyCandDossierModal"
              checked={rescheduleNotify}
              onChange={(e) => setRescheduleNotify(e.target.checked)}
              className="w-4 h-4 rounded text-indigo-600 focus:ring-indigo-500 border-line bg-inset cursor-pointer"
            />
            <label htmlFor="notifyCandDossierModal" className="text-xs text-ink cursor-pointer select-none">
              <span className="font-semibold">Notify Candidate</span> (Sends in-app notification & official email)
            </label>
          </div>

          <div className="flex items-center justify-end gap-3 pt-3 border-t border-line">
            <button
              type="button"
              onClick={onClose}
              disabled={rescheduling}
              className="px-4 py-2 rounded-xl bg-surface-2 hover:bg-surface-3 text-ink text-xs font-semibold cursor-pointer disabled:opacity-50"
            >
              Cancel
            </button>
            <button
              type="submit"
              disabled={rescheduling}
              className="inline-flex items-center gap-2 px-5 py-2 rounded-xl bg-gradient-to-r from-amber-500 to-orange-500 hover:from-amber-400 hover:to-orange-400 text-white text-xs font-bold shadow-lg shadow-amber-500/20 cursor-pointer disabled:opacity-50"
            >
              {rescheduling ? (
                <>
                  <RefreshCw className="w-3.5 h-3.5 animate-spin" />
                  <span>Updating...</span>
                </>
              ) : (
                <>
                  <Send className="w-3.5 h-3.5" />
                  <span>Confirm & Notify</span>
                </>
              )}
            </button>
          </div>
        </form>
      </div>
    </div>
  );
}

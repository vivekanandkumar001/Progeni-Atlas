'use client';

import React, { useCallback, useEffect, useState } from 'react';
import { FileText } from 'lucide-react';
import { fetchCandidateResumes, formatBytes, type CandidateResume } from '@/lib/api';
import { LOADING_RESUME } from '@/constants/ui_strings';

export const ResumeSyncFooter: React.FC = () => {
  const [resume, setResume] = useState<CandidateResume | null>(null);
  const [loaded, setLoaded] = useState(false);

  const loadResume = useCallback(() => {
    void (async () => {
      const resumes = await fetchCandidateResumes();
      const active = (resumes ?? []).find((item) => item.is_active) ?? (resumes ?? [])[0] ?? null;
      setResume(active);
      setLoaded(true);
    })();
  }, []);

  useEffect(() => {
    loadResume();
  }, [loadResume]);

  const fileName = resume?.file_name?.trim() || '';
  const fileSize = resume ? formatBytes(resume.file_size_bytes ?? resume.file_size ?? resume.fileSizeBytes) : null;

  return (
    <div className="flex items-center gap-2.5 border-t border-line pt-4">
      <div className="p-2 rounded-lg bg-cyan-500/10 text-accent-cyan shrink-0">
        <FileText className="w-4 h-4" />
      </div>
      <div className="flex min-w-0 flex-wrap items-baseline gap-x-2 gap-y-0.5">
        <span className="text-sm font-medium text-ink truncate" title={fileName || undefined}>
          {!loaded ? LOADING_RESUME : fileName || 'No resume uploaded yet'}
        </span>
        {fileSize && (
          <span className="text-xs text-ink-muted font-mono">({fileSize})</span>
        )}
      </div>
    </div>
  );
};

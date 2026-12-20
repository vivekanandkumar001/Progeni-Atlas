'use client';

import { useCallback, useEffect, useRef, useState } from 'react';

export interface ToastState {
  text: string;
  type: 'success' | 'error';
}

export type showToastFn = (text: string, type?: 'success' | 'error') => void;

export function useToast() {
  const [toastMessage, setToastMessage] = useState<ToastState | null>(null);
  const timerRef = useRef<ReturnType<typeof setTimeout> | null>(null);

  useEffect(() => {
    return () => {
      if (timerRef.current !== null) {
        clearTimeout(timerRef.current);
        timerRef.current = null;
      }
    };
  }, []);

  const showToast: showToastFn = useCallback((text, type = 'success') => {
    if (timerRef.current !== null) {
      clearTimeout(timerRef.current);
    }
    setToastMessage({ text, type });
    timerRef.current = setTimeout(() => {
      timerRef.current = null;
      setToastMessage(null);
    }, 4000);
  }, []);

  return { toastMessage, showToast };
}

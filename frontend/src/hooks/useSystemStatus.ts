import { useEffect, useState } from 'react';
import { getDatabaseHealth, getSystemInfo } from '../services/api';

export function useSystemStatus() {
  const [status, setStatus] = useState<'checking' | 'connected' | 'unavailable'>('checking');
  useEffect(() => {
    const controller = new AbortController();
    const timeout = window.setTimeout(() => controller.abort(), 8000);
    Promise.all([getSystemInfo(controller.signal), getDatabaseHealth(controller.signal)])
      .then(([, health]) => setStatus(health.status === 'healthy' ? 'connected' : 'unavailable'))
      .catch(() => setStatus('unavailable'));
    return () => { controller.abort(); window.clearTimeout(timeout); };
  }, []);
  return status;
}

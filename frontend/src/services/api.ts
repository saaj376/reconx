import { config } from './config';
import type { Health, SystemInfo } from '../types/system';

export async function apiGet<T>(path: string, signal?: AbortSignal): Promise<T> {
  const response = await fetch(`${config.apiBaseUrl}${path}`, { signal, headers: { Accept: 'application/json' } });
  if (!response.ok) throw new Error(`Service request failed (${response.status})`);
  return response.json() as Promise<T>;
}
export const getSystemInfo = (signal?: AbortSignal) => apiGet<SystemInfo>('/api/v1/system/info', signal);
export const getDatabaseHealth = (signal?: AbortSignal) => apiGet<Health>('/health/database', signal);

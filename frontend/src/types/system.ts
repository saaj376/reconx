export interface SystemInfo { name: string; version: string; api_version: string; stage: string }
export interface Health { status: 'healthy' | 'unhealthy'; service: string }

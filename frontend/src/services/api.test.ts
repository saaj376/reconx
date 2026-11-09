import { expect, it, vi } from 'vitest';
import { getSystemInfo } from './api';
it('surfaces unsuccessful API responses', async () => {
  vi.stubGlobal('fetch', vi.fn().mockResolvedValue({ ok: false, status: 503 }));
  await expect(getSystemInfo()).rejects.toThrow('503');
});
it('passes cancellation to fetch', async () => {
  const fetchMock = vi.fn().mockResolvedValue({ ok: true, json: async () => ({ name: 'ReconX' }) });
  vi.stubGlobal('fetch', fetchMock);
  const controller = new AbortController();
  expect(await getSystemInfo(controller.signal)).toEqual({ name: 'ReconX' });
  expect(fetchMock).toHaveBeenCalledWith(expect.stringContaining('/api/v1/system/info'), expect.objectContaining({ signal: controller.signal }));
});

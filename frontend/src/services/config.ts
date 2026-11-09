/** Only VITE_ variables are public. Never place secrets in them. */
const apiBaseUrl = (import.meta.env.VITE_API_BASE_URL || 'http://localhost:8000').replace(/\/$/, '');
if (!/^https?:\/\//.test(apiBaseUrl)) throw new Error('VITE_API_BASE_URL must be an absolute HTTP(S) URL');
export const config = Object.freeze({ apiBaseUrl });

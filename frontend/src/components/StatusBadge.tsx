export function StatusBadge({ status }: { status: 'checking' | 'connected' | 'unavailable' }) {
  return <span className={`status-badge ${status}`} role="status"><span className="status-dot" />
    {status === 'checking' ? 'Checking services' : status === 'connected' ? 'Services connected' : 'Services unavailable'}
  </span>;
}

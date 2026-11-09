export function PlaceholderPage({ title, description }: { title: string; description: string }) {
  return <><div className="eyebrow">WORKSPACE / {title.toUpperCase()}</div>
    <div className="page-heading"><div><h1>{title}</h1><p>{description}</p></div><span className="stage-badge">Stage 01 · Foundation</span></div>
    <section className="panel placeholder"><div className="placeholder-symbol" aria-hidden="true">⊞</div><span className="eyebrow">FOUNDATION READY</span><h2>{title === 'Dashboard' ? 'Your financial workspace starts here' : `${title} is on the roadmap`}</h2><p>Functionality will be implemented in subsequent stages.<br/>No financial data is connected or processed in Stage 1.</p></section>
    <section className="principle"><span aria-hidden="true">◇</span><div><h3>Evidence first. Always.</h3><p>Financial truth comes from deterministic, auditable rules and source evidence. AI may investigate and explain, but cannot determine financial truth or authorize financial operations.</p></div></section>
    {title === 'Dashboard' && <div className="foundation-grid"><article className="panel"><span className="eyebrow">01 / PLATFORM</span><h3>A connected foundation</h3><p>Versioned API, PostgreSQL connectivity, and a modular workspace for the stages ahead.</p></article><article className="panel"><span className="eyebrow">02 / NEXT STAGES</span><h3>Built for financial clarity</h3><p>Future modules will introduce ingestion, reconciliation, integrity checks, and evidence-grounded investigations.</p></article></div>}
  </>;
}

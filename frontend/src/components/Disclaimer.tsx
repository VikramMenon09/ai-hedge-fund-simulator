export function Disclaimer({ text }: { text?: string }) {
  const body = text && text.trim()
    ? text
    : "Results come from historical data and a simplified model. Past performance does not predict future results. No real trade is ever placed.";
  const hasStatement = /investment advice/i.test(body);
  return (
    <p className="disclaimer" role="note">
      <strong>{hasStatement ? "Simulation only." : "Simulation, not investment advice."}</strong> {body}
    </p>
  );
}

import type { Me } from "../api";

export function Identity(props: { me: Me; onLogout: () => void }) {
  const { me, onLogout } = props;
  const scope = Object.entries(me.attributes);
  return (
    <section className="card identity">
      <div>
        <strong>{me.username}</strong>
        <span className="muted"> · {me.roles.join(", ") || "no platform role"}</span>
        {scope.map(([k, v]) => (
          <span key={k} className="badge">
            {k}: {v}
          </span>
        ))}
      </div>
      <button type="button" onClick={onLogout}>
        Sign out
      </button>
    </section>
  );
}

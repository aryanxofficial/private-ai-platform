// Renders tool results straight from the rows, never from LLM text (architecture §4.2, D18).

export function indianGrouping(n: number): string {
  const sign = n < 0 ? "-" : "";
  const digits = String(Math.round(Math.abs(n)));
  if (digits.length <= 3) return sign + digits;
  const tail = digits.slice(-3);
  let head = digits.slice(0, -3);
  const groups: string[] = [];
  while (head.length > 2) {
    groups.unshift(head.slice(-2));
    head = head.slice(0, -2);
  }
  if (head) groups.unshift(head);
  return `${sign}${[...groups, tail].join(",")}`;
}

export function display(value: unknown, format = "text"): string {
  if (value === null || value === undefined) return "–";
  if (typeof value === "number") {
    if (format === "inr") return `₹${indianGrouping(value)}`;
    return indianGrouping(value);
  }
  return String(value);
}

export interface TableProps {
  columns: string[];
  rows: unknown[][];
  truncated: boolean;
  title?: string | undefined;
  labels?: string[] | undefined;
  formats?: string[] | undefined;
  filters?: { label: string; value: string }[] | undefined;
  notes?: string[] | undefined;
}

export function DataTable(props: TableProps) {
  const { columns, rows, truncated, title, labels, formats, filters, notes } = props;
  return (
    <div className="table-wrap">
      {title && <h3>{title}</h3>}
      {filters && filters.length > 0 && (
        <div className="filters">
          {filters.map((f) => (
            <span key={f.label} className="badge">
              {f.label}: {f.value}
            </span>
          ))}
        </div>
      )}
      {rows.length === 0 ? (
        <p className="muted">No matching rows.</p>
      ) : (
        <table>
          <thead>
            <tr>
              {columns.map((c, i) => (
                <th key={c}>{labels?.[i] ?? c.replace(/_/g, " ")}</th>
              ))}
            </tr>
          </thead>
          <tbody>
            {rows.map((row, i) => (
              <tr key={i}>
                {row.map((cell, j) => (
                  <td key={j} className={typeof cell === "number" ? "num" : undefined}>
                    {display(cell, formats?.[j])}
                  </td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      )}
      {truncated && <p className="muted">Showing the first {rows.length} rows.</p>}
      {notes?.map((n) => (
        <p key={n} className="note">
          {n}
        </p>
      ))}
    </div>
  );
}

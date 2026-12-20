// Renders tool results straight from the rows, never from LLM text (architecture §4.2).

function display(value: unknown): string {
  if (value === null || value === undefined) return "";
  if (typeof value === "number") return value.toLocaleString("en-IN");
  return String(value);
}

export function DataTable(props: { columns: string[]; rows: unknown[][]; truncated: boolean }) {
  const { columns, rows, truncated } = props;
  if (rows.length === 0) return <p className="muted">No matching rows.</p>;
  return (
    <div className="table-wrap">
      <table>
        <thead>
          <tr>
            {columns.map((c) => (
              <th key={c}>{c.replace(/_/g, " ")}</th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows.map((row, i) => (
            <tr key={i}>
              {row.map((cell, j) => (
                <td key={j} className={typeof cell === "number" ? "num" : undefined}>
                  {display(cell)}
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
      {truncated && <p className="muted">Showing the first {rows.length} rows.</p>}
    </div>
  );
}

import { useState } from "react";
import { api, ApiError, type ParamSchema, type Tool, type ToolResult } from "../api";
import { DataTable } from "./DataTable";

// Developer panel: runs a permitted tool directly through the same policy gate the
// assistant will use. Only works when the API has BYON_ENABLE_TOOL_API on (dev).

export function coerce(schema: ParamSchema, raw: string): unknown {
  if (raw === "") return undefined;
  if (schema.type === "integer" || schema.type === "number") return Number(raw);
  if (schema.type === "boolean") return raw === "true";
  return raw;
}

export function buildArgs(tool: Tool, values: Record<string, string>): Record<string, unknown> {
  const args: Record<string, unknown> = {};
  for (const [name, schema] of Object.entries(tool.parameters.properties)) {
    const value = coerce(schema, values[name] ?? "");
    if (value !== undefined) args[name] = value;
  }
  return args;
}

function Field(props: { name: string; schema: ParamSchema; value: string; onChange: (v: string) => void }) {
  const { name, schema, value, onChange } = props;
  const label = name.replace(/_/g, " ");
  if (schema.enum) {
    return (
      <label>
        {label}
        <select value={value} onChange={(e) => onChange(e.target.value)}>
          <option value="">any</option>
          {schema.enum.map((option) => (
            <option key={String(option)} value={String(option)}>
              {String(option)}
            </option>
          ))}
        </select>
      </label>
    );
  }
  return (
    <label>
      {label}
      <input
        value={value}
        inputMode={schema.type === "string" ? "text" : "numeric"}
        maxLength={schema.maxLength}
        onChange={(e) => onChange(e.target.value)}
      />
    </label>
  );
}

export function ToolRunner(props: { tools: Tool[] }) {
  const [selected, setSelected] = useState(props.tools[0]?.name ?? "");
  const [values, setValues] = useState<Record<string, string>>({});
  const [result, setResult] = useState<ToolResult | null>(null);
  const [error, setError] = useState<string | null>(null);
  const tool = props.tools.find((t) => t.name === selected);

  if (!tool) return <p className="muted">No data tools are available for your role.</p>;

  async function run(event: React.FormEvent) {
    event.preventDefault();
    if (!tool) return;
    setError(null);
    try {
      setResult(
        await api<ToolResult>(`/v1/tools/${tool.name}/invoke`, {
          method: "POST",
          body: JSON.stringify(buildArgs(tool, values)),
        }),
      );
    } catch (e) {
      setResult(null);
      setError(e instanceof ApiError ? e.message : "request failed");
    }
  }

  return (
    <section className="card">
      <h2>Data tools (developer view)</h2>
      <form onSubmit={run} className="tool-form">
        <label>
          tool
          <select
            value={selected}
            onChange={(e) => {
              setSelected(e.target.value);
              setValues({});
              setResult(null);
            }}
          >
            {props.tools.map((t) => (
              <option key={t.name} value={t.name}>
                {t.name}
              </option>
            ))}
          </select>
        </label>
        {Object.entries(tool.parameters.properties).map(([name, schema]) => (
          <Field
            key={name}
            name={name}
            schema={schema}
            value={values[name] ?? ""}
            onChange={(v) => setValues({ ...values, [name]: v })}
          />
        ))}
        <button type="submit">Run</button>
      </form>
      <p className="muted">{tool.description}</p>
      {error && <p className="error">{error}</p>}
      {result && (
        <DataTable
          title={result.title}
          columns={result.columns}
          labels={result.labels}
          formats={result.formats}
          rows={result.rows}
          truncated={result.truncated}
        />
      )}
    </section>
  );
}

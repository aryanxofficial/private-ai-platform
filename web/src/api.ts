import { accessToken } from "./auth";
import { config } from "./config";

export class ApiError extends Error {
  constructor(
    readonly status: number,
    message: string,
  ) {
    super(message);
  }
}

export async function api<T>(path: string, init: RequestInit = {}): Promise<T> {
  const token = await accessToken();
  if (!token) throw new ApiError(401, "not signed in");
  const response = await fetch(`${config.apiBase}${path}`, {
    ...init,
    headers: { ...init.headers, Authorization: `Bearer ${token}`, "Content-Type": "application/json" },
  });
  if (!response.ok) {
    const body = (await response.json().catch(() => ({}))) as { detail?: string };
    throw new ApiError(response.status, body.detail ?? response.statusText);
  }
  return (await response.json()) as T;
}

export interface Me {
  subject: string;
  username: string;
  roles: string[];
  attributes: Record<string, string>;
  permissions: string[];
  /** Full content retention is on (§6.10): the UI must say so on every screen. */
  payload_retention?: boolean;
}

export interface ParamSchema {
  type: "string" | "integer" | "number" | "boolean";
  description?: string;
  enum?: (string | number)[];
  minimum?: number;
  maximum?: number;
  maxLength?: number;
  pattern?: string;
}

export interface Tool {
  name: string;
  description: string;
  parameters: { properties: Record<string, ParamSchema>; required?: string[] };
}

export interface ToolResult {
  tool: string;
  title: string;
  columns: string[];
  labels: string[];
  formats: string[];
  rows: unknown[][];
  row_count: number;
  truncated: boolean;
}

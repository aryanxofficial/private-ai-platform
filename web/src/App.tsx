import { useEffect, useState } from "react";
import { api, ApiError, type Me, type Tool } from "./api";
import { completeLoginIfCallback, login, logout, userManager } from "./auth";
import { Admin } from "./components/Admin";
import { Chat } from "./components/Chat";
import { Identity } from "./components/Identity";
import { ToolRunner } from "./components/ToolRunner";

type State =
  | { kind: "loading" }
  | { kind: "signed-out" }
  | { kind: "ready"; me: Me; tools: Tool[] }
  | { kind: "error"; message: string };

export function App() {
  const [state, setState] = useState<State>({ kind: "loading" });

  useEffect(() => {
    void (async () => {
      try {
        const fromCallback = await completeLoginIfCallback();
        const user = fromCallback ?? (await userManager.getUser());
        if (!user || user.expired) {
          setState({ kind: "signed-out" });
          return;
        }
        if (fromCallback) await api("/v1/sessions", { method: "POST" }); // audited session start
        const [me, tools] = await Promise.all([api<Me>("/v1/me"), api<Tool[]>("/v1/tools")]);
        setState({ kind: "ready", me, tools });
      } catch (e) {
        if (e instanceof ApiError && e.status === 401) setState({ kind: "signed-out" });
        else setState({ kind: "error", message: e instanceof Error ? e.message : "unexpected error" });
      }
    })();
  }, []);

  return (
    <main>
      <header>
        <h1>BYON</h1>
        <span className="muted">Private AI Platform · AutoSphere Motors (synthetic demo)</span>
      </header>
      {state.kind === "loading" && <p className="muted">Loading…</p>}
      {state.kind === "signed-out" && (
        <section className="card">
          <p>Sign in with your AutoSphere account.</p>
          <button type="button" onClick={() => void login()}>
            Sign in
          </button>
        </section>
      )}
      {state.kind === "error" && <p className="error">{state.message}</p>}
      {state.kind === "ready" && (
        <>
          {state.me.payload_retention && (
            <p className="banner" role="alert">
              Content retention is on for this deployment: your questions and answers are
              stored for a limited period for audit.
            </p>
          )}
          <Identity me={state.me} onLogout={() => void logout()} />
          <Chat />
          <ToolRunner tools={state.tools} />
          <Admin permissions={state.me.permissions} />
        </>
      )}
    </main>
  );
}

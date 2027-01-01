import { InMemoryWebStorage, User, UserManager, WebStorageStateStore } from "oidc-client-ts";
import { config } from "./config";

// Authorization Code + PKCE (S256) against Keycloak (architecture §6.2).
// Tokens live in memory only, never in localStorage. A reload re-runs the redirect,
// which is silent while the Keycloak session is alive.
export const userManager = new UserManager({
  authority: config.authority,
  client_id: config.clientId,
  redirect_uri: config.redirectUri,
  post_logout_redirect_uri: config.postLogoutRedirectUri,
  response_type: "code",
  scope: "openid",
  userStore: new WebStorageStateStore({ store: new InMemoryWebStorage() }),
  automaticSilentRenew: true,
});

export async function completeLoginIfCallback(): Promise<User | null> {
  if (window.location.pathname !== "/callback") return null;
  const user = await userManager.signinRedirectCallback();
  window.history.replaceState({}, "", "/");
  return user;
}

export function login(): Promise<void> {
  return userManager.signinRedirect();
}

export function logout(): Promise<void> {
  return userManager.signoutRedirect();
}

export async function accessToken(): Promise<string | null> {
  const user = await userManager.getUser();
  return user && !user.expired ? user.access_token : null;
}

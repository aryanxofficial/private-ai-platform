// Same origin as the gateway in every environment: no cross-origin token handling.
const origin = window.location.origin;

export const config = {
  // The issuer Keycloak puts in tokens (D16: HTTPS on the gateway).
  authority: "https://localhost:8443/auth/realms/byon-dev",
  clientId: "byon-web",
  redirectUri: `${origin}/callback`,
  postLogoutRedirectUri: `${origin}/`,
  apiBase: "/api",
};

// Same origin as the gateway in every environment: no cross-origin token handling.
const origin = window.location.origin;

export const config = {
  authority: `${window.location.protocol}//localhost:8080/auth/realms/byon-dev`,
  clientId: "byon-web",
  redirectUri: `${origin}/callback`,
  postLogoutRedirectUri: `${origin}/`,
  apiBase: "/api",
};

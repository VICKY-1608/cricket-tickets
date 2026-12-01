// ---------------------------------------------------------------------------
// AUTH — Neon Auth (Managed Better Auth), email + password.
//
// The browser talks to Neon Auth directly (it keeps a session cookie on the
// Neon Auth domain). For our own API we ask Neon Auth for a short-lived JWT
// and send it as "Authorization: Bearer <jwt>"; the Python backend verifies
// it against Neon Auth's public keys (JWKS).
//
// Public interface used by the rest of the app:
//   Auth.init()                       load config + current session (call once)
//   Auth.currentUser()                cached user or null (sync)
//   Auth.signIn(email, password)
//   Auth.signUp(name, email, password)
//   Auth.logout()
//   Auth.token()                      fresh JWT for API calls, or null
// ---------------------------------------------------------------------------
const Auth = (() => {
  let baseUrl = null;
  let user = null;
  let jwt = null;
  let jwtExpiresAt = 0; // ms

  function rememberJwt(token) {
    if (!token) return;
    try {
      const payload = JSON.parse(atob(token.split('.')[1].replace(/-/g, '+').replace(/_/g, '/')));
      jwt = token;
      jwtExpiresAt = payload.exp * 1000;
    } catch {
      /* not a JWT — ignore */
    }
  }

  async function call(method, path, body) {
    const res = await fetch(baseUrl + path, {
      method,
      credentials: 'include', // send/receive the Neon Auth session cookie
      headers: body ? { 'Content-Type': 'application/json' } : {},
      body: body ? JSON.stringify(body) : undefined,
    });
    rememberJwt(res.headers.get('set-auth-jwt'));
    const data = await res.json().catch(() => null);
    if (!res.ok) {
      const err = new Error(friendlyError(data, res.status));
      err.status = res.status;
      throw err;
    }
    return data;
  }

  function friendlyError(data, status) {
    const code = data?.code || '';
    if (code === 'INVALID_EMAIL_OR_PASSWORD') return 'Wrong email or password.';
    if (code === 'USER_ALREADY_EXISTS' || code === 'USER_ALREADY_EXISTS_USE_ANOTHER_EMAIL')
      return 'An account with this email already exists. Try signing in.';
    if (code === 'PASSWORD_TOO_SHORT') return 'Password is too short (at least 8 characters).';
    if (code === 'EMAIL_NOT_VERIFIED') return 'Please verify your email first — check your inbox.';
    if (status === 403 && /origin/i.test(data?.message || ''))
      return 'This site is not allowed by Neon Auth yet. Add it under Auth → Domains in the Neon Console.';
    return data?.message || `Sign-in service error (${status}).`;
  }

  async function refreshSession() {
    try {
      const data = await call('GET', '/get-session');
      user = data?.user ?? null;
      rememberJwt(data?.session?.token);
    } catch {
      user = null;
    }
    if (!user) {
      jwt = null;
      jwtExpiresAt = 0;
    }
    return user;
  }

  async function init() {
    const res = await fetch('/api/config');
    if (!res.ok) throw new Error('Could not load app config.');
    baseUrl = (await res.json()).authUrl.replace(/\/$/, '');
    await refreshSession();
  }

  function currentUser() {
    return user && { id: user.id, name: user.name || user.email, email: user.email };
  }

  async function signIn(email, password) {
    email = (email || '').trim().toLowerCase();
    if (!email || !password) throw new Error('Enter your email and password.');
    await call('POST', '/sign-in/email', { email, password });
    if (!(await refreshSession())) throw new Error('Signed in, but no session was created. Check that cookies are allowed.');
    return currentUser();
  }

  async function signUp(name, email, password) {
    name = (name || '').trim();
    email = (email || '').trim().toLowerCase();
    if (!name) throw new Error('Please enter your name.');
    if (!/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(email)) throw new Error('Please enter a valid email.');
    if ((password || '').length < 8) throw new Error('Password must be at least 8 characters.');
    await call('POST', '/sign-up/email', { name, email, password });
    // If email verification is switched on, there is no session until the user verifies.
    if (!(await refreshSession())) {
      const err = new Error('Account created! Check your email to verify it, then sign in.');
      err.needsVerification = true;
      throw err;
    }
    return currentUser();
  }

  async function logout() {
    user = null;
    jwt = null;
    jwtExpiresAt = 0;
    try {
      await call('POST', '/sign-out', {});
    } catch {
      /* already signed out */
    }
  }

  // A JWT valid for at least another 30 seconds, fetched from Neon Auth if needed.
  async function token() {
    if (!user) return null;
    if (jwt && jwtExpiresAt - Date.now() > 30_000) return jwt;
    try {
      const data = await call('GET', '/token');
      rememberJwt(data?.token);
    } catch (e) {
      if (e.status === 401) user = null;
      return null;
    }
    return jwt;
  }

  return { init, currentUser, signIn, signUp, logout, token };
})();

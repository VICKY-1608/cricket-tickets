// ---------------------------------------------------------------------------
// API CLIENT — talks to the Python backend (backend/main.py) under /api.
// Same function names and return shapes as the old mock, so app.js is unchanged.
// Errors are thrown as Error objects with a .status (401, 404, 409, 400...).
// ---------------------------------------------------------------------------
const API = (() => {
  async function request(method, path, body) {
    const headers = {};
    const token = await Auth.token();
    if (token) headers.Authorization = 'Bearer ' + token;
    if (body) headers['Content-Type'] = 'application/json';

    let res;
    try {
      res = await fetch('/api' + path, { method, headers, body: body ? JSON.stringify(body) : undefined });
    } catch {
      throw Object.assign(new Error('Cannot reach the server. Is it running?'), { status: 0 });
    }
    const data = await res.json().catch(() => null);
    if (!res.ok) {
      const detail = data?.detail;
      let message;
      if (typeof detail === 'string') message = detail; // our API's own error message
      else if (res.status === 404) message = 'The server API was not found (404). The backend may not be deployed.';
      else if (res.status >= 500) message = `The server had a problem (error ${res.status}). Please try again shortly.`;
      else message = `Request failed (error ${res.status}).`;
      throw Object.assign(new Error(message), { status: res.status });
    }
    return data;
  }

  return {
    getStadium: () => request('GET', '/stadium'),
    getMatches: () => request('GET', '/matches'),
    getSeatMap: (matchId) => request('GET', `/matches/${encodeURIComponent(matchId)}/seats`),
    createBooking: ({ matchId, seatIds }) => request('POST', '/bookings', { matchId, seatIds }),
    getBooking: (ref) => request('GET', `/bookings/${encodeURIComponent(ref)}`),
    getMyBookings: () => request('GET', '/me/bookings'),
    cancelBooking: (ref) => request('POST', `/bookings/${encodeURIComponent(ref)}/cancel`),
  };
})();

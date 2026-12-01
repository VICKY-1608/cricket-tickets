// ---------------------------------------------------------------------------
// UI — talks only to API (api.js) and Auth (auth.js).
// Simple hash router:  #/  #/match/:id  #/login  #/bookings  #/booking/:ref
// ---------------------------------------------------------------------------
(() => {
  const $app = document.getElementById('app');
  const $nav = document.getElementById('nav');

  // Seats picked before being sent to sign-in, so they survive the detour.
  let pending = null; // { matchId, seatIds: [] }
  // Guards against an older, slower view finishing after a newer one.
  let renderId = 0;

  // ---- Helpers -------------------------------------------------------------
  const esc = (s) =>
    String(s).replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[c]);
  const money = (n) => '₹' + n.toLocaleString('en-IN');
  const fmtDate = (iso) =>
    new Date(iso).toLocaleString(undefined, {
      weekday: 'short', day: 'numeric', month: 'short', hour: 'numeric', minute: '2-digit',
    });
  const go = (path) => (location.hash = '#' + path);

  function loading() {
    $app.innerHTML = '<p class="muted center">Loading…</p>';
  }
  function showError(err) {
    if (err.status === 401) return go('/login?next=' + encodeURIComponent(currentPath()));
    $app.innerHTML = `
      <div class="card center">
        <h2>Something went wrong</h2>
        <p class="muted">${esc(err.message || err)}</p>
        <a class="btn" href="#/">Back to matches</a>
      </div>`;
  }
  const currentPath = () => (location.hash.slice(1) || '/').split('?')[0];

  // ---- Header --------------------------------------------------------------
  function renderNav() {
    const user = Auth.currentUser();
    $nav.innerHTML = `
      <a href="#/">Matches</a>
      ${user ? '<a href="#/bookings">My bookings</a>' : ''}
      ${
        user
          ? `<span class="user-chip" title="${esc(user.email)}">${esc(user.name)}</span>
             <button class="link-button" id="logout" type="button">Sign out</button>`
          : '<a class="btn btn-small" href="#/login">Sign in</a>'
      }`;
    const logout = document.getElementById('logout');
    if (logout)
      logout.onclick = async () => {
        logout.disabled = true;
        await Auth.logout();
        pending = null;
        go('/');
        route();
      };
  }

  // ---- Views ---------------------------------------------------------------
  async function viewMatches() {
    const t = ++renderId;
    loading();
    let matches;
    try { matches = await API.getMatches(); } catch (e) { return t === renderId && showError(e); }
    if (t !== renderId) return;

    $app.innerHTML = `
      <section class="hero">
        <h1>Upcoming matches</h1>
        <p class="muted">Pick a match, choose your seats, and you're in.</p>
      </section>
      <div class="match-list">
        ${matches.map((m) => `
          <article class="card match">
            <div class="match-meta">
              <span class="tag">${esc(m.format)}</span>
              <span class="muted">${fmtDate(m.startsAt)}</span>
            </div>
            <h2 class="match-title">${esc(m.home)} <span class="vs">vs</span> ${esc(m.away)}</h2>
            <div class="match-foot">
              <span>From <strong>${money(m.fromPrice)}</strong>
                · <span class="${m.seatsLeft < 40 ? 'warn' : 'muted'}">${m.seatsLeft} seats left</span></span>
              ${m.seatsLeft > 0
                ? `<a class="btn" href="#/match/${esc(m.id)}">Book seats</a>`
                : '<span class="tag tag-sold">Sold out</span>'}
            </div>
          </article>`).join('')}
      </div>`;
  }

  async function viewSeats(matchId, notice) {
    const t = ++renderId;
    loading();
    let data;
    try { data = await API.getSeatMap(matchId); } catch (e) { return t === renderId && showError(e); }
    if (t !== renderId) return;

    const { match, stands, maxSeats } = data;
    const priceOf = new Map();
    const labelOf = new Map();
    const available = new Set();
    stands.forEach((st) =>
      st.seats.forEach((s) => {
        priceOf.set(s.id, st.price);
        labelOf.set(s.id, `${st.name} ${s.label}`);
        if (s.status === 'available') available.add(s.id);
      })
    );

    // Restore seats picked before signing in, if they're still free.
    const selected = new Set(
      pending && pending.matchId === matchId ? pending.seatIds.filter((id) => available.has(id)) : []
    );
    pending = null;

    $app.innerHTML = `
      <a class="back" href="#/">← All matches</a>
      <section class="card">
        <div class="match-meta">
          <span class="tag">${esc(match.format)}</span>
          <span class="muted">${fmtDate(match.startsAt)}</span>
        </div>
        <h1 class="match-title">${esc(match.title)}</h1>
        <p class="muted">Select up to ${maxSeats} seats. Tap a seat again to remove it.</p>
        <div class="legend">
          <span><i class="seat-dot available"></i>Available</span>
          <span><i class="seat-dot selected"></i>Your pick</span>
          <span><i class="seat-dot sold"></i>Sold</span>
        </div>
      </section>

      ${notice ? `<div class="alert">${esc(notice)}</div>` : ''}

      <div class="field-banner" aria-hidden="true">PITCH · this way</div>

      ${stands.map((st) => {
        const rows = {};
        st.seats.forEach((s) => (rows[s.row] ||= []).push(s));
        return `
          <section class="card stand">
            <header class="stand-head">
              <h2>${esc(st.name)}</h2>
              <span class="price">${money(st.price)} <span class="muted">/ seat</span></span>
            </header>
            <div class="seat-grid">
              ${Object.entries(rows).map(([row, seats]) => `
                <div class="seat-row">
                  <span class="row-label">${row}</span>
                  ${seats.map((s) => `
                    <button type="button" class="seat ${s.status}"
                      data-seat="${s.id}" aria-label="Seat ${s.label}, ${money(st.price)}"
                      aria-pressed="${selected.has(s.id)}"
                      ${s.status === 'sold' ? 'disabled' : ''}>${s.number}</button>`).join('')}
                </div>`).join('')}
            </div>
          </section>`;
      }).join('')}

      <div class="summary-bar">
        <div>
          <div id="sel-seats" class="muted"></div>
          <div id="sel-total" class="total"></div>
        </div>
        <button id="book" class="btn btn-large" type="button"></button>
      </div>`;

    const $seats = document.getElementById('sel-seats');
    const $total = document.getElementById('sel-total');
    const $book = document.getElementById('book');

    function update() {
      const ids = [...selected];
      const total = ids.reduce((sum, id) => sum + priceOf.get(id), 0);
      $seats.textContent = ids.length
        ? `${ids.length} seat${ids.length > 1 ? 's' : ''}: ${ids.map((id) => labelOf.get(id)).join(', ')}`
        : 'No seats selected';
      $total.textContent = money(total);
      $book.disabled = ids.length === 0;
      $book.textContent = Auth.currentUser() ? 'Confirm booking' : 'Sign in to book';
      $app.querySelectorAll('.seat.available').forEach((b) => {
        b.setAttribute('aria-pressed', selected.has(b.dataset.seat));
      });
    }

    $app.querySelectorAll('.seat.available').forEach((btn) => {
      btn.addEventListener('click', () => {
        const id = btn.dataset.seat;
        if (selected.has(id)) selected.delete(id);
        else if (selected.size >= maxSeats) return flash(`You can book at most ${maxSeats} seats at a time.`);
        else selected.add(id);
        update();
      });
    });

    $book.addEventListener('click', async () => {
      if (!Auth.currentUser()) {
        pending = { matchId, seatIds: [...selected] };
        return go('/login?next=' + encodeURIComponent('/match/' + matchId));
      }
      $book.disabled = true;
      $book.textContent = 'Booking…';
      try {
        const booking = await API.createBooking({ matchId, seatIds: [...selected] });
        go('/booking/' + booking.id + '?new=1');
      } catch (e) {
        if (e.status === 409) {
          pending = { matchId, seatIds: [...selected] };
          return viewSeats(matchId, e.message);
        }
        if (e.status === 401) return showError(e);
        flash(e.message);
        update();
      }
    });

    update();
  }

  function viewLogin(next, mode = 'signin') {
    ++renderId;
    if (Auth.currentUser()) return go(next);
    const signUp = mode === 'signup';
    $app.innerHTML = `
      <section class="card narrow">
        <h1>${signUp ? 'Create an account' : 'Sign in'}</h1>
        <p class="muted">${signUp ? 'Book and manage your tickets in one place.' : 'Welcome back! Sign in to book tickets.'}</p>
        <form id="login-form" novalidate>
          ${signUp ? '<label>Name <input name="name" autocomplete="name" required /></label>' : ''}
          <label>Email <input name="email" type="email" autocomplete="email" required /></label>
          <label>Password
            <input name="password" type="password" minlength="8" required
              autocomplete="${signUp ? 'new-password' : 'current-password'}" />
          </label>
          <p id="login-error" class="error" role="alert"></p>
          <button class="btn btn-large full" type="submit">${signUp ? 'Create account' : 'Sign in'}</button>
        </form>
        <p class="center muted switch-mode">
          ${signUp ? 'Already have an account?' : 'New here?'}
          <button id="switch-mode" class="link-button" type="button">${signUp ? 'Sign in' : 'Create an account'}</button>
        </p>
      </section>`;

    document.getElementById('switch-mode').onclick = () => viewLogin(next, signUp ? 'signin' : 'signup');
    const form = document.getElementById('login-form');
    const $error = document.getElementById('login-error');
    const $submit = form.querySelector('button[type=submit]');
    const { name, email, password } = form.elements;
    (name || email).focus();

    form.addEventListener('submit', async (ev) => {
      ev.preventDefault();
      $error.textContent = '';
      $submit.disabled = true;
      try {
        if (signUp) await Auth.signUp(name.value, email.value, password.value);
        else await Auth.signIn(email.value, password.value);
        renderNav();
        go(next);
      } catch (e) {
        if (e.needsVerification) {
          viewLogin(next, 'signin');
          return flash(e.message);
        }
        $error.textContent = e.message;
        $submit.disabled = false;
      }
    });
  }

  async function viewBooking(ref, isNew) {
    const t = ++renderId;
    loading();
    let b;
    try { b = await API.getBooking(ref); } catch (e) { return t === renderId && showError(e); }
    if (t !== renderId) return;

    const cancelled = b.status === 'cancelled';
    $app.innerHTML = `
      ${isNew ? '<div class="alert alert-success">Booking confirmed! Show this ticket at the gate.</div>' : ''}
      <article class="ticket ${cancelled ? 'is-cancelled' : ''}">
        <div class="ticket-main">
          <p class="muted small">${esc(b.stadium.name)}</p>
          <h1 class="match-title">${esc(b.match.title)}</h1>
          <p>${esc(b.match.format)} · ${fmtDate(b.match.startsAt)}</p>
          <table class="seat-table">
            <thead><tr><th>Seat</th><th>Stand</th><th class="num">Price</th></tr></thead>
            <tbody>
              ${b.seatDetails.map((s) => `
                <tr><td>${esc(s.label)}</td><td>${esc(s.stand)}</td><td class="num">${money(s.price)}</td></tr>`).join('')}
            </tbody>
            <tfoot><tr><td colspan="2">Total</td><td class="num">${money(b.total)}</td></tr></tfoot>
          </table>
        </div>
        <div class="ticket-stub">
          <span class="muted small">Booking ref</span>
          <strong class="ref">${esc(b.id)}</strong>
          <span class="tag ${cancelled ? 'tag-sold' : 'tag-ok'}">${cancelled ? 'Cancelled' : 'Confirmed'}</span>
        </div>
      </article>
      <div class="actions">
        <a class="btn btn-ghost" href="#/bookings">My bookings</a>
        <button class="btn btn-ghost" type="button" onclick="window.print()">Print</button>
        <a class="btn" href="#/">Book another match</a>
      </div>`;
  }

  async function viewMyBookings() {
    const t = ++renderId;
    if (!Auth.currentUser()) return go('/login?next=/bookings');
    loading();
    let list;
    try { list = await API.getMyBookings(); } catch (e) { return t === renderId && showError(e); }
    if (t !== renderId) return;

    if (!list.length) {
      $app.innerHTML = `
        <div class="card center">
          <h1>No bookings yet</h1>
          <p class="muted">Your tickets will show up here.</p>
          <a class="btn" href="#/">Browse matches</a>
        </div>`;
      return;
    }

    $app.innerHTML = `
      <h1>My bookings</h1>
      <div class="booking-list">
        ${list.map((b) => `
          <article class="card booking ${b.status === 'cancelled' ? 'is-cancelled' : ''}">
            <div>
              <div class="match-meta">
                <strong class="ref">${esc(b.id)}</strong>
                <span class="tag ${b.status === 'cancelled' ? 'tag-sold' : 'tag-ok'}">${esc(b.status)}</span>
              </div>
              <h2 class="match-title small-title">${esc(b.match.title)}</h2>
              <p class="muted">${fmtDate(b.match.startsAt)} · ${b.seatDetails.map((s) => esc(s.label)).join(', ')} · ${money(b.total)}</p>
            </div>
            <div class="booking-actions">
              <a class="btn btn-small" href="#/booking/${esc(b.id)}">View ticket</a>
              ${b.status === 'confirmed'
                ? `<button class="btn btn-small btn-danger" data-cancel="${esc(b.id)}" type="button">Cancel</button>`
                : ''}
            </div>
          </article>`).join('')}
      </div>`;

    $app.querySelectorAll('[data-cancel]').forEach((btn) =>
      btn.addEventListener('click', async () => {
        const ref = btn.dataset.cancel;
        if (!confirm(`Cancel booking ${ref}? The seats will be released.`)) return;
        btn.disabled = true;
        try {
          await API.cancelBooking(ref);
          viewMyBookings();
        } catch (e) {
          btn.disabled = false;
          flash(e.message);
        }
      })
    );
  }

  // ---- Toast ---------------------------------------------------------------
  let flashTimer;
  function flash(msg) {
    let el = document.getElementById('toast');
    if (!el) {
      el = document.createElement('div');
      el.id = 'toast';
      el.setAttribute('role', 'status');
      document.body.appendChild(el);
    }
    el.textContent = msg;
    el.classList.add('show');
    clearTimeout(flashTimer);
    flashTimer = setTimeout(() => el.classList.remove('show'), 3000);
  }

  // ---- Router --------------------------------------------------------------
  function route() {
    const [path, query = ''] = (location.hash.slice(1) || '/').split('?');
    const params = new URLSearchParams(query);
    const parts = path.split('/').filter(Boolean);
    renderNav();
    window.scrollTo(0, 0);

    if (parts.length === 0) return viewMatches();
    if (parts[0] === 'match' && parts[1]) return viewSeats(parts[1]);
    if (parts[0] === 'login') return viewLogin(params.get('next') || '/');
    if (parts[0] === 'bookings') return viewMyBookings();
    if (parts[0] === 'booking' && parts[1]) return viewBooking(parts[1], params.has('new'));
    showError(new Error('Page not found.'));
  }

  window.addEventListener('hashchange', route);
  Auth.init()
    .catch((e) => console.error('Auth init failed:', e))
    .finally(route);
})();

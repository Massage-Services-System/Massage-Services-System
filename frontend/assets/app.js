'use strict';
(() => {
  const $ = (selector, root = document) => root.querySelector(selector);
  const $$ = (selector, root = document) => [...root.querySelectorAll(selector)];
  const paths = {
    calendar: '<rect x="3" y="5" width="18" height="16" rx="3"/><path d="M7 3v4m10-4v4M3 11h18m-13 4h1m6 0h1m-8 3h1"/>',
    shield: '<path d="M12 3 20 6v6c0 5-8 9-8 9s-8-4-8-9V6l8-3Z"/><path d="m8 12 3 3 5-6"/>',
    lotus: '<path d="M12 21c-5-3-7-7 0-17 7 10 5 14 0 17Zm0 0C5 21 2 15 2 10c5 0 9 3 10 11Zm0 0c7 0 10-6 10-11-5 0-9 3-10 11Z"/><path d="M7 15C4 12 5 6 5 6l5 4m7 5c3-3 2-9 2-9l-5 4"/>',
    body: '<circle cx="12" cy="4" r="2"/><path d="m8 9-4 5m12-5 4 5M8 8l4 1 4-1m-4 1v7m0 0-4 6m4-6 4 6"/>',
    spark: '<path d="m12 2 2.5 7.5L22 12l-7.5 2.5L12 22l-2.5-7.5L2 12l7.5-2.5L12 2Z"/>',
    stones: '<ellipse cx="12" cy="18" rx="10" ry="4"/><path d="M4 15c-2-5 2-7 8-7s10 2 8 7M7 9c-1-4 1-6 5-6s6 2 5 6"/>',
    hands: '<path d="M3 17V9c0-2 3-2 3 0v4l3-3c2-2 4 0 2 2l-3 4m13 1V9c0-2-3-2-3 0v4l-3-3c-2-2-4 0-2 2l3 4M3 17l5 4m13-4-5 4M9 4l1-2m5 2-1-2"/>',
    leaf: '<path d="M20 3C10 1 2 7 5 15c7 8 17 0 15-12Z"/><path d="m4 21 12-13M7 17l-1-6m5 2 6 1"/>',
    wave: '<path d="M2 8c4-6 6 6 10 0s6 6 10 0M2 14c4-6 6 6 10 0s6 6 10 0M2 20c4-6 6 6 10 0s6 6 10 0"/>',
    close: '<path d="m6 6 12 12M18 6 6 18"/>',
    chevron: '<path d="m6 9 6 6 6-6"/>',
    info: '<circle cx="12" cy="12" r="9"/><path d="M12 11v6m0-10h.01"/>',
    check: '<path d="m5 12 5 5L20 7"/>',
    plus: '<path d="M12 5v14M5 12h14"/>',
    telegram: '<path d="m3 11 18-7-4 17-6-6-3 3 1-6 8-5-10 7-4-3Z"/>',
  };
  const icon = (name) => `<span class="icon" aria-hidden="true"><svg viewBox="0 0 24 24">${paths[name] || paths.lotus}</svg></span>`;
  function icons(root = document) { $$('[data-icon]', root).forEach(el => { el.innerHTML = `<svg viewBox="0 0 24 24" aria-hidden="true">${paths[el.dataset.icon] || paths.lotus}</svg>`; }); }
  const esc = (value) => String(value ?? '').replace(/[&<>"']/g, x => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[x]));
  const state = { services: [], therapists: [], zones: [], zone: null, selected: new Set(), pose: 'front', selecting: false, filter: 'all', token: '', user: null, config: null, visits: [], booking: null, catalogRequest: 0, availabilityRequest: 0, submitting: false, cancelledId: null };
  try { state.token = sessionStorage.getItem('massage.session') || ''; } catch { /* Storage may be disabled in the host. */ }
  const apiBase = (window.MASSAGE_API_BASE || '').replace(/\/$/, '') + '/api/v1';
  async function api(path, options = {}) {
    const headers = { 'Content-Type': 'application/json', ...options.headers };
    if (state.token) headers.Authorization = `Bearer ${state.token}`;
    const controller = new AbortController();
    const timeout = setTimeout(() => controller.abort(), 12000);
    try {
      const response = await fetch(apiBase + path, { ...options, headers, signal: controller.signal });
      const data = await response.json().catch(() => ({}));
      if (!response.ok) {
        if (response.status === 401) { state.user = null; saveToken(''); }
        const error = new Error(data.error?.message || 'Nie udało się wykonać operacji. Spróbuj ponownie.');
        error.code = data.error?.code; error.status = response.status; throw error;
      }
      return data;
    } catch (error) {
      if (error.name === 'AbortError') throw new Error('Serwer odpowiada zbyt długo. Spróbuj ponownie.');
      if (error instanceof TypeError) throw new Error('Brak połączenia z serwerem. Sprawdź internet i spróbuj ponownie.');
      throw error;
    } finally { clearTimeout(timeout); }
  }
  function saveToken(token) { state.token = token; try { token ? sessionStorage.setItem('massage.session', token) : sessionStorage.removeItem('massage.session'); } catch {} }
  try { localStorage.removeItem('massage.session'); } catch {}
  let authPromise;
  async function ensureAuth() {
    if (state.user) return state.user;
    if (authPromise) return authPromise;
    authPromise = (async () => {
      if (state.token) {
        try { state.user = await api('/me'); updateSession(); return state.user; }
        catch (error) { if (error.status !== 401) throw error; saveToken(''); }
      }
      const tg = window.Telegram?.WebApp;
      let result;
      if (tg?.initData) result = await api('/auth/telegram', {method: 'POST', body: JSON.stringify({init_data: tg.initData})});
      else if (state.config?.demo_available) result = await api('/auth/demo', {method: 'POST', body: '{}'});
      else throw new Error('Otwórz aplikację przez @MassageServicesSystem_bot w Telegramie, aby zarezerwować wizytę.');
      saveToken(result.access_token); state.user = result.user; updateSession(); return state.user;
    })();
    try { return await authPromise; } finally { authPromise = null; }
  }
  function updateSession() {
    const label = $('#session-label');
    if (state.user) { label.textContent = state.user.demo ? '✧ Podgląd lokalny' : `✧ Witaj, ${state.user.name}`; label.title = state.user.demo ? 'Rezerwacje testowe — oddzielne od kont Telegram' : ''; }
  }
  let toastTimer;
  function toast(message) { const el = $('#toast'); el.textContent = message; el.hidden = false; clearTimeout(toastTimer); toastTimer = setTimeout(() => { el.hidden = true; }, 4500); }
  function inlineError(id, error) { const el = $(id); el.textContent = error?.message || String(error); el.hidden = false; }
  function localDate(offset = 0) {
    const parts = new Intl.DateTimeFormat('en-CA', {timeZone:'Europe/Warsaw',year:'numeric',month:'2-digit',day:'2-digit'}).formatToParts(new Date());
    const get = type => parts.find(x => x.type === type).value;
    const date = new Date(`${get('year')}-${get('month')}-${get('day')}T12:00:00Z`);
    date.setUTCDate(date.getUTCDate() + offset); return date.toISOString().slice(0,10);
  }
  const formatDate = date => new Intl.DateTimeFormat('pl-PL', {day:'numeric', month:'long', year:'numeric', timeZone:'Europe/Warsaw'}).format(new Date(`${date}T12:00:00Z`));
  function showHome(scrollToCatalog = false) {
    $('#home-view').hidden = false; $('#visits-view').hidden = true;
    $$('[data-nav]').forEach(el => el.classList.toggle('active', el.dataset.nav === (scrollToCatalog ? 'massages' : 'home')));
    if (scrollToCatalog) $('#rituals').scrollIntoView({behavior:'smooth'}); else window.scrollTo({top:0, behavior:'smooth'});
  }
  const bodyParts = {
    head:'M132 28Q150 17 168 28Q179 39 173 61L163 79L137 79L127 61Q121 42 132 28Z',
    neck:'M138 80H162L165 103Q150 113 135 103Z',
    right_shoulder:'M134 102L134 119L112 139L94 128Q97 111 117 107Z',
    left_shoulder:'M166 102L166 119L188 139L206 128Q203 111 183 107Z',
    chest:'M134 122Q150 128 166 122L185 140L183 177Q150 185 117 177L115 140Z',
    abdomen:'M118 182Q150 189 182 182L188 235Q150 246 112 235Z',
    upper_back:'M133 120Q150 127 167 120L185 140L182 182Q150 191 118 182L115 140Z',
    lower_back:'M118 188Q150 196 182 188L187 233Q150 245 113 233Z',
    right_upper_arm:'M93 133L111 142L99 194L82 188Z', left_upper_arm:'M207 133L189 142L201 194L218 188Z',
    right_forearm:'M81 194L98 200L84 256L69 251Z', left_forearm:'M219 194L202 200L216 256L231 251Z',
    right_hand:'M69 256L83 261L79 281L67 292Q59 291 62 282Z', left_hand:'M231 256L217 261L221 281L233 292Q241 291 238 282Z',
    right_armpit:'M111 138L119 147L116 169L106 154Z', left_armpit:'M189 138L181 147L184 169L194 154Z',
    right_hip:'M112 241L145 249L144 275L108 270Z', left_hip:'M188 241L155 249L156 275L192 270Z',
    right_thigh:'M108 277L144 280L139 355Q126 361 114 353Z', left_thigh:'M192 277L156 280L161 355Q174 361 186 353Z',
    right_calf:'M115 363Q128 370 138 363L135 429L119 429Z', left_calf:'M185 363Q172 370 162 363L165 429L181 429Z',
    right_foot:'M119 435L135 435L136 457Q120 467 109 461L110 453Z', left_foot:'M181 435L165 435L164 457Q180 467 191 461L190 453Z'
  };
  const raised = {right_shoulder:'M131 104L132 120L109 135L92 120L96 104Z', right_upper_arm:'M92 106L67 77L51 86L80 126Z', right_forearm:'M51 79L48 42Q51 31 63 37L68 73Z', right_hand:'M48 36L46 17Q48 9 56 13L62 21L63 35Z', right_armpit:'M110 135L118 140L117 164L104 148Z'};
  function renderBody() {
    const focused = document.activeElement?.closest('#body-map [data-zone]')?.dataset.zone;
    const back = state.pose === 'back', up = state.pose === 'raised';
    const torso = 'M135 101Q150 111 165 101L190 126L187 184L195 252L187 287L181 432L191 459L172 467L161 460L155 369L150 303L145 369L139 460L128 467L109 459L119 432L113 287L105 252L113 184L110 126Z';
    const visible = id => !(back && ['chest','abdomen'].includes(id)) && !(!back && ['upper_back','lower_back'].includes(id)) && !(id.includes('armpit') && !(up && id === 'right_armpit'));
    const parts = state.zones.filter(z => bodyParts[z.id] && visible(z.id));
    const mirror = back ? 'transform="translate(300 0) scale(-1 1)"' : '';
    const silhouette = Object.keys(bodyParts).filter(visible).map(id => `<path class="body-base" ${mirror} d="${up && raised[id] ? raised[id] : bodyParts[id]}"/>`).join('');
    $('#body-map').innerHTML = `<title>${state.pose === 'back' ? 'Widok z tyłu' : up ? 'Przód z podniesioną prawą ręką' : 'Widok z przodu'}</title><ellipse cx="150" cy="480" rx="68" ry="6" fill="#dcc38b" opacity=".05"/><path class="body-base" d="${torso}"/>${silhouette}` + parts.map(z => `<g class="body-zone ${state.selected.has(z.id) ? 'selected' : ''}" data-zone="${esc(z.id)}" role="button" tabindex="0" aria-pressed="${state.selected.has(z.id)}" aria-label="${esc(z.name)}, ${z.duration_minutes} minut" ${mirror}><title>${esc(z.name)} · ${z.duration_minutes} min</title><path d="${up && raised[z.id] ? raised[z.id] : bodyParts[z.id]}"/></g>`).join('');
    if (focused) $$('#body-map [data-zone]').find(el => el.dataset.zone === focused)?.focus({preventScroll:true});
    $('#body-side-label').textContent = back ? 'TYŁ CIAŁA' : up ? 'PRAWA RĘKA PODNIESIONA' : 'PRZÓD CIAŁA';
    $$('[data-pose]').forEach(b => { const active = b.dataset.pose === state.pose; b.classList.toggle('active', active); b.setAttribute('aria-pressed', active); });
  }
  function renderZoneList() {
    $('#zone-list').innerHTML = state.zones.map(z => `<button data-zone-choice="${esc(z.id)}" class="${state.selected.has(z.id) ? 'active' : ''}" aria-pressed="${state.selected.has(z.id)}"><span>${esc(z.name)}</span><small>${z.duration_minutes} min</small></button>`).join('');
    $('#selected-zone-tags').innerHTML = state.zones.filter(z => state.selected.has(z.id)).map(z => `<button data-zone-choice="${esc(z.id)}" aria-label="Usuń strefę ${esc(z.name)}">${esc(z.name)} ×</button>`).join('');
    const minutes = state.zones.filter(z => state.selected.has(z.id)).reduce((sum,z) => sum + z.duration_minutes, 0);
    $('#zone-count').textContent = `${state.selected.size} stref`;
    $('#custom-duration').textContent = minutes ? `${minutes} minut` : 'Wybierz strefy';
    $('#custom-price').textContent = minutes ? `${minutes * (state.config?.policy.price_per_minute || 3)} zł` : '';
    $('#custom-book').disabled = !minutes || minutes > 480;
    $('#reset-zone').hidden = !minutes;
    $('#zone-context').hidden = !minutes;
    $('#zone-context').textContent = minutes > 480 ? 'Sesja może trwać maksymalnie 480 minut. Usuń część stref.' : 'Możesz zarezerwować własny zestaw stref lub wybrać gotowy rytuał poniżej.';
    renderBody();
  }
  function selectZone(zone) {
    if (!state.zones.some(z => z.id === zone)) return;
    state.selected.has(zone) ? state.selected.delete(zone) : state.selected.add(zone);
    renderZoneList();
  }
  function renderServices() {
    const services = state.services.filter(s => state.filter === 'all' || s.category === state.filter);
    $('#catalog-count').textContent = `${services.length} ${services.length === 1 ? 'masaż' : services.length < 5 ? 'masaże' : 'masaży'}`;
    $('#service-grid').innerHTML = services.length ? services.map(s => `<article class="service-card"><div class="service-top"><div class="service-icon">${icon(s.icon)}</div><span class="service-category">${esc(s.category)}</span></div><h3>${esc(s.name)}</h3><p>${esc(s.description)}</p><div class="service-bottom"><div class="service-meta"><span class="duration">${s.duration} min</span><span class="price">${s.price} <small>zł</small></span></div><button class="choose-service" data-service="${s.id}" aria-label="Wybierz ${esc(s.name)}">Wybierz</button></div></article>`).join('') : `<div class="empty-state">${icon('lotus')}<p>Brak masaży w tej kategorii dla wybranej strefy.</p><button class="text-link" data-reset-filters>Pokaż wszystkie masaże</button></div>`;
  }
  async function loadCatalog() {
    const requestId = ++state.catalogRequest;
    $('#catalog-error').hidden = true;
    $('#service-grid').innerHTML = '<div class="loading-state"><span class="spinner"></span>Przygotowujemy Twoją chwilę spokoju…</div>';
    try {
      const services = await api('/massages');
      if (requestId !== state.catalogRequest) return;
      state.services = services;
      const categories = [...new Set(services.map(service => service.category))];
      $('#filter-tabs').innerHTML = ['all', ...categories].map(category => `<button data-filter="${esc(category)}" aria-pressed="${state.filter === category}" class="${state.filter === category ? 'active' : ''}">${category === 'all' ? 'Wszystkie' : esc(category)}</button>`).join('');
      renderServices();
    } catch (error) {
      if (requestId !== state.catalogRequest) return;
      $('#service-grid').innerHTML = '<div class="empty-state"><p>Oferta jest chwilowo niedostępna.</p><button class="btn btn-outline" data-retry-catalog>Spróbuj ponownie</button></div>';
      inlineError('#catalog-error', error);
    }
  }
  async function openBooking(serviceId) {
    if (state.submitting) return;
    const custom = Number(serviceId) === state.config.custom_service_id;
    const preset = state.services.find(s => s.id === Number(serviceId));
    if (!preset && !custom) return;
    let quote;
    try { quote = await api('/quote', {method:'POST', body:JSON.stringify({service_id:Number(serviceId), ...(custom ? {zone_ids:[...state.selected]} : {})})}); }
    catch (error) { toast(error.message); return; }
    const service = {...(preset || {id:Number(serviceId), category:'Indywidualny', icon:'body'}), name:quote.name, duration:quote.duration, price:quote.price, zone_ids:quote.zones.map(z => z.id), zone_details:quote.zones};
    if (!state.therapists.length) { toast('Nie udało się wczytać masażystów. Odśwież stronę.'); return; }
    state.booking = { service, therapist: state.therapists[0].id, date: localDate(1), time: null, stage: 0, hold: null };
    state.submitting = false;
    $('#summary-icon').innerHTML = icon(service.icon); $('#summary-category').textContent = service.category;
    $('#summary-name').textContent = service.name; $('#summary-duration').textContent = `${service.duration} minut`; $('#summary-price').textContent = `${service.price} zł`;
    $('#therapist-select').innerHTML = state.therapists.map(t => `<option value="${t.id}">${esc(t.name)}</option>`).join('');
    renderTherapist();
    $('#summary-zones').textContent = service.zone_details.map(z => `${z.name} · ${z.duration_minutes} min`).join(', ');
    $('#booking-date').min = localDate(); $('#booking-date').max = localDate(state.config.policy.horizon_days); $('#booking-date').value = state.booking.date;
    $('#booking-note').value = ''; $('#booking-error').hidden = true; $('#booking-success').hidden = true; $('#booking-body').hidden = false;
    setBookingStage(0); renderQuickDates();
    $('#booking-dialog').showModal();
    await loadAvailability();
  }
  function renderQuickDates() {
    $('#date-quick-list').innerHTML = Array.from({length:5}, (_, i) => {
      const date = localDate(i + 1); const d = new Date(`${date}T12:00:00Z`);
      const day = new Intl.DateTimeFormat('pl-PL', {weekday:'short',timeZone:'Europe/Warsaw'}).format(d);
      const month = new Intl.DateTimeFormat('pl-PL', {month:'short',timeZone:'Europe/Warsaw'}).format(d);
      return `<button type="button" data-quick-date="${date}" class="${date === state.booking.date ? 'active' : ''}" aria-label="${esc(formatDate(date))}" aria-pressed="${date === state.booking.date}"><span>${esc(day)}</span><strong>${d.getUTCDate()}</strong><small>${esc(month)}</small></button>`;
    }).join('');
  }
  async function loadAvailability() {
    const b = state.booking;
    if (!b) return;
    const requestId = ++state.availabilityRequest;
    await releaseHold(b);
    b.time = null; $('#booking-next').disabled = true;
    $('#time-slots').innerHTML = '<div class="loading-state"><span class="spinner"></span>Sprawdzamy wolne terminy…</div>';
    $('#booking-error').hidden = true;
    try {
      const data = await api(`/availability?service_id=${b.service.id}&therapist_id=${b.therapist}&date=${encodeURIComponent(b.date)}&zone_ids=${encodeURIComponent(b.service.zone_ids.join(','))}`);
      if (requestId !== state.availabilityRequest || state.booking !== b) return;
      $('#time-slots').innerHTML = data.slots.length ? data.slots.map(time => `<button type="button" data-time="${time}" aria-pressed="false">${time}</button>`).join('') : '<div class="empty-state">Brak wolnych godzin. Wybierz inną datę lub masażystę.</div>';
    } catch (error) {
      if (requestId !== state.availabilityRequest || state.booking !== b) return;
      $('#time-slots').innerHTML = '<div class="empty-state"><button class="text-link" data-retry-slots>Sprawdź ponownie</button></div>';
      inlineError('#booking-error', error);
    }
  }
  function setBookingStage(stage) {
    state.booking.stage = stage;
    $('#booking-select-step').hidden = stage !== 0; $('#booking-review-step').hidden = stage !== 1;
    $('#booking-back').hidden = stage !== 1;
    $('#booking-next').textContent = stage === 0 ? 'Sprawdź rezerwację' : 'Potwierdź rezerwację';
    $('#booking-next').disabled = !state.booking.time;
    $('#step-choice').classList.toggle('active', stage >= 0); $('#step-summary').classList.toggle('active', stage >= 1); $('#step-done').classList.remove('active');
    if (stage === 1) {
      const b = state.booking; const therapist = state.therapists.find(t => t.id === b.therapist);
      $('#review-details').innerHTML = `<dl><dt>Masaż</dt><dd>${esc(b.service.name)}</dd><dt>Masażysta</dt><dd>${esc(therapist.name)}</dd><dt>Data</dt><dd>${esc(formatDate(b.date))}</dd><dt>Godzina</dt><dd>${b.time} · Warszawa</dd><dt>Czas trwania</dt><dd>${b.service.duration} minut</dd><dt>Strefy</dt><dd>${esc(b.service.zone_details.map(z => z.name).join(', '))}</dd><dt>Do zapłaty na miejscu</dt><dd>${b.service.price} zł</dd></dl>`;
    }
  }
  async function bookingNext() {
    const b = state.booking;
    if (!b?.time || state.submitting || state.selecting) return;
    if (!b.hold || b.hold.expires_at * 1000 <= Date.now()) { await loadAvailability(); inlineError('#booking-error', new Error('Czas na potwierdzenie minął. Wybierz godzinę ponownie.')); return; }
    if (b.stage === 0) { setBookingStage(1); $('#booking-note').focus({preventScroll:true}); return; }
    state.submitting = true; $('#booking-next').disabled = true; $('#booking-next').textContent = 'Potwierdzamy…'; $('#booking-error').hidden = true;
    try {
      await ensureAuth();
      const booking = await api('/bookings', {method:'POST', body:JSON.stringify({service_id:b.service.id, therapist_id:b.therapist, date:b.date, time:b.time, note:$('#booking-note').value.trim(), zone_ids:b.service.zone_ids, hold_id:b.hold.id})});
      b.hold = null; $('#hold-status').hidden = true;
      $('#booking-body').hidden = true; $('#booking-success').hidden = false;
      $('#step-summary').classList.add('active'); $('#step-done').classList.add('active');
      $('#success-detail').textContent = `${booking.service} · ${formatDate(booking.date)}, ${booking.time}\n${booking.therapist} · ${booking.duration} min · ${booking.price} zł`;
      $('#success-detail').style.whiteSpace = 'pre-line'; $('#booking-reference').textContent = `NUMER WIZYTY: ${booking.id}`;
      $('#success-visits').focus({preventScroll:true});
      updateVisitCount().catch(() => {});
      try { window.Telegram?.WebApp?.HapticFeedback?.notificationOccurred('success'); } catch {}
    } catch (error) {
      if (error.status === 401) { state.user = null; saveToken(''); }
      if (['slot_unavailable','hold_expired','hold_changed'].includes(error.code)) { setBookingStage(0); await loadAvailability(); }
      inlineError('#booking-error', error);
      $('#booking-next').textContent = b.stage === 0 ? 'Sprawdź rezerwację' : 'Potwierdź rezerwację';
    } finally { state.submitting = false; $('#booking-next').disabled = !b.time; }
  }
  async function updateVisitCount() {
    if (!state.user) return;
    state.visits = await api('/bookings');
    const count = state.visits.filter(b => !b.past && b.status === 'confirmed').length;
    $('#visit-count').hidden = !count; $('#visit-count').textContent = count;
  }
  function renderVisits() {
    const upcoming = state.visits.filter(v => !v.past && v.status === 'confirmed').sort((a,b) => (a.date+a.time).localeCompare(b.date+b.time));
    const history = state.visits.filter(v => v.past || v.status === 'cancelled');
    const visitCard = v => {
      const date = new Date(`${v.date}T12:00:00Z`);
      const month = new Intl.DateTimeFormat('pl-PL',{month:'short',timeZone:'Europe/Warsaw'}).format(date);
      return `<article class="visit-card"><div class="visit-date"><strong>${date.getUTCDate()}</strong><span>${esc(month)} ${date.getUTCFullYear()}</span></div><div><h3>${esc(v.service)}</h3><p class="visit-zones">${esc((v.zones || []).map(z => z.name).join(', '))}</p><p>${esc(v.therapist)} · ${v.time}–${v.end_time} · ${v.duration} min · ${v.price} zł</p><p>Nr ${esc(v.id)}</p><a class="text-link" href="https://t.me/MassageServicesSystem_bot?start=booking_${encodeURIComponent(v.id)}" target="_blank" rel="noopener noreferrer">Kontakt z salonem przez Telegram</a></div><span class="visit-status ${v.status === 'cancelled' ? 'cancelled' : ''}">${v.status === 'cancelled' ? 'Anulowana' : v.past ? 'Zakończona' : v.started ? 'W trakcie' : 'Potwierdzona'}</span>${!v.started && v.status === 'confirmed' ? `<button class="btn btn-outline" data-cancel="${esc(v.id)}">Anuluj</button>` : ''}</article>`;
    };
    $('#visits-content').innerHTML = `${state.user?.demo ? '<p class="visits-demo-note">Podgląd lokalny. To Twoje rezerwacje testowe na tym urządzeniu.</p>' : ''}${upcoming.length ? '<h2 class="visits-group-title">Nadchodzące wizyty</h2>' + upcoming.map(visitCard).join('') : `<div class="empty-state">${icon('calendar')}<h2>Tu zaczyna się Twój spokój.</h2><p>Nie masz jeszcze nadchodzących wizyt. Znajdź swój rytuał.</p><button class="btn btn-gold" data-action="browse">Odkryj masaże</button></div>`}${history.length ? '<h2 class="visits-group-title">Historia i anulowane wizyty</h2>' + history.map(visitCard).join('') : ''}`;
  }
  async function showVisits() {
    $('#home-view').hidden = true; $('#visits-view').hidden = false;
    $$('[data-nav]').forEach(el => el.classList.toggle('active', el.dataset.nav === 'visits'));
    window.scrollTo({top:0, behavior:'smooth'});
    $('#visits-content').innerHTML = '<div class="loading-state"><span class="spinner"></span>Wczytujemy Twoje wizyty…</div>';
    try { await ensureAuth(); await updateVisitCount(); renderVisits(); }
    catch (error) { $('#visits-content').innerHTML = `<div class="empty-state">${icon('calendar')}<p>${esc(error.message)}</p><a class="btn btn-gold" href="https://t.me/MassageServicesSystem_bot" target="_blank" rel="noopener noreferrer">Otwórz w Telegramie</a><button class="text-link" data-retry-visits>Spróbuj ponownie</button></div>`; }
  }
  async function cancelVisit() {
    if (!state.cancelledId || state.submitting) return;
    state.submitting = true; $('#confirm-cancel').disabled = true; $('#confirm-cancel').textContent = 'Anulujemy…'; $('#cancel-error').hidden = true;
    try {
      await api(`/bookings/${encodeURIComponent(state.cancelledId)}/cancel`, {method:'POST', body:'{}'});
      $('#cancel-dialog').close(); toast('Wizyta została anulowana.'); await showVisits();
    } catch (error) { inlineError('#cancel-error', error); }
    finally { state.submitting = false; $('#confirm-cancel').disabled = false; $('#confirm-cancel').textContent = 'Anuluj wizytę'; }
  }
  document.addEventListener('click', async event => {
    const target = event.target.closest('button, a, [data-zone]');
    if (!target) return;
    if (target.matches('.brand')) { event.preventDefault(); showHome(); }
    else if (target.dataset.nav === 'visits') await showVisits();
    else if (target.dataset.nav === 'home') showHome();
    else if (target.dataset.nav === 'massages' || target.dataset.action === 'browse') showHome(true);
    else if (target.hasAttribute('data-zone-choice')) await selectZone(target.dataset.zoneChoice);
    else if (target.matches('[data-zone]')) await selectZone(target.dataset.zone);
    else if (target.id === 'reset-zone' || target.hasAttribute('data-reset-filters')) { state.selected.clear(); state.filter = 'all'; renderZoneList(); await loadCatalog(); }
    else if (target.id === 'custom-book') await openBooking(state.config.custom_service_id);
    else if (target.dataset.pose) { state.pose = target.dataset.pose; renderBody(); } else if (target.dataset.filter) {
      state.filter = target.dataset.filter;
      $$('[data-filter]').forEach(el => { const active = el === target; el.classList.toggle('active', active); el.setAttribute('aria-pressed', active); }); renderServices();
    } else if (target.dataset.service) await openBooking(target.dataset.service);
    else if (target.dataset.quickDate && state.booking) { state.booking.date = target.dataset.quickDate; $('#booking-date').value = state.booking.date; renderQuickDates(); await loadAvailability(); }
    else if (target.dataset.time && state.booking) { await selectTime(target.dataset.time); } else if (target.id === 'booking-next') await bookingNext();
    else if (target.id === 'booking-back') { $('#booking-error').hidden = true; setBookingStage(0); }
    else if (target.dataset.close && !state.submitting) $( '#' + target.dataset.close).close();
    else if (target.id === 'success-visits') { $('#booking-dialog').close(); await showVisits(); }
    else if (target.dataset.cancel) { state.cancelledId = target.dataset.cancel; $('#cancel-error').hidden = true; $('#cancel-dialog').showModal(); }
    else if (target.id === 'confirm-cancel') await cancelVisit();
    else if (target.hasAttribute('data-retry-catalog')) await loadCatalog();
    else if (target.hasAttribute('data-retry-slots')) await loadAvailability();
    else if (target.hasAttribute('data-retry-visits')) await showVisits();
  });
  $('#body-map').addEventListener('keydown', event => { const zone = event.target.closest('[data-zone]'); if (zone && (event.key === 'Enter' || event.key === ' ')) { event.preventDefault(); selectZone(zone.dataset.zone); } });
  $('#therapist-select').addEventListener('change', async event => { state.booking.therapist = Number(event.target.value); renderTherapist(); await loadAvailability(); });
  $('#booking-date').addEventListener('change', async event => { state.booking.date = event.target.value; renderQuickDates(); await loadAvailability(); });
  $('#booking-dialog').addEventListener('close', () => { state.availabilityRequest++; releaseHold(state.booking).catch(() => {}); });
  $$('dialog').forEach(dialog => { dialog.addEventListener('cancel', event => { if (state.submitting) event.preventDefault(); }); });
  $('#confirm-cancel').addEventListener('keydown', event => { if (event.key === 'Enter' && state.submitting) event.preventDefault(); });
  function renderTherapist() {
    const therapist = state.therapists.find(t => t.id === state.booking?.therapist);
    $('#therapist-specialty').textContent = therapist?.specialty || '';
    const photo = $('#therapist-photo');
    photo.hidden = !therapist?.photo_url;
    if (therapist?.photo_url) { photo.src = therapist.photo_url; photo.alt = therapist.name; }
    else photo.removeAttribute('src');
  }
  async function releaseHold(b) {
    if (!b?.hold) return;
    const hold = b.hold; b.hold = null; $('#hold-status').hidden = true;
    await api(`/holds/${encodeURIComponent(hold.id)}/release`, {method:'POST', body:'{}', keepalive:true});
  }
  async function selectTime(time) {
    if (state.selecting || state.submitting) return;
    const b = state.booking;
    const choice = {therapist:b.therapist, date:b.date};
    state.selecting = true; b.time = null; $('#booking-next').disabled = true;
    $('#booking-error').hidden = true;
    try {
      await ensureAuth();
      const hold = await api('/holds', {method:'POST', body:JSON.stringify({service_id:b.service.id, therapist_id:choice.therapist, date:choice.date, time, zone_ids:b.service.zone_ids})});
      if (state.booking !== b || b.therapist !== choice.therapist || b.date !== choice.date || !$('#booking-dialog').open) { await api(`/holds/${hold.id}/release`, {method:'POST', body:'{}'}); return; }
      b.time = time; b.hold = hold;
      b.service.duration = hold.quote.duration; b.service.price = hold.quote.price;
      b.service.zone_details = hold.quote.zones;
      $('#summary-zones').textContent = hold.quote.zones.map(z => `${z.name} · ${z.duration_minutes} min`).join(', ');
      $('#summary-duration').textContent = `${b.service.duration} minut`; $('#summary-price').textContent = `${b.service.price} zł`;
      $$('[data-time]').forEach(el => { const active = el.dataset.time === time; el.classList.toggle('active', active); el.setAttribute('aria-pressed', active); });
      $('#booking-next').disabled = false; tickHold();
    } catch (error) { await loadAvailability(); inlineError('#booking-error', error); }
    finally { state.selecting = false; }
  }
  function tickHold() {
    const b = state.booking;
    if (!b?.hold || !$('#booking-dialog').open) return;
    const seconds = Math.max(0, Math.ceil(b.hold.expires_at - Date.now()/1000));
    const status = $('#hold-status'); status.hidden = false;
    status.textContent = `Termin przytrzymany: ${Math.floor(seconds/60)}:${String(seconds%60).padStart(2,'0')}`;
    if (!seconds && !state.submitting) { b.time = null; b.hold = null; setBookingStage(0); loadAvailability().catch(() => {}); inlineError('#booking-error', new Error('Termin wygasł. Wybierz godzinę ponownie.')); }
  }
  setInterval(tickHold, 1000);
  setInterval(() => { if ($('#booking-dialog').open && state.booking?.stage === 0 && !state.booking?.hold && !state.submitting && !state.selecting && !document.hidden) loadAvailability().catch(() => {}); }, 15000);
  document.addEventListener('visibilitychange', () => { if (!document.hidden) tickHold(); });
  async function boot() {
    icons();
    try { const tg = window.Telegram?.WebApp; if (tg?.initData) { tg.ready(); tg.expand(); tg.setHeaderColor('#0c0d0b'); tg.setBackgroundColor('#0c0d0b'); } } catch {}
    try {
      const [config, zones, therapists] = await Promise.all([api('/config'), api('/zones'), api('/therapists')]);
      state.config = config; state.zones = zones; state.therapists = therapists; renderZoneList();
      await loadCatalog();
      if (state.token || window.Telegram?.WebApp?.initData) { ensureAuth().then(updateVisitCount).catch(error => toast(error.message)); }
    } catch (error) {
      inlineError('#catalog-error', error); $('#service-grid').innerHTML = '<div class="empty-state"><p>Nie udało się połączyć z aplikacją.</p><button class="btn btn-outline" data-retry-boot>Odśwież połączenie</button></div>';
    }
  }
  document.addEventListener('click', event => { if (event.target.closest('[data-retry-boot]')) boot(); });
  boot();
})();

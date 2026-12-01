'use strict';
(() => {
  const $ = (s, root = document) => root.querySelector(s);
  const $$ = (s, root = document) => [...root.querySelectorAll(s)];
  const esc = value => String(value ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
  const state = {token:'', me:null, tab:'bookings', zones:[], presets:[], therapists:[], schedules:[], daysOff:[], bookings:[], policy:null, date:'', offset:0, serial:0, busy:false};
  const base = (window.MASSAGE_API_BASE || '').replace(/\/$/, '') + '/api/v1';
  try { state.token = sessionStorage.getItem('massage.session') || ''; } catch {}
  let onSave = null, toastTimer;
  const weekdays = ['Poniedziałek','Wtorek','Środa','Czwartek','Piątek','Sobota','Niedziela'];
  const time = minute => `${String(Math.floor(minute/60)).padStart(2,'0')}:${String(minute%60).padStart(2,'0')}`;
  const minute = value => Number(value.slice(0,2))*60 + Number(value.slice(3,5));
  function showError(error, editor = false) { const el = $(editor ? '#editor-error' : '#admin-error'); el.textContent = error.message || String(error); el.hidden = false; }
  function toast(message) { $('#admin-toast').textContent = message; $('#admin-toast').hidden = false; clearTimeout(toastTimer); toastTimer = setTimeout(() => { $('#admin-toast').hidden = true; }, 5000); }
  function token(value) { state.token = value; try { value ? sessionStorage.setItem('massage.session', value) : sessionStorage.removeItem('massage.session'); } catch {} }
  function signedOut(message = 'Zaloguj się loginem i hasłem lub przez Telegram.') {
    token(''); state.serial++; state.me = null;
    $('#admin-workspace').hidden = true; $('#admin-content').replaceChildren(); $('#admin-login').hidden = false;
    $('#admin-request').hidden = true; $('#admin-logout').hidden = true; $('#admin-status').textContent = message;
  }
  async function api(path, payload) {
    const controller = new AbortController(), timer = setTimeout(() => controller.abort(), 15000);
    try {
      const response = await fetch(base + path, {method:payload === undefined ? 'GET':'POST', headers:{'Content-Type':'application/json', ...(state.token ? {Authorization:`Bearer ${state.token}`} : {})}, body:payload === undefined ? undefined : JSON.stringify(payload), signal:controller.signal, cache:'no-store'});
      const data = await response.json().catch(() => ({}));
      if (!response.ok) {
        if (response.status === 401) signedOut();
        throw Object.assign(new Error(data.error?.message || 'Nie udało się wykonać operacji.'), {status:response.status});
      }
      return data;
    } catch (error) { if (error.name === 'AbortError') throw new Error('Serwer nie odpowiedział. Spróbuj ponownie.'); throw error; }
    finally { clearTimeout(timer); }
  }
  const button = (text, action, id = '', extra = '') => `<button class="btn btn-outline" data-action="${action}" data-id="${esc(id)}" ${extra}>${text}</button>`;
  const badge = (text, off = false) => `<span class="admin-badge ${off ? 'off':''}">${esc(text)}</span>`;
  function editor(title, html, save, submit = 'Zapisz zmiany') {
    $('#editor-title').textContent = title;
    $('#editor-form').className = 'admin-form';
    $('#editor-form').innerHTML = html + `<button class="btn btn-gold" type="submit">${esc(submit)}</button>`;
    $('#editor-error').hidden = true; onSave = save; $('#admin-editor').showModal();
  }
  const field = (name, label, value = '', type = 'text', attrs = '') => `<label for="field-${name}">${label}</label><input id="field-${name}" name="${name}" type="${type}" value="${esc(value)}" required ${attrs}>`;
  const check = (name, label, checked) => `<label class="check"><input type="checkbox" name="${name}" ${checked ? 'checked':''}>${label}</label>`;
  const textarea = (name, label, value, max = 500) => `<label for="field-${name}">${label}</label><textarea id="field-${name}" name="${name}" rows="4" maxlength="${max}" required>${esc(value)}</textarea>`;
  const dataList = pairs => `<dl class="admin-data">${pairs.map(([label,value]) => `<dt>${label}</dt><dd>${esc(value)}</dd>`).join('')}</dl>`;
  async function boot() {
    $('#admin-error').hidden = true; $('#admin-status').textContent = 'Sprawdzamy dostęp…';
    try {
      if (!state.token && window.Telegram?.WebApp?.initData) {
        const tg = window.Telegram.WebApp; tg.ready(); tg.expand();
        token((await api('/auth/telegram', {init_data:tg.initData})).access_token);
      }
      if (!state.token) { signedOut(); return; }
      state.me = await api('/admin/access');
      $('#admin-logout').hidden = false;
      $('#admin-request').hidden = state.me.demo || state.me.status !== 'none' || state.me.admin;
      if (!state.me.admin) {
        $('#admin-login').hidden = false; $('#admin-workspace').hidden = true;
        $('#admin-status').textContent = state.me.demo ? 'Podgląd lokalny nie ma dostępu do danych salonu.' : state.me.status === 'pending' ? 'Wniosek oczekuje na zatwierdzenie przez właściciela.' : state.me.status === 'rejected' ? 'Właściciel nie przyznał dostępu.' : 'Konto Telegram potwierdzone. Możesz poprosić o dostęp.';
        return;
      }
      $('#admin-login').hidden = true; $('#admin-workspace').hidden = false; $('#access-tab').hidden = !state.me.owner;
      $('#admin-status').textContent = state.me.owner ? 'Właściciel · pełny dostęp do salonu' : 'Administrator · dostęp przez Telegram';
      await loadTab();
    } catch (error) { $('#admin-login').hidden = false; showError(error); }
  }
  async function loadTab() {
    const serial = ++state.serial, tab = state.tab;
    $('#admin-error').hidden = true; $('#admin-content').innerHTML = '<p class="admin-note">Wczytujemy dane…</p>';
    $$('[data-tab]').forEach(el => { const active = el.dataset.tab === tab; el.classList.toggle('active', active); el.setAttribute('aria-pressed', active); });
    try {
      let html;
      if (tab === 'bookings') {
        state.bookings = await api('/admin/bookings?' + new URLSearchParams({...(state.date ? {date:state.date}:{}), offset:state.offset, limit:100}));
        html = `<div class="admin-toolbar"><h2>Wizyty</h2><label>Data <input type="date" data-booking-date value="${esc(state.date)}"></label>${button('Wszystkie daty','all-dates')}${button('Odśwież','refresh')}</div>` + (state.bookings.length ? `<div class="admin-grid">${state.bookings.map(b => `<article class="admin-panel"><div class="admin-toolbar"><h3>${esc(b.customer)}</h3>${badge(b.status === 'cancelled' ? 'Anulowana' : b.past ? 'Zakończona':'Potwierdzona', b.status === 'cancelled')}</div>${dataList([['Wizyta',b.id],['Termin',`${b.date} · ${b.time}–${b.end_time}`],['Masaż',b.service],['Masażysta',b.therapist],['Czas / cena',`${b.duration} min · ${b.price} zł`],['Strefy',(b.zones || []).map(z => `${z.name} (${z.duration_minutes || '—'} min)`).join(', ')],['Preferencje',b.note || '—']])}<div class="admin-actions">${!b.started && b.status === 'confirmed' ? button('Anuluj wizytę','cancel-booking',b.id):''}${b.contact_available ? button('Napisz przez bota','message',b.id):badge('Konto demo',true)}</div></article>`).join('')}</div>` : '<div class="empty-state"><p>Brak wizyt dla tego wyboru.</p></div>') + `<div class="admin-actions">${state.offset ? button('Poprzednie','previous'):''}${state.bookings.length === 100 ? button('Następne','next'):''}</div>`;
      } else if (tab === 'zones') {
        state.zones = await api('/admin/zones');
        html = `<div class="admin-toolbar"><h2>Strefy i czas</h2>${button('Dodaj strefę','new-zone')}</div><p class="admin-note">Czasy aktywnych stref sumują się w sesji. Zapisane wizyty zachowują swój czas i cenę. Nowe strefy pojawią się na liście; mapa ma 24 regiony anatomiczne.</p><div class="admin-grid">${state.zones.map(z => `<article class="admin-panel"><h3>${esc(z.name)}</h3>${badge(`${z.duration_minutes} min`)} ${!z.active ? badge('Wyłączona',true):''}<div class="admin-actions">${button('Edytuj','zone',z.id)}</div></article>`).join('')}</div>`;
      } else if (tab === 'presets') {
        [state.presets,state.zones] = await Promise.all([api('/admin/presets'),api('/admin/zones')]);
        html = `<div class="admin-toolbar"><h2>Gotowe presety</h2>${button('Dodaj preset','new-preset')}</div><div class="admin-grid">${state.presets.map(p => `<article class="admin-panel"><h3>${esc(p.name)}</h3><p>${esc(p.description)}</p>${badge(`${p.duration} min · ${p.price} zł`)} ${!p.available ? badge('Niedostępny',true):''}<p>${esc(p.zones.map(id => state.zones.find(z => z.id === id)?.name || id).join(', '))}</p><div class="admin-actions">${button('Edytuj','preset',p.id)}</div></article>`).join('')}</div>`;
      } else if (tab === 'team') {
        [state.therapists,state.schedules,state.daysOff] = await Promise.all([api('/admin/therapists'),api('/admin/schedules'),api('/admin/days-off')]);
        html = `<div class="admin-toolbar"><h2>Zespół i godziny pracy</h2>${button('Dodaj masażystę','new-therapist')}</div><div class="admin-grid">${state.therapists.map(t => `<article class="admin-panel"><div class="admin-person">${t.photo_url ? `<img class="admin-avatar" src="${esc(t.photo_url)}" width="64" height="64" alt="${esc(t.name)}" loading="lazy">`:`<span class="admin-avatar">${esc(t.initials)}</span>`}<div><h3>${esc(t.name)}</h3><p>${esc(t.specialty)}</p></div></div>${!t.active ? badge('Wyłączony',true):''}<div class="admin-actions">${button('Profil i zdjęcie','therapist',t.id)}${button('Godziny pracy','schedule',t.id)}${button('Dodaj dzień wolny','day-off',t.id)}</div><p class="admin-note">${weekdays.map((day,i) => {const s = state.schedules.find(s => s.therapist_id === t.id && s.weekday === i); return `${day}: ${s?.enabled ? `${time(s.start_minute)}–${time(s.end_minute)}`:'wolne'}`;}).join('<br>')}</p>${state.daysOff.filter(d => d.therapist_id === t.id).map(d => `<div class="admin-actions">${badge(`Wolne: ${d.date}`,true)}${button('Usuń dzień wolny','remove-day-off',t.id,`data-date="${esc(d.date)}"`)}</div>`).join('')}</article>`).join('')}</div>`;
      } else if (tab === 'policy') {
        state.policy = await api('/admin/settings');
        html = `<article class="admin-panel"><h2>Zasady rezerwacji</h2>${dataList([['Cena / min',`${state.policy.price_per_minute} zł`],['Co ile termin',`${state.policy.slot_step} min`],['Wyprzedzenie',`${state.policy.lead_minutes} min`],['Okres zapisów',`${state.policy.horizon_days} dni`],['Blokada wyboru',`${state.policy.hold_minutes} min`]])}<p class="admin-note">Stawka za minutę dotyczy własnego zestawu stref. Gotowe presety mają osobną cenę.</p>${button('Edytuj ustawienia','policy')}</article>`;
      } else if (tab === 'access') {
        const requests = await api('/admin/access/requests');
        html = `<h2>Dostęp przez Telegram</h2><p class="admin-note">Tylko właściciel może przyznawać i odbierać uprawnienia. Rejestracja nie nadaje ich automatycznie.</p><div class="admin-grid">${requests.map(r => `<article class="admin-panel"><h3>${esc(r.name)}</h3>${badge(r.status)}<p>${esc(r.requested_at)}</p><div class="admin-actions">${r.status !== 'approved' ? button('Przyznaj dostęp','approve',r.user_id):''}${r.status !== 'rejected' ? button('Odbierz / odrzuć','reject',r.user_id):''}</div></article>`).join('') || '<p class="admin-note">Brak wniosków.</p>'}</div>`;
      } else if (tab === 'audit') {
        const rows = await api('/admin/audit');
        html = `<h2>Historia zmian</h2><p class="admin-note">Ostatnie 100 operacji. Treści wiadomości i notatek nie są zapisywane w tym rejestrze.</p><div class="admin-table-wrap"><table class="admin-table"><thead><tr><th>Data (UTC)</th><th>Administrator</th><th>Operacja</th></tr></thead><tbody>${rows.map(r => `<tr><td>${esc(r.created_at)}</td><td>${esc(r.actor)}</td><td>${esc(r.action)}</td></tr>`).join('')}</tbody></table></div>`;
      }
      if (serial === state.serial) $('#admin-content').innerHTML = html || '';
    } catch (error) { if (serial === state.serial) { $('#admin-content').replaceChildren(); showError(error); } }
  }
  function editZone(id) {
    const zone = state.zones.find(z => z.id === id);
    editor(zone ? 'Edytuj strefę':'Nowa strefa', (!zone ? field('id','Identyfikator (małe litery i _)', '', 'text','pattern="[a-z][a-z0-9_]{1,39}" maxlength="40"'):'') + field('name','Nazwa',zone?.name || '', 'text','maxlength="80" minlength="2"') + field('duration_minutes','Czas (minuty)',zone?.duration_minutes || 10,'number','min="5" max="120" step="5"') + field('sort_order','Kolejność',zone?.sort_order || 0,'number','min="0" max="1000"') + check('active','Aktywna',zone?.active ?? true), async form => {
      const f = form.elements;
      await api('/admin/zones' + (zone ? '/' + encodeURIComponent(id):''), {name:f.name.value, duration_minutes:Number(f.duration_minutes.value), sort_order:Number(f.sort_order.value), active:f.active.checked, ...(!zone ? {id:f.id.value}:{})});
    });
  }
  function editPreset(id) {
    const p = state.presets.find(p => p.id === Number(id));
    editor(p ? 'Edytuj preset':'Nowy preset', field('name','Nazwa',p?.name || '','text','maxlength="100"') + textarea('description','Opis',p?.description || '') + field('price','Cena (zł)',p?.price ?? 180,'number','min="0" max="10000" step="1"') + field('category','Kategoria',p?.category || 'Relaks','text','maxlength="60"') + `<label for="field-icon">Symbol</label><select id="field-icon" name="icon">${['lotus','hands','spark','stones','leaf','wave','body'].map(i => `<option ${p?.icon === i ? 'selected':''}>${i}</option>`).join('')}</select><fieldset><legend>Strefy presetu</legend><div class="admin-zone-checks">${state.zones.filter(z => z.active || p?.zones.includes(z.id)).map(z => `<label class="check"><input type="checkbox" name="zones" value="${esc(z.id)}" ${p?.zones.includes(z.id) ? 'checked':''}>${esc(z.name)} · ${z.duration_minutes} min${!z.active ? ' (wyłączona)':''}</label>`).join('')}</div></fieldset><p class="admin-editor-help">Czas jest sumą wybranych stref (maksymalnie 480 minut).</p>` + check('active','Aktywny',p?.active ?? true), async form => {
      const f = form.elements;
      await api('/admin/presets' + (p ? '/' + p.id:''), {name:f.name.value, description:f.description.value, price:Number(f.price.value), category:f.category.value, icon:f.icon.value, zone_ids:$$('input[name=zones]:checked',form).map(i => i.value), active:f.active.checked});
    });
  }
  function editTherapist(id) {
    const t = state.therapists.find(t => t.id === Number(id));
    editor(t ? 'Profil masażysty':'Nowy masażysta', field('name','Imię i nazwisko',t?.name || '','text','maxlength="100"') + field('specialty','Specjalizacja',t?.specialty || '','text','maxlength="180"') + field('initials','Inicjały',t?.initials || '','text','maxlength="4"') + check('active','Przyjmuje rezerwacje',t?.active ?? true) + '<label for="field-photo">Zdjęcie (opcjonalnie)</label><input id="field-photo" type="file" name="photo" accept="image/jpeg,image/png,image/webp"><p class="admin-editor-help">Zdjęcie zostanie przycięte do kwadratu. Dane lokalizacji i inne metadane są usuwane.</p>', async form => {
      const f = form.elements, file = f.photo.files[0];
      let image;
      if (file) image = await resizePhoto(file);
      const saved = await api('/admin/therapists' + (t ? '/' + t.id:''), {name:f.name.value, specialty:f.specialty.value, initials:f.initials.value, active:f.active.checked});
      if (image) { try { await api(`/admin/therapists/${saved.id}/photo`, {image}); } catch (error) { toast('Profil zapisany. Zdjęcie: ' + error.message); } }
    });
  }
  async function resizePhoto(file) {
    if (!['image/jpeg','image/png','image/webp'].includes(file.type) || file.size > 10_000_000) throw new Error('Wybierz JPG, PNG lub WebP do 10 MB.');
    const url = URL.createObjectURL(file);
    try {
      const image = new Image(); image.src = url; await image.decode();
      const canvas = document.createElement('canvas'); canvas.width = canvas.height = 512;
      const ctx = canvas.getContext('2d'); ctx.fillStyle = '#fff'; ctx.fillRect(0,0,512,512);
      const size = Math.min(image.naturalWidth,image.naturalHeight);
      ctx.drawImage(image,(image.naturalWidth-size)/2,(image.naturalHeight-size)/2,size,size,0,0,512,512);
      return canvas.toDataURL('image/webp',.85).split(',')[1];
    } finally { URL.revokeObjectURL(url); }
  }
  function editSchedule(id) {
    const tid = Number(id);
    editor('Godziny pracy', `<label for="field-weekday">Dzień tygodnia</label><select id="field-weekday" name="weekday">${weekdays.map((d,i) => `<option value="${i}">${d}</option>`).join('')}</select>` + field('start','Od','10:00','time','step="300"') + field('end','Do','18:00','time','step="300"') + check('enabled','Dzień roboczy',true) + '<p class="admin-editor-help">Zapis dotyczy jednego dnia tygodnia u tego masażysty. Zmiana kolidująca z potwierdzoną wizytą zostanie odrzucona.</p>', async form => {
      const f = form.elements;
      await api('/admin/schedules',{therapist_id:tid,weekday:Number(f.weekday.value),start_minute:minute(f.start.value),end_minute:minute(f.end.value),enabled:f.enabled.checked});
    });
    const form = $('#editor-form');
    const fill = () => { const row = state.schedules.find(s => s.therapist_id === tid && s.weekday === Number(form.elements.weekday.value)); form.elements.start.value = time(row?.start_minute ?? 600); form.elements.end.value = time(row?.end_minute ?? 1080); form.elements.enabled.checked = !!row?.enabled; };
    form.elements.weekday.addEventListener('change',fill); fill();
  }
  function editPolicy() {
    const p = state.policy;
    editor('Zasady rezerwacji',field('price_per_minute','Cena za minutę własnej sesji (zł)',p.price_per_minute,'number','min="1" max="100"') + `<label for="field-slot_step">Odstęp między terminami (min)</label><select id="field-slot_step" name="slot_step">${[5,10,15,30,60].map(n => `<option ${n === p.slot_step ? 'selected':''}>${n}</option>`).join('')}</select>` + field('lead_minutes','Minimalne wyprzedzenie (min)',p.lead_minutes,'number','min="0" max="1440"') + field('horizon_days','Ile dni naprzód',p.horizon_days,'number','min="7" max="180"') + field('hold_minutes','Czas na potwierdzenie (min)',p.hold_minutes,'number','min="1" max="15"'), async form => {
      const data = Object.fromEntries(new FormData(form)); Object.keys(data).forEach(k => {data[k] = Number(data[k]);}); await api('/admin/settings',data);
    });
  }
  document.addEventListener('click', async event => {
    const el = event.target.closest('button'); if (!el || el.disabled || state.busy) return;
    try {
      if (el.dataset.tab) { state.tab = el.dataset.tab; await loadTab(); }
      else if (el.id === 'admin-retry') await boot();
      else if (el.id === 'admin-request') { await api('/admin/access/request',{}); await boot(); }
      else if (el.id === 'admin-logout') signedOut('Wylogowano.');
      else if (el.id === 'editor-close') $('#admin-editor').close();
      else if (el.dataset.action) {
        const action = el.dataset.action, id = el.dataset.id;
        if (action === 'refresh') await loadTab();
        else if (action === 'all-dates') { state.date = ''; state.offset = 0; await loadTab(); }
        else if (action === 'next' || action === 'previous') { state.offset = Math.max(0,state.offset + (action === 'next' ? 100:-100)); await loadTab(); }
        else if (action === 'zone' || action === 'new-zone') editZone(id);
        else if (action === 'preset' || action === 'new-preset') editPreset(id);
        else if (action === 'therapist' || action === 'new-therapist') editTherapist(id);
        else if (action === 'schedule') editSchedule(id);
        else if (action === 'policy') editPolicy();
        else if (action === 'day-off') editor('Dzień wolny',field('date','Data','','date'),form => api('/admin/days-off',{therapist_id:Number(id),date:form.elements.date.value,off:true}));
        else if (action === 'remove-day-off') editor('Usunąć dzień wolny?',`<p class="admin-editor-help">${esc(el.dataset.date)} — dzień znów będzie dostępny zgodnie z grafikiem.</p>`,() => api('/admin/days-off',{therapist_id:Number(id),date:el.dataset.date,off:false}),'Usuń dzień wolny');
        else if (action === 'cancel-booking') editor('Anulować wizytę?',`<p class="admin-editor-help">Wizyta ${esc(id)} zostanie anulowana, a termin zwolniony. Klient otrzyma wiadomość przez bota.</p>`,() => api(`/admin/bookings/${encodeURIComponent(id)}/cancel`,{}),'Anuluj wizytę');
        else if (action === 'message') editor('Wiadomość przez Telegram',textarea('message','Wiadomość dla klienta','',1500) + '<p class="admin-editor-help">Wiadomość trafi przez bota do właściciela tej wizyty. Klient może odpowiedzieć komendą /kontakt.</p>',form => api(`/admin/bookings/${encodeURIComponent(id)}/message`,{message:form.elements.message.value}),'Wyślij przez bota');
        else if (action === 'approve' || action === 'reject') editor(action === 'approve' ? 'Przyznać dostęp?':'Odebrać dostęp?', '<p class="admin-editor-help">Administrator ma dostęp do wizyt i zarządzania salonem. Decyzję można zmienić w tej zakładce.</p>',() => api(`/admin/access/requests/${encodeURIComponent(id)}`,{status:action === 'approve' ? 'approved':'rejected'}),'Potwierdź decyzję');
      }
    } catch (error) { showError(error); }
  });
  document.addEventListener('change',event => { if (event.target.matches('[data-booking-date]')) { state.date = event.target.value; state.offset = 0; loadTab(); } });
  $('#owner-login-form').addEventListener('submit', async event => {
    event.preventDefault(); if (state.busy) return;
    state.busy = true; $('#owner-login-submit').disabled = true; $('#admin-error').hidden = true;
    const form = event.target;
    try {
      const result = await api('/admin/login', {login:form.elements.login.value.trim(), password:form.elements.password.value});
      token(result.access_token); state.tab = 'bookings'; state.offset = 0;
      await boot();
    } catch (error) { showError(error); }
    finally { form.elements.password.value = ''; state.busy = false; $('#owner-login-submit').disabled = false; }
  });
  $('#editor-form').addEventListener('submit',async event => {
    event.preventDefault(); if (state.busy || !onSave) return;
    state.busy = true; const submit = $('button[type=submit]',event.target); submit.disabled = true; $('#editor-error').hidden = true;
    try { await onSave(event.target); $('#admin-editor').close(); toast('Zapisano.'); await loadTab(); }
    catch (error) { showError(error,true); }
    finally { state.busy = false; submit.disabled = false; }
  });
  $('#admin-editor').addEventListener('cancel',event => { if (state.busy) event.preventDefault(); });
  $('#telegram-sdk').addEventListener('load', () => { if (!state.token && !state.busy) boot(); });
  boot();
})();

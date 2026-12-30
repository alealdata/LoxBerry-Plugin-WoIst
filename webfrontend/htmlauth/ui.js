/* Wo ist? - web page */
"use strict";
let D = null, dirty = false, tagWay = 0;
const root = document.getElementById("wo-root"), $ = id => document.getElementById(id);
const esc = s => String(s === undefined || s === null ? "" : s).replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
root.addEventListener("input", () => { dirty = true; });

function toast(text, bad) {
  const t = $("wo-toast");
  t.textContent = text; t.className = "show" + (bad ? " bad" : "");
  clearTimeout(t.h); t.h = setTimeout(() => { t.className = ""; }, bad ? 8000 : 3500);
}
async function api(action, data) {
  try {
    const r = await fetch("ajax.php", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(Object.assign({ action }, data)) });
    const j = await r.json();
    if (!j.ok && action !== "get") toast(j.error || "Das hat nicht geklappt", true);
    return j;
  } catch (e) { toast("Keine Antwort vom LoxBerry", true); return { ok: false }; }
}
// runs an action behind a button, then draws the page again
async function run(btn, action, data, text) {
  btn.disabled = true;
  const r = await api(action, data);
  btn.disabled = false;
  if (r.ok) { dirty = false; toast(r.text || text || "Gespeichert"); }
  await load();
  return r;
}
const num = (v, d) => Number(v).toLocaleString("de-AT", { minimumFractionDigits: d || 0, maximumFractionDigits: d || 0 });
const km = v => v < 1 ? `${num(v * 1000)}\u00a0m` : `${num(v, 1)}\u00a0km`;
const ago = m => m < 1 ? "gerade eben" : m < 60 ? `vor ${m}\u00a0min` : m < 2880 ? `vor ${Math.round(m / 60)}\u00a0h` : `vor ${Math.round(m / 1440)} Tagen`;
const card = (title, body) => `<section class="ds-card">${title ? `<h2 class="ds-title">${title}</h2>` : ""}${body}</section>`;
const field = (label, input, hint) => `<label class="ds-field">${label}${input}${hint ? `<span class="ds-hint">${hint}</span>` : ""}</label>`;
const input = (id, value, more) => `<input class="ds-input" id="${id}" value="${esc(value)}" ${more || ""}>`;
const check = (id, on, label, hint) => `<label class="ds-check"><input type="checkbox" id="${id}" ${on ? "checked" : ""}><span>${label}${hint ? `<br><span class="ds-hint">${hint}</span>` : ""}</span></label>`;
const val = id => $(id).value.trim(), numval = id => { const s = val(id).replace(",", "."); return s === "" ? null : Number(s); };
const on = (id, fn) => { const e = $(id); if (e) e.onclick = () => fn(e); };

// ------------------------------------------------------------------ sign-in
const SECURE = location.protocol === "https:" || ["localhost", "127.0.0.1", "[::1]"].includes(location.hostname);
const insecure = what => `<div class="wo-warn"><b>Diese Verbindung ist nicht verschlüsselt.</b> ${what} deshalb nur über https. Schalte es im LoxBerry unter „Webserver“ mit „Aktiviere HTTPS / SSL“ ein und öffne diese Seite dann mit https. Der Browser warnt beim ersten Mal, weil der LoxBerry sein Zertifikat selbst ausstellt.</div>
    <div class="wo-btns"><a class="ds-btn" href="https://${esc(location.hostname)}${esc(location.pathname + location.search)}">Mit https öffnen</a></div>`;
const codeInput = id => input(id, "", 'inputmode="numeric" autocomplete="one-time-code" maxlength="7"');
function loginCard() {
  const a = D.auth;
  const again = a.state === "ok";                         // still signed in, but the service has restarted without the password
  if (again && (a.renew || !a.user)) return "";
  if (a.state === "code") return card("Code eingeben", `<p>${esc(a.text)}.</p><div class="wo-grid">${field("Code mit 6 Ziffern", codeInput("l-code"))}</div>
    <div class="wo-btns"><button class="ds-btn" id="l-send">Bestätigen</button><button class="ds-btn off" id="l-new">Neuen Code anfordern</button><button class="ds-btn off" id="l-out">Abbrechen</button></div>`);
  const title = again ? "Bitte einmal neu anmelden" : "Bei Apple anmelden", why = again ? `<p>Nach dem Neustart kennt das Plugin dein Passwort nicht mehr. Die Anmeldung läuft noch einige Stunden weiter, dann verlangt Apple eine neue. Melde dich am besten gleich an.</p>` : "";
  if (!SECURE) return card(title, why + (a.text ? `<div class="wo-warn">${esc(a.text)}</div>` : "") + insecure("Dein Apple-Passwort nimmt das Plugin"));
  return card(title, `${why}${a.text ? `<div class="wo-warn">${esc(a.text)}</div>` : ""}
    <p>Für iPhone, Watch, iPad, Mac und AirPods. Danach fragt Apple nach einem Code.</p>
    <div class="wo-grid">${field("Apple-Account", input("l-user", a.user, 'type="text" autocomplete="username"'))}${field("Passwort", input("l-pw", "", 'type="password" autocomplete="current-password"'))}</div>
    <div class="wo-btns"><button class="ds-btn" id="l-go">Anmelden</button></div>
    <p class="ds-hint">Die Anmeldung geht direkt vom LoxBerry an Apple. Apple bietet dafür keine offizielle Schnittstelle an; ändert Apple etwas, kann das Plugin ausfallen. Das Passwort bleibt nur im Arbeitsspeicher. Nach einem Neustart des LoxBerry musst du dich neu anmelden.</p>`);
}
function bindLogin() {
  on("l-go", b => run(b, "login", { user: val("l-user"), password: $("l-pw").value }, "Apple hat geantwortet"));
  on("l-send", b => run(b, "code", { code: val("l-code") }, "Angemeldet"));
  on("l-new", b => run(b, "new_code", {}, "Neuer Code angefordert"));
  on("l-out", b => run(b, "logout", {}, "Abgebrochen"));
}

// ------------------------------------------------------------------ overview
const placeOf = d => { const v = d.values; return v.home ? "Zu Hause" : v.zone > 0 ? esc(v.zone_name) : v.zone === 0 ? "Unterwegs" : !d.loc ? "Keine Position" : d.near ? "Nahe " + esc(d.near) : D.config.zones.length ? "Position ungenau" : "Keine Zone"; };
// every zone has its colour, the same everywhere: persons, devices and map. All are dark enough for white text
const COLORS = ["#8a3fb5", "#b4530a", "#1f5fbf", "#b0256e", "#4a6b12", "#7d5a00", "#a3312f", "#4b4fc4", "#6b4632", "#2c6e49", "#5b6472"], AWAY = "#0b1433";
const colorOf = id => { const i = D.config.zones.findIndex(z => z.id === id); return i < 0 ? "" : i ? COLORS[(i - 1) % COLORS.length] : "#0e7c82"; };
const OLD = "Altes Gerät, wird nicht mehr benützt";
const isOld = d => d.old;
const addressOf = d => d.address && !(d.values.zone > 0) ? (d.values.accuracy > 100 ? "etwa " : "") + esc(d.address) : "";
const clock = ts => new Date(ts * 1000).toLocaleTimeString("de-AT", { hour: "2-digit", minute: "2-digit" });
const tracking = d => !!d.track && d.track.until > D.now;
const trackText = d => tracking(d) ? `Tracking bis ${clock(d.track.until)}` : "";
// devices by person, those without one last
function byPerson(list, of) {
  const g = new Map();
  list.forEach(d => { const p = (of || (x => x.person))(d) || ""; if (!g.has(p)) g.set(p, []); g.get(p).push(d); });
  return [...g].sort((a, b) => !a[0] - !b[0] || a[0].localeCompare(b[0], "de"));
}
const personName = p => p ? esc(p) : "Ohne Person";
function lead() {
  const act = D.devices.filter(d => d.enabled);
  if (D.auth.state !== "ok" && !act.some(d => d.src === "tag")) return D.auth.state === "code" ? "Apple wartet auf den Code" : D.auth.state === "login" && D.auth.user ? "Neue Anmeldung bei Apple nötig" : "Noch nicht bei Apple angemeldet";
  if (!act.length) return "Noch kein Gerät ausgewählt";
  if (!D.config.zones.length) return "Dein Zuhause fehlt noch";
  const known = D.config.presence.filter(r => r.key in D.present);
  if (known.length) {
    const here = known.filter(r => D.present[r.key]).map(r => esc(r.name));
    return !here.length ? "Niemand zu Hause" : here.length === known.length && here.length > 1 ? "Alle zu Hause" : here.length > 3 ? `${here.length} von ${known.length} zu Hause` : `${here.length > 1 ? here.slice(0, -1).join(", ") + " und " + here[here.length - 1] : here[0]} ${here.length > 1 ? "sind" : "ist"} zu Hause`;
  }
  const home = act.filter(d => d.values.home === 1).length, away = act.filter(d => d.values.home === 0);
  if (!home && !away.length) return "Noch keine Positionen";
  return !away.length ? "Alles zu Hause" : away.length === 1 ? `${esc(away[0].name)} ist ${away[0].values.zone > 0 ? "in der Zone " + esc(away[0].values.zone_name) : "unterwegs"}` : `${home} zu Hause, ${away.length} nicht`;
}
// zone of a person; undefined when away or not known
const zoneOf = r => D.present[r.key] ? D.config.zones[0].id : D.at[r.key] > 0 && D.at[r.key] !== D.config.zones[0].id ? D.at[r.key] : undefined;
// where everybody is, as buttons
const here = () => D.config.presence.length && D.devices.some(d => d.enabled) ? `<div class="wo-here">${D.config.presence.map(r => `<a href="index.php?tab=presence"${colorOf(zoneOf(r)) ? ` class="in" style="--c:${colorOf(zoneOf(r))}"` : ""}><b>${esc(r.name)}</b> ${esc(presentText(r))}</a>`).join("")}</div>` : "";
// errors, sign-in and what is still missing: on the start page and with the devices
function notices() {
  let s = "";
  if (D.error) s += `<div class="wo-warn" style="margin-top:12px">${esc(D.error)}. Das Plugin versucht es von selbst weiter; die letzten Werte bleiben stehen.</div>`;
  if (D.tags.error) s += `<div class="wo-warn" style="margin-top:12px">Tags: ${esc(D.tags.error)}</div>`;
  const lost = !D.devices.length && D.backups.find(b => b.devices), act = D.devices.some(d => d.enabled);
  if (lost) s += card("Einstellungen aus dem Backup?", `<p>Es ist kein Gerät eingetragen. Im letzten Backup vom ${esc(when(lost.ts))} stehen ${contents(lost)}.</p><div class="wo-btns"><button class="ds-btn" data-back="${esc(lost.name)}">Backup zurückholen</button></div>`);
  s += loginCard();
  if (D.auth.state === "ok" && !act && TAB === "map") s += card("Nächster Schritt", `<p>Wähle die Geräte aus, die nach Loxone sollen.</p><div class="wo-btns"><a class="ds-btn" href="index.php?tab=devices">Geräte auswählen</a></div>`);
  else if (act && !D.config.zones.length) s += card("Nächster Schritt", `<p>Lege dein Zuhause fest. Erst dann gibt es „zu Hause“ und die Entfernung.</p><div class="wo-btns"><a class="ds-btn" href="index.php?tab=map&amp;zone=new">Zuhause festlegen</a></div>`);
  return s;
}
function bindNotices() { bindLogin(); root.querySelectorAll("[data-back]").forEach(autoBack); }

// ------------------------------------------------------------------ map
// The map is built once and only its content changes, so section and zoom stay as the user left them
let M = null, E = null;                       // map, zone being edited
const located = () => D.devices.filter(d => d.enabled && d.loc);
const showPerson = p => {
  const b = L.latLngBounds(located().filter(d => d.person === p).map(d => [d.loc.lat, d.loc.lon]));
  if (b.isValid()) M.map.fitBounds(b, { padding: [70, 70], maxZoom: 17 });
};
const showAll = () => {
  const b = L.latLngBounds([]);
  located().forEach(d => b.extend([d.loc.lat, d.loc.lon]));
  D.config.zones.forEach(z => b.extend(L.latLng(z.lat, z.lon).toBounds(2 * z.radius)));
  if (b.isValid()) M.map.fitBounds(b, { padding: [50, 50], maxZoom: 17 });
};
function showDevice(key) {
  const d = located().find(x => x.key === key);
  if (d) M.map.setView([d.loc.lat, d.loc.lon], 17);
}
function pins() {
  M.pins.clearLayers();
  // devices lying on top of each other share one label, otherwise only the last one would be readable
  const groups = [];
  located().forEach(d => {
    const p = M.map.latLngToLayerPoint([d.loc.lat, d.loc.lon]), g = groups.find(x => x.p.distanceTo(p) < 44);
    if (g) g.list.push(d); else groups.push({ p, list: [d] });
  });
  groups.forEach(g => {
    const d = g.list[0], people = byPerson(g.list);
    const names = people.flatMap(([p, l]) => p ? [esc(p) + (l.length > 1 ? ` (${l.length})` : g.list.length === 1 ? ": " + esc(d.name) : "")] : l.map(x => esc(x.name)));
    const text = names.slice(0, 3).join(", ") + (names.length > 3 ? ` +${names.length - 3}` : "");
    const icon = L.divIcon({ className: "wo-pin", iconSize: [0, 0], html: `<span style="--c:${g.list.every(x => x.values.zone === d.values.zone) && colorOf(d.values.zone) || AWAY}">${text}</span>` });
    const rows = people.map(([p, l]) => (p ? `<div class="wo-pop">${esc(p)}</div>` : "") + l.map(x => `<b>${esc(x.name)}</b><br>${[placeOf(x), addressOf(x)].filter(Boolean).join(", ")}<br>${ago(x.values.age)}, auf ${num(x.values.accuracy)}\u00a0m genau`).join("<br>")).join("<br>");
    L.marker([d.loc.lat, d.loc.lon], { icon, title: g.list.map(x => x.name).join(", ") }).bindPopup(rows, { offset: [0, -30], maxHeight: 260 }).addTo(M.pins);
  });
  untangle();
}
// labels must not cover each other: persons are moved up, names of zones wait until there is room
function untangle() {
  const kept = [], hits = r => kept.some(k => r.left < k.right && r.right > k.left && r.top < k.bottom && r.bottom > k.top);
  M.el.querySelectorAll(".wo-pin span").forEach(s => {
    let up = 0;
    s.style.setProperty("--up", "0px");
    while (up < 200 && hits(s.getBoundingClientRect())) s.style.setProperty("--up", (up += 8) + "px");
    kept.push(s.getBoundingClientRect());
  });
  M.areas.eachLayer(a => {
    const t = a.getTooltip() && a.getTooltip().getElement();
    if (!t) return;
    const r = t.getBoundingClientRect(), no = hits(r);
    t.style.visibility = no ? "hidden" : "";
    if (!no) kept.push(r);
  });
}
const circleOf = (z, home, more) => L.circle([z.lat, z.lon], Object.assign({ radius: z.radius, color: home ? "#0e7c82" : colorOf(z.id) || "#4a5480", weight: 2, fillOpacity: .1 }, more));
function drawAreas() {
  M.areas.clearLayers();
  D.config.zones.forEach((z, i) => {
    if (E && E.id === z.id) return;
    circleOf(z, !i).bindTooltip(esc(z.name), { permanent: true, direction: "bottom", className: "wo-zone" })
      .on("click", e => { if (!E) { L.DomEvent.stopPropagation(e); editZone(z.id); } }).addTo(M.areas);
  });
  located().forEach(d => L.circle([d.loc.lat, d.loc.lon], { radius: d.loc.acc, color: "#0b1433", weight: 1, dashArray: "4 4", fillOpacity: .05, interactive: false }).addTo(M.areas));
  untangle();
}
// the way of the devices that are or were followed
function ways() {
  M.ways.clearLayers();
  D.devices.filter(d => d.enabled && d.track).forEach(d => {
    const pts = d.track.points.map(p => [p[1], p[2]]);
    if (pts.length > 1) L.polyline(pts, { color: "#b3261e", weight: 4, opacity: .75, interactive: false }).addTo(M.ways);
    d.track.points.forEach(p => L.circleMarker([p[1], p[2]], { radius: 5, color: "#b3261e", weight: 2, fillColor: "#fff", fillOpacity: 1 }).bindTooltip(`${esc(d.name)}, ${clock(p[0])}`).addTo(M.ways));
  });
}
function askTrack(key) {
  const d = D.devices.find(x => x.key === key);
  if (E) stopEdit();
  $("m-edit").innerHTML = card(`${esc(d.name)} verfolgen`, `<p>Das Plugin fragt alle 2 Minuten ab und zeichnet den Weg auf der Karte. Es endet von selbst. Der Weg wird einen Tag später gelöscht und geht nicht an Loxone.</p>
    <p class="ds-hint">Das kostet auf allen Geräten im Apple-Account Akku. Verfolge Geräte anderer nur, wenn die Person davon weiß und einverstanden ist.</p>
    <div class="wo-grid">${field("Dauer", `<select class="ds-input" id="k-min"><option value="30">30 Minuten</option><option value="60" selected>1 Stunde</option><option value="120">2 Stunden</option><option value="240">4 Stunden</option></select>`)}</div>
    <div class="wo-btns"><button class="ds-btn" id="k-go">Tracking starten</button><button class="ds-btn off" id="k-stop">Abbrechen</button></div>`);
  on("k-stop", stopEdit);
  on("k-go", async b => { const minutes = Number($("k-min").value); b.disabled = true; const r = await api("track", { key, minutes }); b.disabled = false; if (r.ok) { stopEdit(); toast(r.text); await load(); showDevice(key); } });
  $("m-edit").scrollIntoView({ block: "center" });
}
// places visited again and again
function drawPlaces() {
  M.places.clearLayers();
  D.places.forEach(p => L.circle([p.lat, p.lon], { radius: 150, color: "#b88700", weight: 2, dashArray: "4 6", fillOpacity: .12 }).bindTooltip(`Vorschlag: an ${p.days} Tagen besucht`).on("click", e => { if (!E) { L.DomEvent.stopPropagation(e); editZone(0, p); } }).addTo(M.places));
}
const clampRadius = v => Math.min(20000, Math.max(50, Math.round(v / 10) * 10));
// id 0: a new zone in the middle of the map
function editZone(id, at) {
  const zs = D.config.zones, i = zs.findIndex(z => z.id === id), c = at ? { lat: at.lat, lng: at.lon } : M.map.getCenter();
  if (i < 0 && zs.length >= 50) return toast("Höchstens 50 Zonen", true);
  E = i < 0 ? { id: 0, name: zs.length ? "" : "Zuhause", lat: c.lat, lon: c.lng, radius: 150 } : Object.assign({}, zs[i]);
  const home = i === 0 || !zs.length, src = located();
  dirty = true;
  M.map.closePopup();
  drawAreas();
  $("m-tools").hidden = true;
  $("m-edit").innerHTML = card(i < 0 ? (home ? "Zuhause festlegen" : "Neue Zone") : "Zone ändern", `<p class="ds-label">Tippe auf die Karte oder ziehe den Mittelpunkt. Mit dem weißen Punkt am Rand änderst du die Größe.</p>
    <div class="wo-grid">${field("Name", input("e-name", E.name, 'maxlength="30" placeholder="z. B. Arbeit"'))}${field("Radius in m", input("e-rad", E.radius, 'type="number" min="50" max="20000" step="10"'))}
    ${src.length ? field("Position übernehmen von", `<select class="ds-input" id="e-from"><option value="">Gerät wählen</option>${src.map(d => `<option value="${esc(d.key)}">${esc(d.name)} (${ago(d.values.age)})</option>`).join("")}</select>`) : ""}</div>
    <div class="wo-btns"><button class="ds-btn" id="e-save">Speichern</button><button class="ds-btn off" id="e-stop">Abbrechen</button>${i > 0 || (i === 0 && zs.length === 1) ? `<button class="ds-btn off" id="e-del">Löschen</button>` : ""}</div>
    ${i === 0 && zs.length > 1 ? `<p class="ds-hint">Dein Zuhause lässt sich verschieben, aber nicht löschen, solange es andere Zonen gibt. Sonst würde die nächste Zone zum Zuhause.</p>` : ""}`);
  const icon = (cls, size) => L.divIcon({ className: "wo-grip " + cls, iconSize: [size, size] });
  const ring = circleOf(E, home, { dashArray: "8 6", interactive: false }).addTo(M.edit);
  const mid = L.marker([E.lat, E.lon], { draggable: true, icon: icon("mid", 30), title: "Zone verschieben", zIndexOffset: 1000 }).addTo(M.edit);
  const edge = L.marker([E.lat, E.lon], { draggable: true, icon: icon("edge", 24), title: "Größe ändern", zIndexOffset: 1000 }).addTo(M.edit);
  // zoomed out the two grips would lie on top of each other
  const small = () => { const m = M.map, a = m.latLngToLayerPoint([E.lat, E.lon]), b = m.latLngToLayerPoint([E.lat, L.latLng(E.lat, E.lon).toBounds(2 * E.radius).getEast()]); return b.x - a.x < 36; };
  const place = grip => {
    ring.setLatLng([E.lat, E.lon]).setRadius(E.radius);
    mid.setLatLng([E.lat, E.lon]);
    if (!grip) edge.setLatLng([E.lat, L.latLng(E.lat, E.lon).toBounds(2 * E.radius).getEast()]);
    edge.setOpacity(small() ? 0 : 1);
    edge.getElement().style.pointerEvents = small() ? "none" : "";
  };
  const move = p => { p = p.wrap(); E.lat = Number(p.lat.toFixed(6)); E.lon = Number(p.lng.toFixed(6)); place(); };
  const closer = () => { if (small()) { const b = L.latLng(E.lat, E.lon).toBounds(2 * E.radius); M.map.setView([E.lat, E.lon], Math.min(17, M.map.getZoom() + 4, M.map.getBoundsZoom(b, false, [120, 120]))); } };
  M.move = p => { move(p); closer(); };
  M.place = place;
  mid.on("drag", () => move(mid.getLatLng()));
  mid.on("dragend", closer);
  edge.on("drag", () => { E.radius = clampRadius(M.map.distance([E.lat, E.lon], edge.getLatLng())); $("e-rad").value = E.radius; place(true); });
  edge.on("dragend", () => place());
  $("e-rad").oninput = () => { const v = numval("e-rad"); if (v >= 50 && v <= 20000) { E.radius = v; place(); } };
  if ($("e-from")) $("e-from").onchange = () => { const d = located().find(x => x.key === $("e-from").value); if (d) { move(L.latLng(d.loc.lat, d.loc.lon)); fit(); } };
  const fit = () => M.map.fitBounds(L.latLng(E.lat, E.lon).toBounds(2 * E.radius), { padding: [60, 60], maxZoom: 17 });
  move(L.latLng(E.lat, E.lon));
  if (i >= 0 || at) fit();
  on("e-stop", stopEdit);
  on("e-save", b => {
    const name = val("e-name"), radius = numval("e-rad");
    if (!name) { $("e-name").focus(); return toast("Gib der Zone einen Namen", true); }
    if (!(radius >= 50 && radius <= 20000)) return toast("Der Radius muss zwischen 50 und 20000 m liegen", true);
    storeZone(b, list => {
      const z = { id: E.id, name, lat: E.lat, lon: E.lon, radius }, at = list.findIndex(x => x.id === z.id);
      if (at < 0) list.push(Object.assign(z, { id: 0 })); else list[at] = z;
    }, "Zone gespeichert");
  });
  on("e-del", b => { if (confirm(`Zone „${E.name}“ löschen?${home ? "\n\nOhne Zuhause meldet das Plugin nicht mehr, wer zu Hause ist." : "\n\nIhre Nummer in Loxone fällt damit weg."}`)) storeZone(b, list => { const at = list.findIndex(x => x.id === E.id); if (at >= 0) list.splice(at, 1); }, "Zone gelöscht"); });
}
// works on the zones as they are stored now, not on those from when the page was opened
async function storeZone(b, change, text) {
  b.disabled = true;
  const now = await api("get");
  if (now.ok) {
    const list = now.config.zones;
    change(list);
    if ((await api("save_zones", { zones: list })).ok) { stopEdit(); toast(text); await load(); return; }
  } else toast("Der Dienst antwortet nicht. Es wurde nichts geändert", true);
  b.disabled = false;
}
function stopEdit() {
  E = null; M.move = M.place = null; dirty = false;
  M.edit.clearLayers();
  $("m-edit").innerHTML = ""; $("m-tools").hidden = false;
  drawAreas();
}
function map() {
  if (typeof L === "undefined") {
    const fail = () => { root.innerHTML = `<div class="wo-warn">Die Karte konnte nicht geladen werden. Lade die Seite neu.</div>`; };
    if (map.tried) return fail();
    map.tried = true;                              // the connection may have broken off: once more
    const t = document.createElement("script");
    t.src = "leaflet.js"; t.onload = map; t.onerror = fail;
    document.head.append(t);
    return;
  }
  const first = !M || !M.el.isConnected;
  if (first) {
    root.innerHTML = `<h1 class="wo-lead" id="m-lead"></h1><div id="m-top"></div><div class="wo-map" id="m-map"></div><div id="m-edit"></div><div class="wo-btns" id="m-tools" style="margin-top:12px"><button class="ds-btn" id="m-all">Alles zeigen</button><button class="ds-btn off" id="m-new">Zone hinzufügen</button><button class="ds-btn off" id="m-poll">Jetzt abfragen</button></div><div id="m-list"></div>
      <p class="ds-hint" style="margin-top:12px">Der Kreis um ein Gerät zeigt, wie ungenau die Ortung ist. Die Kartenbilder kommen von OpenStreetMap; der Dienst sieht dadurch, welchen Ausschnitt du ansiehst, aber keine Gerätenamen.</p>`;
    M = { el: $("m-map"), map: L.map("m-map", { zoomSnap: 0.5 }).setView([47.6, 13.8], 7), pins: L.layerGroup(), ways: L.layerGroup(), places: L.layerGroup(), areas: L.layerGroup(), edit: L.layerGroup() };
    E = null;
    M.map.attributionControl.setPrefix("Leaflet");
    L.tileLayer("https://tile.openstreetmap.org/{z}/{x}/{y}.png", { maxZoom: 19, attribution: "© OpenStreetMap-Mitwirkende" })
      .on("tileerror", () => { if (!M.warned) { M.warned = true; toast("Kartenbilder nicht erreichbar. Hat dieses Gerät Internet?", true); } }).addTo(M.map);
    M.areas.addTo(M.map); M.places.addTo(M.map); M.ways.addTo(M.map); M.edit.addTo(M.map); M.pins.addTo(M.map);
    M.map.on("zoomend", () => { pins(); if (M.place) M.place(); });
    M.map.on("click", e => { if (M.move) M.move(e.latlng); });
    on("m-new", () => editZone(0));
    on("m-all", showAll);
    on("m-poll", b => run(b, "poll"));
  }
  $("m-lead").innerHTML = lead();
  $("m-top").innerHTML = here() + notices();
  bindNotices();
  drawAreas();
  if (first) { showAll(); const k = new URLSearchParams(location.search).get("device"); if (k) showDevice(k); if (new URLSearchParams(location.search).get("zone") === "new") editZone(0); }
  pins();
  ways();
  drawPlaces();
  const act = D.devices.filter(d => d.enabled), more = D.found.length;
  const row = d => `<div class="ds-row"><div class="ds-row-main"><div class="ds-row-name">${esc(d.name)}</div><div class="ds-label">${d.loc ? `${[placeOf(d), addressOf(d)].filter(Boolean).join(" · ")} · ${ago(d.values.age)}${d.values.distance !== undefined && !d.values.home ? ` · ${km(d.values.distance)} entfernt` : ""}${isOld(d) ? " · " + OLD : ""}` : isOld(d) ? OLD : "Noch keine Position"}${d.track ? `<br>${trackText(d) || "Weg von " + clock(d.track.from) + " bis " + clock(d.track.until)} · ${plural(d.track.points.length, "Punkt", "Punkte")}` : ""}</div></div>
    <div class="wo-btns">${d.loc ? `<button class="ds-btn off" data-show="${esc(d.key)}">Zeigen</button>` : ""}${tracking(d) ? `<button class="ds-btn" data-untrack="${esc(d.key)}">Tracking beenden</button>` : (d.track ? `<button class="ds-btn off" data-wipe="${esc(d.key)}">Weg löschen</button>` : "") + (d.src === "icloud" && D.auth.state === "ok" && !isOld(d) ? `<button class="ds-btn off" data-track="${esc(d.key)}">Verfolgen</button>` : "")}</div></div>`;
  const zoneRows = D.config.zones.map((z, i) => `<div class="ds-row"><div class="ds-row-main"><div class="ds-row-name"><i class="wo-dot" style="background:${colorOf(z.id)}"></i>${esc(z.name)}</div><div class="ds-label">${i ? "" : "Zuhause · "}Nr. ${z.id} · Radius ${num(z.radius)}\u00a0m</div></div><button class="ds-btn off" data-zone="${z.id}">Ändern</button></div>`).join("");
  const visit = p => `an ${p.days} Tagen besucht, zuletzt ${p.ago < 1 ? "heute" : p.ago === 1 ? "gestern" : `vor ${p.ago} Tagen`}`;
  const placeRows = D.places.map(p => `<div class="ds-row"><div class="ds-row-main"><div class="ds-row-name">${esc(p.address) || "Wiederkehrender Ort"}</div><div class="ds-label">${visit(p)}</div></div><div class="wo-btns"><button class="ds-btn off" data-pshow="${p.id}">Zeigen</button><button class="ds-btn" data-pzone="${p.id}">Als Zone anlegen</button><button class="ds-btn off" data-pskip="${p.id}">Nicht vorschlagen</button></div></div>`).join("");
  $("m-list").innerHTML = (placeRows ? card("Vorgeschlagene Zonen", placeRows) : "") + card("Zonen", (zoneRows || `<p class="ds-label">Noch keine Zone. Die erste ist dein Zuhause.</p>`) + (D.config.places && D.config.zones.length && !placeRows ? `<p class="ds-hint">Orte, an denen iPhone oder Watch an drei Tagen länger waren, schlägt das Plugin hier als Zone vor.</p>` : "")) + byPerson(act).map(([p, list]) => card("", `<div class="wo-head"><h2 class="ds-title">${personName(p)}</h2>${list.filter(d => d.loc).length > 1 ? `<button class="ds-btn off" data-person="${esc(p)}">Alle zeigen</button>` : ""}</div>` + list.map(row).join(""))).join("")
    + (more || !act.length ? `<p class="ds-label" style="margin-top:12px">${more ? `${more} ${more === 1 ? "weiteres Gerät" : "weitere Geräte"} im Apple-Account nicht ausgewählt.` : "Noch kein Gerät ausgewählt."} <a href="index.php?tab=devices">Geräte auswählen</a></p>` : "");
  root.querySelectorAll("[data-zone]").forEach(b => { b.onclick = () => { if (E) stopEdit(); editZone(Number(b.dataset.zone)); M.el.scrollIntoView({ block: "start" }); }; });
  const place = b => D.places.find(p => p.id === Number(Object.values(b.dataset)[0])), top = () => M.el.scrollIntoView({ block: "start" });
  root.querySelectorAll("[data-pshow]").forEach(b => { b.onclick = () => { const p = place(b); M.map.setView([p.lat, p.lon], 16); top(); }; });
  root.querySelectorAll("[data-pzone]").forEach(b => { b.onclick = () => { if (E) stopEdit(); editZone(0, place(b)); top(); }; });
  root.querySelectorAll("[data-pskip]").forEach(b => { b.onclick = () => run(b, "place_skip", { id: place(b).id }, "Wird nicht mehr vorgeschlagen"); });
  root.querySelectorAll("[data-track]").forEach(b => { b.onclick = () => askTrack(b.dataset.track); });
  root.querySelectorAll("[data-untrack]").forEach(b => { b.onclick = () => run(b, "track", { key: b.dataset.untrack, minutes: 0 }); });
  root.querySelectorAll("[data-wipe]").forEach(b => { b.onclick = () => run(b, "track_clear", { key: b.dataset.wipe }, "Weg gelöscht"); });
  root.querySelectorAll("[data-person]").forEach(b => { b.onclick = () => { showPerson(b.dataset.person); M.el.scrollIntoView({ block: "center" }); }; });
  root.querySelectorAll("[data-show]").forEach(b => { b.onclick = () => { showDevice(b.dataset.show); M.el.scrollIntoView({ block: "center" }); }; });
}

// ------------------------------------------------------------------ presence
const presentText = r => !(r.key in D.present) ? "offen" : D.present[r.key] ? "zu Hause" : (D.config.zones.find(z => z.id === zoneOf(r)) || {}).name || (D.coming[r.key] ? `kommt heim, noch etwa ${D.eta[r.key]}\u00a0min` : "unterwegs");
const MUTE = "Meldet sich nicht, zählt gerade nicht mit";
const newRule = (name, devices) => ({ key: "", name, mode: "any", count: 2, devices });
let R = null;
function presence() {
  if (!R || !dirty) R = D.config.presence.map(r => Object.assign({}, r, { devices: [...r.devices], count: r.mode === "count" ? r.count : 2 }));
  const act = D.devices.filter(d => d.enabled);
  // an old iPhone in a drawer would keep the person at home for ever
  const carried = d => /iphone|watch/i.test((d.match || [])[1] || "") && d.loc && d.values.age < 1440;
  const missing = byPerson(act.filter(carried)).filter(([p]) => p && !R.some(r => r.name === p));
  const box = (r, i, d) => `<label class="ds-check"><input type="checkbox" data-dev="${i}" value="${esc(d.key)}" ${r.devices.includes(d.key) ? "checked" : ""}><span>${esc(d.name)}<br><span class="ds-hint">${isOld(d) ? OLD : d.silent ? MUTE : placeOf(d)}</span></span></label>`;
  // devices of the person first, the others can be opened
  const boxes = (r, i) => {
    const near = act.filter(d => r.devices.includes(d.key) || d.person && d.person === r.name), rest = act.filter(d => !near.includes(d));
    const groups = byPerson(rest).map(([p, l]) => `<h4 class="wo-person">${personName(p)}</h4><div class="wo-grid">${l.map(d => box(r, i, d)).join("")}</div>`).join("");
    return `<div class="wo-grid">${near.map(d => box(r, i, d)).join("")}</div>` + (!rest.length ? "" : near.length ? `<details><summary>Weitere Geräte (${rest.length})</summary>${groups}</details>` : groups);
  };
  root.innerHTML = `<h1 class="wo-lead">Anwesenheit</h1>` + card("", `<p>Verknüpfe hier die Geräte einer Person. Loxone bekommt je Person einen Wert, dazu „Jemand zu Hause“.</p>
    ${!D.config.zones.length ? `<div class="wo-warn">Dein Zuhause fehlt noch. <a href="index.php?tab=map&amp;zone=new">Zuhause festlegen</a></div>` : ""}${act.length ? "" : `<div class="wo-warn">Noch kein Gerät ausgewählt. <a href="index.php?tab=devices">Geräte auswählen</a></div>`}
    <div class="wo-btns">${missing.length ? `<button class="ds-btn ${R.length ? "off" : ""}" id="r-people">${missing.length === 1 ? esc(missing[0][0]) + " anlegen" : missing.length + " Personen anlegen"}</button>` : ""}${act.length ? `<button class="ds-btn off" id="r-add">Verknüpfung hinzufügen</button>` : ""}</div>
    ${missing.length ? `<p class="ds-hint">Vorschlag mit iPhones und Watches, die sich in den letzten 24 Stunden gemeldet haben: ${missing.map(([p]) => esc(p)).join(", ")}. Gespeichert wird erst mit „Speichern“.</p>` : ""}`)
    + R.map((r, i) => card("", `<div class="wo-head"><h2 class="ds-title">${esc(r.name) || "Neue Verknüpfung"}</h2><span class="ds-label">${r.key ? `Gerade: ${esc(presentText(r))} · <code>presence/${esc(r.key)}</code>` : "noch nicht gespeichert"}</span></div>
      <div class="wo-grid">${field("Name", input("r-name-" + i, r.name, 'maxlength="30" placeholder="z. B. Anna"'))}${field("Zu Hause, wenn", `<select class="ds-input" id="r-mode-${i}" data-mode="${i}">${[["any", "eines der Geräte zu Hause ist (oder)"], ["all", "alle Geräte zu Hause sind (und)"], ["count", "mindestens … Geräte zu Hause sind"]].map(([k, t]) => `<option value="${k}" ${k === r.mode ? "selected" : ""}>${t}</option>`).join("")}</select>`)}${r.mode === "count" ? field("Mindestens", input("r-count-" + i, r.count, 'type="number" min="1" max="40"')) : ""}</div>
      ${boxes(r, i)}<div class="wo-btns">${r.key ? `<button class="ds-btn off" data-ring="${esc(r.key)}">Handy klingeln lassen</button>` : ""}<button class="ds-btn off" data-rdel="${i}">Entfernen</button></div>`)).join("")
    + (R.length || D.config.presence.length ? `<div class="wo-btns" style="margin-top:20px"><button class="ds-btn" id="r-save">Speichern</button></div>` : "")
    + card("Oder und Und", `<ul><li><b>Oder</b> (iPhone oder Watch): zu Hause, sobald eines der Geräte da ist. Weg erst, wenn alle weg sind. Ein vergessenes Gerät hält die Person also auf „zu Hause“.</li><li><b>Und</b> (iPhone und Watch): zu Hause nur, wenn alle da sind. Weg, sobald eines weg ist.</li><li><b>Mindestens …:</b> zum Beispiel zwei von drei Geräten.</li><li>${D.config.silent_h ? `Meldet sich ein Gerät ${plural(D.config.silent_h, "Stunde", "Stunden")} nicht, zum Beispiel mit leerem Akku, entscheiden nur die anderen.` : "Verstummte Geräte zählen weiter mit."} Das stellst du in den Einstellungen ein.</li><li>Fehlt die Position eines Geräts und hängt das Ergebnis davon ab, bleibt der letzte Wert stehen.</li></ul>`);
  if (D.config.presence.length) {
    root.insertAdjacentHTML("beforeend", card("Protokoll", `<div id="r-log"><p class="ds-label">Wird geladen …</p></div>`));
    showJournal();
  }
  const read = () => R.forEach((r, i) => {
    r.name = val("r-name-" + i); r.mode = $("r-mode-" + i).value; if ($("r-count-" + i)) r.count = numval("r-count-" + i);
    r.devices = [...root.querySelectorAll(`[data-dev="${i}"]:checked`)].map(x => x.value);
  });
  const change = fn => () => { read(); fn(); dirty = true; presence(); };
  on("r-people", change(() => missing.forEach(([p, l]) => R.push(newRule(p, l.map(d => d.key))))));
  on("r-add", change(() => R.push(newRule("", []))));
  root.querySelectorAll("[data-ring]").forEach(b => { b.onclick = async () => { b.disabled = true; const r = await api("sound", { person: b.dataset.ring }); b.disabled = false; if (r.ok) toast(r.text); }; });
  root.querySelectorAll("[data-mode]").forEach(s => { s.onchange = change(() => { }); });
  root.querySelectorAll("[data-rdel]").forEach(b => { b.onclick = change(() => R.splice(Number(b.dataset.rdel), 1)); });
  on("r-save", async b => {
    read();
    if (R.some(r => !r.name)) return toast("Gib jeder Verknüpfung einen Namen", true);
    b.disabled = true;
    const r = await api("save_presence", { presence: R });
    b.disabled = false;
    if (r.ok) { R = null; dirty = false; toast("Gespeichert"); load(); }
  });
}

// ------------------------------------------------------------------ devices
const isPhone = d => d.src === "icloud" && /iPhone|Watch/.test((d.match || [])[1] || "");
function devices() {
  const tile = d => {
    const v = d.values, l = d.loc, k = esc(d.key), w = d.wifi;
    const info = [v.distance !== undefined && !v.home ? `${km(v.distance)} entfernt` : "", l ? ago(v.age) : "", l ? `auf ${num(v.accuracy)}\u00a0m genau` : ""].filter(Boolean).join(" · ");
    const akku = v.battery === undefined ? "" : `Akku ${d.src === "tag" ? "etwa " : ""}${v.battery}\u00a0%${v.charging ? ", lädt" : ""}${v.battery_low ? " · <b>bitte laden</b>" : ""}`;
    const seen = !w ? "" : v.wifi ? "Im WLAN" : D.wifi_error ? esc(D.wifi_error) : w.seen ? "WLAN: zuletzt gesehen " + ago(Math.max(0, Math.floor((D.now - w.seen) / 60))) : "WLAN: noch nicht gesehen";
    return `<section class="ds-card"><h2 class="ds-title">${esc(d.name)}</h2><div class="wo-place"${d.enabled && colorOf(v.zone) ? ` style="color:${colorOf(v.zone)}"` : ""}>${d.enabled ? placeOf(d) : "Ausgeschaltet"}</div>${l ? `<a href="index.php?tab=map&amp;device=${k}">${addressOf(d) || "Auf der Karte zeigen"}</a>` : ""}
      <div class="ds-label">${[isOld(d) ? OLD : "", d.enabled && d.silent && !isOld(d) ? "Meldet sich nicht" : "", seen, trackText(d), info, akku].filter(Boolean).join("<br>")}</div>
      ${d.sound && d.enabled ? `<div class="wo-btns"><button class="ds-btn off" data-sound="${k}">Ton abspielen</button></div>` : ""}
      <details><summary>Bearbeiten</summary><div class="wo-edit">${field("Name", input("n-" + d.key, d.name, 'maxlength="40"'))}${field("Person", input("p-" + d.key, d.person, 'maxlength="40" list="wo-people" placeholder="Ohne Person"'))}
        ${isPhone(d) ? field("WLAN (MAC-Adresse)", input("w-" + d.key, w ? w.macs.join(", ") : "", 'maxlength="90" placeholder="02:11:22:33:44:55" autocapitalize="off" spellcheck="false"'), "Hat das Gerät zwei, trenne sie mit Beistrich. Es zählt trotzdem nur einmal.") + `<div class="wo-btns"><button class="ds-btn off" data-find="${k}">Im WLAN suchen</button></div><div id="f-${k}"></div>` : ""}
        <div class="ds-label">${d.src === "tag" ? "Tag" : esc([(d.match || [])[1], (d.match || [])[2]].filter(Boolean).join(", "))} · Kennung <code>${k}</code></div>
        <div class="wo-btns"><button class="ds-btn" data-save="${k}">Speichern</button><button class="ds-btn off" data-toggle="${k}">${d.enabled ? "Ausschalten" : "Einschalten"}</button><button class="ds-btn off" data-del="${k}">Entfernen</button></div></div></details></section>`;
  };
  const people = [...new Set([...D.devices, ...D.found].map(d => d.person).filter(Boolean))].sort((a, b) => a.localeCompare(b, "de"));
  const groups = byPerson(D.devices), all = D.found.map((f, i) => ({ ...f, i }));
  const found = f => `<div class="ds-row"><div class="ds-row-main"><div class="ds-row-name">${esc(f.name)}</div><div class="ds-label">${esc([f.model, f.owner, f.status].filter(Boolean).join(" · "))}${f.located ? "" : " · ohne Position"}${f.old ? `<br><b>${OLD}</b>` : ""}</div></div><button class="ds-btn ${f.old ? "off" : ""}" data-add="${f.i}">${f.old ? "Trotzdem übernehmen" : "Übernehmen"}</button></div>`;
  const list = l => { const g = byPerson(l); return g.map(([p, x]) => (g.length > 1 || p ? `<h3 class="wo-person">${personName(p)}</h3>` : "") + x.map(found).join("")).join(""); };
  const now = all.filter(f => !f.old), old = all.filter(f => f.old);
  root.innerHTML = `<h1 class="wo-lead">${lead()}</h1>${here()}${notices()}`
    + groups.map(([p, l]) => (groups.length > 1 || p ? `<h2 class="wo-person">${personName(p)}</h2>` : "") + `<div class="wo-devs">${[...l].sort((a, b) => !!a.old - !!b.old || b.enabled - a.enabled).map(tile).join("")}</div>`).join("") + `<datalist id="wo-people">${people.map(p => `<option value="${esc(p)}">`).join("")}</datalist>`
    + (D.devices.some(d => d.enabled) ? `<div class="wo-btns" style="margin-top:20px"><button class="ds-btn" id="o-poll">Jetzt abfragen</button><span class="ds-label">${D.polled ? "Letzte Abfrage " + ago(Math.floor((D.now - D.polled) / 60)) + `, sonst alle ${D.pause}\u00a0min` + (D.pause > D.config.interval && !D.error ? D.all_home ? " (alle zu Hause)" : " (nachts)" : "") : ""}</span></div>` : "")
    + (D.auth.state === "ok" ? card("Im Apple-Account gefunden", (list(now) || `<p class="ds-label">${!D.polled ? "Die Liste wird gerade geladen …" : D.devices.length ? "Keine weiteren Geräte." : "Keine Geräte."}</p>`)
      + (old.length ? `<details><summary>Alte Geräte (${old.length})</summary>${list(old)}<p class="ds-hint" style="margin-top:8px">Sie sind nicht erreichbar, haben keine Position aus den letzten sieben Tagen, und die Person benützt ein anderes Gerät dieser Art. Ganz weg sind sie erst, wenn die Person sie am iPhone unter Einstellungen → eigener Name aus dem Account entfernt.</p></details>` : "")
      + `<p class="ds-hint">${D.config.family ? "Geräte der Familienfreigabe sind dabei. Übernimm sie nur, wenn die Person davon weiß und einverstanden ist." : "Geräte der Familie erscheinen, wenn du die Familienfreigabe in den Einstellungen einschaltest."} Nur übernommene Geräte werden an Loxone gemeldet.</p>`) : "")
    + tagCard();
  bindNotices();
  bindTags();
  on("o-poll", b => run(b, "poll"));
  const get = k => D.devices.find(d => d.key === k);
  const send = (d, enabled) => Object.assign({ key: d.key, name: val("n-" + d.key), person: val("p-" + d.key), enabled }, isPhone(d) ? { wifi: val("w-" + d.key) } : {});
  root.querySelectorAll("[data-sound]").forEach(b => { b.onclick = () => run(b, "sound", { key: b.dataset.sound }); });
  root.querySelectorAll("[data-find]").forEach(b => { b.onclick = () => findWifi(b, b.dataset.find); });
  root.querySelectorAll("[data-save]").forEach(b => { b.onclick = async () => { const d = get(b.dataset.save); b.disabled = true; const r = await api("save_device", send(d, d.enabled)); b.disabled = false; if (r.ok) { dirty = false; toast("Gespeichert"); load(); } }; });
  root.querySelectorAll("[data-toggle]").forEach(b => { b.onclick = () => run(b, "save_device", send(get(b.dataset.toggle), !get(b.dataset.toggle).enabled)); });
  root.querySelectorAll("[data-add]").forEach(b => { b.onclick = () => run(b, "add_device", { id: D.found[b.dataset.add].id }, "Übernommen"); });
  root.querySelectorAll("[data-del]").forEach(b => { b.onclick = () => { const d = get(b.dataset.del); if (confirm(`${d.name} entfernen?${d.src === "tag" ? "\n\nDer Schlüssel des Tags wird gelöscht. Bewahre die Schlüsseldatei auf, falls du ihn wieder eintragen willst." : ""}`)) run(b, "delete_device", { key: d.key }, "Entfernt"); }; });
}
// phones in the home network, to choose from
async function findWifi(b, key) {
  const box = $("f-" + key);
  b.disabled = true; dirty = true;
  box.innerHTML = `<p class="ds-label">Suche läuft, etwa 10 Sekunden. Das Handy soll dabei wach und im WLAN sein.</p>`;
  const r = await api("wifi_find");
  b.disabled = false;
  if (!r.ok) { box.innerHTML = ""; return; }
  const row = x => `<div class="ds-row"><div class="ds-row-main"><div class="ds-row-name">${x.viewer ? "Das Gerät, mit dem du diese Seite ansiehst" : x.phone ? "iPhone oder iPad" : "Vermutlich Handy oder Uhr"}</div><div class="ds-label"><code>${esc(x.mac)}</code> · ${esc(x.ip)}${x.used ? " · gehört zu " + esc(x.used) : ""}</div></div>${x.used ? "" : `<button class="ds-btn off" data-mac="${esc(x.mac)}">Eintragen</button>`}</div>`;
  const sure = r.rows.filter(x => x.viewer || x.phone), other = r.rows.filter(x => !x.viewer && !x.phone);
  box.innerHTML = (sure.map(row).join("") || `<p class="ds-label">Kein iPhone gefunden. Entsperre es und suche noch einmal.</p>`) + (other.length ? `<details><summary>Weitere (${other.length})</summary>${other.map(row).join("")}</details>` : "")
    + `<p class="ds-hint">Am sichersten: Öffne diese Seite auf dem Handy selbst, dann steht es ganz oben. Sonst vergleiche mit der WLAN-Adresse am iPhone unter Einstellungen → WLAN → Info-Symbol. „Private WLAN-Adresse“ darf dort nicht auf „Rotierend“ stehen.</p>`;
  box.querySelectorAll("[data-mac]").forEach(m => { m.onclick = () => {
    const f = $("w-" + key), have = f.value.split(/[\s,;]+/).filter(Boolean);
    if (!have.includes(m.dataset.mac)) f.value = [...have, m.dataset.mac].join(", ");
    m.disabled = true; toast("Eingetragen, jetzt noch speichern");
  }; });
}
function tagCard() {
  const t = D.tags;
  let s = `<p>AirTags und andere Objekte liefert Apple nur verschlüsselt. Das Plugin braucht deshalb für jeden Tag seine Schlüsseldatei. Einzelheiten stehen in der <a href="index.php?tab=help">Hilfe</a>.</p>`;
  if (!t.installed) return card("AirTags und Objekte", s + `<div class="wo-warn">Der Teil für Tags ist nicht installiert. Starte unter „Einstellungen“ die Einrichtung.</div>`);
  if (!SECURE) return card("AirTags und Objekte", s + insecure("Schlüssel und Passwörter nimmt das Plugin"));
  s += `<div class="wo-grid">${field("Schlüsseldatei", `<input class="ds-input" type="file" id="t-file" accept=".json,.plist,.txt,.key">`, "JSON von FindMy.py, entschlüsselte plist, devices.json von macless-haystack oder Textdatei mit dem privaten Schlüssel")}${field("Name", input("t-name", "", 'maxlength="40" placeholder="z. B. Schlüsselbund"'))}${field("Person", input("t-person", "", 'maxlength="40" list="wo-people" placeholder="Ohne Person"'))}</div>
    <div class="wo-btns"><button class="ds-btn" id="t-add">Tag hinzufügen</button></div>`;
  if (t.state === "ok") s += `<div class="wo-btns"><span class="ds-label">Für Tags angemeldet${t.polled ? ", letzte Abfrage " + ago(Math.floor((D.now - t.polled) / 60)) : ""}.</span><button class="ds-btn off" id="t-out">Tags abmelden</button></div>`;
  else if (t.state === "code") s += `<h3 style="margin:0">Code für Tags</h3><div class="wo-grid">${field("Code erhalten über", `<select class="ds-input" id="t-way">${(t.ways || []).map((w, i) => `<option value="${i}" ${i === tagWay ? "selected" : ""}>${esc(w)}</option>`).join("")}</select>`)}${field("Code mit 6 Ziffern", codeInput("t-code"))}</div>
    <div class="wo-btns"><button class="ds-btn off" id="t-req">Code anfordern</button><button class="ds-btn" id="t-send">Bestätigen</button><button class="ds-btn off" id="t-out">Abbrechen</button></div>`;
  else if (D.devices.some(d => d.src === "tag")) s += `<h3 style="margin:0">Anmeldung für Tags</h3>${t.text ? `<div class="wo-warn">${esc(t.text)}</div>` : ""}
    <p>Nimm dafür einen <b>zweiten Apple-Account</b>, nicht deinen eigenen. Der Tag muss nicht zu diesem Account gehören, der Schlüssel reicht. Der Account muss schon einmal auf einem Apple-Gerät angemeldet gewesen sein. Das Passwort wird nicht gespeichert; läuft die Sitzung ab, meldest du dich neu an.</p>
    <div class="wo-grid">${field("Apple-Account", input("t-user", "", 'autocomplete="off"'))}${field("Passwort", input("t-pw", "", 'type="password" autocomplete="off"'))}</div>
    <div class="wo-btns"><button class="ds-btn" id="t-go">Für Tags anmelden</button></div><p class="ds-hint">Bei der ersten Anmeldung lädt das Plugin rund 2 MB Programmteile von Apple. Der Account zeigt danach ein zusätzliches Gerät.</p>`;
  return card("AirTags und Objekte", s);
}
function bindTags() {
  on("t-add", async b => {
    const f = $("t-file").files[0];
    if (!f) return toast("Wähle zuerst die Schlüsseldatei", true);
    if (f.size > 512 * 1024) return toast("Die Datei ist zu groß für einen Schlüssel", true);
    const data = await new Promise(ok => { const r = new FileReader(); r.onload = () => ok(String(r.result).split(",")[1] || ""); r.readAsDataURL(f); });
    run(b, "tag_import", { data, name: val("t-name"), person: val("t-person") }, "Tag hinzugefügt");
  });
  on("t-go", b => run(b, "tag_login", { user: val("t-user"), password: $("t-pw").value }, "Apple hat geantwortet"));
  on("t-req", b => { tagWay = Number($("t-way").value); run(b, "tag_request", { way: tagWay }, "Code angefordert"); });
  on("t-send", b => run(b, "tag_code", { way: Number($("t-way").value), code: val("t-code") }, "Für Tags angemeldet"));
  on("t-out", b => run(b, "tag_logout", {}, "Abgemeldet"));
}

// ------------------------------------------------------------------ zones
let Z = null;
function zones() {
  if (!Z) Z = D.config.zones.length ? D.config.zones.map(z => Object.assign({}, z)) : [{ id: 0, name: "Zuhause", lat: null, lon: null, radius: 150 }];
  const src = D.devices.filter(d => d.loc);
  root.innerHTML = `<h1 class="wo-lead">Zonen</h1>` + card("", `<p>Die erste Zone ist dein Zuhause. Weitere Zonen sind zum Beispiel Arbeit oder Schule; Loxone bekommt ihre Nummer. Einfacher geht es auf der <a href="index.php?tab=map">Karte</a>; hier trägst du genaue Koordinaten ein.</p>
    ${Z.map((z, i) => `<div class="ds-row"><div class="ds-row-main wo-grid">${field(i ? "Name" : "Name (Zuhause)", input("z-name-" + i, z.name, 'maxlength="30"'))}${field("Breitengrad, Längengrad", input("z-pos-" + i, z.lat === null ? "" : `${z.lat}, ${z.lon}`, 'placeholder="48.20849, 16.37208"'))}${field("Radius in m", input("z-rad-" + i, z.radius, 'type="number" min="50" max="20000" step="10"'))}
      ${src.length ? field("Position übernehmen von", `<select class="ds-input" data-from="${i}"><option value="">Gerät wählen</option>${src.map(d => `<option value="${esc(d.key)}">${esc(d.name)} (${ago(d.values.age)}, ${num(d.values.accuracy)}\u00a0m genau)</option>`).join("")}</select>`) : ""}</div>
      <div class="ds-label">${z.id ? "Nr. " + z.id : "neu"}</div>${i ? `<button class="ds-btn off" data-zdel="${i}">Entfernen</button>` : ""}</div>`).join("")}
    <div class="wo-btns"><button class="ds-btn" id="z-save">Speichern</button><button class="ds-btn off" id="z-add">Zone hinzufügen</button></div>
    <p class="ds-hint">Koordinaten findest du auch in Karten-Apps. Unter 100 m Radius kommt es eher zu Fehlern, weil Ortungen im Haus oft um einige zehn Meter danebenliegen. „Verlassen“ gilt erst, wenn die Position samt Ungenauigkeit klar außerhalb liegt.</p>`);
  const read = () => Z.forEach((z, i) => {
    const m = val("z-pos-" + i).match(/^(-?\d+(?:\.\d+)?)\s*[,; ]\s*(-?\d+(?:\.\d+)?)$/);
    z.name = val("z-name-" + i); z.lat = m ? Number(m[1]) : null; z.lon = m ? Number(m[2]) : null; z.radius = numval("z-rad-" + i);
  });
  root.querySelectorAll("[data-from]").forEach(s => { s.onchange = () => { const d = D.devices.find(x => x.key === s.value); if (d) $("z-pos-" + s.dataset.from).value = `${d.loc.lat.toFixed(6)}, ${d.loc.lon.toFixed(6)}`; }; });
  root.querySelectorAll("[data-zdel]").forEach(b => { b.onclick = () => { read(); Z.splice(Number(b.dataset.zdel), 1); dirty = true; zones(); }; });
  on("z-add", () => { read(); Z.push({ id: 0, name: "", lat: null, lon: null, radius: 150 }); dirty = true; zones(); });
  on("z-save", async b => {
    read();
    if (Z.some(z => z.lat === null)) return toast("Position fehlt oder ist nicht lesbar. Beispiel: 48.20849, 16.37208", true);
    b.disabled = true;
    const r = await api("save_zones", { zones: Z });
    b.disabled = false;
    if (r.ok) { Z = null; dirty = false; toast("Gespeichert"); load(); }
  });
}

// ------------------------------------------------------------------ Loxone
const FIELDS = [["home", "1 = zu Hause, 0 = nicht zu Hause"], ["zone", "Nummer der Zone, 0 = unterwegs, -1 = unbekannt"], ["distance", "Entfernung von zu Hause in km"], ["battery", "Akku in %"], ["charging", "1 = lädt (nicht bei Tags)"], ["battery_low", "1 = Akku schwach, zu Hause und lädt nicht (iPhone und Watch)"], ["wifi", "1 = im WLAN, nur mit eingetragener MAC-Adresse"], ["accuracy", "Genauigkeit in m"], ["age", "Alter der Position in min"], ["online", "1 = Gerät erreichbar (nicht bei Tags)"], ["zone_name", "Name der Zone, nur MQTT"], ["name", "Name des Geräts, nur MQTT"], ["lat", "Breitengrad, nur wenn eingeschaltet"], ["lon", "Längengrad, nur wenn eingeschaltet"]];
// who came and went, newest first
let who = "", LOG_MORE = false;
async function showJournal() {
  const r = await api("journal"), box = $("r-log");
  if (!r.ok || !box) return;
  if (!r.days) { box.innerHTML = `<p class="ds-label">Das Protokoll ist aus. Du schaltest es in den <a href="index.php?tab=settings">Einstellungen</a> ein.</p>`; return; }
  const name = k => (D.config.presence.find(p => p.key === k) || { name: k }).name;
  const day = ts => new Date(ts * 1000).toLocaleDateString("de-AT", { weekday: "long", day: "numeric", month: "long" });
  const long = s => s < 5400 ? `${Math.max(1, Math.round(s / 60))}\u00a0min` : s < 172800 ? `${num(s / 3600, 1)}\u00a0h` : plural(Math.round(s / 86400), "Tag", "Tage");
  // how long: from the arrival at the same place to the departure
  const stayed = i => { const x = r.rows[i], a = x.come ? null : r.rows.slice(i + 1).find(y => y.who === x.who && y.zone === x.zone); return a && a.come ? ` · war ${long(x.ts - a.ts)} dort` : ""; };
  const rows = r.rows.map((x, i) => ({ ...x, stay: stayed(i) })).filter(x => !who || x.who === who), shown = LOG_MORE ? rows : rows.slice(0, 20);
  let last = "";
  box.innerHTML = (D.config.presence.length > 1 ? `<div class="wo-grid">${field("Person", `<select class="ds-input" id="j-who"><option value="">Alle</option>${D.config.presence.map(p => `<option value="${esc(p.key)}" ${p.key === who ? "selected" : ""}>${esc(p.name)}</option>`).join("")}</select>`)}</div>` : "")
    + (shown.map(x => { const d = day(x.ts), h = d === last ? "" : `<h3 class="wo-person">${d}</h3>`; last = d; return `${h}<div class="ds-row"><div class="ds-row-main"><div class="ds-row-name">${esc(name(x.who))} ${x.come ? "angekommen" : "gegangen"}: ${esc(x.name)}</div><div class="ds-label">${clock(x.ts)}${x.stay}</div></div></div>`; }).join("") || `<p class="ds-label">Noch kein Eintrag. Der erste kommt, wenn jemand in einer Zone ankommt oder sie verlässt.</p>`)
    + `<div class="wo-btns" style="margin-top:12px">${rows.length > shown.length ? `<button class="ds-btn off" id="j-more">Alle ${rows.length} zeigen</button>` : ""}${r.rows.length ? `<button class="ds-btn off" id="j-clear">Protokoll löschen</button>` : ""}</div>
    <p class="ds-hint">Die Uhrzeit ist der Moment, in dem das Plugin es bemerkt hat, meist einige Minuten später. Einträge bleiben ${plural(r.days, "Tag", "Tage")}.</p>`;
  if ($("j-who")) $("j-who").onchange = e => { who = e.target.value; e.target.blur(); showJournal(); };
  on("j-more", () => { LOG_MORE = true; showJournal(); });
  on("j-clear", async () => { if (confirm("Das ganze Protokoll löschen? Das lässt sich nicht rückgängig machen.") && (await api("journal_clear")).ok) { toast("Gelöscht"); showJournal(); } });
}
function loxone() {
  const c = D.config, p = esc(c.mqtt.prefix), k = esc((D.devices.find(d => d.enabled) || { key: "iphone" }).key), base = `${location.protocol}//${location.host}/plugins/${location.pathname.split("/").slice(-2)[0]}/trigger.php`;
  root.innerHTML = `<h1 class="wo-lead">Loxone</h1>
    ${card("Übertragung", `<p>Ein Weg reicht: MQTT, wenn das MQTT-Gateway schon läuft, sonst UDP.</p>${check("s-mq", c.mqtt.enabled, "MQTT")}<div class="wo-grid">${field("MQTT-Thema", input("s-pre", c.mqtt.prefix))}</div>
      ${check("s-udp", c.udp.enabled, "UDP direkt an den Miniserver")}<div class="wo-grid">${field("Miniserver", `<select class="ds-input" id="s-ms">${Object.keys(MINISERVERS).map(n => `<option value="${esc(n)}" ${n === c.udp.ms ? "selected" : ""}>${esc(MINISERVERS[n])}</option>`).join("")}</select>`)}${field("UDP-Port", input("s-port", c.udp.port, 'type="number" min="1024" max="65535"'))}</div>
      <div id="u-check"><p class="ds-label">Port wird geprüft …</p></div>
      <div class="wo-btns"><button class="ds-btn" id="u-save">Speichern</button></div>
      <details><summary>Verwendete UDP-Ports</summary><div id="u-known"></div></details>`)}
    ${card("Werte empfangen", `<p>Lade die passende Vorlage und importiere sie in Loxone Config als virtuellen UDP-Eingang. Sie enthält alle ausgewählten Geräte und die Personen aus „Anwesenheit“.</p>
      <div class="wo-btns"><a class="ds-btn ${c.mqtt.enabled ? "" : "off"}" data-ajax="false" download href="ajax.php?action=template&amp;kind=mqtt">Vorlage für MQTT</a><a class="ds-btn ${c.udp.enabled ? "" : "off"}" data-ajax="false" download href="ajax.php?action=template&amp;kind=udp">Vorlage für UDP</a></div>
      <p class="ds-label">MQTT ${c.mqtt.enabled ? (D.mqtt.connected ? "ist verbunden" : "ist getrennt. " + esc(D.mqtt.error)) : "ist aus"}, UDP ${c.udp.enabled ? (D.udp_error ? "meldet: " + esc(D.udp_error) : "ist an") : "ist aus"}. Beim MQTT-Gateway von LoxBerry 4 musst du <code>${p}/#</code> selbst als Abonnement eintragen.</p>
      <div class="wo-scroll"><table><tr><th>MQTT-Thema</th><th>UDP</th><th>Bedeutung</th></tr>${FIELDS.map(f => `<tr><td><code>${p}/${k}/${f[0]}</code></td><td>${/name/.test(f[0]) ? "" : `<code>${k} ${f[0]}=</code>`}</td><td>${f[1]}</td></tr>`).join("")}
      ${D.config.presence.map(r => `<tr><td><code>${p}/presence/${esc(r.key)}</code></td><td><code>presence ${esc(r.key)}=</code></td><td>1 = ${esc(r.name)} ist zu Hause</td></tr><tr><td><code>${p}/presence/${esc(r.key)}/coming</code></td><td><code>presence ${esc(r.key)} coming=</code></td><td>1 = ${esc(r.name)} kommt gerade heim</td></tr><tr><td><code>${p}/presence/${esc(r.key)}/eta</code></td><td><code>presence ${esc(r.key)} eta=</code></td><td>Geschätzte Minuten bis zur Ankunft, 0 = zu Hause, 999 = nicht auf dem Heimweg</td></tr>`).join("")}${D.config.presence.slice(0, 1).map(r => D.config.zones.map(z => [["arrived", "kommt an"], ["left", "geht"]].map(([w, t]) => `<tr><td><code>${p}/presence/${esc(r.key)}/zone${z.id}/${w}</code></td><td><code>presence ${esc(r.key)} zone${z.id} ${w}=</code></td><td>Kurz 1 = ${esc(r.name)} ${t}: ${esc(z.name)}${D.config.presence.length > 1 ? ", ebenso für die anderen" : ""}</td></tr>`).join("")).join("")).join("")}${D.config.presence.length ? `<tr><td><code>${p}/presence/anyone</code></td><td><code>presence anyone=</code></td><td>1 = jemand ist zu Hause, 0 = alle sind weg</td></tr>${[["eta", "Minuten bis zur nächsten Ankunft, Werte wie oben"], ["last", `Kurz 1 = der Letzte ist gegangen, alle sind seit ${c.empty}\u00a0min weg`], ["first", "Kurz 1 = der Erste kommt ins leere Haus"]].map(([w, t]) => `<tr><td><code>${p}/presence/anyone/${w}</code></td><td><code>presence anyone ${w}=</code></td><td>${t}</td></tr>`).join("")}` : ""}
      <tr><td><code>${p}/service/login</code></td><td><code>service login=</code></td><td>1 = neue Anmeldung nötig</td></tr><tr><td><code>${p}/service/error</code></td><td><code>service error=</code></td><td>1 = Apple antwortet nicht</td></tr></table></div>`)}
    ${card("Befehle senden", `<p>Loxone kann eine Abfrage auslösen und ein Gerät klingeln lassen, zum Beispiel über einen Taster „Handy suchen“.</p>
      <div class="wo-btns"><a class="ds-btn" data-ajax="false" download href="ajax.php?action=template&amp;kind=out">Vorlage für Befehle</a></div>
      <p class="ds-label">Per HTTP:<br><code>${esc(base)}?key=${esc(c.trigger_key)}&amp;do=sound&amp;device=${k}</code><br><code>${esc(base)}?key=${esc(c.trigger_key)}&amp;do=refresh</code></p>
      <p class="ds-label">Per MQTT: <code>${p}/${k}/cmd/sound</code> oder <code>${p}/${k}/cmd/refresh</code> mit dem Wert 1</p>${c.presence.length ? `<p class="ds-label">Handy einer Person suchen, es klingelt ihr aktuelles iPhone:<br><code>${esc(base)}?key=${esc(c.trigger_key)}&amp;do=sound&amp;person=${esc(c.presence[0].key)}</code><br><code>${p}/presence/${esc(c.presence[0].key)}/cmd/sound</code> mit dem Wert 1</p>` : ""}`)}
    ${card("Wofür es taugt", `<p>Die Werte kommen mit einigen Minuten Verzögerung. Gut für „Letzter geht“, Heizung nach Ankunftszeit, Akku-Warnung und Handysuche. <b>Öffne damit keine Türen oder Tore und schalte keine Alarmanlage unscharf.</b></p>`)}`;
  bindTransfer();
}
// which UDP port is free? Asks LoxBerry, the other plugins and the project on the Miniserver
function bindTransfer() {
  let seq = 0, timer = 0;
  const look = async refresh => {
    const my = ++seq, port = numval("s-port"), box = $("u-check");
    if (!(port >= 1024 && port <= 65535)) { box.innerHTML = `<div class="wo-warn">Der Port muss zwischen 1024 und 65535 liegen.</div>`; return; }
    const r = await api("udp_check", { port, ms: $("s-ms").value, refresh: refresh === true });
    if (my !== seq || !$("u-check")) return;
    if (!r.ok) { box.innerHTML = ""; return; }
    const read = r.projects.some(p => p.file), names = r.conflicts.map(k => `${k.source}, ${k.what}`);
    box.innerHTML = names.length ? `<div class="wo-warn"><b>Port ${port} wird schon verwendet:</b> ${esc(names.join("; "))}. Senden beide, vermischen sich die Werte.<div class="wo-btns" style="margin-top:8px"><button class="ds-btn" id="u-free">Freien Port ${r.suggest} übernehmen</button></div></div>`
      : `<div class="wo-note"><b>Port ${port} ist frei</b>, laut LoxBerry${read ? " und Loxone-Projekt" : ""}.${r.input ? " Der passende Eingang ist in Loxone schon angelegt." : ""}${read ? "" : " Das Loxone-Projekt konnte nicht gelesen werden, Einzelheiten unter „Verwendete UDP-Ports“."}</div>`;
    on("u-free", () => { $("s-port").value = r.suggest; dirty = true; look(); });
    const day = f => { const d = /_(\d{4})(\d\d)(\d\d)(\d\d)(\d\d)/.exec(f); return d ? `${d[3]}.${d[2]}.${d[1]}, ${d[4]}:${d[5]}` : ""; };
    $("u-known").innerHTML = `<ul>${r.projects.map(p => `<li>${esc(p.name)}: ${p.file ? `Projekt vom ${day(p.file)} mit ${plural(p.count, "UDP-Eingang", "UDP-Eingängen")}` : ""} ${esc(p.error)}</li>`).join("")}</ul><div class="wo-btns" style="margin:8px 0"><button class="ds-btn off" id="u-read">Vom Miniserver neu auslesen</button></div>
      <div class="wo-scroll"><table><tr><th>Port</th><th>Verwendet von</th></tr>${r.known.map(k => `<tr><td>${k.port === port ? `<b>${k.port}</b>` : k.port}</td><td>${esc(k.source)}<br><span class="ds-hint">${esc(k.what)}</span></td></tr>`).join("")}</table></div>`;
    on("u-read", b => { b.disabled = true; look(true); });
  };
  $("s-port").oninput = () => { clearTimeout(timer); timer = setTimeout(look, 500); };
  $("s-ms").onchange = look;
  on("u-save", async b => {
    b.disabled = true;
    const r = await api("save_transfer", { mqtt: { enabled: $("s-mq").checked, prefix: val("s-pre") }, udp: { enabled: $("s-udp").checked, ms: $("s-ms").value, port: numval("s-port") } });
    b.disabled = false;
    if (r.ok) { dirty = false; toast("Gespeichert"); load(); }
  });
  look();
}

// ------------------------------------------------------------------ settings
function settings() {
  const c = D.config, a = D.auth;
  root.innerHTML = `<h1 class="wo-lead">Einstellungen</h1>
    ${card("Abfrage", `<div class="wo-grid">${field("Abstand für Apple-Geräte in min", input("s-int", c.interval, 'type="number" min="2" max="240"'))}${field("Abstand für Tags in min", input("s-tag", c.tag_interval, 'type="number" min="15" max="720"'))}</div>
      ${check("s-loc", c.locate, "Geräte bei jeder Abfrage neu orten", "Genauer und aktueller, kostet auf den Geräten etwas Akku. Ohne Haken kommt die letzte Position, die Apple kennt.")}
      ${check("s-fam", c.family, "Geräte der Familienfreigabe anzeigen", "Übernimm Geräte anderer nur mit deren Einverständnis.")}
      ${check("s-co", c.coords, "Genaue Koordinaten an Loxone und MQTT senden", "Ohne Haken gehen nur Zone und Entfernung hinaus. Den MQTT-Broker können auch andere Plugins mitlesen.")}
      ${check("s-ad", c.address, "Anschrift anzeigen", "Für Geräte außerhalb der Zonen. Dafür schickt der LoxBerry deren Position an OpenStreetMap, ohne Namen von Gerät oder Person. Die Anschrift steht nur im Plugin, nicht in Loxone.")}
      ${check("s-pl", c.places, "Wiederkehrende Orte als Zone vorschlagen", "Dafür merkt sich das Plugin 60 Tage lang, wo iPhones und Watches länger als 20 Minuten waren, ohne Namen und nur auf dem LoxBerry. Ausschalten löscht diese Orte.")}`)}
    ${card("Seltener abfragen", `${check("s-sv", c.saver.enabled, "Akku der Geräte schonen", "Sind alle zu Hause oder ist es Nacht, fragt das Plugin seltener ab. Wer weggeht, wird dann später bemerkt; mit MAC-Adresse unter „Geräte“ meist nach etwa 10 Minuten.")}
      <div class="wo-grid">${field("Abstand in min daheim", input("s-svh", c.saver.home, 'type="number" min="2" max="240"'))}${field("Abstand in min nachts", input("s-svn", c.saver.night, 'type="number" min="2" max="240"'))}${field("Nacht von", input("s-svf", c.saver.from, 'type="time"'))}${field("Nacht bis", input("s-svt", c.saver.to, 'type="time"'))}</div>`)}
    ${card("Akku-Warnung", `${check("s-ba", c.battery.enabled, "Warnen, wenn iPhone oder Watch zu Hause nicht lädt", "Loxone bekommt je Gerät den Wert „battery_low“, zum Beispiel für eine Push-Nachricht.")}
      <div class="wo-grid">${field("Akku unter %", input("s-bab", c.battery.below, 'type="number" min="5" max="80"'))}${field("Von", input("s-baf", c.battery.from, 'type="time"'))}${field("Bis", input("s-bat", c.battery.to, 'type="time"'))}</div>`)}
    ${card("Anwesenheit", `<div class="wo-grid">${field("Verstummte Geräte nicht mitzählen nach Stunden", input("s-si", c.silent_h, 'type="number" min="0" max="48"'), "0 = immer mitzählen. Meldet sich kein Gerät der Person, bleibt der letzte Wert stehen.")}${field("„Letzter geht“ nach Minuten", input("s-em", c.empty, 'type="number" min="0" max="120"'), "So lange müssen alle weg sein. Kommt vorher jemand zurück, passiert nichts.")}${field("Protokoll Kommen und Gehen, Tage", input("s-jo", c.journal, 'type="number" min="0" max="365"'), "0 = aus. Ausschalten löscht das Protokoll.")}</div>`)}
    <div class="wo-btns" style="margin-top:20px"><button class="ds-btn" id="s-save">Speichern</button></div>
    ${card("Apple-Account", a.state === "ok" ? `<p>Angemeldet als ${esc(a.user)}. Das Passwort ist nicht gespeichert.</p><div class="wo-btns"><button class="ds-btn off" id="s-out">Abmelden</button></div>` : `<p>Nicht angemeldet.</p><div class="wo-btns"><a class="ds-btn" href="index.php">Zur Anmeldung</a></div>`)}
    ${backupCard()}
    ${serviceCard()}`;
  bindBackup();
  on("s-save", b => run(b, "save_settings", { interval: numval("s-int"), tag_interval: numval("s-tag"), locate: $("s-loc").checked, family: $("s-fam").checked, coords: $("s-co").checked, address: $("s-ad").checked, silent_h: numval("s-si"), empty: numval("s-em"), journal: numval("s-jo"), saver: { enabled: $("s-sv").checked, home: numval("s-svh"), night: numval("s-svn"), from: val("s-svf"), to: val("s-svt") }, battery: { enabled: $("s-ba").checked, below: numval("s-bab"), from: val("s-baf"), to: val("s-bat") }, places: $("s-pl").checked }));
  on("s-out", b => { if (confirm("Bei Apple abmelden? Die Sitzung wird gelöscht, die Geräteauswahl bleibt.")) run(b, "logout", {}, "Abgemeldet"); });
  bindService();
}
const when = ts => new Date(ts * 1000).toLocaleString("de-AT", { dateStyle: "short", timeStyle: "short" });
const plural = (n, one, many) => `${n} ${n === 1 ? one : many}`;
const contents = b => `${plural(b.devices, "Gerät", "Geräte")}, ${plural(b.zones, "Zone", "Zonen")}`;
let hints = [];
function backupCard() {
  return card("Sicherung", `${hints.length ? `<div class="wo-warn">${hints.map(esc).join("<br>")}</div>` : ""}<p>Sichert alle Einstellungen in eine Datei auf deinem Gerät: Geräte, Personen, Anwesenheit, Zonen und Übertragung. Anmeldung und Passwort bei Apple sind nie enthalten.</p>
    ${check("b-keys", false, "Schlüssel der Tags und Schlüssel für Loxone mitsichern", "Sie stehen lesbar in der Datei. Wer sie hat, kann deine Tags orten.")}
    <p class="ds-hint">Die Datei enthält Namen und die Lage deiner Zonen. Bewahre sie sicher auf.</p>
    <div class="wo-btns"><button class="ds-btn" id="b-save">Sicherung herunterladen</button><button class="ds-btn off" id="b-pick">Sicherung einspielen</button>${D.undo ? '<button class="ds-btn off" id="b-undo">Einspielen rückgängig</button>' : ""}<input type="file" id="b-file" accept=".json,application/json" hidden></div>
    <h3 style="margin:8px 0 0">Automatische Backups am LoxBerry</h3><p class="ds-label">Vor jedem Update legt das Plugin selbst ein Backup an und behält die letzten fünf. Sie enthalten auch die Schlüssel und bleiben auf dem LoxBerry.</p>
    ${D.backups.map(b => `<div class="ds-row"><div class="ds-row-main"><div class="ds-row-name">${esc(when(b.ts))}</div><div class="ds-label">${b.version ? "Version " + esc(b.version) + " · " : ""}${contents(b)}</div></div><button class="ds-btn off" data-back="${esc(b.name)}">Zurückholen</button></div>`).join("") || `<p class="ds-label">Noch keines vorhanden. Das erste entsteht beim nächsten Update.</p>`}
    ${D.backups.length ? `<div class="wo-btns"><button class="ds-btn off" id="b-clear">Alle Backups löschen</button></div>` : ""}`);
}
const REPLACE = "\n\nDie jetzigen Einstellungen werden ersetzt. Das lässt sich 7 Tage lang rückgängig machen.";
async function bringBack(btn, action, data, text) {
  btn.disabled = true;
  const r = await api(action, data);
  btn.disabled = false;
  if (!r.ok) return;
  hints = r.hints || []; dirty = false; Z = null;
  toast(text);
  await load();
}
const autoBack = b => { b.onclick = () => { const x = D.backups.find(y => y.name === b.dataset.back); if (confirm(`Backup vom ${when(x.ts)} zurückholen?\n\n${contents(x)}${REPLACE}`)) bringBack(b, "auto_restore", { name: x.name }, "Backup zurückgeholt"); }; };
function bindBackup() {
  root.querySelectorAll("[data-back]").forEach(autoBack);
  on("b-save", async b => {
    b.disabled = true;
    const r = await api("backup", { keys: $("b-keys").checked });
    b.disabled = false;
    if (!r.ok) return;
    const d = new Date(r.backup.ts * 1000), two = n => String(n).padStart(2, "0"), a = document.createElement("a");
    a.href = URL.createObjectURL(new Blob([JSON.stringify(r.backup)], { type: "application/json" }));
    a.download = `WoIst_Sicherung_${d.getFullYear()}-${two(d.getMonth() + 1)}-${two(d.getDate())}.json`;
    document.body.append(a); a.click(); a.remove();
    setTimeout(() => URL.revokeObjectURL(a.href), 10000);
  });
  on("b-pick", () => { $("b-file").value = ""; $("b-file").click(); });
  $("b-file").onchange = async () => {
    const f = $("b-file").files[0];
    if (!f) return;
    if (f.size > 1e6) return toast("Die Datei ist zu groß für eine Sicherung dieses Plugins", true);
    let x = null;
    try { x = JSON.parse(await f.text()); } catch (e) { /* answered below */ }
    if (!x || x.type !== "woist-sicherung" || !x.config) return toast("Das ist keine Sicherung dieses Plugins", true);
    const n = k => Array.isArray(x.config[k]) ? x.config[k].length : 0;
    if (confirm(`Sicherung vom ${when(x.ts)} einspielen?\n\n${contents({ devices: n("devices"), zones: n("zones") })}${REPLACE}`)) bringBack($("b-pick"), "restore", { backup: x }, "Sicherung eingespielt");
  };
  on("b-undo", b => { if (confirm("Einstellungen von vor dem Einspielen wiederherstellen?")) bringBack(b, "restore_undo", {}, "Frühere Einstellungen gelten wieder"); });
  on("b-clear", b => { if (confirm("Alle automatischen Backups endgültig löschen? Das lässt sich nicht rückgängig machen. Das nächste Update legt wieder eines an.")) run(b, "auto_clear", {}, "Backups gelöscht"); });
}
const serviceCard = () => card("Dienst", `<p class="ds-label">${D.version ? "Version " + esc(D.version) + ", läuft" : D.stopped ? "angehalten" : "läuft nicht"}</p><div class="wo-btns"><button class="ds-btn off" id="v-re">Dienst neu starten</button>${D.version ? '<button class="ds-btn off" id="v-stop">Dienst anhalten</button>' : ""}<button class="ds-btn off" id="v-setup">Einrichtung starten</button><button class="ds-btn off" id="v-log">Protokoll</button><button class="ds-btn off" id="v-slog">Protokoll der Einrichtung</button></div><pre class="wo-log" id="v-out" hidden></pre>`);
function bindService() {
  on("v-re", b => run(b, "service", { what: "restart" }, "Dienst gestartet"));
  on("v-stop", b => run(b, "service", { what: "stop" }, "Dienst angehalten. Die Anmeldung bleibt 15 Minuten erhalten"));
  on("v-setup", b => run(b, "setup", {}, "Einrichtung gestartet"));
  const show = name => async () => { const r = await api("log", { name }), o = $("v-out"); if (r.ok) { o.hidden = false; o.textContent = r.log || "(leer)"; o.scrollTop = o.scrollHeight; } };
  on("v-log", show("")); on("v-slog", show("setup"));
}

async function load() {
  D = await api("get");
  if (!D.ok) {
    const text = D.updating ? "Das Plugin wird gerade aktualisiert" : D.setup_running ? "Die Einrichtung läuft" : D.installed === false ? "Die Einrichtung fehlt noch" : D.stopped ? "Der Dienst ist angehalten" : "Der Dienst läuft nicht";
    root.innerHTML = `<h1 class="wo-lead">${text}</h1>` + (D.updating ? "" : serviceCard());
    bindService();
    return;
  }
  ({ map, presence, devices, zones, loxone, settings })[TAB]();
}
if (TAB !== "help") {
  load();
  // refreshes by itself, but never while somebody is typing or reading a log
  setInterval(() => { const f = document.activeElement, o = $("v-out"); if (!dirty && !document.hidden && !(f && root.contains(f) && /INPUT|SELECT/.test(f.tagName)) && !(o && !o.hidden) && !root.querySelector("details[open]")) load(); }, 15000);
}

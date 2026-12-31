/* What is particular to each kind of device on the bundled dashboard: its icon, what it is doing
   now, the cars behind a charger, a temperature through the day, and the advice. What a device is,
   which readings go with it and every figure of the advice come from the integration
   (`utility_tariffs/devices`, `device_more`, `device_ways`). What it is doing now is read from the
   entities named there, so it follows Home Assistant without asking again. */
import { WORDS, HOUR, esc, num, r1, chart } from "./utility-tariffs-tile.js";

const RUNNING = 10; // W. Under this a device is resting, whatever its plug still draws
const STANDBY = 0.5; // W
const WORKING = 2; // W. What a small device that works draws at least
const LONG = 50; // km or miles driven before a cost for a hundred says anything
const UNSURE = 0.1; // of what a charger used: with more in no car we know, a cost for a hundred would be too low
const NAMED = new Set(["washer", "dryer", "dish", "cook", "tv", "heat", "cool", "fan", "vent", "light", "other"]); // their status is worth its own words
const STEADY = new Set(["net", "vent", "light", "fan", "other"]); // they work on a few watts, so any draw means that they are on
const HEATED = new Set(["water", "pool", "tub"]);
const ACTIVE = /^(on|open|playing|run|running|in_use|active|heat(ing)?|cool(ing)?|dry(ing)?|preheating|defrosting|fan|cleaning|wash(ing)?|rins(e|ing)|spin(ning)?|charging)$/i;
const RESTING = /^(off|idle|standby|stand_by|sleep(ing)?|inactive|stopped|not_running|ready|finished|complete(d)?|end(ed)?)$/i;
const SILENT = new Set(["unavailable", "unknown", "", undefined]);
const REST_ICON = "mdi:home-lightning-bolt";

Object.assign(WORDS.en, {
  kind_charger: "Car charger", kind_water: "Water heater", kind_heat: "Heating or heat pump", kind_store: "Storage heater", kind_bike: "E-bike or scooter charger", kind_pool: "Pool pump or heater", kind_tub: "Hot tub", kind_dry: "Dehumidifier", kind_cool: "Air conditioning",
  kind_fridge: "Fridge or freezer", kind_washer: "Washing machine", kind_dryer: "Tumble dryer", kind_dish: "Dishwasher", kind_cook: "Cooking", kind_tv: "TV and entertainment", kind_desk: "Computer or desk", kind_fan: "Fan", kind_vent: "Ventilation that is always on", kind_net: "Internet box, network or server", kind_light: "Lighting", kind_other: "Something else",
  live_on: "On", live_off: "Off", live_standby: "Standby", live_heating: "Heating", live_charging: "Charging", live_charging_car: "Charging: {name}", live_plugged_car: "Plugged in: {name}", live_no_charge: "Not charging", live_plugged: "Plugged in", live_unplugged: "Not plugged in",
  live_water: "water {degrees}", live_target: "set to {degrees}", live_freezer: "freezer {degrees}", live_left: "{time} left", rest_note: "Everything without its own meter",
  cars_title: "What each car took", cars_none: "Add your cars in “Choose devices” to see which one is charging and what each one cost.", cars_unknown: "Not known which car", cars_per: "{amount} for each 100 {unit}", cars_note: "A charge goes to the car whose battery was filling. Charging away from home is not in these costs.",
  warm_title: "Temperature today", warm_water: "Water temperature today", warm_note: "Shaded while it was running.",
  runs_charger: "Last charges", runs_water: "Last times it heated", from_to: "{from} to {to}", each_run: "Each run, on average",
  tip_time: "Start it at about {time}", tip_after: "Start charging after {time}", tip_time_note: "{count} of the last {of} runs were at a dearer time. They cost {paid}, and would have cost {saving} less.", tip_solar: "Your own solar is often spare then.",
  tip_cheapest: "Run it in the cheapest hours of the day", tip_next: "The next good time to start is {day} at {time}.",
  tip_left_on: "Turn it off at night", tip_left_on_note: "It stayed on for {count} of the last {of} nights. That cost {saving}.",
  tip_standby: "Switch it off at the plug", tip_standby_note: "It draws {watts} W when nobody uses it. That cost {saving} in the last 10 days.",
  tip_more: "It uses more than it did", tip_more_note: "It took {amount} a day in the last week, {percent}% more than in the weeks before.", tip_more_new: "It took {amount} a day in the last week, and almost nothing in the weeks before.", tip_more_fridge: "A worn seal or a door left open is the usual cause.",
  tip_warm: "Warm the home a little before {time}", tip_cool: "Cool the home a little before {time}", tip_before_note: "The dearer rate starts then, so it has less to do at that price. How much that saves depends on your home, so there is no figure here.",
  tip_fine: "Nothing to change", tip_steady_note: "It uses about the same every day. A rise would show here, as it can mean a fault.", tip_cheap_note: "It already runs at your cheaper times.",
  tip_short: "It starts and stops a lot", tip_short_note: "It starts about {starts} times a day, for about {minutes} minutes each. Short runs use more and wear it out.", tip_short_heat: "A lower flow temperature often helps.",
  tip_tank: "The tank loses about {degrees} an hour", tip_tank_note: "A thicker jacket on the tank, or lagging on the pipes beside it, keeps the heat in for longer.",
  tip_outside: "Dry the washing outside on {weekday}", tip_outside_note: "No rain is forecast from {from} to {to}. A load in the dryer costs about {each}.",
  tip_peak: "Don’t run it at the same time as {other}", tip_peak_note: "Your bill has a price for the most power you draw. That was {kw} on {day} at {time}, when both were running.",
  save_title: "What your devices could save", save_lead: "In the last 10 days you could have saved about {amount}.", save_note: "Worked out from when your devices ran, at the prices of the same days.", save_awake: "Washing machines, dryers and dishwashers are only moved to hours you are likely up. You can change those in “Choose devices”.",
  set_kind: "What is it?", set_kind_of: "What is {name}?", set_cars: "Cars that charge here", set_take: "Take away", set_take_one: "Take away {name}", set_found: "Found in your home", set_battery: "Add a car by its battery level", set_pick: "Choose one", set_cars_note: "A car has no cost of its own, so nothing is counted twice.",
  set_show: "Also show", set_show_of: "Also show with {name}", set_nothing: "Nothing", set_status: "Status", set_power: "Power", set_left: "Time left", set_temperature: "Temperature", set_target: "Temperature it is set to", set_freezer: "Freezer temperature", set_show_note: "These are filled in when they are found. A sensor from another device is fine.",
  set_awake: "Suggest times between", set_from: "From", set_to: "To", set_any: "Any time", set_awake_note: "Fire services advise against running these while you sleep, so the hours begin as the ones you are likely up.",
});

const DEVICES_CSS = `
.ic{display:grid;place-items:center;flex:none;width:44px;height:44px;border-radius:12px;background:var(--utt-inset);color:var(--utt-soft);--mdc-icon-size:24px}.devmore .ic,.asking .ic{background:var(--utt-card)}.on-now>.ic,.on-now>button .ic{background:color-mix(in srgb,var(--utt-good) 18%,var(--utt-card));color:var(--utt-good)}
.dev>button .ic{grid-row:1/3;align-self:start}
.dname b,.right b{display:block}.dname .soft{display:block;white-space:normal;font-size:15px;line-height:20px}.right{text-align:right;white-space:nowrap}.right b{font-weight:700}.right .soft{font-size:15px;line-height:20px}.on-now>button [data-live],.lit.on-now [data-live]{color:var(--utt-good);font-weight:500}
.lit{display:grid;grid-template-columns:44px minmax(0,1fr) auto;gap:4px 12px;align-items:center}.lit>.track{grid-column:2/4}.lit b{display:block;font-weight:600}.lit .soft{display:block;font-size:15px;line-height:20px}.car{padding:10px 0;border-top:1px solid var(--utt-line)}h3+.car{border-top:0}
.devmore .track{background:var(--utt-line)}.track .level{background:var(--utt-good)}.devmore .row .soft.under{display:block;white-space:normal;font-size:15px;line-height:20px}.devmore .row .v,.devmore .row>.v{flex:none}
.advice{display:flex;gap:12px;padding:12px 14px;border-radius:12px;background:color-mix(in srgb,#e0a100 16%,var(--utt-card));--mdc-icon-size:22px}.advice.ok{background:color-mix(in srgb,var(--utt-good) 14%,var(--utt-card))}.advice ha-icon{flex:none}.advice b{display:block}.advice p{margin:2px 0 0;font-size:15px;line-height:21px}
.save{display:flex;justify-content:space-between;align-items:center;gap:14px;width:100%;min-height:60px;padding:9px 0;border:0;border-top:1px solid var(--utt-line);background:transparent;text-align:left}.save .lead2{display:flex;align-items:center;gap:12px;min-width:0}.save b{display:block;font-weight:600;overflow-wrap:anywhere}.save .sum{flex:none;white-space:nowrap}.save .soft{display:block;font-size:15px;line-height:20px}.save:hover b:first-child{text-decoration:underline;text-underline-offset:3px}
.chart .heated{fill:#e0a100;fill-opacity:.2}.chart .warm{fill:none;stroke:var(--utt-cost);stroke-width:2.5;stroke-linejoin:round}.chart .spot{fill:transparent}
.opens .lead2{display:flex;align-items:center;gap:12px;min-width:0}.field{display:flex;flex-direction:column;gap:4px;min-width:0}.field label{font-size:15px;color:var(--utt-soft)}.kinds{display:grid;grid-template-columns:44px minmax(0,1fr);gap:12px;align-items:end}.hours2{display:grid;grid-template-columns:1fr 1fr;gap:10px}
.asking h3{margin:8px 0 -2px}.carpick{display:flex;align-items:center;justify-content:space-between;gap:12px;padding:4px 0}.carpick b{display:block;font-weight:600;overflow-wrap:anywhere}.carpick .soft{display:block;font-size:14px;line-height:19px}.parts{display:flex;flex-direction:column;gap:12px}`;

const face = (icon) => `<span class="ic"><ha-icon icon="${esc(icon)}" aria-hidden="true"></ha-icon></span>`;
const field = (id, label, options, more = "") => `<div class="field"><label for="${esc(id)}">${esc(label)}</label><select id="${esc(id)}" ${more}>${options.map(([v, words, on]) => `<option value="${esc(v)}" ${on ? "selected" : ""}>${esc(words)}</option>`).join("")}</select></div>`;

/* ---- What it is doing now ---- */

const known = (hass, id) => { const state = hass.states[id]; return state && !SILENT.has(state.state) ? state : null; };
const isOn = (hass, id) => known(hass, id)?.state === "on";

function wattsOf(hass, id) {
  const state = known(hass, id), value = num(state?.state);
  return value === null ? null : value * (state.attributes.unit_of_measurement === "kW" ? 1000 : 1);
}

const tight = (words) => words.replace(/ /g, "\u00a0"); // a figure stays with its unit
const powerWords = (voice, watts) => tight(watts >= 1000 ? voice.kw(watts / 1000) : `${Math.round(watts)} W`);

function degrees(voice, value, unit) {
  return tight(`${new Intl.NumberFormat(voice.lang, { maximumFractionDigits: 1 }).format(value).replace("-", "−")} ${unit}`);
}

/* A temperature, from a sensor or from what a thermostat reads or is set to. */
function warmth(hass, voice, id, setting = false) {
  const state = hass.states[id], thermostat = /^(climate|water_heater)\./.test(id ?? "");
  const value = num(thermostat ? state?.attributes[setting ? "temperature" : "current_temperature"] : state?.state);
  return value === null ? null : degrees(voice, value, (thermostat ? hass.config.unit_system?.temperature : state.attributes.unit_of_measurement) ?? "°C");
}

/* How long is left: from the moment it ends, or from a length of time. */
function timeLeft(hass, voice, id) {
  const state = known(hass, id);
  if (!state) return null;
  const unit = { h: 60, min: 1, s: 1 / 60, d: 1440 }[state.attributes.unit_of_measurement], value = num(state.state);
  const ends = /^\d{4}-/.test(state.state) ? Date.parse(state.state) : NaN, minutes = Math.round(unit && value !== null ? value * unit : (ends - Date.now()) / 60000);
  if (!(minutes > 0)) return null;
  const say = (n, name) => new Intl.NumberFormat(voice.lang, { style: "unit", unit: name, unitDisplay: "short" }).format(n), hours = Math.floor(minutes / 60);
  return voice.say("live_left", { time: [hours && say(hours, "hour"), minutes % 60 && say(minutes % 60, "minute")].filter(Boolean).join(" ") });
}

/* The status in Home Assistant's own words. A thermostat's action says more than its mode. A bare
   on or off, or a word for rest, is `plain`: the power says better whether the device is running. */
function statusOf(hass, id) {
  const state = known(hass, id), action = state?.attributes.hvac_action;
  if (!state) return null;
  const words = action ? hass.formatEntityAttributeValue?.(state, "hvac_action") ?? action : hass.formatEntityState?.(state) ?? state.state;
  return { on: ACTIVE.test(action ?? state.state), words, plain: /^(on|off)$/i.test(action ?? state.state), rests: RESTING.test(action ?? state.state) };
}

const joined = (parts) => { const words = parts.filter(Boolean).join(" · "); return words.charAt(0).toUpperCase() + words.slice(1); };

function chargerNow(hass, voice, look, on, status) {
  const filling = look.cars.find((car) => isOn(hass, car.charging)), plugged = look.cars.filter((car) => isOn(hass, car.plugged));
  const car = filling ?? (plugged.length === 1 ? plugged[0] : null);
  if (on) return car ? voice.say("live_charging_car", { name: car.name }) : voice.say("live_charging");
  return car ? voice.say("live_plugged_car", { name: car.name }) : status?.words ?? voice.say("live_no_charge");
}

/* Whether a device is running and what to say of it, or null when nothing here tells. */
function liveOf(hass, voice, look) {
  const { kind, shows } = look, watts = wattsOf(hass, shows.power), status = statusOf(hass, shows.status);
  const on = watts !== null ? watts >= (STEADY.has(kind) && (!status || status.on) ? WORKING : RUNNING) : status?.on ?? false, told = watts !== null || status !== null;
  const drawn = watts !== null && watts >= STANDBY ? powerWords(voice, watts) : null;
  if (kind === "charger") return told ? { on, words: joined([chargerNow(hass, voice, look, on, status), on && drawn]) } : null;
  const warm = warmth(hass, voice, shows.temperature), target = warmth(hass, voice, shows.target, true), cold = warmth(hass, voice, shows.freezer);
  const resting = watts !== null && watts >= STANDBY && !on ? "live_standby" : on ? (kind === "water" || kind === "heat" ? "live_heating" : "live_on") : kind === "fridge" ? "live_standby" : "live_off"; // a fridge rests between two runs
  const named = status && NAMED.has(kind) && (watts === null || !(status.plain || (on && status.rests)));
  const doing = named ? status.words : told && (kind !== "fridge" || !warm) ? voice.say(resting) : null;
  const parts = [doing, warm && (HEATED.has(kind) ? voice.say("live_water", { degrees: warm }) : warm), target && voice.say("live_target", { degrees: target }), cold && voice.say("live_freezer", { degrees: cold }), timeLeft(hass, voice, shows.left), kind !== "fridge" && !shows.left && drawn];
  const words = joined(parts);
  return words ? { on, words } : null;
}

function carNow(hass, voice, car) {
  const level = num(known(hass, car.id)?.state), on = isOn(hass, car.charging), plug = known(hass, car.plugged);
  return { on, words: joined([level !== null && `${Math.round(level)}%`, on ? voice.say("live_charging") : plug && voice.say(plug.state === "on" ? "live_plugged" : "live_unplugged")]) };
}

/* A line that follows Home Assistant between two draws of the page. */
const line = (id, live, car = "") => `<span class="soft" data-live="${esc(id)}" ${car ? `data-car="${esc(car)}"` : ""}>${esc(live?.words ?? "")}</span>`;

const looksOf = (view) => (view.card.looks ??= new Map());

/* The icon, the name and what it is doing: the front of every row that names a device. */
function front(view, d) {
  if (!d.look) return { on: false, html: `${face(REST_ICON)}<span class="dname"><b>${esc(d.name)}</b><span class="soft">${view.text("rest_note")}</span></span>` };
  looksOf(view).set(d.id, d.look);
  const live = liveOf(view.hass, view.voice, d.look);
  return { on: live?.on ?? false, html: `${face(d.look.icon)}<span class="dname"><b>${esc(d.name)}</b>${line(d.id, live)}</span>` };
}

/* The entities the lines on the page are read from. */
function followed(looks) {
  return [...looks.values()].flatMap((look) => [...Object.values(look.shows), ...look.cars.flatMap((car) => [car.id, car.charging, car.plugged])]).filter(Boolean);
}

/* Write the lines again where they stand: a power that moves every second must not redraw a page. */
function relive(root, looks, hass, voice) {
  for (const el of root.querySelectorAll("[data-live]")) {
    const look = looks.get(el.dataset.live), car = look?.cars.find((one) => one.id === el.dataset.car);
    if (!look) continue;
    const live = car ? carNow(hass, voice, car) : liveOf(hass, voice, look);
    if (el.textContent !== (live?.words ?? "")) el.textContent = live?.words ?? "";
    el.closest(".car, .lit, .dev")?.classList.toggle("on-now", live?.on ?? false);
  }
}

/* ---- What opens under a device ---- */

function carsPart(view, d) {
  if (d.look?.kind !== "charger") return "";
  const { voice } = view, mine = Object.fromEntries((d.cars ?? []).map((car) => [car.id, car]));
  if (!d.look.cars.length) return view.hass.user?.is_admin ? view.note("cars_none") : "";
  const total = (key) => Object.values(mine).reduce((all, car) => all + car[key], 0), kwh = d.kwh - total("kwh"), cost = d.cost - total("cost");
  const rows = d.look.cars.map((car) => {
    const used = mine[car.id] ?? { kwh: 0, cost: 0, driven: 0 }, live = carNow(view.hass, voice, car), level = num(view.hass.states[car.id]?.state);
    const each = used.driven >= LONG && used.kwh > 0 && kwh < d.kwh * UNSURE ? `<span class="soft">${view.text("cars_per", { amount: voice.money((used.cost / used.driven) * 100), unit: used.unit })}</span>` : "";
    const bar = level === null ? "" : `<span class="track thin"><i class="level" style="width:${r1(Math.min(Math.max(level, 0), 100))}%"></i></span>`;
    return `<div class="lit car ${live.on ? "on-now" : ""}">${face("mdi:car-electric")}<span><b>${esc(car.name)}</b>${line(d.id, live, car.id)}${each}</span><span class="right"><b>${esc(voice.money(used.cost))}</b><span class="soft">${esc(voice.amount(used.kwh, "kWh"))}</span></span>${bar}</div>`;
  });
  const lost = kwh > 0.05 ? `<div class="row"><span>${view.text("cars_unknown")} <span class="soft">${esc(voice.amount(kwh, "kWh"))}</span></span><b class="v">${esc(voice.money(Math.max(cost, 0)))}</b></div>` : "";
  return `<h3>${view.text("cars_title")}</h3>${rows.join("")}${lost}${view.note("cars_note")}`;
}

/* The temperature through today, shaded while the device ran. */
function warmPart(view, d, warm) {
  const id = d.look?.shows.temperature;
  if (!warm || !id) return "";
  const { voice } = view, start = Date.parse(warm.start), unit = view.hass.states[id]?.attributes.unit_of_measurement ?? "°C";
  const x = (iso) => 40 + (Math.min(Math.max(Date.parse(iso) - start, 0), 24 * HOUR) / (24 * HOUR)) * 352;
  const values = warm.read.map(([, value]) => value), step = Math.max(...values) - Math.min(...values) > 25 ? 10 : 5;
  const low = Math.floor(Math.min(...values) / step) * step, high = Math.max(Math.ceil(Math.max(...values) / step) * step, low + step), y = (value) => 112 - ((value - low) / (high - low)) * 100;
  const marks = Array.from({ length: Math.round((high - low) / step) + 1 }, (_, i) => low + i * step).map((v) => `<path d="M40 ${r1(y(v))}H392" class="line"/><text x="34" y="${r1(y(v) + 4)}" text-anchor="end" class="soft">${v}°</text>`).join("");
  const ran = warm.ran.map(([from, to]) => `<rect x="${r1(x(from))}" y="12" width="${r1(Math.max(x(to) - x(from), 1.5))}" height="100" class="heated"/>`).join("");
  const path = warm.read.map(([at, value], i) => `${i ? "L" : "M"}${r1(x(at))} ${r1(y(value))}`).join("");
  const every = Math.max(1, Math.round(warm.read.length / 48)), spots = warm.read.filter((_, i) => i % every === 0 || i === warm.read.length - 1);
  const hits = spots.map(([at, value]) => `<circle cx="${r1(x(at))}" cy="${r1(y(value))}" r="4" class="spot" data-tip="${esc(`${voice.clock(Date.parse(at))}, ${degrees(voice, value, unit)}`)}"/>`).join("");
  const ticks = [0, 6, 12, 18, 24].map((h) => `<text x="${r1(40 + (h / 24) * 352)}" y="130" text-anchor="middle" class="soft">${String(h % 24).padStart(2, "0")}</text>`).join("");
  const title = view.say(HEATED.has(d.look.kind) ? "warm_water" : "warm_title");
  return `<h3>${esc(title)}</h3>${chart("0 0 400 134", `${title}, ${view.say("from_to", { from: degrees(voice, Math.min(...values), unit), to: degrees(voice, Math.max(...values), unit) })}`, `${ran}${marks}<path d="${path}" class="warm"/>${ticks}${hits}`)}${ran ? view.note("warm_note") : ""}`;
}

function runsPart(view, d, runs) {
  if (!runs.length) return "";
  const { voice } = view, { kind, cars = [], shows = {} } = d.look ?? {}, unit = view.hass.states[shows.temperature]?.attributes.unit_of_measurement ?? "°C";
  const ends = (run) => (run.from === undefined ? "" : view.say("from_to", cars.length ? { from: `${run.from}%`, to: `${run.to}%` } : { from: degrees(voice, run.from, unit), to: degrees(voice, run.to, unit) }));
  const rows = runs.map((run) => {
    const start = Date.parse(run.start), end = Date.parse(run.end), whose = cars.length ? run.car ?? view.say("cars_unknown") : "";
    return `<div class="row"><span>${esc(`${voice.day(start)}, ${voice.clock(start)} – ${voice.clock(end)}`)}<span class="soft under">${esc([whose, ends(run), tight(voice.amount(run.kwh, "kWh"))].filter(Boolean).join(" · "))}</span></span><b class="v">${esc(voice.money(run.cost))}</b></div>`;
  });
  const title = { charger: "runs_charger", water: "runs_water" }[kind] ?? "dev_runs";
  const each = runs.length > 1 ? `<div class="row"><span>${view.text("each_run")}</span><b class="v">${esc(voice.money(runs.reduce((all, run) => all + run.cost, 0) / runs.length))}</b></div>` : "";
  return `<h3>${view.text(title)}</h3><div>${rows.join("")}${each}</div>${view.note("dev_runs_note")}`;
}

/* ---- Advice ---- */

/* A temperature difference, which the integration gives in degrees Celsius. */
function fall(view, look, celsius) {
  const unit = view.hass.states[look?.shows.temperature]?.attributes.unit_of_measurement ?? "°C";
  return degrees(view.voice, unit === "°F" ? celsius * 1.8 : celsius, unit);
}

/* The title of a piece of advice and the sentences under it, or null for one this page is too old to know. */
function advised(view, tip, look, names = {}) {
  const { voice } = view, say = (key, values) => view.say(key, values), saving = tip.saving ? voice.money(tip.saving) : "", at = (iso) => Date.parse(iso);
  const paid = () => say("tip_time_note", { count: tip.count, of: tip.of, paid: voice.money(tip.paid), saving });
  const known = {
    other_time: () => [say(tip.after ? "tip_after" : "tip_time", { time: view.clockAt(tip.at) }), paid(), tip.solar && say("tip_solar")],
    cheapest_hours: () => [say("tip_cheapest"), paid(), tip.next && say("tip_next", { day: voice.weekday(at(tip.next)), time: voice.clock(at(tip.next)) })],
    left_on: () => [say("tip_left_on"), say("tip_left_on_note", { count: tip.count, of: tip.of, saving })],
    standby: () => [say("tip_standby"), say("tip_standby_note", { watts: tip.watts, saving })],
    uses_more: () => [say("tip_more"), say(tip.percent === null ? "tip_more_new" : "tip_more_note", { amount: voice.amount(tip.kwh, "kWh"), percent: tip.percent }), look?.kind === "fridge" && say("tip_more_fridge")],
    before_dear: () => [say(look?.kind === "cool" ? "tip_cool" : "tip_warm", { time: view.clockAt(tip.at) }), say("tip_before_note")],
    steady: () => [say("tip_fine"), say("tip_steady_note")],
    cheap_already: () => [say("tip_fine"), say("tip_cheap_note")],
    short_runs: () => [say("tip_short"), say("tip_short_note", { starts: tip.starts, minutes: tip.minutes }), look?.kind === "heat" && say("tip_short_heat")],
    tank_cools: () => [say("tip_tank", { degrees: fall(view, look, tip.degrees) }), say("tip_tank_note")],
    dry_outside: () => [say("tip_outside", { weekday: voice.weekday(at(tip.from)) }), say("tip_outside_note", { from: voice.clock(at(tip.from)), to: voice.clock(at(tip.to)), each: voice.money(tip.each) })],
    peak: () => names[tip.other] && [say("tip_peak", { other: names[tip.other] }), say("tip_peak_note", { kw: voice.kw(tip.kw), day: voice.day(at(tip.when)), time: voice.clock(at(tip.when)) })],
  }[tip.kind]?.();
  return known ? { title: known[0], note: known.slice(1).filter(Boolean).join(" "), fine: ["steady", "cheap_already"].includes(tip.kind) } : null;
}

function tipsPart(view, d, tips, names) {
  return tips.map((tip) => advised(view, tip, d.look, names)).filter(Boolean).map(tipBox).join("");
}

/* One piece of advice, in green when there is nothing to change. */
function tipBox(tip) {
  return `<div class="advice ${tip.fine ? "ok" : ""}"><ha-icon icon="mdi:${tip.fine ? "check-circle-outline" : "lightbulb-on-outline"}" aria-hidden="true"></ha-icon><div><b>${esc(tip.title)}</b><p>${esc(tip.note)}</p></div></div>`;
}

/* The biggest saving of each device, the biggest first. A tap opens the device. */
function saveCard(view, ways, looks) {
  const { voice } = view, rows = (ways ?? []).map((way) => ({ way, tip: advised(view, way, looks[way.id]) })).filter((row) => row.tip);
  if (!rows.length) return "";
  const moved = rows.some(({ way }) => ["washer", "dryer", "dish"].includes(looks[way.id]?.kind) && way.kind !== "uses_more");
  const list = rows.map(({ way, tip }) => `<button type="button" class="save" data-do="devjump" data-v="${esc(way.id)}"><span class="lead2">${face(looks[way.id]?.icon ?? "mdi:power-plug")}<span><b>${esc(way.name)}</b><span class="soft">${esc(tip.title)}</span></span></span><b class="v good sum">${esc(voice.money(way.saving))}</b></button>`).join("");
  return `<section class="card"><div class="top"><h2>${view.text("save_title")}</h2></div>${view.note("save_lead", { amount: voice.money(rows.reduce((all, { way }) => all + way.saving, 0)) })}<div>${list}</div><p class="note">${view.text("save_note")}${moved ? ` ${view.text("save_awake")}` : ""}</p></section>`;
}

/* ---- Choosing what is shown ---- */

const HOURS = Array.from({ length: 24 }, (_, h) => `${String(h).padStart(2, "0")}:00`);
const AWAKE = ["06:00", "23:00"];

function carChoice(view, list, x) {
  const { cars } = x.look, mine = new Set(cars.map((car) => car.id)), free = list.cars.filter((car) => !mine.has(car.id));
  const row = (car, under, words, here) => `<div class="carpick"><span><b>${esc(car.name)}</b>${under ? `<span class="soft">${esc(under)}</span>` : ""}</span><button type="button" class="${here ? "solid" : "plainb"}" data-do="devcar" data-v="${esc(`${x.id} ${car.id} ${here ? "add" : "drop"}`)}" aria-label="${view.text(here ? "dev_add_one" : "set_take_one", { name: car.name })}">${view.text(words)}</button></div>`;
  const others = free.filter((car) => !car.car);
  const more = others.length ? field(`set-car-${x.id}`, view.say("set_battery"), [["", view.say("set_pick"), true], ...others.map((car) => [car.id, car.name])], `data-car-of="${esc(x.id)}"`) : "";
  return `<h3>${view.text("set_cars")}</h3><div>${cars.map((car) => row(car, "", "set_take", false)).join("")}${free.filter((car) => car.car).map((car) => row(car, view.say("set_found"), "dev_add", true)).join("")}</div>${more}${view.note("set_cars_note")}`;
}

function awakeChoice(view, x) {
  const [from, to] = x.look.awake, any = from === to, clock = (time) => view.clockAt(Number(time.slice(0, 2)) * 60 + Number(time.slice(3, 5)));
  const pick = (now, key, end) => field(`set-${key}-${x.id}`, view.say(key === "from" ? "set_from" : "set_to"), [["", view.say("set_any"), any], ...[...new Set([...HOURS, now])].sort().map((time) => [time, clock(time), !any && time === now])], `data-awake="${end}" data-of="${esc(x.id)}"`);
  return `<h3>${view.text("set_awake")}</h3><div class="hours2">${pick(from, "from", 0)}${pick(to, "to", 1)}</div>${view.note("set_awake_note")}`;
}

/* What a device is, its cars and the readings shown with it. */
function lookChoice(view, list, x, several) {
  if (!x.look || !list.kinds) return "";
  const kinds = Object.keys(list.kinds).map((kind) => [kind, view.say(`kind_${kind}`), kind === x.look.kind]), { roles, awake } = list.kinds[x.look.kind];
  const kind = `<div class="kinds">${face(x.look.icon)}${field(`set-kind-${x.id}`, view.say(several ? "set_kind_of" : "set_kind", { name: x.name }), kinds, `data-kind-of="${esc(x.id)}"`)}</div>`;
  const reading = (role) => { const now = x.look.shows[role] ?? ""; return field(`set-${role}-${x.id}`, view.say(`set_${role}`), [["", view.say("set_nothing"), !now], ...list.choices[role].map((one) => [one.id, one.name, one.id === now])], `data-role="${role}" data-of="${esc(x.id)}"`); };
  const shown = `${roles.map(reading).join("")}${view.note("set_show_note")}`;
  const extra = several ? `<details data-key="show-${esc(x.id)}"><summary>${view.text("set_show_of", { name: x.name })}</summary><div class="parts">${shown}</div></details>` : `<h3>${view.text("set_show")}</h3>${shown}`;
  return `${kind}${x.look.kind === "charger" ? carChoice(view, list, x) : ""}${extra}${awake ? awakeChoice(view, x) : ""}`;
}

/* The hours after one end is picked. "Any time" is the same hour twice, and picking an hour
   again starts from the usual ones. */
function awakeAfter([from, to], end, picked) {
  if (!picked) return ["00:00", "00:00"];
  const hours = from === to ? [...AWAKE] : [from, to];
  hours[end] = picked;
  return hours;
}

/* The change a pick on that page asks for, or null for one that is not about what is shown. */
function lookChange({ kindOf, carOf, role, awake, of }, value, sensor) {
  if (kindOf) return { change: "kind", device: kindOf, kind: value };
  if (carOf) return value ? { change: "car", device: carOf, entity: value } : null;
  if (role) return { change: "reading", device: of, role, ...(value ? { entity: value } : {}) };
  if (awake !== undefined) return { change: "awake", device: of, awake: awakeAfter(sensor(of).look.awake, Number(awake), value) };
  return null;
}

export { known, wattsOf, DEVICES_CSS, degrees, field, tipBox, face, front, liveOf, carNow, followed, relive, carsPart, warmPart, runsPart, tipsPart, saveCard, lookChoice, lookChange };

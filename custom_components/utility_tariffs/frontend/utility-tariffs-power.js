/* The picture at the top of the bundled dashboard: the home with the power of the grid, solar and
   the battery, live and as today is played back, and the icon of each page. Power comes from the
   meters' own 5-minute statistics and the battery's level from its recorded history. A price is the
   one the integration gives for that moment: nothing about a tariff is worked out here. */
import { WORDS, HOUR, NAVY, Voice, esc, num, stopsOf, store } from "./utility-tariffs-tile.js";

const STEP = 300000;
const LONGEST = 12; // steps a slow meter's reading is spread over, at most: an hour
const COARSE = 0.02; // kWh: the unit from which a meter shows steps rather than power
const LEAST = 0.05; // kW. Below this a meter is only counting its own rounding
const COLOURS = { solar: "#ffc857", battery: "#4fdcc0", grid: "#c9bbf3", line: "#a995e8", home: "#ffffff", cost: "#ff8a6b" };
const FLOWS = ["import", "export", "battery_charge", "battery_discharge", "house"];

Object.assign(WORDS.en, {
  pill_grid: "Grid", pill_to_grid: "To grid", pill_solar: "Solar", pill_home: "Home", pill_battery: "Battery", pill_charging: "Charging",
  at_costing: "{name} at {time} was costing you", at_earning: "{name} at {time} was earning you",
  run_grid_fills: "The grid is filling your battery", run_solar_fills: "Solar is running your home and filling your battery",
  run_solar: "Solar is running your home", run_battery: "Your battery is running your home", run_grid: "The grid is running your home", run_quiet: "Your home is quiet",
});

/* ---- What was recorded today ---- */

const middle = (list) => [...list].sort((a, b) => a - b)[Math.floor(list.length / 2)];

/* The unit a meter counts in, when every rise is a whole number of it, or 0 for one that counts finely. */
function tickOf(changes) {
  const sizes = [...new Set(changes.map((v) => Math.round(v * 1e5) / 1e5))].sort((a, b) => a - b), gaps = sizes.slice(1).map((v, i) => v - sizes[i]);
  const tick = Math.min(sizes[0], ...gaps.filter((gap) => gap > 5e-5));
  return tick > 0 && sizes.every((v) => Math.abs(v / tick - Math.round(v / tick)) < 0.02) ? tick : 0;
}

/* The power of each 5 minutes from what a meter rose by. A meter that counts in tenths of a kWh, or
   reports every half hour, stands still and then jumps. What the jump may have been used over is
   every step since the last one, so it is spread over those: one tick for the first kind, all of it
   for the second. The energy stays the same. `skip` steps before the day are read and dropped. */
function powerSteps(rows, first, count, skip = 0) {
  let energy = Array(count).fill(0);
  const heard = Array(count).fill(false), rises = [];
  for (const row of rows || []) {
    const i = Math.round(((typeof row.start === "number" ? row.start : Date.parse(row.start)) - first) / STEP);
    if (i < 0 || i >= count || row.change === null || row.change === undefined) continue;
    heard[i] = true;
    if (row.change > 0) rises.push([i, row.change]);
  }
  if (rises.length) {
    const tick = tickOf(rises.map(([, change]) => change)), waits = rises.slice(1).map(([i], k) => i - rises[k][0]);
    const slow = waits.length > 0 && middle(waits) >= 3, spread = (amount, from, to) => { for (let i = from; i <= to; i += 1) energy[i] += amount / (to - from + 1); };
    let before = -1;
    for (const [i, change] of rises) {
      const from = Math.max(before + 1, i - LONGEST + 1), some = slow ? change : Math.min(tick, change);
      let unheard = i;
      while (unheard > from && !heard[unheard - 1]) unheard -= 1;
      spread(some, from, i);
      spread(change - some, unheard, i);
      before = i;
    }
    // Since the last rise the meter has used less than one more of them.
    const rest = count - 1 - before, most = (slow ? rises.at(-1)[1] : tick) / (rest + 1);
    for (let i = before + 1; i < count; i += 1) energy[i] = Math.min(most, energy[before]);
    // One tick more or less in 5 minutes is a jump of a kW or so, so a coarse meter shows a quarter of an hour.
    if (!slow && tick >= COARSE) energy = energy.map((_, i) => { const near = energy.slice(Math.max(i - 1, 0), i + 2); return near.reduce((a, b) => a + b, 0) / near.length; });
  }
  return energy.slice(skip).map((kwh) => (kwh * HOUR) / STEP);
}

/* The battery's level as pairs of a time and a percentage, oldest first. */
const levelsOf = (rows) => (rows || []).map((row) => [(row.lu ?? row.lc) * 1000, num(row.s)]).filter(([at, level]) => Number.isFinite(at) && level !== null);

const midnightOf = (voice, now) => {
  const at = voice.local(now), first = Math.round((now - at.hod * HOUR) / 60000) * 60000, moved = voice.local(first);
  if (moved.day === at.day) return first - moved.hod * HOUR; // the clocks changed today
  return first + (24 - moved.hod) * HOUR;
};

/* Today's power and battery level for each electricity tariff, read again every five minutes. */
const record = {
  held: {}, asked: {},

  /* What is held for a tariff, or null when it is of another day or was never recorded. */
  of(tile, voice, now = Date.now()) {
    const day = this.held[tile.key];
    return day && day.name === voice.local(now).day ? day : null;
  },

  async refresh(hass, tile) {
    const now = Date.now();
    if (tile.service !== "electricity" || !tile.meters.import || now - (this.asked[tile.key] ?? 0) < STEP - 10000) return;
    this.asked[tile.key] = now;
    const voice = new Voice(hass, tile), first = midnightOf(voice, now), from = first - HOUR;
    const ids = FLOWS.map((flow) => tile.meters[flow]).filter(Boolean), start_time = new Date(from).toISOString();
    try {
      const [used, level] = await Promise.all([
        hass.callWS({ type: "recorder/statistics_during_period", start_time, statistic_ids: ids, period: "5minute", types: ["change"], units: { energy: "kWh" } }),
        tile.battery_soc ? hass.callWS({ type: "history/history_during_period", start_time, entity_ids: [tile.battery_soc], minimal_response: true, no_attributes: true, significant_changes_only: false }).catch(() => null) : null,
      ]);
      this.held[tile.key] = dayOf(tile, used || {}, levelsOf(level?.[tile.battery_soc]), first, voice.local(now).day);
      store.tell();
    } catch (err) {
      console.error("Utility Tariffs: could not read today's power", err);
    }
  },
};

/* One day as steps of five minutes, or null when the import meter has no record to play. */
function dayOf(tile, used, levels, first, name) {
  const rows = used[tile.meters.import] || [], last = rows.at(-1), skip = HOUR / STEP;
  if (!last) return null;
  const end = typeof last.start === "number" ? last.start : Date.parse(last.start), steps = Math.round((end - first) / STEP) + 1;
  if (steps < 1) return null;
  const flows = {};
  for (const flow of FLOWS) if (used[tile.meters[flow]]?.length) flows[flow] = powerSteps(used[tile.meters[flow]], first - HOUR, steps + skip, skip);
  return { name, first, levels, flows, stops: Array.from({ length: steps }, (_, i) => first + i * STEP) };
}

/* The moments the slider can stop at: each five minutes recorded, or else each whole hour. */
const momentsOf = (hass, day) => (day ? day.stops : stopsOf(hass));

/* ---- The power of the home at a moment ---- */

/* The hours the sun rises and sets, near enough for a picture and for telling solar from rounding. */
function sunHours(hass, voice, now) {
  const sun = hass.states["sun.sun"], hod = (key) => { const ms = Date.parse(sun?.attributes?.[key]); return Number.isFinite(ms) && ms - now < 25 * HOUR ? voice.local(ms).hod : null; };
  const rise = hod("next_rising"), set = hod("next_setting");
  if (rise !== null && set !== null) return { rise, set, known: true };
  if (!sun) return { rise: 7, set: 19, known: false };
  return { rise: null, set: null, up: sun.state === "above_horizon", known: true }; // weeks of day or night
}

const isUp = ({ rise, set, up }, hod) => (rise === null ? up : rise < set ? hod >= rise && hod < set : hod >= rise || hod < set);
const awayFrom = (hour, hod) => Math.min(Math.abs(hour - hod), 24 - Math.abs(hour - hod));
const lightAt = (sun, hod) => (sun.rise !== null && Math.min(awayFrom(sun.rise, hod), awayFrom(sun.set, hod)) < 0.6 ? "turn" : isUp(sun, hod) ? "day" : "night");

const settled = (kw) => (kw < LEAST ? 0 : kw);

/* What each part of the home takes or gives, in kW. A part with no meter is null. Solar is what the
   home, the battery and the grid took that neither the grid nor the battery gave. */
function balance(flows, up) {
  const has = (flow) => flows[flow] !== undefined, net = (flows.import ?? 0) - (flows.export ?? 0), filling = (flows.battery_charge ?? 0) - (flows.battery_discharge ?? 0);
  const battery = has("battery_charge") || has("battery_discharge") ? filling : null, home = has("house") ? flows.house : null;
  const left = up ? home + filling - net : 0, most = Math.max(home ?? 0, Math.abs(net), Math.abs(filling)); // meters never agree to the last watt
  const solar = home === null || (has("battery_discharge") && !has("battery_charge")) ? null : left < most * 0.05 ? 0 : settled(left);
  return { grid: has("import") ? net : null, battery, home, solar };
}

const flowsAt = (day, at) => {
  const i = Math.min(Math.max(Math.floor((at - day.first) / STEP), 0), day.stops.length - 1);
  return Object.fromEntries(Object.entries(day.flows).map(([flow, steps]) => [flow, steps[i]]));
};

function levelAt(day, at) {
  let level = null;
  for (const [when, value] of day.levels) { if (when > at) break; level = value; }
  return level;
}

/* What had been spent by a moment: the hours priced so far, and the share of this hour that its own
   power says has gone. An hour not priced yet counts what the meters say at the price in force. */
function spentBy(st, day, at) {
  const here = Math.floor((at - day.first) / STEP), start = st.voice.local(at).hour, hourStart = Math.max(here - Math.round(((st.hod % 1) * HOUR) / STEP), 0);
  const cost = (i) => {
    const f = flowsAt(day, day.stops[i]), slot = st.slots.find((q) => day.stops[i] >= q.s && day.stops[i] < q.e);
    return (((f.import ?? 0) * (slot?.p ?? st.price ?? 0) - (f.export ?? 0) * (slot?.x ?? 0)) * STEP) / HOUR;
  };
  const steps = Array.from({ length: Math.min(HOUR / STEP, day.stops.length - hourStart) }, (_, i) => cost(hourStart + i)), gone = here - hourStart;
  const sum = (list) => list.reduce((a, b) => a + b, 0), before = sum(st.hours.slice(0, start).map((v) => v ?? 0)), priced = st.hours[start] ?? null;
  if (priced === null) return before + sum(steps.slice(0, gone));
  const all = sum(steps.map(Math.abs));
  return before + priced * (all > 0 ? sum(steps.slice(0, gone).map(Math.abs)) / all : (gone * STEP) / HOUR);
}

/* One line on what runs the home, or nothing where the home has no meter of its own. */
function runs({ grid, battery, home, solar }) {
  if (home === null) return null;
  const buy = settled(grid ?? 0), fill = settled(battery ?? 0), give = settled(-(battery ?? 0)), sun = solar ?? 0;
  if (fill && buy > home) return "run_grid_fills";
  if (fill && sun >= home * 0.9) return "run_solar_fills";
  const [most] = [["run_solar", sun], ["run_battery", give], ["run_grid", buy]].sort((a, b) => b[1] - a[1]);
  return most[1] ? most[0] : "run_quiet";
}

/* The story of the tile with the power of every part of the home in it. With today's record a moment
   in the past tells its own power, cost and level. Without one it stays the story of its hour. */
function moment(st, hass, day) {
  if (!st.electricity) return st;
  const { voice } = st, sun = sunHours(hass, voice, st.now), light = lightAt(sun, st.hod), up = !sun.known || isUp(sun, st.hod);
  if (!st.known || st.waiting) return { ...st, light, power: null };
  if (st.at === null) {
    const net = st.buy - st.sell, power = { ...balance(st.tile.powers, up), grid: st.tile.powers.import === undefined && !net ? null : net };
    return { ...st, light, power, runs: runs(power) };
  }
  if (!day) return { ...st, light, power: null, charge: null };
  const power = balance(flowsAt(day, st.at), up), net = power.grid, buy = settled(net), sell = settled(-net), sold = st.slot?.x ?? 0;
  const told = { ...st, light, power, runs: runs(power), buy, sell, sold, charge: levelAt(day, st.at), spent: spentBy(st, day, st.at) };
  const say = (key, values) => voice.say(key, values);
  if (st.price === null) return { ...told, until: "", flow: { long: "", d: "", colour: "" }, lead: say(buy ? "buying_grid" : sell ? "selling_grid" : "idle"), big: voice.kw(buy || sell), unit: "" }; // its price is not published yet
  const rate = buy ? buy * st.price : -sell * sold, earns = rate < -0.005;
  const flow = buy ? { long: say("buying", { kw: voice.kw(buy), price: voice.price(st.price) }), d: "M8 3v10M3.5 8.5 8 13l4.5-4.5", colour: earns ? COLOURS.battery : COLOURS.cost }
    : sell ? { long: say("selling", { kw: voice.kw(sell), price: voice.price(sold) }), d: "M8 13V3M3.5 7.5 8 3l4.5 4.5", colour: COLOURS.battery }
      : { long: say("idle"), d: "M3 8h10", colour: "#dcebf2" };
  return { ...told, rate, flow, until: "", lead: say(earns ? "at_earning" : "at_costing", { time: voice.clock(st.at), name: st.name }), big: voice.money(Math.abs(rate)), unit: say("an_hour") };
}

/* ---- The picture ---- */

const SKIES = { day: "linear-gradient(160deg,#2b76b6,#7fb7dd)", night: "linear-gradient(160deg,#0b1630,#2a4576)", turn: "linear-gradient(160deg,#1c3566 10%,#6b6a92 60%,#e0976f)" };
const STARS = Array.from({ length: 44 }, (_, i) => `<circle cx="${(i * 97) % 600}" cy="${((i * 53) % 120) + 8}" r="${i % 5 ? 0.8 : 1.4}" fill="#fff" opacity="${(0.3 + (i % 4) * 0.15).toFixed(2)}"/>`).join("");
const MOON = '<path transform="translate(440 42) scale(1.75)" d="M2-9.5A9.5 9.5 0 1 0 9.5 3 7.5 7.5 0 0 1 2-9.5z" fill="#eef2f8"/>';

/* A line between two parts of the home, its dots moving the way the energy goes. The dots carry on
   where they were when the picture is drawn again. */
function wire(path, colour, kw, back) {
  const on = kw !== null && Math.abs(kw) >= LEAST, line = `<path d="${path}" stroke="${on ? colour : "#ffffff"}" stroke-opacity="${on ? 0.35 : 0.12}"/>`;
  return on ? `${line}<path class="wire${back ? " back" : ""}" style="animation-delay:-${Math.round(performance.now() % 1000)}ms" d="${path}" stroke="${colour}" stroke-dasharray="2 16"/>` : line;
}

function powerPill(x, y, label, value, colour, k) {
  return `<g transform="translate(${x},${y}) scale(${k})"><rect x="-48" y="-20" width="96" height="40" rx="10" fill="#07101f" fill-opacity=".74"/><text y="-4" text-anchor="middle" font-size="13" fill="#c3cee0">${esc(label)}</text><text y="13" text-anchor="middle" font-size="16" font-weight="700" fill="${colour}">${esc(value)}</text></g>`;
}

const watts = (voice, kw) => (Math.abs(kw) < 0.995 ? `${Math.round(Math.abs(kw) * 100) * 10} W` : voice.kw(Math.abs(kw)));

function homeDrawn(day, solar) {
  const glass = day ? "#7fb0d6" : "#ffd479";
  return `<rect x="230" y="128" width="150" height="100" fill="${day ? "#f4efe6" : "#d9d3c8"}"/><path d="M214 132L305 62L396 132Z" fill="#7a5646"/>${solar ? '<path d="M258 108L305 72L352 108Z" fill="#1d4f8f" stroke="#bcd6f5" stroke-width="2"/><path d="M282 90H328M305 72V108" stroke="#bcd6f5" stroke-width="1.5"/>' : ""}<rect x="246" y="148" width="34" height="30" fill="${glass}"/><rect x="330" y="148" width="34" height="30" fill="${glass}"/><rect x="291" y="180" width="28" height="48" fill="#3b5169"/>`;
}

function batteryDrawn(charge) {
  const filled = 52 * Math.min(Math.max((charge ?? 0) / 100, 0), 1);
  return `<g transform="translate(398,166)"><rect x="11" y="-7" width="14" height="7" fill="#e9eef5"/><rect width="36" height="62" rx="6" fill="#0c1526" stroke="#e9eef5" stroke-width="3"/><rect class="level" x="5" y="${(57 - filled).toFixed(1)}" width="26" height="${filled.toFixed(1)}" rx="3" fill="${COLOURS.battery}"/></g>`;
}

/* The home at the moment of the story. A part the home has no meter for is left out. */
function powerPicture(st, phone) {
  const { voice, power, charge } = st, say = (key) => voice.say(key), day = st.light === "day", k = phone ? 1.25 : 1, low = phone ? 243 : 248;
  const { grid = null, solar = null, battery = null, home = null } = power ?? {}, fills = battery !== null && battery >= LEAST;
  const land = day ? ["#4f8a6b", "#3c7256"] : ["#12243f", "#0d1a30"];
  const cell = `${say(fills ? "pill_charging" : "pill_battery")}${charge === null ? "" : ` ${Math.round(charge)}%`}`;
  const pills = [
    grid !== null && [62, low, say(grid <= -LEAST ? "pill_to_grid" : "pill_grid"), grid, COLOURS.grid],
    st.solar && solar !== null && [305, phone ? 36 : 40, say("pill_solar"), solar, COLOURS.solar],
    home !== null && [phone ? 291 : 305, low, say("pill_home"), home, COLOURS.home],
    st.battery && battery !== null && [phone ? 446 : 420, low, cell, battery, COLOURS.battery],
  ].filter(Boolean);
  const said = pills.map(([, , label, kw]) => `${label} ${watts(voice, kw)}`).join(", ");
  return `<svg class="home${st.old ? " old" : ""}" viewBox="0 0 510 270" preserveAspectRatio="xMaxYMax meet" ${said ? `role="img" aria-label="${esc(said)}"` : 'aria-hidden="true"'}>${st.light === "night" ? STARS + MOON : day ? '<circle cx="440" cy="42" r="22" fill="#ffe28a"/>' : ""}
<path d="M-900 205H0Q150 170 300 198T600 190H1500V300H-900Z" fill="${land[0]}"/><path d="M-900 232H0Q180 210 360 228T600 224H1500V300H-900Z" fill="${land[1]}"/>
<path stroke="${day ? "#eef3f8" : "#8fa0bd"}" stroke-width="3" fill="none" d="M40 228L62 92L84 228M48 180H76M53 148H71M36 112H88M42 92H82M48 180L71 148M76 180L53 148"/>${homeDrawn(day, st.solar)}${st.battery ? batteryDrawn(charge) : ""}
<g fill="none" stroke-width="4" stroke-linecap="round">${wire("M84 214C140 248 190 248 250 228", COLOURS.line, grid, grid < 0)}${st.solar ? wire("M305 108V180", COLOURS.solar, solar) : ""}${st.battery ? wire("M340 228C360 240 385 236 398 214", COLOURS.battery, battery, !fills) : ""}</g>${pills.map(([x, y, label, kw, colour]) => powerPill(x, y, label, watts(voice, kw), colour, k)).join("")}</svg>`;
}

/* ---- The icon of each page ---- */

const soft = (d, colour) => `<path d="${d}" fill="${colour}" stroke="none"/>`, ink = (d, colour) => `<path d="${d}"${colour ? ` stroke="${colour}"` : ""}/>`;
const spot = (x, y, r, colour) => `<circle cx="${x}" cy="${y}" r="${r}" fill="${colour}" stroke="none"/>`;
const GREEN = "#1fbf9f", AMBER = "#f5a623", BLUE = "#4a9fe0";
const DIAL = "M3 24A13 13 0 0 1 29 24V26H3Z", TAG = "M4 4H16L28.5 16.5L16.5 28.5L4 16Z", RECEIPT = "M7 3H25V29L22 26.8L19 29L16 26.8L13 29L10 26.8L7 29Z";
const PAGE_ICONS = {
  // The dial of what electricity costs this moment.
  overview: `${soft(DIAL, `${BLUE}44`)}<g stroke-width="4" stroke-linecap="butt">${ink("M7.5 23A8.5 8.5 0 0 1 11.6 16", GREEN)}${ink("M12.6 15.4A8.5 8.5 0 0 1 19.4 15.4", AMBER)}${ink("M20.4 16A8.5 8.5 0 0 1 24.5 23", "#f0714f")}</g>${ink(DIAL)}${ink("M16 23.5L19 17.5")}`,
  // A price tag, for electricity.
  prices: soft(TAG, `${GREEN}55`) + ink(TAG) + spot(9.3, 9.3, 2, "currentColor") + soft("M19 11.8L12.6 18.6H16.2L15 24L21.4 16.8H17.8Z", AMBER),
  // The house of the picture: panels, a lit window, the door and the battery beside it.
  home: soft("M5.5 14L13.5 6.5L21.5 14V27.5H5.5Z", `${BLUE}55`) + soft("M9 12.6L13.5 8.4L18 12.6Z", BLUE) + soft("M8 16.5H12V20.5H8Z", AMBER) + ink("M2.5 15.5L13.5 5L22.5 13.6M5.5 13.5V28H20") + ink("M14.5 28V19.5H18.5V28") + soft("M24.2 22H28V27H24.2Z", GREEN) + ink("M22.6 18.5H29.6V28.4H22.6ZM25 18.2V16H27.2V18.2"),
  // A receipt.
  bills: soft(RECEIPT, `${GREEN}40`) + ink(RECEIPT) + ink("M11.5 9.5H20.5M11.5 14H20.5") + spot(16, 20, 3.6, AMBER),
  // Plans side by side, the best one ticked.
  plan: soft("M12 12H20V28.5H12Z", GREEN) + soft("M3.5 18H12V28.5H3.5Z", "#8b74e088") + soft("M20 21.5H28.5V28.5H20Z", `${BLUE}88`) + ink("M3.5 28.5V18H12M12 28.5V12H20V28.5M20 21.5H28.5V28.5M2 28.5H30") + ink("M11.8 5.6L14.8 8.4L20.4 2.8", GREEN),
};
const pageIcon = (key) => `<svg class="pageicon" viewBox="0 0 32 32" aria-hidden="true" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">${PAGE_ICONS[key]}</svg>`;

const POWER_CSS = `
.hero{position:absolute;inset:0;display:flex;align-items:flex-end;overflow:hidden;background:${NAVY}}.hero.old{filter:grayscale(1) brightness(.92)}
.hero .words{position:relative;left:0;right:auto;top:0;z-index:1;flex:1;min-width:0;align-self:flex-start;padding:22px 0 0 28px}
.home{display:block;width:495px;flex:none;overflow:visible}
.wire{animation:wire 1s linear infinite}.wire.back{animation-direction:reverse}@keyframes wire{to{stroke-dashoffset:-18}}
.hero .big{font-size:58px;line-height:1.12}.hero .until{color:#fff}
.pageicon{display:block;width:30px;height:30px}
.clock{min-width:44px;text-align:right}
.phone .hero{display:block}.phone .hero .words{left:0;top:0;padding:14px 18px 0}.phone .home{position:absolute;left:0;bottom:0;width:100%}
.phone .hero .big{font-size:44px;line-height:1.08}.phone .hero .flowrow{font-size:15px;line-height:21px;max-width:none}.phone .hero .until{font-size:14.5px;line-height:19px}
@media (prefers-reduced-motion:reduce){.wire{animation:none}}`;

export { STEP, SKIES, POWER_CSS, PAGE_ICONS, balance, dayOf, levelsOf, lightAt, midnightOf, moment, momentsOf, pageIcon, powerPicture, powerSteps, record, runs, sunHours };

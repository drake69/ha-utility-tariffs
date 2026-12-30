/* What a home's water, gas or oil went on, how long a tank lasts and the ways to use less. Every
   figure comes from the integration (`utility_tariffs/uses`). Whether the boiler is on now is read
   from the entity named there. */
import { WORDS, esc, r1 } from "./utility-tariffs-tile.js";
import { degrees, face, field, tipBox } from "./utility-tariffs-devices.js";

const ICONS = { heating: "mdi:radiator", hot_water: "mdi:water-boiler" };
const REST_ICONS = { water: "mdi:water", gas: "mdi:gas-burner", tank: "mdi:fire", heat: "mdi:fire" };
const SOON = 60; // days left in a tank from which it is worth saying when to order
const FINE = new Set(["boiler_cheaper", "less_for_weather"]);

Object.assign(WORDS.en, {
  uses_water: "What used your water", uses_gas: "What used your gas", uses_tank: "What used your fuel", uses_heat: "What used your heat", uses_days: "The last {n} days",
  use_heating: "Heating", use_hot_water: "Hot water", use_rest: "Everything else", use_rest_note: "Cooking, a fire, and what we can’t tell apart", use_once: "Once, {amount}", use_times: "{n} times, {amount} each on average", use_on: "On now", use_off: "Off now",
  uses_note_water: "Each use is priced at the time it ran. Daily charges are not in these costs.", uses_note_burned: "The meter counts the whole home. We split it by when the boiler was heating rooms or water. Daily charges are not in these costs.",
  uses_add_water: "Does a shower, a washing machine or the garden have its own water meter? Add it as a water device in the Energy dashboard’s settings, and its part shows here.",
  tank_title: "Your tank", tank_left: "{amount} left", tank_share: "{percent}% of the tank", tank_days: "Days left at the pace of the last two weeks: about {n}", tank_wait: "How long it lasts shows after about a week of readings.",
  less_title: "Ways to use less",
  use_never: "Water never stopped at night", use_never_note: "At least {amount} an hour ran from {from} to {to}, {n} nights in a row. A toilet that keeps filling is a usual cause. At this pace it costs about {cost} a month.",
  use_flow: "Turn the heating’s flow down from {from} to {to}", use_flow_note: "A condensing boiler wastes less heat when its water comes back cooler. Rooms warm up a little slower.", use_flow_tank: "A hot water tank must stay hot enough to be safe, so do not go lower if your boiler fills one.",
  use_electric: "An electric heater is the cheaper way to heat water", use_boiler: "The boiler is the cheaper way to heat water", use_heat_note: "A kWh of heat costs about {electric} from an electric heater in the cheapest hours, and about {boiler} from the boiler, if it is {percent}% efficient.",
  use_more: "The home takes {percent}% more than the weather explains", use_more_note: "That is the last {n} days against the weeks before, each day judged by how cold it was. A changed setting, an open window or a boiler that needs a service can cause it.",
  use_less: "You used {percent}% less than such weather usually takes", use_less_note: "That is the last {n} days against the weeks before, each day judged by how cold it was.",
  use_order: "Order in about {n} days", use_order_note: "That leaves two weeks in the tank for the delivery.", use_order_now: "Order now", use_order_now_note: "Days left: about {n}. A delivery can take a week or two.",
  use_falls: "The tank fell while the burner was off", use_falls_note: "It lost {amount} in total, on {n} occasions in the last {days} days. Check the tank and the pipe for a leak.",
  setup_gas: "Set up your boiler", setup_tank: "Set up your tank and boiler", setup_heat: "Tell heating and hot water apart", setup_note: "Choose the entities that say what the boiler is doing. What we find is filled in, and you can leave any of them empty.",
  uset_heating: "On while it heats the rooms", uset_hot_water: "On while it heats water", uset_stored: "Is hot water kept in a tank?", uset_flow: "Temperature of the water sent to the radiators", uset_outside: "Temperature outside", uset_tank: "Level of the tank", uset_capacity: "What the full tank holds, in {unit}", use_yes: "Yes", use_no: "No", use_unsure: "Not sure",
});

const USES_CSS = `.use{display:grid;grid-template-columns:44px minmax(0,1fr) auto;gap:4px 12px;align-items:center;padding:10px 0;border-top:1px solid var(--utt-line)}.use:first-child{border-top:0}.use b{display:block;font-weight:600;overflow-wrap:anywhere}.use .soft{display:block;font-size:15px;line-height:20px}.tips{display:grid;gap:10px}.tankleft{font-size:24px;line-height:30px;font-weight:700}.setup .parts{padding:0;margin:12px 0 0;background:none}.setup[open]{padding-bottom:20px}`;

/* An amount in the tariff's unit. A few cubic metres of water read better in litres. */
function amountOf(view, unit, used) {
  const [value, name] = unit === "m³" && used < 10 ? [used * 1000, "L"] : [used, unit];
  return view.voice.amount(name === "L" ? Math.round(value) : value, name).replace(/ /g, "\u00a0");
}

const litres = (view, value) => view.voice.amount(value < 10 ? value : Math.round(value), "L").replace(/ /g, "\u00a0");

/* Whether the entity says the boiler is at it now, or null when it says nothing. */
function onNow(hass, id) {
  const state = hass.states[id];
  if (!state || ["unavailable", "unknown"].includes(state.state)) return null;
  return id.startsWith("climate.") ? /heating$/.test(state.attributes.hvac_action ?? "") : state.state === "on";
}

function useRow(view, found, part) {
  const { voice } = view, rest = part.id === "rest", on = part.entity ? onNow(view.hass, part.entity) : null;
  const name = part.name ?? view.say(rest ? (found.use === "water" ? "dev_rest" : "use_rest") : `use_${part.id}`);
  const under = rest ? view.say(found.use === "water" ? "rest_note" : "use_rest_note") : on !== null ? view.say(on ? "use_on" : "use_off") : part.times ? view.say(part.times > 1 ? "use_times" : "use_once", { n: part.times, amount: litres(view, part.each) }) : "";
  return `<div class="use ${on ? "on-now" : ""}">${face(part.icon ?? (rest ? REST_ICONS[found.use] : ICONS[part.id]))}<span><b>${esc(name)}</b><span class="soft">${esc(under)}</span></span><span class="right"><b>${esc(voice.money(part.cost))}</b><span class="soft">${esc(amountOf(view, found.unit, part.used))}</span></span></div>`;
}

const box = (view, title, body, aside = "", cls = "") => `<section class="card ${cls}"><div class="top"><h2>${view.text(title)}</h2>${aside}</div>${body}</section>`;

function usesCard(view, found, admin) {
  const add = found.use === "water" && admin ? `${view.note("uses_add_water")}<button type="button" class="more" data-do="energy"><span>${view.text("dev_energy")}</span></button>` : "";
  if (!found.parts.length) return add && box(view, "uses_water", add);
  const rows = found.parts.map((part) => useRow(view, found, part)).join("");
  return box(view, `uses_${found.use}`, `<div>${rows}</div>${view.note(found.use === "water" ? "uses_note_water" : "uses_note_burned")}${add}`, `<span class="soft">${found.days > 1 ? view.text("uses_days", { n: found.days }) : view.text("today")}</span>`);
}

function tankCard(view, { tank, unit }) {
  if (!tank) return "";
  const share = tank.percent === null ? "" : view.say("tank_share", { percent: tank.percent }), left = tank.amount === null ? share : view.say("tank_left", { amount: amountOf(view, unit, tank.amount) });
  const bar = tank.percent === null ? "" : `<span class="track" aria-hidden="true"><i class="bar" style="width:${r1(Math.min(Math.max(tank.percent, 0), 100))}%"></i></span>`;
  const pace = tank.a_day ? `<div class="row"><span>${view.text("a_day")}</span><b class="v">${esc(view.voice.amount(tank.a_day, unit))}</b></div>` : "";
  return box(view, "tank_title", `<div class="tankleft">${esc(left)}</div>${tank.amount !== null && share ? `<p class="note">${esc(share)}</p>` : ""}${bar}<p class="note">${tank.days === null ? view.text("tank_wait") : view.text("tank_days", { n: tank.days })}</p>${pace}`);
}

/* The title of a piece of advice and the sentences under it, or null for one this page is too old to know. */
function advised(view, found, tip) {
  const { voice } = view, say = (key, values) => view.say(key, values), unit = view.hass.config.unit_system?.temperature ?? "°C";
  const warm = (celsius) => degrees(voice, Math.round(unit === "°F" ? celsius * 1.8 + 32 : celsius), unit);
  const heat = (title) => [say(title), say("use_heat_note", { electric: voice.price(tip.electric), boiler: voice.price(tip.boiler), percent: tip.efficiency })];
  return {
    never_stops: () => [say("use_never"), say("use_never_note", { amount: litres(view, tip.litres), n: tip.nights, cost: voice.money(tip.month), from: view.clockAt(60), to: view.clockAt(300) })],
    lower_flow: () => [say("use_flow", { from: warm(tip.flow), to: warm(tip.to) }), say("use_flow_note"), tip.tank && say("use_flow_tank")],
    electric_cheaper: () => heat("use_electric"),
    boiler_cheaper: () => heat("use_boiler"),
    more_for_weather: () => [say("use_more", { percent: tip.percent }), say("use_more_note", { n: tip.days })],
    less_for_weather: () => [say("use_less", { percent: tip.percent }), say("use_less_note", { n: tip.days })],
    tank_falls: () => [say("use_falls"), say("use_falls_note", { amount: amountOf(view, found.unit, tip.amount), n: tip.count, days: 10 })],
    order: () => (tip.order_in > 2 ? [say("use_order", { n: tip.order_in }), say("use_order_note")] : [say("use_order_now"), say("use_order_now_note", { n: tip.days })]),
  }[tip.kind]?.() ?? null;
}

function lessCard(view, found) {
  const { tank } = found, order = tank && tank.days !== null && tank.days <= SOON ? [{ kind: "order", ...tank }] : [];
  const tips = [...order, ...found.tips].map((tip) => ({ tip, words: advised(view, found, tip) })).filter((row) => row.words);
  return tips.length ? box(view, "less_title", `<div class="tips">${tips.map(({ tip, words }) => tipBox({ title: words[0], note: words.slice(1).filter(Boolean).join(" "), fine: FINE.has(tip.kind) })).join("")}</div>`) : "";
}

/* The boiler and the tank: each entity can be changed, and what was found is filled in. */
function setupCard(view, found, choices, failed) {
  const { now, roles } = found.setup, use = (role) => `data-use="${role}"`;
  if (!roles.length) return "";
  const one = (role) => {
    if (role === "stored") return field("use-stored", view.say("uset_stored"), [["", view.say("use_unsure"), !now.stored], ["yes", view.say("use_yes"), now.stored === "yes"], ["no", view.say("use_no"), now.stored === "no"]], use(role));
    if (role === "capacity") return `<div class="field"><label for="use-capacity">${view.text("uset_capacity", { unit: found.unit })}</label><input type="number" id="use-capacity" min="1" step="any" inputmode="decimal" value="${esc(now.capacity ?? "")}" ${use(role)}></div>`;
    return field(`use-${role}`, view.say(`uset_${role}`), [["", view.say("set_nothing"), !now[role]], ...(choices[role] ?? []).map((row) => [row.id, row.name, row.id === now[role]])], use(role));
  };
  const body = choices ? `<div class="parts asking">${roles.map(one).join("")}</div>` : view.note("dev_reading");
  return `<details class="card fold setup" data-key="uses"><summary>${view.text(`setup_${found.use}`)}</summary>${view.note("setup_note")}${failed ? `<p class="note warn" role="alert">${view.text("dev_not_saved")}</p>` : ""}${body}</details>`;
}

/* Every card of this part of the page. The page leaves out the empty ones and puts them in columns. */
function usesColumn(view, found, { admin, choices, failed }) {
  return [tankCard(view, found), usesCard(view, found, admin), lessCard(view, found), admin ? setupCard(view, found, choices, failed) : ""];
}

/* The change a pick asks for. An empty one says there is none. */
function useChange(role, value) {
  if (!value) return { role };
  return { role, [["stored", "capacity"].includes(role) ? role : "entity"]: role === "capacity" ? Number(value) : value };
}

export { USES_CSS, usesColumn, useChange };

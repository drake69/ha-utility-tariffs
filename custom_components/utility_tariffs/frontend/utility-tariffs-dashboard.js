// The bundled dashboard: one tariff, with the look of the tile and a page behind each question.
//
// The dashboard strategy puts one of these cards on each tab. It shares the tile's drawing and its
// reading of Home Assistant (`utility-tariffs-tile.js`), and asks `utility_tariffs/board` for what
// no entity holds: the plans compared over each range, every bill line by line and the split of
// this bill. It works nothing out about a tariff itself. Every price and total is the
// integration's: the card only adds, subtracts and draws them.

import {
  WORDS, ICONS, LEVELS, NAVY, HOUR, story, store, nextChange, esc, num, r1, go, scene, flowRow, pillOf,
  statsOf, stopsOf, chart, scale, moneyScale, READ_CSS, Readout, priceChart, sourcesBar, bestTimes, todayTab, billBars, billNote, billTitle, savedNote, cheaperText, Voice,
} from "./utility-tariffs-tile.js";

const CARD = "utility-tariffs-dashboard";
const EDITOR = "utility-tariffs-dashboard-editor";
const SETTINGS = "/config/integrations/integration/utility_tariffs";
const REPAIRS = "/config/repairs";
const PAGES = ["overview", "prices", "home", "bills", "plan"];
const RANGES = [1, 3, 6, 12]; // whole bills, as the "Compare plans over" setting offers
const BARS = 6; // earlier bills drawn beside this one
const DAY = 24 * HOUR;
const SOURCES = { solar: "#f2b233", battery: "#17a673", grid_cheap: "#5b9fd4", grid_dear: "var(--utt-cost)" };

Object.assign(WORDS.en, {
  page_overview: "Overview", page_prices: "Prices", page_home: "Your home", page_home_short: "Home", page_bills: "Bills", page_plan: "Plan",
  pages: "Pages of this tariff", needs_meter: "Add your meter to see what you spend", needs_old: "These prices are out of date. Open Repairs to see why",
  price_title: "Prices today and tomorrow", per_unit: "per {unit}", see_prices: "See your rates and price changes",
  next_price: "Next, from {time}", lowest_ahead: "Lowest ahead, {day} at {time}", today_title: "Today, hour by hour", today_to: "Today up to {time}",
  see_home: "See how your home uses energy", see_bill: "See every line of the bill", see_more: "See more",
  lowest_today: "Lowest today", highest_today: "Highest today", standing: "Standing charge", standing_day: "{amount} a day", selling_earns: "Selling earns",
  then_price: "Then {price}, {band} rate", then_plain: "Then {price}", rates: "Your rates", rate_head: "Rate", when_head: "When, today", all_day: "All day", not_today: "Not today",
  rates_note: "All taxes included.", rates_feed: "This tariff follows a price that changes through the day, so it has no fixed rates.",
  average_today: "Average today", changes: "Price changes", before: "Before", after: "After", change: "Change", no_changes: "These prices have held since {day}.", no_history: "No earlier prices are held for this tariff.",
  next_change: "The next price change held is on {day}.", tier_now: "Price step {tier} of {count}, {price} per {unit}.", tier_left: "{amount} left before the price becomes {price}.", tier_last: "This is the last step.",
  saved_lead: "Solar and the battery have saved you", saved_lead_solar: "Solar has saved you", this_bill_unit: "this bill", saved_share: "{share} off what you would have paid",
  uses_lead: "Your home uses", a_day_unit: "a day", over_days: "Over the last {n} days", used_a_day: "Used a day", always_on: "Always on", each_cost: "Each {unit} used cost",
  saved_title: "What solar and the battery saved", saved_title_solar: "What solar saved", without_them: "Without them", solar: "Solar", battery: "Battery", saved_word: "Saved", held_wear: "Still held, less wear", you_pay: "You pay",
  saved_note: "{amount} saved on this bill so far.", saved_lines: "Line by line", would_pay: "Without", paid: "Paid",
  saved_days: "Saved each day", saved_days_note: "The best day was {day}, {amount}.", saved_days_low: "The worst was {day}, {amount}.", from_title: "Where your energy came from", grid_cheap: "Grid, cheaper rates", grid_dear: "Grid, dearer rates", grid_only: "Grid", from_note: "Of {amount} a day over the last {n} days.",
  use_title: "How much your home uses", always_cost: "Always on costs", month: "{amount} a month", always_hours: "Always on, hour by hour", always_note: "What the home stays above nine tenths of the time.",
  heat_title: "What you buy, by day and hour", heat_note: "{amount} of electricity bought in a usual week. The dearest hour is {weekday} from {time}, {top}.", heat_up: "up to {amount}", heat_cell: "{weekday}, {from} to {to}: {amount}",
  later_week: "This shows once a week of energy is recorded.", later_house: "This shows once the meter for the whole home is set.",
  bill_lead: "This bill is heading for", bill_lead_so: "This bill so far", less_than_last: "{amount} less than your last bill", more_than_last: "{amount} more than your last bill", day_of: "Day {day} of {days}", so_far_label: "So far",
  step_line: "Price step {n}", this_lines: "This bill, line by line", bill_for: "Bill for {span}", line: "Line", used_head: "Used", cost: "Cost", heading_head: "Heading for", last_head: "Last bill", bill_to_head: "Bill to {day}",
  bill_before: "The bill before", bill_next: "The next bill", days_note: "{n} days, {amount} a day.", first_held: "This is the first bill held.", more_than: "{amount} more than the bill before.", less_than: "{amount} less than the bill before.",
  part_note: "Only {share} of this bill was recorded, so it is less than the real bill.", changed_note: "The prices changed inside this bill, so each day is priced at the rates of that day.", plan_then: "On {plan}.",
  day_title: "This bill, day by day", day_title_old: "Day by day, {span}", day_blue: "Blue is what each day cost.", day_both: "Blue is what each day cost, green is what selling paid you, {amount} in all.", day_most: "The dearest day was {day}, {amount}.", day_ahead: "Paler days are still to come, at the pace so far.",
  day_cost: "{day}: {amount}", day_sold: ", less {amount} for selling", day_pace: " at the pace so far", day_line: "{name}, {amount} a day before selling", day_line_plain: "{name}, {amount} a day", days_read: "Reading the days of this bill", no_days: "No day of this bill was recorded.",
  bills_title: "Bill by bill", you_paid: "You paid", selling_paid: "Selling paid you", saved_by: "Saved by solar and the battery", saved_by_solar: "Saved by solar",
  stack_now: "Without them, this bill would be heading for {without}, not {paid}.", stack_old: "Without them, this bill would have been {without}. You paid {paid}: using your own energy saved {own} and selling paid {sold}.",
  stack_credit: "Without them, this bill would have been {without}. It ended {credit} in credit: using your own energy saved {own} and selling paid {sold}.",
  stack_tap: "Tap a bill to see it line by line. The dashed bar is where this bill is heading.", show_bill: "Show the bill for {span}, {amount}", show_now: "Show this bill", one_bill: "Each bill that closes adds a bar here.",
  two_plans: "This bill was on more than one plan", plan_days: "{n} days",
  plan_lead: "Your plan ranks", plan_best: "Your plan is", cheapest_word: "the cheapest", of_plans: "of {n}", cheapest_less: "The cheapest is {amount} less over {span}", next_more: "The next is {amount} more over {span}", past_prices: "On the energy you used, at today’s prices",
  your_plan: "Your plan", cheapest_plan: "Cheapest plan", next_plan: "Next cheapest", saving: "Saving", your_plan_named: "Your plan, {plan}",
  span_1: "your last bill", span_n: "your last {n} bills", over_1: "Last bill", over_n: "{n} bills", over_year: "1 year", compare_over: "Compare over", ranks_title: "Your last bill on other plans", ranks_title_n: "Your last {n} bills on other plans",
  flips: "The cheapest plan depends on how far back you look: {first} on your last bill, {last} over {n} bills. A longer range evens out summer and winter.", same_best: "The same plan is cheapest over every range held.", more_later: "Longer ranges open as more whole bills are held.", range_needs: "“Needs you” uses the range you pick here, and starts on the longest one held.",
  ranks_note: "Past use at today’s prices, not a forecast. Check a plan’s terms before you switch.", no_ranks: "Plans are compared once a whole bill of energy is recorded.", switch_title: "What if you switched", switch_note: "{span} on {plan}, line by line.", yours_head: "Yours", other_head: "Theirs", same: "Same",
  ways_title: "Ways to pay less", ways_none: "The last {n} days show no saving to make.", ways_sum: "Together worth up to {amount} a month. From the last {n} days, at today’s prices.", a_month: "a month",
  way_battery_empty: "Keep the battery for the dear hours", way_battery_empty_note: "It ran out around {time} on {days} of {of} days, about {kwh} kWh short each time.", way_filled: "It had been full on {n} of those days.",
  way_always_on: "Trim what is always on", way_always_on_note: "The home rarely drops below {watts} W. Every {per} W less saves this much.",
  way_move_load: "Move a tenth of dear use to the cheapest rate", way_move_load_note: "{dear} kWh a month is bought at the dearer rates. This is worth it for moving {moved} kWh.",
  estimate_title: "What a bill would be", estimate_note: "An estimate for a typical use of {amount}, not from a meter.",
  unset_title: "More you can turn on", unset_intro: "Choose a sensor for each meter and more of this dashboard fills in.", unset_export: "Energy exported to the grid shows what selling paid you.", unset_house: "Energy used by the whole home shows what solar and a battery saved.",
  unset_battery_discharge: "Energy taken out of the battery splits the saving between solar and the battery.", unset_battery_charge: "Energy put into the battery makes that split exact.", unset_fits: "This looks right: {sensors}.", unset_none: "No sensor here looks right.", open_settings: "Open the settings",
  bill_feed: "Too many of the prices for this bill are not published yet. It appears here when they are.",
  bill_waiting: "Half hours still waiting for their published price, and not in this bill yet: {n}.",
  bill_wait: "The bill appears here after the first whole day.",
  look: "Look", look_new: "New look", look_new_note: "One card for each tariff, with its pages in a row of buttons.",
  look_classic: "Classic look", look_classic_note: "The earlier dashboard, made of standard cards.",
});

const CHEVRON = '<svg width="16" height="16" viewBox="0 0 16 16" aria-hidden="true" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="m6 3 5 5-5 5"/></svg>';
const BACK = CHEVRON.replace("m6 3 5 5-5 5", "m10 3-5 5 5 5");
const sum = (list) => list.reduce((a, b) => a + b, 0);
const dateMs = (iso) => Date.parse(`${iso}T12:00:00Z`);
const near = (value) => Math.abs(value) < 0.005;

/* What `utility_tariffs/board` said about each tariff, shared by the cards on the page. */
const boards = {
  held: {}, asked: {}, days: {},

  async refresh(hass, key, force = false) {
    const now = Date.now();
    if (!force && now - (this.asked[key] ?? 0) < 290000) return;
    this.asked[key] = now;
    try {
      this.held[key] = await hass.callWS({ type: "utility_tariffs/board", key });
    } catch (err) {
      console.error("Utility Tariffs: could not read the dashboard", err);
      this.asked[key] = now - 240000; // ask again in a minute
    }
    store.tell();
  },

  /* The days of one earlier bill, read when it is opened. */
  daysOf(hass, key, end) {
    const id = `${key} ${end}`;
    if (this.days[id] === undefined) {
      this.days[id] = null;
      hass.callWS({ type: "utility_tariffs/board_days", key, end })
        .then((found) => { this.days[id] = found.days; })
        .catch((err) => { console.error("Utility Tariffs: could not read the days of a bill", err); delete this.days[id]; })
        .finally(() => store.tell());
    }
    return this.days[id];
  },
};

/* One draw of the card: the story the tile tells, the board, and what is open. */
class View {
  constructor(card, tile, st) {
    this.st = st; this.tile = tile; this.voice = st.voice; this.card = card; this.hass = card._hass;
    this.board = boards.held[tile.key] ?? null;
    this.bills = this.board?.bills ?? [];
    this.unit = st.electricity ? "kWh" : st.per;
  }

  say(key, values) { return this.voice.say(key, values); }
  text(key, values) { return esc(this.say(key, values)); }
  note(key, values) { return `<p class="note">${this.text(key, values)}</p>`; }
  entity(key) { return this.hass.states[this.tile.entities[key]] ?? null; }
  value(key) { return num(this.entity(key)?.state); }
  of(key) { return this.entity(key)?.attributes ?? {}; }
  signed(value, digits = 2) { return near(value) ? this.say("same") : `${value > 0 ? "+" : "−"}${this.voice.money(Math.abs(value), digits)}`; }
  span(first, last) {
    const say = new Intl.DateTimeFormat(this.voice.lang, { timeZone: "UTC", day: "numeric", month: "short", year: "numeric" });
    return say.formatRange(dateMs(first), dateMs(last));
  }

  /* A bill line as a person reads it: the library names the steps of a price tier_1, tier_2. */
  line(name) {
    const step = /^tier_(\d+)$/.exec(name);
    return step ? this.say("step_line", { n: step[1] }) : name;
  }

  /* A time of day from its minutes past midnight, on the user's clock. */
  clockAt(minutes) {
    return new Intl.DateTimeFormat(this.voice.lang, { timeZone: "UTC", hour: "2-digit", minute: "2-digit", hourCycle: this.voice.twelve ? "h12" : "h23" }).format(minutes * 60000);
  }

  /* Whether solar and a battery have their own words, or solar alone. */
  kit(both, solar) { return this.st.battery ? both : solar; }
}

const rowsOf = (list) => list.map(([name, note, value]) => `<div class="row"><span>${esc(name)}${note ? ` <span class="soft">${esc(note)}</span>` : ""}</span><b class="v">${esc(value)}</b></div>`).join("");

function table(label, heads, rows, foot = null) {
  const row = (cells, cls = "") => `<tr${cls}>${cells.map((cell, i) => (i ? `<td>${esc(cell)}</td>` : `<th scope="row">${cell?.html ?? esc(cell)}</th>`)).join("")}</tr>`;
  return `<table aria-label="${esc(label)}"><thead><tr>${heads.map((head) => `<th scope="col">${esc(head)}</th>`).join("")}</tr></thead><tbody>${rows.map((cells) => row(cells)).join("")}</tbody>${foot ? `<tfoot>${row(foot)}</tfoot>` : ""}</table>`;
}

function card(title, body, { more = null, page = null, aside = "" } = {}) {
  const link = more ? `<button type="button" class="more" data-do="page" data-v="${page}"><span>${esc(more)}</span>${CHEVRON}</button>` : "";
  return `<section class="card"><div class="top"><h2>${esc(title)}</h2>${aside.startsWith("<") ? aside : `<span class="soft aside">${esc(aside)}</span>`}</div>${body}${link}</section>`;
}

/* Bars with rounded tops, on a chart 400 units wide. */
function columns(list, { top, base = 128, tall = 104, gap = 2, r = 3 }) {
  const step = 352 / Math.max(list.length, 1);
  return list.map((bar, i) => {
    const a = 40 + i * step + gap / 2, b = 40 + (i + 1) * step - gap / 2, y = base - (Math.max(bar.v, 0) / top) * tall, k = Math.min(r, Math.max(base - y, 0), (b - a) / 2);
    return { ...bar, x: r1((a + b) / 2), y: r1(y - 5), a: r1(a), w: r1(b - a), d: `M${r1(a)} ${base}V${r1(y + k)}q0-${r1(k)} ${r1(k)}-${r1(k)}H${r1(b - k)}q${r1(k)} 0 ${r1(k)} ${r1(k)}V${base}Z` };
  });
}

/* The banner: the picture of the hour with what this page is about in words over it. */
function bannerWords(view, page) {
  const { st, voice, tile } = view, say = (key, values) => view.say(key, values), money = (v, d) => voice.money(v, d);
  const plain = { lead: st.lead, big: st.big, unit: st.unit, flow: flowRow(st, st.flow.long, "flowrow"), until: st.until, pill: pillOf(st), stats: statsOf(st) };
  if (st.old || page === "overview") {
    if (!st.known && !st.old && st.electricity) plain.stats = priceStats(view);
    return plain;
  }
  const line = (text) => (text ? `<span class="flowrow">${esc(text)}</span>` : "");
  if (page === "prices") {
    const next = nextChange(st.slots, st.shown), ahead = next && !next.last ? next : null;
    const label = ahead && (tile.dynamic ? say("then_plain", { price: voice.price(ahead.p) }) : say("then_price", { price: voice.price(ahead.p), band: ahead.band }));
    return { lead: say("costs", { name: st.name }), big: st.price === null ? "" : voice.price(st.price), unit: say("per", { unit: st.per }), pill: st.pill ? pillOf(st) : "",
      flow: line(!st.slot ? "" : tile.dynamic ? st.untilShort : ahead ? say("rate_until", { band: st.slot.band, time: voice.clock(ahead.s) }) : say("rate", { band: st.slot.band })), until: label || "", stats: priceStats(view) };
  }
  if (page === "home") {
    const saved = view.value("savings_this_period"), use = view.of("unit_cost"), share = view.value("savings_share_this_period"), each = view.value("unit_cost");
    const stats = [use.daily_kwh !== undefined && [say("used_a_day"), voice.amount(use.daily_kwh, "kWh")], use.always_on_w !== undefined && [say("always_on"), `${use.always_on_w} W`], each !== null && [say("each_cost", { unit: "kWh" }), voice.price(each)]].filter(Boolean).map(([label, value]) => ({ label, value }));
    if (saved !== null && saved > 0) return { ...plain, lead: say(view.kit("saved_lead", "saved_lead_solar")), big: money(saved), unit: say("this_bill_unit"), flow: line(share === null ? "" : say("saved_share", { share: `${Math.round(share)}%` })), until: "", pill: "", stats };
    if (use.daily_kwh !== undefined) return { ...plain, lead: say("uses_lead"), big: voice.amount(use.daily_kwh, "kWh"), unit: say("a_day_unit"), flow: line(say("over_days", { n: use.days })), until: "", pill: "", stats };
    return plain;
  }
  if (page === "bills") {
    const so = view.value("bill_so_far"), bill = view.of("bill_so_far"), gap = st.heading !== null && st.last !== null ? st.last - st.heading : null;
    if (so === null) return plain;
    const stats = [[say("so_far_label"), money(so)], st.spent !== null && [say(st.spent < 0 ? "made_today" : "spent_today"), money(Math.abs(st.spent))], st.last !== null && [say("last_bill"), money(st.last)]].filter(Boolean).map(([label, value]) => ({ label, value }));
    return { lead: say(st.heading === null ? "bill_lead_so" : "bill_lead"), big: st.heading === null ? money(so) : money(st.heading, 0), unit: "", pill: "", flow: line(gap === null ? "" : say(gap >= 0 ? "less_than_last" : "more_than_last", { amount: money(Math.abs(gap), 0) })),
      until: bill.days_in_period ? say("day_of", { day: bill.days_priced, days: bill.days_in_period }) : "", stats };
  }
  const range = rangeOf(view);
  if (!range) return plain;
  const { mine, other } = rivals(range), gap = mine.bill - other.bill, first = range.rank === 1, over = spanWords(view, range.bills);
  return { lead: say(first ? "plan_best" : "plan_lead"), big: first ? say("cheapest_word") : String(range.rank), unit: say("of_plans", { n: range.compared }), pill: "",
    flow: line(range.summary || !other.name ? "" : say(first ? "next_more" : "cheapest_less", { amount: money(Math.abs(gap)), span: over })), until: say("past_prices"),
    stats: [[say("your_plan"), money(mine.bill)], other.name && [say(first ? "next_plan" : "cheapest_plan"), money(other.bill)], !first && [say("saving"), money(gap)]].filter(Boolean).map(([label, value]) => ({ label, value })) };
}

/* The cheapest and dearest price of today, and what selling earns. */
function priceStats(view) {
  const { st, voice } = view, today = voice.local(st.now).day;
  const slots = st.slots.filter((slot) => voice.local(slot.s).day === today);
  if (!slots.length) return [];
  const low = slots.reduce((a, b) => (b.p < a.p ? b : a)), high = slots.reduce((a, b) => (b.p > a.p ? b : a)), sold = st.slot?.x ?? 0;
  return [[view.say("lowest_today"), low.p], high.p > low.p && [view.say("highest_today"), high.p], sold > 0 && [view.say("selling_earns"), sold]].filter(Boolean).map(([label, value]) => ({ label, value: voice.price(value) }));
}

function banner(view, page, width, replay) {
  const { st } = view, phone = width < 700, h = phone ? 200 : 164;
  const pic = scene(st, { w: width, h, s: phone ? 0.95 : 1.4, ...(phone ? { east: 0.86 } : {}) }); // beside the words, not under them
  const b = bannerWords(view, page);
  if (phone && page === "plan") b.until = ""; // the line above it often takes two
  const stats = b.stats.map((x) => `<span class="stat"><span class="l">${esc(x.label)}</span><span class="v">${esc(x.value)}</span></span>`).join("");
  const tags = `${pic.way !== "still" ? `<span class="tag" style="${pic.tagFlow}">${esc(st.voice.kw(pic.way === "in" ? st.buy : st.sell))}</span>` : ""}${st.battery && st.charge !== null ? `<span class="tag" style="${pic.tagBattery}">${Math.round(st.charge)}%</span>` : ""}`;
  return {
    top: `${pic.svg}<div class="words"><h1 class="lead">${esc(b.lead)}</h1><span class="big">${esc(b.big)}${b.unit ? `<span class="unit">${esc(b.unit)}</span>` : ""}</span>${b.flow}${b.until || b.pill ? `<span class="until">${b.pill}${esc(b.until)}</span>` : ""}</div>${tags}`,
    stats, h, foot: Boolean(stats || replay),
  };
}

/* ---- Overview and prices ---- */

function priceCard(view, full) {
  const { st, voice } = view;
  if (!st.slots.length) return "";
  const next = nextChange(st.slots, st.shown), ahead = st.slots.filter((slot) => slot.s > st.shown), rows = [];
  if (!full && next && !next.last) {
    rows.push([view.say("next_price", { time: voice.clock(next.s) }), view.tile.dynamic ? "" : next.band, voice.price(next.p)]);
    const low = ahead.reduce((a, b) => (a === null || b.p < a.p ? b : a), null);
    if (low) rows.push([view.say("lowest_ahead", { day: view.say(voice.local(low.s).day === voice.local(st.now).day ? "today" : "tomorrow").toLowerCase(), time: voice.clock(low.s) }), view.tile.dynamic ? "" : low.band, voice.price(low.p)]);
  }
  const live = !full && st.known && st.electricity && st.at === null ? sourcesBar(st) : "";
  return card(view.say("price_title"), `${live}${priceChart(st, true)}${rowsOf(rows)}`, { aside: view.say("per_unit", { unit: st.per }), ...(full ? {} : { more: view.say("see_prices"), page: "prices" }) });
}

/* Today hour by hour, with the lines the day is made of. */
function todayCard(view, more = true) {
  const { st, voice } = view;
  if (!st.known || (view.tile.dynamic && st.spent === null)) return "";
  const bill = view.of("bill_so_far"), today = voice.local(st.now).day;
  const lines = st.at === null ? (bill.days || []).find((day) => day.date === today)?.lines ?? {} : {};
  const inside = new Set((bill.lines || []).filter((line) => line.included).map((line) => line.line));
  const rows = rowsOf(Object.entries(lines).filter(([name, v]) => !inside.has(name) && !near(v)).map(([name, v]) => [view.line(name), "", voice.money(v)]));
  const title = st.at === null ? view.say("today_title") : view.say("today_to", { time: voice.clock(st.shown) });
  return card(title, todayTab(st, rows, true), more ? { more: view.say("see_home"), page: "home" } : {});
}

function bestCard(view, count, more) {
  const { st } = view;
  if (!view.tile.best_times?.length || st.old) return "";
  return card(view.say("best"), bestTimes(st, count, true), more ? { more: view.say("see_more"), page: "prices" } : {});
}

function billSoFarCard(view) {
  const so = view.value("bill_so_far");
  if (!view.st.known) return "";
  if (so === null) return card(view.say("this_bill"), view.note(view.tile.dynamic ? "bill_feed" : "bill_wait"));
  return card(billTitle(view.st, view.of("bill_so_far")), `${billBars(view.st, so)}${billNote(view.st)}${waitNote(view, view.of("bill_so_far").half_hours_waiting)}`, { more: view.say("see_bill"), page: "bills" });
}

function estimateCard(view) {
  const total = view.value("estimated_bill"), a = view.of("estimated_bill");
  if (view.st.metered || total === null) return "";
  const rows = (a.lines || []).filter((line) => !line.included).map((line) => [view.line(line.line), "", view.voice.money(line.paid)]);
  return card(view.say("estimate_title"), `${rowsOf(rows)}<div class="row total"><b>${view.text("total")}</b><b class="v">${esc(view.voice.money(total))}</b></div>${view.note("estimate_note", { amount: view.voice.amount(a.usage ?? a.typical_amount, a.unit ?? view.unit) })}`);
}

/* When each band is in force today, as spans of the clock. */
function bandHours(view) {
  const { st, voice } = view, today = voice.local(st.now).day, found = {};
  for (const slot of st.slots.filter((row) => voice.local(row.s).day === today)) {
    const spans = (found[slot.band] ??= { level: slot.level, spans: [] }).spans, last = spans.at(-1);
    if (last && last[1] === slot.s) last[1] = slot.e; else spans.push([slot.s, slot.e]);
  }
  return found;
}

/* A band in force on both sides of midnight reads as one span, 23:00 to 08:00. */
function overnight(view, spans) {
  const { voice } = view, last = spans.at(-1);
  if (spans.length < 2 || voice.local(spans[0][0]).hod > 0 || voice.local(last[1]).day === voice.local(last[0]).day) return spans;
  return [...spans.slice(1, -1), [last[0], spans[0][1]]];
}

function ratesCard(view) {
  const { st, voice, tile } = view, revisions = view.of("tariff_history").revisions || [], now = revisions.at(-1);
  const standing = now?.standing_charge, tier = tierNote(view);
  const extra = `${tier}${standing ? view.note("standing_day", { amount: `${view.say("standing")}: ${voice.money(standing, 3)}` }) : ""}`;
  if (tile.dynamic) {
    const today = st.slots.filter((slot) => voice.local(slot.s).day === voice.local(st.now).day), hours = sum(today.map((slot) => slot.e - slot.s));
    const rows = priceStats(view).map((x) => [x.label, "", x.value]);
    if (hours) rows.splice(2, 0, [view.say("average_today"), "", voice.price(sum(today.map((slot) => slot.p * (slot.e - slot.s))) / hours)]);
    return card(view.say("rates"), `${view.note("rates_feed")}${rowsOf(rows)}${extra}`, { aside: view.say("per_unit", { unit: st.per }) });
  }
  const hours = bandHours(view), prices = now?.import_prices ?? Object.fromEntries(st.slots.map((slot) => [slot.band, slot.p]));
  const rows = Object.entries(prices).filter(([, price]) => price !== null).map(([band, price]) => {
    const when = hours[band], whole = when?.spans.length === 1 && when.spans[0][1] - when.spans[0][0] >= 23 * HOUR;
    const spans = !when ? view.say("not_today") : whole ? view.say("all_day") : overnight(view, when.spans).map(([a, b]) => `${voice.clock(a)}\u2060–\u2060${voice.clock(b)}`).join(", ");
    return [{ html: `<i class="dot" style="background:${LEVELS[when?.level] ?? "var(--utt-soft)"}"></i>${esc(band)}` }, spans, voice.price(price)];
  });
  if (!rows.length) return "";
  const sold = st.slot?.x > 0 ? [[{ html: `<i class="dot" style="background:var(--utt-earn)"></i>${view.text("selling_earns")}` }, "", voice.price(st.slot.x)]] : [];
  return card(view.say("rates"), `${table(view.say("rates"), [view.say("rate_head"), view.say("when_head"), view.say("per_unit", { unit: st.per })], [...rows, ...sold])}${view.note("rates_note")}${extra}`);
}

/* Where the bill stands on a price that steps with the energy used. */
function tierNote(view) {
  const a = view.of("bill_so_far"), { voice } = view;
  if (!a.tier) return "";
  const now = view.say("tier_now", { tier: a.tier, count: a.tier_count, price: voice.price(a.tier_price), unit: view.unit });
  const next = a.tier_kwh_left === null ? view.say("tier_last") : view.say("tier_left", { amount: voice.amount(a.tier_kwh_left, view.unit), price: voice.price(a.next_tier_price) });
  return `<p class="note">${esc(now)} ${esc(next)}</p>`;
}

function changesCard(view) {
  const { voice } = view, a = view.of("tariff_history"), revisions = a.revisions || [], changes = a.changes || [];
  const at = Date.parse(view.entity("next_tariff_change")?.state ?? ""), next = Number.isFinite(at) && at > view.st.now ? view.note("next_change", { day: voice.day(at) }) : "";
  if (!changes.length) return card(view.say("changes"), `${revisions.length ? view.note("no_changes", { day: view.span(revisions[0].from, revisions[0].from) }) : view.note("no_history")}${next}`);
  const days = [...new Set(changes.map((row) => row.date))], shown = days.slice(0, 3);
  const tables = shown.map((day) => {
    const rows = changes.filter((row) => row.date === day).map((row) => [row.what === "standing_charge" ? view.say("standing") : row.what, voice.price(row.before), voice.price(row.after), view.signed(row.change, 3)]);
    return table(view.say("changes"), [view.span(day, day), view.say("before"), view.say("after"), view.say("change")], rows);
  });
  return card(view.say("changes"), `${tables.join("")}${next}`);
}

/* ---- Your home ---- */

function savedCard(view) {
  const { voice, st } = view, total = view.value("savings_this_period"), a = view.of("savings_this_period");
  if (total === null || a.bill_without_system === undefined) return "";
  const without = a.bill_without_system, paid = a.bill_so_far, solar = view.value("solar_savings_this_period"), battery = view.value("battery_savings_this_period");
  const split = solar !== null && battery !== null && st.battery;
  const parts = split ? [["solar", solar, SOURCES.solar], ["battery", battery, SOURCES.battery]] : [[st.battery ? "saved_word" : "solar", total, SOURCES.solar]];
  const rest = without - paid - total; // energy still in the battery, less wear, is in the saving and not in the bill
  if (!near(rest)) parts.push(["held_wear", rest, "var(--utt-soft)"]);
  const top = Math.max(without, paid, 0.01), rows = [["without_them", without, "var(--utt-soft)", 0, without]];
  let level = without;
  for (const [name, value, colour] of parts) {
    rows.push([name, -value, colour, Math.min(level, level - value), Math.max(level, level - value)]);
    level -= value;
  }
  rows.push(["you_pay", paid, "var(--utt-bar)", 0, paid]);
  const pc = (v) => r1((Math.max(v, 0) / top) * 100);
  const bars = rows.map(([name, value, colour, from, to]) => `<div class="fall"><span>${view.text(name)}</span><span class="lane"><i style="left:${pc(from)}%;width:${r1(Math.max(pc(to) - pc(from), 0.6))}%;background:${colour}"></i></span><b class="v">${esc(voice.money(value))}</b></div>`).join("");
  const table_ = (a.rows || []).map((row) => [view.line(row.line), row.would_have_paid === null ? "–" : voice.money(row.would_have_paid), row.paid === null ? "–" : voice.money(row.paid), voice.money(row.saved)]);
  const foot = table_.pop();
  const lines = foot ? `<details data-key="saved"><summary>${view.text("saved_lines")}</summary>${table(view.say("saved_lines"), [view.say("line"), view.say("would_pay"), view.say("paid"), view.say("saved_word")], table_, foot)}</details>` : "";
  return card(view.say(view.kit("saved_title", "saved_title_solar")), `<div class="falls">${bars}</div>${view.note("saved_note", { amount: voice.money(total) })}${lines}`);
}

function savedDaysCard(view) {
  // Today is left out: what the battery took in and has not given back yet reads as a loss.
  const { voice, st } = view, days = (view.of("savings_this_period").daily || []).filter((day) => day.date !== voice.local(st.now).day);
  if (days.length < 2) return "";
  const top = Math.max(0.01, ...days.map((day) => day.saved)), best = days.reduce((a, b) => (b.saved > a.saved ? b : a)), worst = days.reduce((a, b) => (b.saved < a.saved ? b : a));
  const told = near(best.saved - worst.saved) ? [best] : [best, worst], colour = (day) => (!told.includes(day) ? "earnpale" : day === best ? "sold" : "worst");
  const bars = columns(days.map((day) => ({ day, v: day.saved, tip: view.say("day_cost", { day: voice.day(day.date), amount: voice.money(day.saved) }) })), { top, base: 112, tall: 90 });
  const note = told.map((day, i) => view.say(i ? "saved_days_low" : "saved_days_note", { day: voice.day(day.date), amount: voice.money(day.saved) })).join(" ");
  const labels = bars.filter((b) => told.includes(b.day)).map((b) => `<text x="${Math.min(Math.max(b.x, 60), 372)}" y="${b.y}" text-anchor="middle" class="ink b">${esc(voice.money(b.v))}</text>`).join("");
  return card(view.say("saved_days"), `${chart("0 0 400 134", note, `${scale(top, (v) => 112 - (v / top) * 90, moneyScale(voice))}${bars.map((b) => `<path d="${b.d}" class="${colour(b.day)}" data-tip="${esc(b.tip)}"/>`).join("")}${labels}<path d="M40 112H392" class="axis"/><text x="40" y="130" class="soft">${esc(voice.day(days[0].date))}</text><text x="392" y="130" text-anchor="end" class="soft">${esc(voice.day(days.at(-1).date))}</text>`)}<p class="note">${esc(note)}</p>`);
}

function sourcesCard(view) {
  const a = view.of("unit_cost"), shares = a.sources;
  if (!shares) return card(view.say("from_title"), view.note(view.tile.meters.house ? "later_week" : "later_house"));
  const flat = !(shares.grid_cheap > 0 && shares.grid_dear > 0);
  const parts = ["solar", "battery", "grid_cheap", "grid_dear"].filter((key) => shares[key] >= 0.5).map((key) => [flat && key.startsWith("grid") ? "grid_only" : key, shares[key], SOURCES[key]]);
  return card(view.say("from_title"), `<div class="src tall">${parts.map(([, v, colour]) => `<i style="flex:${v} 1 0;background:${colour}"></i>`).join("")}</div><div>${parts.map(([key, v, colour]) => `<div class="row"><span><i class="dot" style="background:${colour}"></i>${view.text(key)}</span><b class="v">${Math.round(v)}%</b></div>`).join("")}</div>${view.note("from_note", { amount: view.voice.amount(a.daily_kwh, "kWh"), n: a.days })}`);
}

function useCard(view) {
  const { voice } = view, a = view.of("unit_cost"), each = view.value("unit_cost");
  if (a.daily_kwh === undefined) return "";
  const rows = [[view.say("used_a_day"), "", voice.amount(a.daily_kwh, "kWh")], [view.say("always_on"), "", `${a.always_on_w} W`], [view.say("always_cost"), "", view.say("month", { amount: voice.money(a.always_on_cost) })]];
  if (each !== null) rows.push([view.say("each_cost", { unit: "kWh" }), "", voice.price(each)]);
  const hours = a.always_on_hours || [], top = Math.max(1, ...hours), bars = columns(hours.map((v, h) => ({ v, tip: `${String(h).padStart(2, "0")}:00, ${v} W` })), { top, base: 92, tall: 70 });
  const most = hours.indexOf(Math.max(...hours));
  const drawn = hours.length ? `<h3>${view.text("always_hours")}</h3>${chart("0 0 400 114", view.say("always_hours"), `${scale(top, (v) => 92 - (v / top) * 70, (v) => String(v))}${bars.map((b) => `<path d="${b.d}" class="barfill" data-tip="${esc(b.tip)}"/>`).join("")}<path d="M40 92H392" class="axis"/><text x="${bars[most].x}" y="${bars[most].y}" text-anchor="middle" class="ink b">${hours[most]} W</text>${hourTicks(110)}`)}${view.note("always_note")}` : "";
  return card(view.say("use_title"), `<div>${rowsOf(rows)}</div>${drawn}`);
}

const hourTicks = (y) => [0, 6, 12, 18, 24].map((h) => `<text x="${r1(40 + (h / 24) * 352)}" y="${y}" text-anchor="middle" class="soft">${String(h % 24).padStart(2, "0")}</text>`).join("");

/* What a usual week buys, a row for each weekday and a cell for each hour. */
function heatCard(view) {
  const { voice } = view, week = view.of("unit_cost").week, title = view.say("heat_title");
  if (!week) return "";
  const cells = week.flatMap((row, day) => row.map((v, hour) => ({ v, day, hour }))), top = Math.max(...cells.map((cell) => cell.v));
  if (top <= 0) return "";
  const name = (day, form) => new Intl.DateTimeFormat(voice.lang, { weekday: form, timeZone: "UTC" }).format(Date.UTC(2024, 0, 1 + day)); // a Monday
  const clock = (hour) => view.clockAt(hour * 60), worst = cells.reduce((a, b) => (b.v > a.v ? b : a));
  const level = (v) => (v <= 0 ? 0 : Math.max(1, Math.ceil((v / top) * 4 - 1e-9)));
  const rows = week.map((row, day) => `<div class="heat"><span class="soft">${esc(name(day, "short"))}</span>${row.map((v, hour) => `<i class="h${level(v)}" data-tip="${view.text("heat_cell", { weekday: name(day, "long"), from: clock(hour), to: clock(hour + 1), amount: voice.money(v) })}"></i>`).join("")}</div>`).join("");
  const note = view.say("heat_note", { amount: voice.money(sum(cells.map((cell) => cell.v))), weekday: name(worst.day, "long"), time: clock(worst.hour), top: voice.money(worst.v) });
  return card(title, `<div class="read" tabindex="0" role="group" aria-label="${esc(title)}"><div role="img" aria-label="${esc(note)}" class="heats">${rows}<div class="heat axis6"><span></span>${["00", "06", "12", "18"].map((h) => `<span class="soft">${h}</span>`).join("")}</div></div></div><div class="keys">${[1, 2, 3, 4].map((step) => `<span><i class="h${step}"></i>${view.text("heat_up", { amount: voice.money((top * step) / 4) })}</span>`).join("")}</div><p class="note">${esc(note)}</p>`);
}

/* ---- Bills ---- */

/* The bill that is open: null for the one that is running. */
const openBill = (view) => (view.card.bill === null ? null : view.bills.find((bill) => bill.end === view.card.bill) ?? null);

function stepper(view) {
  if (!view.bills.length) return "";
  const open = openBill(view), i = open ? view.bills.indexOf(open) : view.bills.length;
  const step = (to, label, icon) => `<button type="button" class="step" data-do="step" data-v="${to === "end" ? "older" : "newer"}" data-to="${esc(label.to ?? "")}" ${label.off ? "disabled" : ""} aria-label="${view.text(label.key)}">${icon}</button>`;
  return `<span class="steps">${step("end", { key: "bill_before", off: i === 0, to: view.bills[i - 1]?.end }, BACK)}${step("next", { key: "bill_next", off: !open, to: view.bills[i + 1]?.end }, CHEVRON)}</span>`;
}

function linesCard(view) {
  const open = openBill(view);
  return open ? oldBillCard(view, open) : thisBillCard(view);
}

function thisBillCard(view) {
  const { st, voice } = view, so = view.value("bill_so_far"), a = view.of("bill_so_far");
  if (so === null) return card(view.say("this_bill"), view.note(view.tile.dynamic ? "bill_feed" : "bill_wait"), { aside: stepper(view) });
  const money = (v) => (v === null || v === undefined ? "–" : voice.money(v)), rows = (a.rows || []).filter((row) => row.total || [row.paid, row.projected, row.last].some((v) => v && !near(v))).map((row) => [view.line(row.line), money(row.paid), money(row.projected), money(row.last)]), foot = rows.pop();
  if (foot) foot[0] = view.say("total");
  const heads = [view.say("line"), view.say("so_far_label"), view.say("heading_head"), view.say("last_head")];
  const seen = view.st.last !== null, ahead = st.heading !== null, keep = (row) => row.filter((_, i) => (i !== 2 || ahead) && (i !== 3 || seen));
  const plans = (a.plans || []).length > 1 ? `<h3>${view.text("two_plans")}</h3>${rowsOf(a.plans.map((plan) => [plan.plan, view.say("plan_days", { n: plan.days }), voice.money(plan.paid)]))}` : "";
  return card(view.say("this_lines"), `${billBars(st, so)}${billNote(st)}${foot ? table(view.say("this_lines"), keep(heads), rows.map(keep), keep(foot)) : ""}${waitNote(view, a.half_hours_waiting)}${tierNote(view)}${plans}${esc(savedNote(st, view.hass)) && `<p class="note">${esc(savedNote(st, view.hass))}</p>`}`, { aside: stepper(view) });
}

/* Energy whose price is not published yet is in no total, so the bill says how much waits. */
const waitNote = (view, count) => (count > 0 ? `<p class="note warn">${view.text("bill_waiting", { n: count })}</p>` : "");

const partNote = (view, bill) => (bill.whole ? "" : `<p class="note warn">${view.text("part_note", { share: `${Math.round(bill.coverage * 100)}%` })}</p>`);

function oldBillCard(view, bill) {
  const { voice } = view, before = view.bills[view.bills.indexOf(bill) - 1] ?? null, was = Object.fromEntries((before?.lines ?? []).map((line) => [line.line, line.paid]));
  const used = (line) => (line.kwh !== null ? voice.amount(line.kwh, view.unit) : line.days !== null ? view.say("days", { n: line.days }) : "");
  const names = new Set(bill.lines.map((line) => line.line)), gone = (before?.lines ?? []).filter((line) => !names.has(line.line));
  const all = [...bill.lines, ...gone.map((line) => ({ line: line.line, paid: 0, kwh: null, days: null }))];
  const heads = [view.say("line"), view.say("used_head"), view.say("cost"), before && view.say("bill_to_head", { day: voice.day(before.end) })].filter(Boolean);
  const rows = all.filter((line) => !near(line.paid) || !near(was[line.line] ?? 0)).map((line) => [view.line(line.line), used(line), voice.money(line.paid), before && voice.money(was[line.line] ?? 0)].filter((cell) => cell !== null));
  const gap = before && before.whole && bill.whole ? bill.total - before.total : null;
  const day = `${view.say("days_note", { n: bill.days, amount: voice.money(bill.total / Math.max(bill.days, 1)) })} ${!before ? view.say("first_held") : gap === null || near(gap) ? "" : view.say(gap > 0 ? "more_than" : "less_than", { amount: voice.money(Math.abs(gap)) })}`;
  const plan = bill.plan && bill.plan !== view.tile.title ? view.note("plan_then", { plan: bill.plan }) : "";
  return card(view.say("bill_for", { span: view.span(bill.start, bill.end) }), `<p class="note">${esc(day)}</p>${partNote(view, bill)}${waitNote(view, bill.waiting)}${table(view.say("bill_for", { span: view.span(bill.start, bill.end) }), heads, rows, [view.say("total"), voice.amount(bill.kwh, view.unit), voice.money(bill.total), before && voice.money(before.total)].filter((cell) => cell !== null))}${bill.price_changed ? view.note("changed_note") : ""}${plan}`, { aside: stepper(view) });
}

/* Up from the line is what each day cost, down from it what selling paid that day. */
function daysCard(view) {
  const { voice, st } = view, open = openBill(view), a = view.of("bill_so_far"), now = view.board?.this_bill;
  const title = open ? view.say("day_title_old", { span: view.span(open.start, open.end) }) : view.say("day_title");
  const days = open ? boards.daysOf(view.hass, view.tile.key, open.end) : now?.days;
  if (!days) return open || !view.board ? card(title, view.note("days_read")) : "";
  if (!days.length) return card(title, view.note("no_days"));
  const first = open ? open.start : a.period_start ?? days[0].date, count = open ? Math.round((dateMs(open.end) - dateMs(open.start)) / DAY) + 1 : a.days_in_period ?? days.length;
  const byDate = Object.fromEntries(days.map((day) => [day.date, day])), left = count - Math.round((dateMs(days.at(-1).date) - dateMs(first)) / DAY) - 1;
  const so = view.value("bill_so_far"), pace = !open && st.heading !== null && so !== null && left > 0 ? (st.heading - so + (now.sold_heading ?? now.sold) - now.sold) / left : 0;
  const list = Array.from({ length: count }, (_, i) => {
    const date = new Date(dateMs(first) + i * DAY).toISOString().slice(0, 10), day = byDate[date], ahead = !open && date > days.at(-1).date;
    const cost = day ? day.total + day.sold : ahead ? Math.max(pace, 0) : 0;
    return { date, ahead, sold: day?.sold ?? 0, v: cost, tip: `${view.say("day_cost", { day: voice.day(date), amount: voice.money(cost) })}${day?.sold > 0 ? view.say("day_sold", { amount: voice.money(day.sold) }) : ""}${ahead ? view.say("day_pace") : ""}` };
  });
  const before = open ? view.bills[view.bills.indexOf(open) - 1] : view.bills.at(-1), usual = before?.whole ? (before.total + before.sold) / before.days : null;
  const top = Math.max(0.01, usual ?? 0, ...list.map((day) => day.v)), up = columns(list, { top, base: 122, tall: 84, r: 2 }), done = up.filter((day) => !day.ahead), most = done.reduce((m, day) => (day.v > m.v ? day : m));
  const depth = Math.max(...list.map((day) => day.sold)), low = Math.min((depth / top) * 84, 40), floor = 122 + (depth > 0 ? low : 0);
  const down = up.map((day) => (day.sold > 0 ? `<path d="M${day.a} 123h${day.w}v${r1(Math.max((day.sold / depth) * low, 1.5))}h-${day.w}Z" fill="var(--utt-earn)" data-tip="${esc(day.tip)}"/>` : "")).join("");
  const line = usual === null ? "" : `<path d="M40 ${r1(122 - (usual / top) * 84)}H392" class="usual"/><path d="M40 8H62" class="usual"/><text x="68" y="12" class="ink">${view.text(before.sold > 0.005 ? "day_line" : "day_line_plain", { name: open ? view.say("bill_to_head", { day: voice.day(before.end) }) : view.say("last_bill"), amount: voice.money(usual) })}</text>`;
  const sold = open ? open.sold : now.sold;
  const note = [sold > 0.005 ? view.say("day_both", { amount: voice.money(sold) }) : view.say("day_blue"), view.say("day_most", { day: voice.day(most.date), amount: voice.money(most.v) }), !open && left > 0 && pace > 0 ? view.say("day_ahead") : ""].filter(Boolean).join(" ");
  const bars = up.map((day) => `<path d="${day.d}" class="${day.ahead ? "palefill" : "barfill"}" data-tip="${esc(day.tip)}"/>`).join("");
  return card(title, `${chart(`0 0 400 ${r1(floor + 24)}`, note, `${scale(top, (v) => 122 - (v / top) * 84, moneyScale(voice))}${bars}${down}${line}<text x="${Math.min(Math.max(most.x, 60), 372)}" y="${most.y}" text-anchor="middle" class="ink b">${esc(voice.money(most.v))}</text><path d="M40 122.5H392" class="axis"/><text x="40" y="${r1(floor + 18)}" class="soft">${esc(voice.day(first))}</text><text x="392" y="${r1(floor + 18)}" text-anchor="end" class="soft">${esc(voice.day(list.at(-1).date))}</text>`)}<p class="note">${esc(note)}</p>`);
}

/* Each bill as a stack: what was paid, what selling paid, and what the home's own energy saved.
   The top is the bill with every kWh bought from the grid. A bill in credit starts below the line,
   as selling paid for more than the energy bought. */
function stackCard(view) {
  const { voice, st } = view, open = openBill(view), now = view.board?.this_bill;
  if (!view.board || (!view.bills.length && st.heading === null)) return "";
  const at = open ? view.bills.indexOf(open) : view.bills.length, from = Math.max(0, Math.min(at, view.bills.length - BARS)), shown = view.bills.slice(from, from + BARS);
  const parts = shown.map((bill) => ({ id: bill.end, name: voice.day(bill.end), paid: bill.total, sold: bill.sold, without: bill.without, tip: view.say("show_bill", { span: view.span(bill.start, bill.end), amount: voice.money(bill.total) }) }));
  if (st.heading !== null) parts.push({ id: "", now: true, name: view.say("now"), paid: st.heading, sold: now?.sold_heading ?? 0, without: now?.without_heading ?? null, tip: view.say("show_now") });
  for (const part of parts) part.own = part.without === null ? 0 : Math.max(part.without - part.paid - part.sold, 0);
  const top = Math.max(0.01, ...parts.map((part) => Math.max(part.paid + part.sold + part.own, 0))), low = Math.min(0, ...parts.map((part) => part.paid));
  const tall = 156, base = 22 + (tall * top) / (top - low), end = base + (tall * -low) / (top - low) + (low < 0 ? 16 : 0), y = (v) => base - (v / (top - low)) * tall;
  const step = 352 / parts.length, w = Math.min(step - 10, 44), chosen = open ? parts.find((part) => part.id === open.end) : parts.find((part) => part.now);
  const anySold = parts.some((part) => part.sold > 0.005), anyOwn = parts.some((part) => part.own > 0.005);
  const bars = parts.map((part, i) => {
    const x = 40 + i * step + (step - w) / 2, mid = r1(x + w / 2), on = part === chosen, sold = part.paid + part.sold, all = sold + part.own;
    const box = (a, b, cls) => (b - a > 0.005 ? `<path d="M${r1(x)} ${r1(y(b))}h${r1(w)}V${r1(y(a))}h-${r1(w)}Z" class="${cls}"/>` : "");
    const words = (value, at, cls) => `<text x="${mid}" y="${r1(at)}" text-anchor="middle" class="${cls}${on ? " strong" : ""}">${esc(voice.money(value, 0))}</text>`;
    const inside = part.paid > 0 && y(0) - y(part.paid) >= 24, credit = part.paid < 0;
    const paid = credit ? words(part.paid, y(part.paid) + 14, "ink") : inside ? words(part.paid, y(part.paid) + 17, on && !part.now ? "oninkt" : "ink") : part.own <= 0.005 ? words(part.paid, y(all) - 6, "ink") : "";
    return `${box(sold, all, "own")}${box(0, part.paid, part.now ? "coming" : on ? "barfill" : "palefill")}${box(part.paid, sold, "sold")}${part.own > 0.005 ? words(part.without, y(all) - 6, "soft") : ""}${paid}<text x="${mid}" y="${r1(end + 18)}" text-anchor="middle" class="soft${on ? " strong" : ""}">${esc(part.name)}</text>`;
  }).join("");
  const split = (part) => [part.name, `${view.say(part.now ? "heading" : "you_paid")}: ${voice.money(part.paid)}`, part.sold > 0.005 && `${view.say("selling_paid")}: ${voice.money(part.sold)}`, part.own > 0.005 && `${view.say(view.kit("saved_by", "saved_by_solar"))}: ${voice.money(part.own)}`].filter(Boolean).join("\n");
  const picks = parts.length < 2 ? "" : `<div class="picks" style="grid-template-columns:repeat(${parts.length},minmax(0,1fr))">${parts.map((part) => `<button type="button" data-do="bill" data-v="${esc(part.id)}" aria-pressed="${part === chosen}" aria-label="${esc(part.tip)}" data-tip="${esc(split(part))}"></button>`).join("")}</div>`;
  const keys = anySold || anyOwn ? `<div class="keys">${[["barfill", "you_paid", true], ["sold", "selling_paid", anySold], ["own", view.kit("saved_by", "saved_by_solar"), anyOwn]].filter((key) => key[2]).map(([cls, key]) => `<span><svg width="14" height="14" aria-hidden="true"><path d="M1 1h12v12H1z" class="${cls}"/></svg>${view.text(key)}</span>`).join("")}</div>` : "";
  const values = chosen && chosen.without !== null && chosen.without - chosen.paid > 0.005 ? { without: voice.money(chosen.without), paid: voice.money(chosen.paid), credit: voice.money(Math.abs(chosen.paid)), own: voice.money(chosen.own), sold: voice.money(chosen.sold) } : null;
  const notes = [values && view.say(chosen.now ? "stack_now" : chosen.paid < 0 ? "stack_credit" : "stack_old", values), view.bills.length ? (open ? "" : view.say("stack_tap")) : view.say("one_bill")].filter(Boolean).join(" ");
  return card(view.say("bills_title"), `${keys}<div class="stack read" data-read="bills">${chart(`0 0 400 ${r1(end + 24)}`, view.say("bills_title"), `${bars}<path d="M40 ${r1(base)}H392" class="axis"/>`)}${picks}</div>${notes ? `<p class="note">${esc(notes)}</p>` : ""}`);
}

/* ---- Plan ---- */

function rangeOf(view) {
  const found = view.board?.comparison;
  return found?.ranges.find((range) => range.bills === found.over) ?? null;
}

/* The followed plan and the one to set it against: the cheapest, or the next when yours is it. */
function rivals(range) {
  const mine = range.plans.find((plan) => plan.yours) ?? { bill: 0 }, others = range.plans.filter((plan) => !plan.yours);
  return { mine, other: others[0] ?? { name: null, bill: mine.bill } };
}

const spanWords = (view, bills) => view.say(bills === 1 ? "span_1" : "span_n", { n: bills });

function rangeButtons(view) {
  const found = view.board.comparison, most = 12 / found.months, held = found.ranges.map((range) => range.bills);
  const shown = [...new Set([...RANGES.filter((n) => n <= most), ...held])].sort((a, b) => a - b);
  const label = (n) => (n === 1 ? view.say("over_1") : n * found.months === 12 ? view.say("over_year") : view.say("over_n", { n }));
  return `<div role="group" aria-label="${view.text("compare_over")}" class="overs">${shown.map((n) => `<button type="button" data-do="over" data-v="${n}" aria-pressed="${n === found.over}" ${held.includes(n) && found.select ? "" : "disabled"}>${esc(label(n))}</button>`).join("")}</div>`;
}

function rangeNote(view) {
  const { ranges, longest, months } = view.board.comparison, best = (range) => range.cheapest ?? view.say("your_plan"), first = best(ranges[0]), last = best(ranges.at(-1));
  const flips = ranges.length < 2 ? "" : first === last && ranges.every((range) => best(range) === first) ? view.say("same_best") : first === last ? "" : view.say("flips", { first, last, n: longest });
  return [flips, longest * months < 12 ? view.say("more_later") : "", view.say("range_needs")].filter(Boolean).join(" ");
}

function ranksCard(view) {
  const { voice } = view, range = rangeOf(view);
  if (!range) return view.board && view.st.known && view.tile.service !== "water" && view.tile.service !== "custom" ? card(view.say("ranks_title"), view.note("no_ranks")) : "";
  const { mine } = rivals(range), top = Math.max(0.01, ...range.plans.map((plan) => plan.bill));
  const rows = range.plans.map((plan) => {
    const gap = plan.bill - mine.bill, name = plan.yours ? view.say("your_plan_named", { plan: view.tile.title }) : plan.name;
    return `<div class="rank${plan.yours ? " yours" : ""}"><div class="row"><span>${plan.rank}. ${esc(name)}</span><span class="v">${esc(voice.money(plan.bill))}<span class="gap${gap < 0 ? " good" : " soft"}">${plan.yours ? "" : esc(view.signed(gap))}</span></span></div><div class="track thin"><i class="${plan.yours ? "bar" : "pale"}" style="width:${r1((Math.max(plan.bill, 0) / top) * 100)}%"></i></div></div>`;
  }).join("");
  const title = range.bills === 1 ? view.say("ranks_title") : view.say("ranks_title_n", { n: range.bills });
  return card(title, `<span id="ranks"></span>${rangeButtons(view)}${range.summary ? `<p class="note">${esc(range.summary)}</p>` : ""}<div class="ranks">${rows}</div><p class="note">${esc(rangeNote(view))}</p>${view.note("ranks_note")}`);
}

function switchCard(view) {
  const { voice } = view, range = rangeOf(view);
  if (!range) return "";
  const { other } = rivals(range), mine = range.lines["Your plan"], theirs = range.lines[other.name];
  if (!mine || !theirs) return "";
  const paid = (list) => Object.fromEntries(list.map((line) => [line.line, line.paid])), a = paid(mine), b = paid(theirs), money = (v) => (v === undefined ? "–" : voice.money(v));
  const rows = [...new Set([...Object.keys(a), ...Object.keys(b)])].filter((name) => !near(a[name] ?? 0) || !near(b[name] ?? 0)).map((name) => [view.line(name), money(a[name]), money(b[name]), view.signed((b[name] ?? 0) - (a[name] ?? 0))]);
  const total = [sum(Object.values(a)), sum(Object.values(b))], over = spanWords(view, range.bills), words = view.say("switch_note", { span: over.charAt(0).toUpperCase() + over.slice(1), plan: other.name });
  return card(view.say("switch_title"), `<p class="note">${esc(words)}</p>${table(words, [view.say("line"), view.say("yours_head"), view.say("other_head"), view.say("change")], rows, [view.say("total"), voice.money(total[0]), voice.money(total[1]), view.signed(total[1] - total[0])])}`);
}

function waysCard(view) {
  const { voice } = view, a = view.of("possible_saving"), ways = a.ways;
  if (!view.entity("possible_saving")) return "";
  if (!ways) return card(view.say("ways_title"), view.note("later_week"));
  if (!ways.length) return !view.st.electricity ? "" : card(view.say("ways_title"), view.note("ways_none", { n: a.days }));
  const values = {
    battery_empty: (way) => ({ time: view.clockAt(way.stops_at ?? 0), days: way.days, of: way.of_days, kwh: voice.number(way.short_kwh ?? 0) }), always_on: (way) => ({ watts: way.watts, per: way.per_watts }), move_load: (way) => ({ dear: voice.number(way.dear_kwh), moved: voice.number(way.moved_kwh) }),
  };
  const rows = ways.filter((way) => values[way.kind]).map((way) => `<div class="way"><span><b>${view.text(`way_${way.kind}`)}</b><span class="soft">${view.text(`way_${way.kind}_note`, values[way.kind](way))}${way.filled_days === undefined ? "" : ` ${view.text("way_filled", { n: way.filled_days })}`}</span></span><span class="v good"><b>${esc(voice.money(way.amount))}</b><span class="soft">${view.text("a_month")}</span></span></div>`).join("");
  return card(view.say("ways_title"), `<div>${rows}</div>${view.note("ways_sum", { amount: voice.money(sum(ways.map((way) => way.amount))), n: a.days })}`);
}

/* The meters not chosen yet, folded away, with the sensors that may fit each. */
function unsetCard(view) {
  const unset = view.board?.unset ?? [];
  if (!unset.length) return "";
  const rows = unset.map((row) => `<li>${view.text(`unset_${row.meter}`)} <span class="soft">${row.candidates.length ? view.text("unset_fits", { sensors: row.candidates.join(", ") }) : view.text("unset_none")}</span></li>`).join("");
  return `<details class="card fold" data-key="unset"><summary>${view.text("unset_title")}</summary><p class="note">${view.text("unset_intro")}</p><ul>${rows}</ul><button type="button" class="more" data-do="settings"><span>${view.text("open_settings")}</span>${CHEVRON}</button></details>`;
}

const grid = (...cards) => `<div class="grid">${cards.filter(Boolean).join("")}</div>`;
const loose = (...cards) => grid(...cards).replace('class="grid"', 'class="grid loose"');
const stackOf = (...cards) => { const kept = cards.filter(Boolean); return kept.length ? `<div class="col">${kept.join("")}</div>` : ""; };

const DRAW = {
  overview: (view) => grid(priceCard(view, false), todayCard(view), billSoFarCard(view), estimateCard(view), bestCard(view, 3, true)) + unsetCard(view),
  prices: (view) => grid(priceCard(view, true), bestCard(view, 5, false), ratesCard(view), changesCard(view)),
  home: (view) => grid(savedCard(view), sourcesCard(view), savedDaysCard(view), useCard(view), todayCard(view, false), heatCard(view)) + unsetCard(view),
  bills: (view) => loose(linesCard(view), stackOf(daysCard(view), stackCard(view))),
  plan: (view) => loose(stackOf(ranksCard(view), waysCard(view)), switchCard(view)),
  // Gas, water and a utility of your own have one meter, so everything fits one page.
  one: (view) => loose(...(view.st.known
    ? [linesCard(view), stackOf(view.st.hours.some((v) => v !== null) ? todayCard(view, false) : "", daysCard(view), stackCard(view)), stackOf(ranksCard(view), waysCard(view)), switchCard(view)]
    : [estimateCard(view)]), ratesCard(view), changesCard(view)),
};

const CSS = `
:host{display:block;color:var(--primary-text-color,#16202b);--utt-cost:#d9583a;--utt-earn:#12806b;--utt-bar:#2f78ad;--utt-pale:#bcd6e8;--utt-good:#0b7a55;--utt-soft:var(--secondary-text-color,#55616e);--utt-line:var(--divider-color,#dfe4e9);--utt-track:var(--secondary-background-color,#edf1f4);--utt-card:var(--ha-card-background,var(--card-background-color,#fff));--h1:#fbe3dc;--h2:#f3ac98;--h3:#d9583a;--h4:#8c2c15}
:host(.dark){--utt-cost:#ff8a6b;--utt-earn:#4fdcc0;--utt-bar:#5b9fd4;--utt-pale:#34506a;--utt-good:#4fdcc0;--h1:#3a2b2b;--h2:#7d4538;--h3:#d06a50;--h4:#ffb29c}
*{box-sizing:border-box}
.wrap{max-width:1200px;margin:0 auto;padding:16px 24px 32px;display:flex;flex-direction:column;gap:16px;font-size:16px;line-height:22px;font-variant-numeric:tabular-nums}
button{font:inherit;color:inherit;cursor:pointer}button:disabled{cursor:default}
button:focus-visible,summary:focus-visible,input:focus-visible{outline:3px solid #2f8fd6;outline-offset:2px}
.banner{border-radius:16px;overflow:hidden;background:${NAVY};color:#fff}
.view{position:relative;overflow:hidden}
.pic{position:absolute;left:0;top:0;display:block}.pic.old{filter:grayscale(1) brightness(.92)}
.words{position:absolute;left:28px;top:14px;right:8px;display:flex;flex-direction:column;gap:2px;align-items:flex-start}
.lead{margin:0;font-size:19px;line-height:24px;font-weight:600}
.big{font-weight:700;font-size:50px;line-height:1.05;white-space:nowrap;letter-spacing:-.01em}
.unit{font-size:22px;font-weight:600;margin-left:8px;letter-spacing:0}
.flowrow{display:flex;align-items:center;gap:6px;font-size:17px;line-height:26px;font-weight:600}
.until{font-size:16px;line-height:22px;color:#c9dbe6}
.pill{display:inline-block;margin-right:8px;padding:0 8px;border-radius:10px;font-weight:700;color:${NAVY}}
.tag{position:absolute;padding:0 8px;border-radius:10px;background:rgba(7,20,38,.78);font-size:14px;line-height:20px;font-weight:700;white-space:nowrap}
.foot{display:flex;flex-wrap:wrap;align-items:center;gap:4px 48px;padding:6px 28px;min-height:56px;border-top:1px solid rgba(255,255,255,.14)}
.stats{display:flex;gap:4px 48px}
.stat .l{display:block;font-size:15px;line-height:18px;color:#b9cbd9}.stat .v{display:block;text-align:left;font-size:21px;line-height:26px;font-weight:700}
.replay{display:flex;align-items:center;gap:10px;flex:1 1 300px;min-width:0;font-size:15px}
.replay button{width:44px;height:44px;flex:none;border:0;border-radius:22px;background:transparent;color:#fff;display:grid;place-items:center}
.replay input{appearance:none;-webkit-appearance:none;flex:1;min-width:0;height:44px;margin:0;cursor:pointer;background:linear-gradient(rgba(255,255,255,.32),rgba(255,255,255,.32)) center/100% 6px no-repeat}
.replay input::-webkit-slider-thumb{-webkit-appearance:none;width:20px;height:20px;border-radius:10px;background:#fff;border:0}
.replay input::-moz-range-thumb{width:20px;height:20px;border-radius:10px;background:#fff;border:0}
nav{display:flex;gap:8px}
nav button,.overs button{flex:1 1 auto;min-height:44px;padding:0 16px;border:1px solid var(--utt-line);border-radius:10px;background:var(--utt-card);font-weight:600;white-space:nowrap}
nav button[aria-current=page],.overs button[aria-pressed=true]{border-color:transparent;background:var(--primary-text-color,#16202b);color:var(--utt-card);font-weight:700}
.overs{display:flex;flex-wrap:wrap;gap:6px}.overs button{padding:0 6px;font-size:15px}.overs button:disabled{border-style:dashed;color:var(--utt-soft)}
.needs{display:flex;align-items:center;gap:12px;width:100%;min-height:52px;padding:8px 14px;border:1px solid #e0a526;border-radius:12px;background:var(--utt-card);text-align:left}.needs svg{flex:none}.needs span{flex:1}
.needs:hover,.more:hover,.step:hover:enabled,nav button:hover:not([aria-current]){background:rgba(127,140,155,.14)}
.grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(440px,100%),1fr));gap:16px;align-items:stretch}.grid.loose{align-items:start}
#ranks{display:none}.col{display:flex;flex-direction:column;gap:16px;min-width:0}
.card{display:flex;flex-direction:column;gap:14px;min-width:0;padding:18px 20px 20px;border:1px solid var(--utt-line);border-radius:12px;background:var(--utt-card)}
.top{display:flex;justify-content:space-between;align-items:center;gap:12px}
h2{margin:0;font-size:20px;line-height:26px;font-weight:700}h3{margin:0;font-size:16px;line-height:22px;font-weight:700}
.aside{white-space:nowrap}
.more{display:flex;justify-content:space-between;align-items:center;gap:12px;min-height:48px;margin-top:auto;padding:8px 14px;line-height:1.3;border:1px solid var(--utt-line);border-radius:10px;background:transparent;font-weight:600;text-align:left}
.row{display:flex;justify-content:space-between;align-items:baseline;gap:12px;padding:4px 0}.row .v,.row b.v{white-space:nowrap;text-align:right}
.card>.row+.row{margin-top:-10px}.job>span:first-child{white-space:nowrap}.job .v{white-space:normal}.phone .job{flex-direction:column;gap:0}.phone .job .v{text-align:left}
.row.total{padding-top:10px;border-top:1px solid var(--utt-line);font-size:18px}
.soft{color:var(--utt-soft)}.good{color:var(--utt-good)}.strong{font-weight:700}
.note{margin:0;color:var(--utt-soft);line-height:23px}.note.warn{color:inherit;padding:8px 12px;border-left:3px solid #e0a526;background:var(--utt-track);border-radius:4px}
.src{display:flex;gap:4px}.src i{display:block;height:12px;min-width:6px;border-radius:6px}.src.tall i{height:22px;border-radius:5px}
.srcwords,.keys{display:flex;flex-wrap:wrap;gap:4px 16px;font-size:15px;line-height:20px;color:var(--utt-soft)}.srcwords i,.dot{display:inline-block;width:12px;height:12px;margin-right:8px;border-radius:6px}
.keys span{display:inline-flex;align-items:center;gap:7px}.keys i{width:16px;height:16px;border-radius:3px}
.chart{display:block;overflow:visible;font-size:12px;font-variant-numeric:tabular-nums}
.chart .ink{fill:var(--primary-text-color,#16202b)}.chart .b{font-weight:700;paint-order:stroke;stroke:var(--utt-card);stroke-width:4px;stroke-linejoin:round}.chart .soft{fill:var(--utt-soft)}.chart .oninkt{fill:#fff}:host(.dark) .chart .oninkt{fill:#0a1a2c}
.chart .line{stroke:var(--utt-line);stroke-width:1;fill:none}.chart .dash{stroke-dasharray:3 4}.chart .axis{stroke:var(--utt-soft);stroke-width:1;fill:none}.chart .usual{stroke:var(--primary-text-color,#16202b);stroke-width:1.5;stroke-dasharray:4 3;fill:none}
.chart .now{stroke:var(--primary-text-color,#16202b);stroke-width:1.5}.chart .dot{fill:var(--utt-card);stroke:var(--primary-text-color,#16202b);stroke-width:2.5}
.barfill{fill:var(--utt-bar)}.palefill{fill:var(--utt-pale)}.sold{fill:var(--utt-earn)}.earnpale{fill:var(--utt-earn);fill-opacity:.4}.worst{fill:#e0a526}.own{fill:var(--utt-track);stroke:var(--utt-soft);stroke-width:1}.coming{fill:none;stroke:var(--utt-bar);stroke-width:1.5;stroke-dasharray:4 4}
.bars{display:flex;flex-direction:column;gap:4px}.track{position:relative;height:16px;border-radius:8px;background:var(--utt-track);overflow:hidden}.track.thin{height:8px;border-radius:4px}.track i{position:absolute;left:0;top:0;bottom:0;border-radius:inherit}.track .bar{background:var(--utt-bar)}.track .pale{background:var(--utt-pale)}
.falls{display:flex;flex-direction:column;gap:10px}.fall{display:grid;grid-template-columns:minmax(90px,auto) 1fr 84px;gap:10px;align-items:center}.fall .v{text-align:right;white-space:nowrap}.falls .fall>span:first-child{width:112px}.lane{position:relative;height:22px}.lane i{position:absolute;top:0;bottom:0;border-radius:5px}
.heats{display:flex;flex-direction:column;gap:3px;font-size:14px;line-height:18px}.heat{display:grid;grid-template-columns:38px repeat(24,minmax(0,1fr));gap:2px;align-items:center}.heat.axis6{grid-template-columns:38px repeat(4,1fr)}.heat i{aspect-ratio:1/1.5;border-radius:3px}
.h0{background:var(--utt-track)}.h1{background:var(--h1)}.h2{background:var(--h2)}.h3{background:var(--h3)}.h4{background:var(--h4)}
table{width:100%;border-collapse:separate;border-spacing:0;line-height:21px}
th,td{padding:9px 0 9px 8px;text-align:right;vertical-align:baseline;border-top:1px solid var(--utt-line)}th:first-child{text-align:left;padding-left:0;font-weight:500}thead th{border-top:0;padding-top:0;font-weight:500;color:var(--utt-soft)}
tfoot th:first-child,tfoot td{font-weight:700;border-top:2px solid var(--utt-soft)}td:last-child{white-space:nowrap}
.steps{display:flex;gap:6px}.step{width:44px;height:44px;flex:none;border:1px solid var(--utt-line);border-radius:10px;background:transparent;display:grid;place-items:center}.step:disabled{opacity:.35}
.stack{position:relative}.picks{position:absolute;left:10%;right:2%;top:0;bottom:0;display:grid}.picks button{border:0;border-radius:6px;background:transparent;padding:0}.picks button[aria-pressed=true]{background:rgba(127,140,155,.16)}
.ranks{display:flex;flex-direction:column;gap:12px}.rank .row{padding:0 0 5px}.yours{font-weight:700}.gap{display:inline-block;min-width:72px;margin-left:8px;font-weight:600}
.way{display:flex;justify-content:space-between;gap:16px;padding:11px 0;border-top:1px solid var(--utt-line)}.way .soft{display:block;font-weight:500}.way .v{text-align:right;white-space:nowrap}
details summary{min-height:44px;display:flex;align-items:center;gap:8px;font-weight:600;cursor:pointer}details summary::before{content:"▸";color:var(--utt-soft)}details[open] summary::before{content:"▾"}.fold ul{margin:0;padding-left:20px;display:flex;flex-direction:column;gap:8px;overflow-wrap:anywhere}.fold{gap:0}.fold[open]{gap:12px}.fold{padding:8px 20px}
.plain{padding:40px 24px;text-align:center;color:var(--utt-soft)}
.phone .wrap{padding:0 0 28px}.phone .banner{border-radius:0}.phone .wrap>.body{padding:0 16px}.body{display:flex;flex-direction:column;gap:16px}
.phone .words{left:20px;top:12px}.phone .lead{font-size:17px;line-height:22px}.phone .big{font-size:42px}.phone .unit{font-size:18px}.phone .flowrow{font-size:16px;line-height:23px;max-width:74%}.phone .until{font-size:15px}
.phone .foot{gap:4px 8px;padding:6px 20px}.phone .stats{flex:1 1 100%;gap:8px}.phone .stat{flex:1 1 0}.phone .stat .l{font-size:13.5px}.phone .stat .v{font-size:19px;line-height:24px}
.phone nav{gap:5px}.phone nav button{padding:0 4px;font-size:15px}.phone .card{padding:16px 16px 18px}.phone .chart{font-size:14.5px}.phone table{font-size:15px}.phone .falls .fall>span:first-child{width:96px}
.flow{animation:flow 1.6s linear infinite}.flow.out{animation-direction:reverse}
@keyframes flow{to{stroke-dashoffset:-10}}
@media (prefers-reduced-motion:reduce){.flow{animation:none}}${READ_CSS}`;

class TariffDashboard extends HTMLElement {
  constructor() {
    super();
    Object.assign(this, { bill: null, at: null, playing: null, page: null, folds: new Set() });
  }

  static getStubConfig() { return { tariff: "electricity" }; }

  setConfig(config) {
    if (config.page && !PAGES.includes(config.page)) throw new Error(`page is ${PAGES.join(", ")}`);
    this.config = { tariff: "electricity", page: "overview", ...config };
    this.page = this.pageAsked();
    this.draw();
  }

  /* The page in the address, so that a link, a reload and the back button all land on it. */
  pageAsked() {
    const asked = location.hash.slice(1);
    return PAGES.includes(asked) ? asked : this.config?.page ?? "overview";
  }

  set hass(hass) {
    const before = this._hass, tile = this.tile();
    this._hass = hass;
    store.refresh(hass);
    if (tile) boards.refresh(hass, tile.key);
    const ids = tile ? [...Object.values(tile.entities), tile.battery_soc, this.select()] : [];
    if (!before || before.themes?.darkMode !== hass.themes?.darkMode || ids.some((id) => id && before.states[id] !== hass.states[id])) this.draw();
  }

  getCardSize() { return 20; }

  connectedCallback() {
    if (!this.shadowRoot) {
      this.attachShadow({ mode: "open" });
      this.shadowRoot.addEventListener("click", (event) => this.clicked(event));
      this.shadowRoot.addEventListener("input", (event) => this.dragged(event));
      this.shadowRoot.addEventListener("toggle", (event) => this.folded(event), true);
      this.read = new Readout(this.shadowRoot);
    }
    this.unwatch = store.watch(() => { const tile = this.tile(); if (tile && this._hass) boards.refresh(this._hass, tile.key); this.draw(); });
    this.moved = () => { const page = this.pageAsked(); if (page !== this.page) { this.page = page; this.draw(); } };
    window.addEventListener("popstate", this.moved);
    window.addEventListener("hashchange", this.moved);
    this.sizes = new ResizeObserver(() => { if (this.clientWidth !== this.width) this.draw(); });
    this.sizes.observe(this);
    this.draw();
  }

  disconnectedCallback() {
    this.unwatch?.();
    this.sizes?.disconnect();
    this.stop();
    window.removeEventListener("popstate", this.moved);
    window.removeEventListener("hashchange", this.moved);
  }

  tile() {
    const wanted = this.config?.tariff;
    return store.tiles?.find((tile) => tile.key === wanted) ?? store.tiles?.find((tile) => tile.service === wanted) ?? null;
  }

  select() { return boards.held[this.tile()?.key]?.comparison?.select ?? null; }

  stop() { clearInterval(this.playing); this.playing = null; }

  open(page) {
    this.stop();
    if (this.tile()?.service !== "electricity") { // everything is on the one page
      this.shadowRoot.querySelector("#ranks")?.closest(".card").scrollIntoView({ block: "start", behavior: "smooth" });
      return;
    }
    Object.assign(this, { page, at: null, bill: null });
    const base = `${location.pathname}${location.search}`;
    history.pushState(history.state, "", page === this.config.page ? base : `${base}#${page}`);
    this.draw();
    this.scrollIntoView({ block: "start" });
  }

  clicked(event) {
    const button = event.target.closest?.("[data-do]");
    if (!button || button.disabled) return;
    const { do: what, v, to } = button.dataset;
    if (what !== "bill") this.read.clear();
    if (what === "page") this.open(v);
    if (what === "settings") go(SETTINGS);
    if (what === "repairs") go(REPAIRS);
    if (what === "bill") { this.bill = v || null; this.draw(); }
    if (what === "step") { this.bill = to || null; this.draw(); }
    if (what === "over") this.compare(Number(v));
    if (what === "play") this.play();
  }

  /* Save how far back plans are compared. The longest range follows the history as it grows. */
  async compare(bills) {
    const found = boards.held[this.tile().key].comparison;
    found.over = bills; // shown at once: the answer brings the same
    this.draw();
    const option = bills === found.longest ? "longest" : String(bills);
    try {
      await this._hass.callService("select", "select_option", { entity_id: found.select, option });
    } catch (err) {
      console.error("Utility Tariffs: could not save the range", err);
    }
    await Promise.all([store.refresh(this._hass, true), boards.refresh(this._hass, this.tile().key, true)]);
  }

  dragged(event) {
    if (event.target.dataset.do !== "slide") return;
    const stops = stopsOf(this._hass), i = Number(event.target.value);
    this.stop();
    this.at = i >= stops.length ? null : stops[i];
    this.draw(true);
  }

  folded(event) {
    const key = event.target.dataset?.key;
    if (key) this.folds[event.target.open ? "add" : "delete"](key);
  }

  play() {
    if (this.playing) { this.stop(); return this.draw(); }
    const stops = stopsOf(this._hass);
    let i = 0;
    this.at = stops[0] ?? null;
    this.playing = setInterval(() => {
      i += 1;
      this.at = i >= stops.length ? null : stops[i];
      if (this.at === null) this.stop();
      this.draw();
    }, 600);
    return this.draw();
  }

  /* The one thing to do, or nothing. */
  needs(view) {
    const line = (text, what, page = "") => `<button type="button" class="needs" data-do="${what}" data-v="${page}">${ICONS.warn}<span><b>${view.text("needs")}</b> ${esc(text)}</span>${CHEVRON}</button>`;
    if (view.st.old) return line(view.say("needs_old"), "repairs");
    if (!view.st.metered) return line(view.say("needs_meter"), "settings");
    return view.tile.cheaper ? line(cheaperText(view.st), "page", "plan") : "";
  }

  draw(keepSlider = false) {
    if (!this.shadowRoot || !this.config) return;
    const hass = this._hass, tile = this.tile(), root = this.shadowRoot;
    this.width = this.clientWidth;
    this.classList.toggle("dark", !!hass?.themes?.darkMode);
    if (!hass || !tile) {
      const words = new Voice(hass, null), key = store.tiles === null ? "loading" : store.tiles.length ? "missing" : "none";
      root.innerHTML = `<style>${CSS}</style><p class="plain">${esc(words.say(key))}</p>`;
      return;
    }
    const back = this.read.keep();
    const st = story(tile, hass, this.at), view = new View(this, tile, st), phone = (this.width || 1200) < 700;
    const pages = !st.electricity ? [] : st.metered ? PAGES : ["overview", "prices"], page = pages.includes(this.page) ? this.page : "overview";
    const stops = page === "overview" && st.known && st.electricity && st.hours.some((v) => v !== null) ? stopsOf(hass) : [], top = banner(view, page, phone ? this.width || 390 : Math.min((this.width || 1200) - 48, 1152), stops.length);
    const needs = page === "overview" ? this.needs(view) : "", body = `${needs}${DRAW[st.electricity ? page : "one"](view)}`;
    if (keepSlider && root.querySelector(".view")) {
      root.querySelector(".view").innerHTML = top.top;
      root.querySelector(".stats").innerHTML = top.stats;
      root.querySelector(".pages").innerHTML = body;
      back();
      return;
    }
    const index = this.at === null ? stops.length : stops.indexOf(this.at);
    const replay = stops.length ? `<div class="replay"><button type="button" data-do="play" aria-label="${view.text(this.playing ? "pause" : "replay")}"><svg width="22" height="22" viewBox="0 0 22 22" aria-hidden="true" fill="currentColor"><path d="${this.playing ? "M6 4h4v14H6zM13 4h4v14h-4z" : "M6 3l12 8-12 8z"}"/></svg></button><span>${esc(st.voice.clock(stops[0] - HOUR))}</span><input type="range" data-do="slide" min="0" max="${stops.length}" step="1" value="${index}" aria-label="${view.text("replay")}" aria-valuetext="${esc(`${st.voice.clock(st.shown)}, ${st.big} ${st.unit}`)}"><span>${view.text("now")}</span></div>` : "";
    const nav = pages.length > 1 ? `<nav aria-label="${view.text("pages")}">${pages.map((key) => `<button type="button" data-do="page" data-v="${key}" ${key === page ? 'aria-current="page"' : ""}>${view.text(phone && key === "home" ? "page_home_short" : `page_${key}`)}</button>`).join("")}</nav>` : "";
    const held = root.activeElement, mark = held?.dataset.do ? `[data-do="${held.dataset.do}"]${held.dataset.v === undefined ? "" : `[data-v="${CSS_.escape(held.dataset.v)}"]`}` : held?.matches?.("summary") ? `[data-key="${held.parentElement.dataset.key}"] > summary` : null;
    root.innerHTML = `<style>${CSS}</style><div class="${phone ? "phone" : ""}"><div class="wrap"><div class="banner"><div class="view" style="height:${top.h}px">${top.top}</div>${top.foot ? `<div class="foot"><div class="stats">${top.stats}</div>${replay}</div>` : ""}</div><div class="body">${nav}<div class="pages body">${body}</div></div></div></div>`;
    for (const key of this.folds) root.querySelector(`details[data-key="${key}"]`)?.setAttribute("open", "");
    if (mark) root.querySelector(mark)?.focus({ preventScroll: true });
    back();
  }
}

/* The dashboard's own settings, opened by Home Assistant from the pencil on the dashboard. */
class DashboardEditor extends HTMLElement {
  setConfig(config) { this.config = config; this.draw(); }

  set hass(hass) {
    const first = !this._hass;
    this._hass = hass;
    if (first) { store.readWords(hass); this.draw(); }
  }

  connectedCallback() { this.unwatch = store.watch(() => this.draw()); this.draw(); }

  disconnectedCallback() { this.unwatch?.(); }

  /* The new look is the default, so choosing it leaves nothing in the configuration. */
  choose(look) {
    const { look: _was, ...config } = this.config;
    this.config = look === "classic" ? { ...config, look } : config;
    this.dispatchEvent(new CustomEvent("config-changed", { detail: { config: this.config }, bubbles: true, composed: true }));
  }

  draw() {
    if (!this.config || !this._hass) return;
    const root = this.shadowRoot || this.attachShadow({ mode: "open" });
    const voice = new Voice(this._hass, null), text = (key) => esc(voice.say(key)), now = this.config.look === "classic" ? "classic" : "new";
    root.innerHTML = `<style>${EDITOR_CSS}</style><fieldset><legend>${text("look")}</legend>${["new", "classic"].map((look) =>
      `<label><input type="radio" name="look" value="${look}" ${look === now ? "checked" : ""}><span><b>${text(`look_${look}`)}</b><small>${text(`look_${look}_note`)}</small></span></label>`).join("")}</fieldset>`;
    for (const input of root.querySelectorAll("input")) input.addEventListener("change", () => this.choose(input.value));
  }
}

const EDITOR_CSS = `
fieldset{border:0;margin:0;padding:0;color:var(--primary-text-color)}
legend{padding:0 0 8px;font-weight:500}
label{display:flex;gap:12px;align-items:flex-start;min-height:44px;padding:10px 0;cursor:pointer}
input{width:20px;height:20px;margin:1px 0 0;flex:none;accent-color:var(--primary-color)}
b{display:block;font-weight:500}
small{display:block;margin-top:2px;font-size:14px;color:var(--secondary-text-color)}`;

const CSS_ = globalThis.CSS ?? { escape: (text) => text };

function define() {
  if (!customElements.get(CARD)) customElements.define(CARD, TariffDashboard);
  if (!customElements.get(EDITOR)) customElements.define(EDITOR, DashboardEditor);
}
if (typeof document !== "undefined") {
  define();
  // Home Assistant swaps the registry custom elements are defined in while it loads.
  let tries = 0;
  const again = setInterval(() => { define(); if (++tries > 300) clearInterval(again); }, 100);
}

export { View, DRAW, boards, bannerWords, rangeOf, rangeNote, TariffDashboard, DashboardEditor };

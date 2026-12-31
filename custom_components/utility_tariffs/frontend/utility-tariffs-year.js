/* The year ahead: what the next twelve months are likely to cost, and whether a fixed monthly
   payment covers it. Every figure comes from the integration (`utility_tariffs/year`). */
import { WORDS, esc } from "./utility-tariffs-tile.js";

const CHEVRON = '<svg width="16" height="16" viewBox="0 0 16 16" aria-hidden="true" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="m6 3 5 5-5 5"/></svg>';
const WHOLE = 0.95; // the share of the days behind that must be recorded for the balance to be right

Object.assign(WORDS.en, {
  year_title: "Your year ahead", year_unit: "over the next 12 months", year_range: "Likely between {low} and {high}.", year_reading: "Working out the year ahead", year_prices: "This shows once the published prices are read.",
  year_last_year: "Based on your use on the same days last year, adjusted for your last four weeks, at the prices known today.",
  year_part_of_last_year: "Based partly on last year and partly on your last four weeks, at the prices known today.",
  year_recent_days: "Based on your last four weeks alone, as last year was not recorded. It cannot see winter or summer coming, so it can be far out.",
  year_feed: "Nobody knows the prices of your plan a year ahead, so those of the last four weeks are repeated.",
  pay_ask: "Check a fixed monthly payment", pay_title: "Your monthly payment", pay_change: "Change your payment",
  pay_on_track: "{amount} a month is about right.", pay_short: "{amount} a month is too little. About {suggested} would cover it.", pay_over: "{amount} a month is more than you need. About {suggested} would cover it.",
  pay_settling: "Your account is settled on {day}. For the year after, about {suggested} a month fits.",
  pay_now: "Balance now", pay_then: "Expected on {day}", pay_between: "from {low} to {high}", pay_credit: "{amount} in credit", pay_owed: "{amount} owed",
  pay_from: "Counted from {day}, starting at {balance}. When a bill comes, give its balance to start again from there.", pay_part: "Only {share} of the days since then were recorded, so you have used more than this shows.",
  pay_amount: "Amount each month", pay_day: "Day of the month it is taken", pay_settles: "Day your supplier next settles the year", pay_balance: "Balance on your last bill, if you know it. Put a minus in front if you owe",
  pay_alone: "For this tariff alone. If one payment covers electricity and gas, enter only this tariff’s part.",
  pay_missing: "Fill in the amount, the day of the month and the date.", pay_late: "Choose a day in the next 12 months.", pay_stop: "Stop checking",
});

/* The form as it is typed. */
const freshPay = () => ({ open: false, amount: "", day: "", settles: "", balance: "", failed: null, busy: false });

/* What the form asks to save, or null while a field it needs is empty or cannot be right. */
function payAsked({ amount, day, settles, balance }) {
  const value = Number(amount), on = Number(day);
  if (!(value > 0) || !Number.isInteger(on) || on < 1 || on > 31 || !settles) return null;
  return { amount: value, pay_day: on, settles, ...(balance === "" ? {} : { balance: Number(balance) }) };
}

const button = (what, words, cls = "", more = "") => `<button type="button" class="${cls}" data-do="${what}" ${more}>${words}</button>`;
const wide = (view, what, key) => button(what, `<span>${view.text(key)}</span>${CHEVRON}`, "more");

/* A balance in words, as a minus sign alone does not say who owes whom. */
function balanceWords(view, amount, digits = 2) {
  const words = view.voice.money(Math.abs(amount), digits);
  return Math.abs(amount) < 0.005 ? words : view.say(amount < 0 ? "pay_owed" : "pay_credit", { amount: words });
}

function input(view, name, key, more) {
  return `<label for="pay-${name}">${view.text(key)}</label><input id="pay-${name}" data-pay="${name}" autocomplete="off" value="${esc(view.card.pay[name])}" ${more}>`;
}

const FAULTS = { missing: "pay_missing", payment_settles: "pay_late" };

function payForm(view, found) {
  const { failed, busy } = view.card.pay, off = busy ? "disabled" : "";
  const fault = failed ? `<p class="note warn" role="alert">${view.text(FAULTS[failed] ?? "dev_not_saved")}</p>` : "";
  return `<div class="asking">${view.note("pay_alone")}${input(view, "amount", "pay_amount", 'type="number" min="0" step="any" inputmode="decimal"')}${input(view, "day", "pay_day", 'type="number" min="1" max="31" step="1" inputmode="numeric"')}${input(view, "settles", "pay_settles", `type="date" min="${esc(found.today)}"`)}${input(view, "balance", "pay_balance", 'type="number" step="any"')}${fault}<div class="two">${button("paysave", view.text("dates_save"), "yes", off)}${found.payment ? button("paystop", view.text("pay_stop"), "", off) : ""}${button("payopen", view.text("dev_cancel"))}</div></div>`;
}

/* What to do about the payment first, then where the account stands. */
function payPart(view, { payment, account }) {
  const { voice } = view, day = voice.day(payment.settles), then = account.at_settlement;
  const values = { amount: voice.money(payment.amount), suggested: voice.money(Math.ceil(account.suggested), 0), day };
  const row = (name, value, note = "") => `<div class="row"><span>${esc(name)}</span><span class="v"><b>${esc(value)}</b></span></div>${note && `<p class="note">${esc(note)}</p>`}`;
  const range = view.say("pay_between", { low: balanceWords(view, then.low, 0), high: balanceWords(view, then.high, 0) });
  const part = account.recorded < WHOLE ? `<p class="note warn">${view.text("pay_part", { share: `${Math.round(account.recorded * 100)}%` })}</p>` : "";
  return `<p class="verdict"><b>${view.text(`pay_${account.settling ? "settling" : account.verdict}`, values)}</b></p><div>${row(view.say("pay_now"), balanceWords(view, account.balance))}${row(view.say("pay_then", { day }), balanceWords(view, then.likely, 0), range)}</div>${part}${view.note("pay_from", { day: voice.day(payment.opened), balance: balanceWords(view, payment.opening) })}`;
}

function forecastPart(view, { forecast, reason }) {
  if (!forecast) return view.note(reason === "days" ? "later_week" : "year_prices");
  const money = (amount) => view.voice.money(amount, 0);
  const basis = [view.say("year_range", { low: money(forecast.low), high: money(forecast.high) }), view.say(`year_${forecast.method}`), forecast.repeats_prices ? view.say("year_feed") : ""].filter(Boolean).join(" ");
  return `<div><span class="devbig">${esc(money(forecast.likely))}</span><span class="soft">${view.text("year_unit")}</span></div><p class="note">${esc(basis)}</p>`;
}

/* The forecast, and under it the check of the payment or the way to set one. */
function yearCard(view, found, { admin, pay }) {
  if (found?.reason === "load") return ""; // the page says elsewhere that the plan needs its load
  const top = `<div class="top"><h2>${view.text("year_title")}</h2></div>`;
  if (!found) return `<section class="card">${top}${view.note("year_reading")}</section>`;
  const checked = found.payment && found.account ? `<h3>${view.text("pay_title")}</h3>${payPart(view, found)}` : "";
  const change = !admin || !(found.forecast || found.payment) ? "" : pay.open ? payForm(view, found) : wide(view, "payopen", found.payment ? "pay_change" : "pay_ask");
  return `<section class="card">${top}${forecastPart(view, found)}${checked}${change}</section>`;
}

export { freshPay, payAsked, yearCard };

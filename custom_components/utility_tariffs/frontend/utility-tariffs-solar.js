/* The solar energy that is expected to be to spare, today and tomorrow, and what to do with it.
   Every figure comes from the integration (`solar` in `utility_tariffs/tiles`). */
import { WORDS, HOUR, chart, esc, r1 } from "./utility-tariffs-tile.js";

Object.assign(WORDS.en, {
  solar_title: "Solar to spare", solar_left: "Left today", solar_tomorrow: "Tomorrow",
  solar_use_now: "You have solar to spare now. Each kWh you use saves {gain} against the cheapest hour to buy.",
  solar_use_later: "Most to spare from {start} to {end}. Each kWh you use then saves {gain} against the cheapest hour to buy.",
  solar_sell: "Selling pays at least as much as the cheapest hour costs. Sell what is to spare, and run things at the cheapest hour.",
  solar_none: "No solar to spare is expected today or tomorrow.",
  solar_waiting: "The solar forecast is found. What is to spare shows here once three whole days of your use are recorded.",
  solar_bar: "{from} to {to}: {kwh} to spare",
  solar_note: "Pale bars are all the panels should make, bright bars what is to spare. An estimate, from the forecast on your Energy dashboard and what you usually use. A battery is filled first.",
});

export const SOLAR_CSS = ".solar-say{margin:0;line-height:24px}.solar-sun{fill:#f2b233;opacity:.3}.solar-spare{fill:#f2b233}";

/* The half hours as whole hours: when each starts, what the panels make and what is to spare. */
export function solarHours(forecast) {
  const hours = new Map();
  for (const row of forecast) {
    const at = Math.floor(Date.parse(row.start) / HOUR) * HOUR, held = hours.get(at) ?? { at, solar: 0, spare: 0 };
    held.solar += row.solar_kwh; held.spare += row.spare_kwh;
    hours.set(at, held);
  }
  return [...hours.values()];
}

/* The day word before a time, for tomorrow only. */
function at(view, iso) {
  const { voice, st } = view, ms = Date.parse(iso), time = voice.clock(ms);
  return voice.local(ms).day === voice.local(st.now).day ? time : view.say("when_tomorrow", { time });
}

export function solarWords(view, solar) {
  if (solar.waiting) return view.say("solar_waiting");
  if (solar.advice === "none" || !solar.next || !solar.worth) return view.say("solar_none");
  if (solar.advice === "sell") return view.say("solar_sell");
  const gain = view.voice.price(solar.worth.gain_per_kwh_used);
  return view.say(`solar_${solar.advice}`, { gain, start: at(view, solar.next.start), end: view.voice.clock(Date.parse(solar.next.end)) });
}

function solarChart(view, hours) {
  const { voice } = view, base = 120, tall = 100, step = 352 / hours.length;
  const top = Math.max(0.5, ...hours.map((hour) => hour.solar)), y = (v) => base - (v / top) * tall;
  const bar = (v, i, cls) => (v < 0.005 ? "" : `<rect class="${cls}" x="${r1(40 + i * step + 1)}" y="${r1(y(v))}" width="${r1(Math.max(step - 2, 1))}" height="${r1(base - y(v))}" rx="1.5"/>`);
  const words = (hour) => view.say("solar_bar", { from: voice.clock(hour.at), to: voice.clock(hour.at + HOUR), kwh: voice.amount(hour.spare, "kWh") });
  const bars = hours.map((hour, i) => `<g data-tip="${esc(words(hour))}"><path d="M${r1(40 + i * step)} 20h${r1(step)}V${base}h-${r1(step)}Z" fill="transparent"/>${bar(hour.solar, i, "solar-sun")}${bar(hour.spare, i, "solar-spare")}</g>`).join("");
  const ticks = hours.map((hour, i) => [voice.local(hour.at).hour, i]).filter(([h]) => h % 12 === 0).map(([h, i]) => `<path d="M${r1(40 + i * step)} 20V${base}" class="line"/><text x="${r1(40 + i * step)}" y="${base + 18}" text-anchor="middle" class="soft">${String(h).padStart(2, "0")}</text>`).join("");
  return chart("0 0 400 146", view.say("solar_title"), `${ticks}<path d="M40 ${base}H392" class="axis"/><text x="34" y="${r1(y(top) + 4)}" text-anchor="end" class="soft">${esc(voice.number(Math.round(top * 10) / 10))}</text><text x="34" y="${base}" text-anchor="end" class="soft">kWh</text>${bars}`);
}

/* The body of the card, or an empty text for a home with no solar forecast. */
export function solarBody(view) {
  const solar = view.tile.solar;
  if (!solar) return "";
  const words = `<p class="${solar.waiting ? "note" : "solar-say"}">${esc(solarWords(view, solar))}</p>`;
  if (solar.waiting) return words;
  const row = (key, kwh) => `<div class="row"><span>${view.text(key)}</span><b class="v">${esc(view.voice.amount(kwh, "kWh"))}</b></div>`;
  const picture = solar.advice === "none" ? "" : solarChart(view, solarHours(solar.forecast));
  return `${words}${picture}${row("solar_left", solar.left_today)}${row("solar_tomorrow", solar.tomorrow)}${view.note("solar_note")}`;
}

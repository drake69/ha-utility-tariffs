---
description: "How the bundled bill dashboard is built and what the standard cards allow"
paths:
  - "custom_components/utility_tariffs/dashboard*.{py,yaml}"
  - "custom_components/utility_tariffs/strategy.py"
  - "custom_components/utility_tariffs/frontend/**"
  - "docs/examples/**"
---

# The bill dashboard

There are two looks. A page with this version's script asks for `look: cards` and gets the card in
`frontend/utility-tariffs-dashboard.js`. An older script, or `look: classic`, gets the examples below.
The look is chosen in the form behind **Edit dashboard** (`DashboardEditor`, `getConfigElement`).
Never set `noEditor`: a dashboard added from Community dashboards then has no way to its settings.

## The card

- `dashboard.py` keeps the views, titles and paths of the examples and puts one card in each
  (`CARD_PAGES` says which page), so a saved address still opens. A new path needs a row there.
- It works nothing out about a tariff. A figure is an entity's, or part of the `utility_tariffs/tiles`,
  `board`, `board_days`, `devices`, `device_more`, `device_ways` or `uses` answer. Say so on the page when there is none.
- The picture and the replay are in `frontend/utility-tariffs-power.js`. Power is the meters' 5-minute
  statistics (`powerSteps` evens out a meter that counts in tenths or reports each half hour) and the
  level is the sensor's history. A home without a meter leaves that part out, and with no 5-minute
  record the replay is hourly. A step of the replay redraws the picture only (`move`): the pages follow
  each hour. The charger with its cars, the hot water and the heating come from the board's `drawn`
  (`pictured` in `device_looks.py`, the part of each kind in `PICTURED`). A part is always drawn and has
  a label only while it runs, and `repaint` draws the picture alone when a power moves.
  The home never shows less than its devices draw (`atLeast`), and a part whose meter has no power yet
  shows the newest five minutes recorded (`lately`). The four powers must always add up (`addUp`). They
  come from the power sensors of the Energy dashboard when every source has one (`live_power.py`, `sensed`). A page's icon means that page, and is not one of the GivEnergy integration's.
- What is said of a device by its kind is in `frontend/utility-tariffs-devices.js`: the icon, the live
  line, the cars, the advice and the choices. A live line carries `data-live` and is written again in
  place (`relive`), so a power that moves each second never redraws the page.
- What water, gas and oil went on is in `frontend/utility-tariffs-uses.js`, on the one page of those
  tariffs. The year ahead and the monthly payment are in `frontend/utility-tariffs-year.js`, on the
  Bills page and that one page. A new script goes in the list in `utility-tariffs-strategy.js` and in the page tests' copies.
- A bill on a price feed can wait for published prices (`half_hours_waiting`). Show the count beside
  its total, and never fill the gap with a guess.
- Every mark in a chart carries its value in a `data-tip`, and `Readout` shows it on a point, a tap or
  an arrow key. Never a `<title>`: a phone cannot show one.
- A word goes in `WORDS.en` in the script and in every `frontend/words/<language>.json`, with the
  same `{values}`. `tests/test_dashboard_card.py` checks that and draws every page in every language.
- The card writes four things: the list of devices, through `utility_tariffs/devices_change`, the
  last days of bills, through `utility_tariffs/bill_end_save` and `bill_end_remove`, and what a boiler
  or a tank is read from, through `utility_tariffs/uses_change`, and a fixed monthly payment, through
  `utility_tariffs/payment_save` and `payment_remove`. All are for administrators. The Energy dashboard's own settings change with the list of devices, so keep every
  field you do not set. News from Home Assistant must not redraw the card under someone typing (`redraw`).
- Text from Home Assistant goes through `esc`. No wildlife in a picture.
- To test the replay, give a throwaway Home Assistant a day of `StatisticsShortTerm` rows and level states.
- A chart is 400 units wide and its text grows with its card, so a wide card makes it huge. `READ_CSS` stops it at
  560px, and the cards go two by two from a card 800 wide (`sizeOf`).
- Look at a change at 390, 820 (a tablet) and 1280 wide, in both themes, and at German, Polish and Irish on a phone.

## The classic look

- Each kind of tariff has an example: `docs/examples/bill-dashboard.yaml` (electricity),
  `gas-dashboard.yaml` and `custom-dashboard.yaml`. `dashboard_bill.yaml`, `dashboard_gas.yaml` and
  `dashboard_custom.yaml` are byte copies (a test compares them), so edit the example and copy it.
  Electricity and gas have one tab each. A custom utility has one for each subentry: the build sets
  its title, icon and a path made from its fixed key, and the example's own `path: custom` is only
  what the pasted copy uses.
- Each tariff has one tab, the first view of its example. Every other view is a `subview` with
  that tab's path as `back_path`, opened by a relative `navigation_path` on a heading or a tile.
  Paths are unique across the examples: electricity keeps its own, others start with the kind
  (`gas-plan`). A markdown link does not navigate.
- A tab never names another tariff's entity. An id with no entity is replaced by one that cannot
  exist, and its cards are left out.
- Money is shown in Home Assistant's currency. A tab whose plan is published in another says so,
  from `dashboard_notes.yaml`. Add no currency setting.
- A picture is an SVG the markdown card builds in a template and shows as
  `<img width="100%" src="data:image/svg+xml,{{ svg | urlencode }}">`. Markdown drops `style` and
  `align`, and draws borders on a table, so layout goes inside the SVG. `<ha-icon>` and
  `<ha-alert>` work in markdown.
- An image cannot read the theme. Text in a picture uses `EXAMPLE_INK` (`dashboard.py`), and the
  built dashboard swaps it for the theme's colour from the `dark` flag the script sends.
- Every entity id in an example is in its map (`EXAMPLE_ENTITIES`, `GAS_ENTITIES`). A tile for a
  sensor the tariff lacks is left out, and a picture that reads one shows an `ha-alert`.
- A figure on a page comes from a sensor. Show a message when the sensor has no value. Never
  put an example number on a page.
- Check a change on a real Home Assistant at phone and laptop width, in both themes, before
  replacing the pictures in `docs/images/`.
- Every card is a standard one or a card this integration ships (`frontend/`, served by
  `strategy.py`). Do not add a card that needs installing: draw it as a picture.
- The tariff tile (`frontend/utility-tariffs-tile.js`, `tile.py`, `docs/tile.md`) is plain
  JavaScript with no build step. It works nothing out about a tariff: a figure is an entity's, a
  cost statistic's or part of the `utility_tariffs/tiles` answer. Its words are in the `WORDS`
  table in the script and in `frontend/words/`, not in `strings.json`. Text from Home Assistant goes through `esc`.
- A table is a picture too. Keep a picture 400 units wide, so it reads on a phone, and work out
  its height from the rows it draws.
- The classic look is written in English. `dashboard_text/<language>.json` maps each English phrase of
  the examples and notes to that language, and `dashboard_text.py` swaps them in when the dashboard is built. A
  key is the exact text in the YAML, so changing a phrase means changing its key in every file
  (`tests/test_dashboard_text.py` fails on a key the YAML lacks). A plain word under 12 characters
  is swapped only as a whole text node, quoted string or title. A key may hold markup or a width
  where a longer language needs room. Never translate a string the template looks up, such as
  `'Your plan'` in `plan_lines`.

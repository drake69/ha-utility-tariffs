# The bill dashboard

The integration comes with a dashboard for the bill, with a tab for each tariff you have added.
A tab says what the tariff is costing you right now, and its pages hold the detail behind that.

![The Overview page on a wide screen](../images/bill-dashboard.png)

## Add it with no setup

Make a new dashboard (Settings, Dashboards, Add dashboard) and choose **Utility Tariffs** under
Community dashboards. Or make a blank dashboard, open its raw configuration editor and use this:

```yaml
strategy:
  type: custom:utility-tariffs
```

The integration builds the dashboard each time it opens, with the entity ids your install really
has, so a renamed device or entity still works and nothing is pasted. It leaves out a tile whose
sensor the tariff does not have. If the page says the strategy timed out, reload it once. To change
the cards, paste the YAML below instead.

An address of a page from an earlier version still opens, at the page that now shows the same.

To go back to the look of the earlier version, made of standard cards, open the dashboard, choose
**Edit dashboard** (the pencil, or the three dots on a phone) and pick **Classic look**. The same
form brings the new look back. In YAML it is `look: classic` under `type`.

## A tab for each tariff

| Tariffs added | Tabs |
| --- | --- |
| Electricity | Electricity |
| Gas | Gas |
| Both | Electricity, then Gas |
| A utility of your own | A tab for each one, after the others, named and iconed as you set it |

A tab reads only its own tariff's sensors. A tariff whose plan the store no longer offers keeps its
tab, with what to do. After adding or removing a tariff, reload a dashboard that is already open.

Amounts are in the currency Home Assistant is set to. A plan from the store published in another
currency is shown in its own, not converted, and its tab says so.

**Gas**, **water** and **a utility of your own** have everything on one page: the bill line by line,
its days, the earlier bills, the rates and the price changes. Gas also has the plans compared. With
no meter set, a tab shows the price and the estimate for a typical use.

A price that changes with the amount used in a bill has no day by day chart and no figure for where
the bill is heading, because a day on its own does not say which step of the price it was on.

## The electricity pages

| Page | What it shows |
| --- | --- |
| Overview | What you are paying or earning an hour, spent today, where the bill is heading and the last bill. Prices today and tomorrow, today hour by hour, this bill, the best time to run something and the devices costing most today. The picture shows the power of the grid, solar, the battery and the home, and [plays today back](#play-today-back). A line marked **Needs you** appears only when another plan would have cost less |
| Prices | The prices ahead, the best time for five jobs, your rates with their hours, the standing charge, and each price change |
| Your home | [What each device cost](../features.md#what-each-device-cost), what solar and the battery saved, in all and each day, where the energy came from, how much the home uses, the load that is always on, and what you buy by weekday and hour |
| Bills | **Line by line**, **day by day** and **bill by bill**. The arrows, or a tap on a bar, open an earlier bill, and its lines and days follow. The bars show what each bill would have been without solar and a battery, with what selling paid you on top |
| Plan | Your plan among the others, with the range to compare over, ways to pay less, and the same bills line by line on the cheapest other plan |

Point at a bar in a chart, or tap it, to see what it stands for.

![The Prices, Your home, Bills and Plan pages on a phone](../images/bill-dashboard-pages.png)

<p align="center">
  <img src="../images/bill-dashboard-this-bill.png" alt="The Bills page" width="640">
</p>

### Play today back

![Four moments of the replay on a phone](../images/bill-dashboard-replay.png)

Press play under the picture, or drag the slider. The day runs in 5-minute steps: the power of each
part of the home and the way it flows, the battery's level, what electricity cost an hour and what you
had spent by then. Press again to stop at a moment. The charts below follow as each hour turns.

- The power comes from your meters' 5-minute statistics in the recorder, so today is there at once. The
  level comes from the history of the battery level sensor.
- Each part needs its meter: the home and solar need the home use meter, and the battery its charge and
  discharge meters. A part with no meter is left out.
- A meter that counts in tenths of a kWh, or reports every half hour, is evened out over the time since
  it last moved. The energy stays the same.
- With no 5-minute statistics for the import meter, the replay goes hour by hour and shows the cost only.

**Compare over** on the Plan page sets how far back plans are compared: the last bill, 3 bills, 6 bills
or a year. It starts on the longest range held, and **Needs you** and the repair about a cheaper plan
use the same range. It is also the entity **Compare plans over**.

### Who can change a setting

Everyone sees the same figures. Only an administrator sees the controls that change a setting: the
budget, the bill dates, the monthly payment, the devices, the boiler, the meters still to choose and
how many bills the plans are compared over. Home Assistant refuses these changes from anyone else.

## Themes, phones and languages

The dashboard follows a light or a dark theme and fits a phone.

![The Prices, Your home, Bills and Plan pages in a light theme](../images/bill-dashboard-pages-light.png)

<p align="center">
  <img src="../images/bill-dashboard-phone.png" alt="The Overview page on a phone" width="300">
</p>

Its words follow your language in Home Assistant: Danish, Dutch, English, French, German, Irish,
Italian, Polish, Portuguese or Spanish. The names of rates, bill lines and plans stay as the supplier
gives them. The translations were not written by native speakers, so tell us about a wrong or clumsy
one.

The pictures use sample meter readings priced on a published plan.

The card comes with the integration, so nothing needs installing. A page that needs more history or
a meter says so. **Ways to pay less** and most of **Your home** need a week of recorded energy.

## Paste it instead

The YAML files here give the earlier look, made of standard cards you can change. Its pages are This
bill, Save money, Savings, Best time, Tariff history, Efficiency and Plan. The pictures are drawn by
the markdown card, so reload the page once after you change theme. The copy for a utility of your own
is [custom-dashboard.yaml](custom-dashboard.yaml): paste it again for each utility and give each copy
its own `path`.


A pasted copy does not change when you add or remove a tariff. The gas tab is in
[gas-dashboard.yaml](gas-dashboard.yaml): add its views after the electricity ones, or paste it alone.

1. Open your dashboard, choose **Edit**, then the three dots, then **Raw configuration editor**.
2. Replace the whole contents with this file. To keep your other views, paste every item under `views:` after your own. The pages open each other by their `path`, so keep the paths as they are.
3. The entity ids use `electricity_tariff`, the name a new tariff's device gets. If you renamed the device, replace `electricity_tariff` in each entity id with its name.

Set an import meter in the options first. The saving needs a house consumption meter too.

## What it reads

| Page of the pasted copy | Entities and attributes it reads |
| --- | --- |
| Front page | **Bill so far** (`days_priced`, `days_in_period`, `projected_bill`), **Last bill**, **Import price** (`raw_today`), **Cost rate**, **Possible saving a month**, **Savings this bill period**, **Cost per unit used this bill period**, **Plan rank** and **Tariff price changes** |
| This bill | **Bill so far** (`rows`, `days`, `plans`, `switch_saving`, `period_start`, `next_period_start`, `days_left`), **Last bill** (`days`, `plan`, `bills`, `bills_per_day`), **Import this bill period** and **Export credit this bill period** |
| Save money | **Possible saving a month** (`ways`), **Plan rank** and **Cheapest plan saving** |
| Savings | **Savings this bill period** (`bill_without_system`, `bill_so_far`, `daily`, `rows`), **Savings share**, **Battery savings**, **Solar savings** and **Export credit this bill period** |
| Best time | **Import price** (`raw_today`, `raw_tomorrow`), **Import rate band**, **Cheapest window start** and **end** |
| Tariff history | **Tariff price changes** (`revisions`, `changes`) and **Next tariff change** |
| Efficiency | **Cost per unit used this bill period** (`sources`, `daily_kwh`, `daily_use`, `always_on_w`, `always_on_cost`, `always_on_hours`, `spend`, `week`, `dear_week`) |
| Plan | **Plan rank** (`top_plans`, `plans_compared`, `plan_lines`, `period_start`, `period_end`) and **Cheapest plan saving** |

Gas has its own bill and plan sensors under the gas subentry. Copy the views and use those entity ids.

## Reading the attributes

The tables are drawn from attributes that hold rows already added up, such as `rows` on **Bill so
far** and on **Savings this bill period**, so a card of your own can show them as they are. See
the [features page](../features.md) for what each attribute holds.

Without a house consumption meter there is no **Savings this bill period**, so the Savings and
Efficiency pages show a message.

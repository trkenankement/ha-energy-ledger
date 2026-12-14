# Energy Ledger

[Türkçe kılavuz](README.tr.md)

Record monthly electricity, natural gas and water bills inside Home Assistant, then see their consumption and amounts in the Energy dashboard. No bank account, cloud account or meter hardware is required. In Turkish the integration is called **Fatura Defteri**.

Since 0.7.0 you can add, edit and delete bills in native Home Assistant forms, import many bills from Excel or pasted text, and undo the last Excel import. Charts live in the built-in **Energy** dashboard; there is no separate sidebar panel. This is a **custom integration**, not an official Home Assistant or Supervisor app.

## Quick start

1. In **HACS**, open the **⋮** menu (top right) → **Custom repositories**, enter `https://github.com/trkenankement/ha-energy-ledger`, choose **Type: Integration** and add it.
2. Open **Energy Ledger** in HACS and select **Download**.
3. Restart Home Assistant.
4. Go to **Settings → Devices & services → Add integration → Energy Ledger** and choose the currency on your bills.
5. Open **Energy Ledger → Configure → Add bill** (or **Import from an Excel file**), then connect the statistics in the Energy dashboard as shown in [Seeing results](#4-seeing-results).

Requirements: Home Assistant 2026.10 or newer, Recorder enabled, and a time zone with whole-hour UTC offsets. Take a full backup before installing or updating.

## 1. What it records

| Kind | Consumption unit | Amount |
| --- | --- | --- |
| Electricity | kWh | Selected currency |
| Natural gas | m³ or kWh, as billed | Selected currency |
| Water | m³ | Selected currency |

One record per kind and bill period. Entering the same pair again replaces the previous bill instead of adding it twice. Summary sensors show recorded totals by unit; historical consumption and amounts are published as separate Recorder statistics.

Natural gas bills often show both m³ (Sm³) and kWh; the amount is calculated from kWh. Choose one unit and use it for every month (recommended: kWh). Gas m³ and kWh are never converted or added together. A correction that changes the unit replaces the original bill and its amount. Missing bills do not mean zero consumption.

## 2. Install

Supported currencies: TRY, EUR, USD and GBP. The currency is fixed at setup; the time zone follows Home Assistant's setting. The integration installs no extra Python packages; it uses libraries Home Assistant already provides.

### HACS custom repository

The repository is public but not in the default HACS catalogue; follow the [Quick start](#quick-start). Installation downloads code from GitHub, not your bills. Updates are offered by HACS; nothing runs `git pull` on its own.

### Manual installation

1. Download the source from [ha-energy-ledger](https://github.com/trkenankement/ha-energy-ledger).
2. Copy `custom_components/energy_ledger` into `/config/custom_components/`, preserving the folder structure.
3. Restart Home Assistant.
4. Open **Settings → Devices & services → Add integration → Energy Ledger** and select the currency.

## 3. Add, correct or import bills

### Add a bill

1. Open **Settings → Devices & services → Energy Ledger → Configure → Add bill**.
2. Choose the kind (for natural gas, the unit on your bill) and the **bill period (consumption month)** as `YYYY-MM`, for example `2026-01`. The form suggests the previous month.
3. Enter the consumption and the **bill amount (incl. VAT)** for this period. Do not add earlier unpaid amounts or late fees. A decimal point or comma is accepted; do not use thousands separators or a currency. Values must be between 0 and 1,000,000,000 with at most six decimal places.
4. Review the new and previous values, then confirm. Closing the form before confirmation saves nothing.

Use the period or last meter-reading month printed on the bill, not the payment or due-date month. A bill spanning two months needs your choice of period; the integration does not prorate it. The current month and the previous 119 months can be entered.

To correct a bill, choose **Edit a bill**, pick it (newest first), change the prefilled values and review the change. To remove one, choose **Delete bill**, pick it from the same newest-first list and confirm. Only Energy Ledger statistics are recalculated; other integrations' history is not changed. A zero-valued deletion marker remains in local storage so old statistics can be overwritten. This is not secure erasure from Recorder history or backups.

A bill is saved first. The statistics are then rebuilt in the background from the complete ledger, which removes stale hourly totals and former baseline points. If Recorder is busy or fails, the saved bill is kept and the rebuild is retried at the next hourly refresh or restart. Only a real problem writing the bill file shows "The write could not be verified".

### Import from Excel

Download the [Excel template](examples/fatura-sablonu.xlsx). Fill in the first sheet, **Faturalar**; the second sheet, **Nasıl doldurulur**, explains the rules with two examples and is never imported. Then choose **Import from an Excel file** in Configure.

- Only the first visible sheet is read, and only columns A–E. Notes, formulas or other values in column F and beyond are ignored.
- Formulas, TRUE/FALSE and error values inside A–E are refused. Save as `.xlsx` without macros, external workbook links, OLE objects or data connections. Cell hyperlinks are allowed and never opened.
- Numbers in number cells are rounded to 15 significant digits and six decimals, as Excel shows them; the review shows the rounded values. Numbers typed as text must follow the strict format above.
- At most 360 bills and a 2 MiB file are accepted.
- If a cell cannot be read, the message names the row, the column and the reason, for example "The **Cost (E)** cell in row 7 could not be read". Nothing is saved until you confirm.

Accepted names (any capitalisation, in Excel and pasted text):

| Field | Accepted headers | Accepted values |
| --- | --- | --- |
| Kind | `Tür`, `Fatura türü`, `kind` | `Elektrik`, `electricity`; `Doğal Gaz`, `Doğalgaz`, `dogalgaz`, `dogal gaz`, `gas`, `natural gas`; `Su`, `water` |
| Period | `Dönem`, `Ay`, `month`, `period` | `2026-01`, `2026/01`, `01.2026`; in Excel also a date cell |
| Unit | `Birim`, `Tüketim birimi`, `unit` | `kWh`; `m³`, `m3`, `Sm³`, `Sm3` (all stored as m³) |
| Consumption | `Tüketim`, `consumption` | A number such as `224,67` |
| Amount | `Tutar`, `Tutar (TL)`, `Tutar (₺)`, `cost`, `amount` | A number such as `1850,40` |

Columns may be in any order. Review old and new values before confirming; bills omitted from the import stay unchanged. The review warns when one import enters natural gas in both m³ and kWh.

**Undo last Excel import** reviews and reverses the most recent Excel import that changed the ledger. It restores previous values and removes newly added bills only where no later edit replaced the import. It survives a restart and does not apply to text imports. Only one undo step is kept, in the same private ledger file. Imports made before 0.6.1 cannot be undone from this menu.

### Paste several bills

Choose **Paste several bills** and paste semicolon-separated lines. The first line is the header, using the names above, for example `kind;month;unit;consumption;cost` or `Tür;Dönem;Birim;Tüketim;Tutar`. Amounts use the currency selected at setup.

All lines are validated before saving; the same kind and period twice in one import is rejected, and errors name the line. An existing kind/period is replaced, while months omitted from the import are kept. At most 360 lines and 65,536 characters are accepted.

## 4. Seeing results

After saving a bill, let Recorder process its queue. Open **Settings → Dashboards → Energy** and select these statistics for each source:

| Kind | Consumption statistic | Amount statistic |
| --- | --- | --- |
| Electricity | `energy_ledger:electricity_consumption` | `energy_ledger:electricity_cost` |
| Natural gas (m³) | `energy_ledger:gas_consumption` | `energy_ledger:gas_cost` |
| Natural gas (kWh) | `energy_ledger:gas_consumption_kwh` | `energy_ledger:gas_cost` |
| Water | `energy_ledger:water_consumption` | `energy_ledger:water_cost` |

These are the seven external statistics the integration publishes. `energy_ledger:gas_consumption_kwh` appears only after a gas bill in kWh has been saved. For natural gas the Energy dashboard uses one unit at a time: choose the gas statistic matching your bills and attach the shared gas amount once. Select these statistics, not the summary sensors.

**Set the view to Month or Year.** A whole monthly bill is allocated to the first hour of its month, so daily and hourly graphs show an accounting spike, not measured daily usage. No invented daily breakdown is generated.

For a simple monthly chart, add a **Statistics graph** card to any dashboard (**Edit dashboard → Add card → Manual**) and paste:

```yaml
type: statistics-graph
title: Monthly bill amounts
period: month
chart_type: bar
days_to_show: 365
stat_types:
  - change
entities:
  - energy_ledger:electricity_cost
  - energy_ledger:gas_cost
  - energy_ledger:water_cost
```

For consumption, add a second card with the same settings:

```yaml
type: statistics-graph
title: Monthly consumption
period: month
chart_type: bar
days_to_show: 365
stat_types:
  - change
entities:
  - energy_ledger:electricity_consumption
  - energy_ledger:gas_consumption_kwh
  - energy_ledger:gas_consumption
  - energy_ledger:water_consumption
```

For electricity, treat the bill as the whole-home grid total and smart plugs as individual-device breakdowns. Do not add the same measured household total and its bill as two grid sources: that double-counts consumption.

The seven summary sensors are grouped under one **Energy Ledger** service device, for example "Electricity consumption (all bills)" and "Natural gas consumption (kWh)".

<!-- Screenshots to add (they cannot be produced in this repository):
- [ ] Configure menu with Add bill, Edit, Delete, Excel and Undo
- [ ] Add bill form with the period and amount help texts
- [ ] Excel import review, including the mixed gas unit warning
- [ ] An import error naming the row and column
- [ ] Energy dashboard in Month view
- [ ] The statistics-graph cards above
-->

## 5. Privacy and access

Your bills are stored only in this Home Assistant and are never sent to the internet by this integration. It contains no cloud client, telemetry or outbound network code. Bill data stays in the `.storage` ledger file, Recorder statistics and backups. Summary sensors expose totals, bill count and latest period, not complete bill rows. Installation tooling and unrelated integrations can still use the internet; this integration is not a firewall. No live packet-capture claim is made.

Excel files use Home Assistant's authenticated upload endpoint and are parsed on the Home Assistant server; no conversion service is used. Home Assistant cleans up the processed temporary upload. If you reach Home Assistant through a remote cloud connection, the upload travels over that connection.

Local does **not** mean admin-only or encrypted. Other Home Assistant users and clients that can read states can see the totals, bill counts and latest periods. Recorder history created by 0.2.x and old backups may still contain complete bill attributes. Configuration forms rely on Home Assistant's administrator permissions. The private file mode protects the raw ledger from other host users where supported; it does not change Recorder, past backups or Home Assistant read permissions. Protect Home Assistant access, host files and backups; never publish real bills, `.storage`, credentials or backup archives.

Removing the integration does not automatically purge its stored bills or Recorder history. If you add it again, the new, empty ledger keeps that history, and Settings > Repairs offers to adopt the bills of the earlier installation.

## 6. Limits and troubleshooting

- One household and one monthly record per kind; multiple meters, tariff calculations, currency conversion and PDF parsing are not supported.
- Currency changes do not revalue historical entries. When Home Assistant's time zone changes, bills keep their months and the statistics are rebuilt at the new zone's month starts. Non-whole-hour time zones are rejected; the ledger then keeps its previous zone.
- Statistics use sparse cumulative points at the baseline, each bill month and the latest completed hour.
- A single import is limited to 360 rows. The ledger has a separate 10,000-record safety limit so the rolling 120-month entry window does not expire older valid records.
- Empty summary totals describe an empty ledger, not proof of zero household usage.
- If the bill file can be read but its content is not recognised, setup stops and **Settings → Repairs** explains that the file was not changed; the integration does not write an empty ledger over it. If the file is not valid JSON at all, Home Assistant itself renames it with a `.corrupt.<time>` suffix and the ledger opens empty; your bills stay in that file. In both cases, restore the file from a backup made before the problem.
- If statistics do not appear, check that a bill was confirmed and Recorder is running, and look for `energy_ledger` in the Home Assistant log. A failed rebuild is retried hourly. Do not replace unrelated working Energy sources while troubleshooting.

## 7. Upgrade notes

Update through HACS or by replacing the component files, then restart Home Assistant and check the bill count plus monthly/yearly totals. Do not remove and re-add the integration as an update method. To roll back, restore the pre-update backup.

- The stable `energy_ledger.<config-entry-id>` storage key is kept across updates.
- 0.5.1 validates the complete ledger and migrates Store `1.1`, `1.2` or `1.3` to `2.1` with Home Assistant's private, atomic file writes. Every old gas bill keeps its m³ unit and amount; bills do not need to be entered again. Older releases cannot read Store 2.1 and must not reinterpret kWh bills added since.
- 0.4.2 migrated Store `1.1` and `1.2` to `1.3`.
- 0.4.1 upgraded the statistics projection to version 3; it rebuilds only the Energy Ledger statistics after Home Assistant starts, including history created by 0.3.x/0.4.0. Bill records and unrelated statistics are kept.
- 0.6.0 removed the separate sidebar panel without changing bills or Energy sources.
- 0.7.0: summary sensors got translated names under one device. Their unique IDs are unchanged, so existing entity IDs and history stayed.

## 8. Verification and development

Run the synthetic unit and contract tests from the repository root:

```sh
python -m unittest discover -s tests -v
```

Tests cover corrections, repeated entry, deletion, independent monthly totals, malformed input, sparse long history, incomplete hours, time zone windows, stored-row integrity, translations, import boundaries and the Excel template. Manager regressions execute the real manager classes against isolated Store and SQLite Recorder doubles: old hourly tails, backdated baselines, projection migration, concurrent corrections, restart recovery, failed Store writes, failed Recorder operations and background rebuilds. These tests are not live Home Assistant acceptance or a stress test. Source-level no-network tests are not packet capture.

Smoke tests in `tests_ha/` set the integration up in a real Home Assistant 2026.10.0 with an in-memory Recorder, record one bill through the Configure menu and unload it. They need `pytest-homeassistant-custom-component` (Python 3.14) and run in CI:

```sh
pip install pytest-homeassistant-custom-component==0.13.371
cd tests_ha && python -m pytest -v
```

GitHub Actions also runs Home Assistant's `hassfest` and the HACS validation on every push; both actions are pinned to a commit.

`tools/build_brand.ps1` regenerates the brand icons and is Windows-only (it uses System.Drawing).

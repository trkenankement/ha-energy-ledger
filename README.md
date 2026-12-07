# Energy Ledger

[Türkçe kılavuz](README.tr.md)

Record monthly electricity, natural gas and water bills inside Home Assistant, then use their consumption and cost statistics in the Energy dashboard. No bank account, cloud account or meter hardware is required.

Add, correct or import bills at **Settings → Devices & services → Energy Ledger → Configure**. Use the built-in **Energy** dashboard for charts and totals; there is no separate sidebar panel.

This is a **custom integration**, not an official Home Assistant or Supervisor app. Version 0.6.0 removes the separate panel without changing existing bills or Energy sources.

## 1. What it records

| Resource | Consumption unit | Cost |
| --- | --- | --- |
| Electricity | kWh | Selected currency |
| Natural gas | m³ or kWh, as billed | Selected currency |
| Water | m³ | Selected currency |

One record per resource and accounting month. Entering that same pair again replaces the previous bill instead of adding it twice. Summary entities show recorded totals by unit; historical consumption and cost are published as separate Recorder statistics.

Only enter a quantity whose unit is confirmed on the bill. Gas m³ and kWh are never converted or added together. A correction that changes the unit replaces the original bill and its cost. Missing bills do not establish zero consumption.

## 2. Install

Requirements: Home Assistant 2026.10 or newer, Recorder enabled, and a time zone with whole-hour UTC offsets. The currency and time zone are fixed at initial setup. Supported currencies: TRY, EUR, USD and GBP. No additional pip requirements are installed by this integration; it uses libraries already supplied by Home Assistant.

Take a full Home Assistant backup first.

An update keeps the stable `energy_ledger.<config-entry-id>` storage key. Version 0.5.1 validates the complete ledger and migrates Store `1.1`, `1.2` or `1.3` to `2.1` using Home Assistant’s private, atomic file writes. Every old gas bill keeps its original m³ unit and amount. Bills do not need to be entered again. Do not remove and re-add the integration as an update method: replace the component files, restart HA, and verify the record count plus monthly/yearly totals. To roll back, restore the pre-update HA backup. Older integrations cannot read Store 2.1 and must not reinterpret any kWh records added since the upgrade.

### Manual installation

1. Download the source from [ha-energy-ledger](https://github.com/trkenankement/ha-energy-ledger).
2. Copy `custom_components/energy_ledger` into `/config/custom_components/`, preserving the folder structure.
3. Restart Home Assistant.
4. Open **Settings → Devices & services → Add integration → Energy Ledger** and select the currency.

### HACS custom repository

The repository is public, but is not in the default HACS catalogue. Use **HACS → Custom repositories → repository URL → Integration → download → restart**. This installation path was verified with v0.2.0. Installation downloads code from GitHub, not your bills. Updates are not automatic `git pull` operations.

## 3. Add or correct a bill

1. Open **Settings → Devices & services → Energy Ledger → Configure → Add bill**.
2. Select the resource, including the billed unit for natural gas, and enter its accounting month as `YYYY-MM`, for example `2026-01`.
3. Enter the month's consumption and total bill cost. A decimal point or comma is accepted; do not use thousands separators. Values must be between 0 and 1,000,000,000, with at most six decimal places.
4. Review the new and previous values, then confirm. Closing the form before confirmation does not save the bill.

Use the consumption period, not automatically the payment or due-date month. A bill spanning two months needs an explicit accounting choice; the integration does not infer or prorate it. The current month and previous 119 months can be entered.

To correct a bill, choose **Edit an existing bill**, select its resource and month, then change the prefilled values. Review the change before saving. To remove one, choose **Delete bill**, select the record and confirm. Only Energy Ledger statistics are recalculated; other integrations' history is not changed. A zero-valued deletion marker remains in local storage so old statistics can be overwritten. This is not secure erasure from Recorder history or backups.

Changed bills are saved first, then the integration’s owned statistics are cleared and rebuilt from the complete ledger. This removes stale hourly totals and former baseline points. An interrupted rebuild remains marked as pending in storage and is retried after startup or at the next hourly refresh. A repeated, identical bill does not trigger a rebuild.

### Import several bills

In Configure, choose **Upload an Excel workbook**. Use the first visible sheet with **Kind | Month | Unit | Consumption | Cost** as headers (Turkish headers are also supported). Use `electricity`, `gas`, or `water` for Kind and `YYYY-MM` for Month. Save as `.xlsx` without formulas, macros or external links. At most 360 bills and a 2 MiB workbook are accepted. Formulas in the imported sheet are rejected; other sheets are not imported. Review old and new values before confirming; records omitted from the workbook remain unchanged.

Download the [blank Excel template](examples/fatura-sablonu.xlsx). The template is Turkish; the first sheet is the input grid.

Use **Undo last Excel import** to review and reverse the most recent Excel import that changed the ledger. It restores prior values and removes newly added bills only where no later edit superseded the import. It survives a restart, and does not apply to text imports. It stores only one undo step, in the same private ledger storage. Imports made before 0.6.1 are not undoable from this menu.

Alternatively, choose **Paste a batch** and paste semicolon-separated rows with the exact header `kind;month;unit;consumption;cost`. Use `electricity` with `kWh`, `gas` with `kWh` or `m3`/`m³`, and `water` with `m3`/`m³`. Costs use the currency selected at setup. Decimal commas are accepted.

Review every row before confirming. All rows are validated before saving; duplicate resource/month pairs within one import are rejected. An existing resource/month is replaced, while months omitted from the import are preserved. At most 360 rows and 65,536 characters are accepted. Recorder publishing follows the local save; this is not an atomic database transaction and interrupted publishing is rebuilt on startup.

## 4. Connect the Energy dashboard

After saving a bill, let Recorder process its queue. Open **Settings → Dashboards → Energy**, choose the relevant electricity/gas/water source, and select:

| Resource | Consumption statistic | Cost statistic |
| --- | --- | --- |
| Electricity | `energy_ledger:electricity_consumption` | `energy_ledger:electricity_cost` |
| Natural gas (m³) | `energy_ledger:gas_consumption` | `energy_ledger:gas_cost` |
| Natural gas (kWh) | `energy_ledger:gas_consumption_kwh` | `energy_ledger:gas_cost` |
| Water | `energy_ledger:water_consumption` | `energy_ledger:water_cost` |

For natural gas, the built-in Energy dashboard uses one unit class at a time: choose the gas statistic matching your bills and attach the shared gas cost once. Do not combine the m³ and kWh totals. Select these external statistics, not the summary sensor entities. A unit’s consumption statistic may not appear until a bill using it has been saved.

**Choose monthly or yearly views.** A whole monthly bill is allocated to the selected month's first hour. Daily/hourly graphs therefore show an accounting spike, not measured daily usage. No invented daily breakdown is generated.

For electricity, treat the bill as the whole-home grid total and smart plugs as individual-device breakdowns. Do not add the same measured household total and its bill as two grid sources: that double-counts consumption.

## 5. Privacy and access

The integration contains no cloud client, telemetry or outbound network code. Bill data stays with Home Assistant in its `.storage` ledger, Recorder statistics and backups. Summary entities expose totals, bill count and latest accounting month, but no longer expose complete bill rows. Installation/update tooling and unrelated HA integrations can still use the internet; this integration is not a firewall. No live packet-capture claim is made.

Excel uses HA’s authenticated upload endpoint and is parsed by the HA server; no conversion service is used. HA cleans up the processed temporary upload. If you access HA through a remote cloud connection, the upload travels over that connection.

Local does **not** mean admin-only or encrypted by this component. Users or clients allowed to read summary states can see totals, record counts and latest months. Recorder history created by 0.2.x and old backups may still contain complete bill attributes. Native configuration forms rely on Home Assistant's administrator permissions. Private file mode protects the raw ledger from other host users where supported; it does not change Recorder, past backups or Home Assistant read permissions. Protect HA access, host files and backups; never publish actual bills, `.storage`, credentials or backup archives to GitHub.

Unloading/removing the integration does not automatically purge its stored bills or Recorder history.

## 6. Limits and troubleshooting

- One household and one monthly record per resource; multiple meters, tariff calculations, currency conversion and PDF parsing are not supported.
- Currency/time zone changes do not revalue historical entries. Non-whole-hour time zones are rejected.
- Statistics use sparse cumulative points at the baseline, each bill month and the latest completed hour. Version 0.4.1 upgrades the projection to version 3 and rebuilds only the six Energy Ledger statistics after HA starts, including history created by 0.3.x/0.4.0. Bill records and unrelated statistics are retained. Version 0.4.2 migrates Store `1.1` and `1.2` to `1.3`. Take a backup before upgrading and re-check the record count plus monthly/yearly totals afterward.
- A single import is limited to 360 rows. The retained local ledger has a separate 10,000-record safety limit so a rolling 120-month entry window does not expire older valid records.
- Empty summary totals describe an empty ledger, not proof of zero household usage.
- If statistics do not appear, verify a bill was confirmed and Recorder is running; check HA logs for `energy_ledger`. Do not replace unrelated working Energy sources while troubleshooting.

## 7. Verification and development

Run the synthetic unit and contract tests from the repository root:

```sh
python -m unittest discover -s tests -v
```

Tests cover corrections, repeated entry, deletion, independent monthly totals, malformed input, sparse long history, incomplete hours, timezone windows, stored-row integrity, translations and import boundaries. Manager regressions execute the real manager classes against isolated Store and SQLite Recorder doubles: old hourly tails, backdated baselines, version-2 projection migration, ten concurrent corrections, restart recovery, failed Store writes and failed Recorder operations. These tests are not live Home Assistant acceptance, a comprehensive stress test or hassfest certification. Source-level no-network tests are not packet capture. The implementation uses HA's `async_add_external_statistics` API, cumulative sums and hourly UTC timestamps.

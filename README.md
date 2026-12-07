# Energy Ledger

[Türkçe kılavuz](README.tr.md)

Record monthly electricity, natural gas and water bills inside Home Assistant, then use their consumption and cost statistics in the Energy dashboard. No bank account, cloud account or meter hardware is required.

Open **Energy Ledger** in the Home Assistant sidebar to see recent bills, recorded annual totals, and month-by-month electricity, gas and water. Select a chart month for exact amounts or expand **Bill breakdown**. The panel is for administrators only; it does not replace the built-in Energy dashboard. The panel and its assets work locally with no CDN or cloud requests.

This is a **custom integration**, not an official Home Assistant integration or Supervisor app. Version 0.4.2 restricts the ledger file permissions and protects confirmations against concurrent bill edits. Its unit and isolated SQLite Recorder tests pass; this release has not been installed or accepted on a live Home Assistant system.

## 1. What it records

| Resource | Consumption unit | Cost |
| --- | --- | --- |
| Electricity | kWh | Selected currency |
| Natural gas | m³ | Selected currency |
| Water | m³ | Selected currency |

One record per resource and accounting month. Entering that same pair again replaces the previous bill instead of adding it twice. Six summary entities show recorded totals; historical consumption and cost are published as separate Recorder statistics.

Only enter a quantity whose unit is confirmed on the bill. Gas billed in kWh is not automatically converted to m³. Missing bills do not establish zero consumption.

## 2. Install

Requirements: Home Assistant 2026.10 or newer, Recorder enabled, and a time zone with whole-hour UTC offsets. The currency and time zone are fixed at initial setup. Supported currencies: TRY, EUR, USD and GBP. No additional pip requirements are installed by this integration; it uses libraries already supplied by Home Assistant.

Take a full Home Assistant backup first.

An update keeps the stable `energy_ledger.<config-entry-id>` storage key. Version 0.4.2 validates the complete existing ledger, migrates Store `1.1` or `1.2` to `1.3`, and only then replaces the file atomically using Home Assistant’s private file mode. Bills do not need to be entered again. Do not remove and re-add the integration as an update method: replace the component files, restart HA, and verify the record count plus monthly/yearly totals. Keep the pre-update backup for rollback; an older integration may not understand a future storage schema.

### Manual installation

1. Download the source from [ha-energy-ledger](https://github.com/trkenankement/ha-energy-ledger).
2. Copy `custom_components/energy_ledger` into `/config/custom_components/`, preserving the folder structure.
3. Restart Home Assistant.
4. Open **Settings → Devices & services → Add integration → Energy Ledger** and select the currency.

### HACS custom repository

The repository is public, but is not in the default HACS catalogue. Use **HACS → Custom repositories → repository URL → Integration → download → restart**. This installation path was verified with v0.2.0. Installation downloads code from GitHub, not your bills. Updates are not automatic `git pull` operations.

## 3. Add or correct a bill

1. In the sidebar panel, choose **Manage bills**, then **Configure → Add / correct bill**.
2. Select the resource and enter its accounting month as `YYYY-MM`, for example `2026-01`.
3. Enter the month's consumption and total bill cost. A decimal point or comma is accepted; do not use thousands separators. Values must be between 0 and 1,000,000,000, with at most six decimal places.
4. Review the new and previous values, then confirm. Closing the form before confirmation does not save the bill.

Use the consumption period, not automatically the payment or due-date month. A bill spanning two months needs an explicit accounting choice; the integration does not infer or prorate it. The current month and previous 119 months can be entered.

To correct a bill, enter the same resource and month again. To remove one, choose **Delete bill**, select the record and confirm. Only Energy Ledger statistics are recalculated; other integrations' history is not changed. A zero-valued deletion marker remains in local storage so old statistics can be overwritten. This is not secure erasure from Recorder history or backups.

Changed bills are saved first, then the six owned statistics are cleared and rebuilt from the complete ledger. This removes stale hourly totals and former baseline points. An interrupted rebuild remains marked as pending in storage and is retried after startup or at the next hourly refresh. A repeated, identical bill does not trigger a rebuild.

### Import several bills

Choose **Import bills** in Configure and paste semicolon-separated rows with the exact header `kind;month;unit;consumption;cost`. Use `electricity` with `kWh`, or `gas`/`water` with `m3` (also accepts `m³`). Costs use the currency selected at setup. Decimal commas are accepted.

Review every row before confirming. All rows are validated before saving; duplicate resource/month pairs within one import are rejected. An existing resource/month is replaced, while months omitted from the import are preserved. At most 360 rows and 65,536 characters are accepted. Recorder publishing follows the local save; this is not an atomic database transaction and interrupted publishing is rebuilt on startup.

## 4. Connect the Energy dashboard

After saving a bill, let Recorder process its queue. Open **Settings → Dashboards → Energy**, choose the relevant electricity/gas/water source, and select:

| Resource | Consumption statistic | Cost statistic |
| --- | --- | --- |
| Electricity | `energy_ledger:electricity_consumption` | `energy_ledger:electricity_cost` |
| Natural gas | `energy_ledger:gas_consumption` | `energy_ledger:gas_cost` |
| Water | `energy_ledger:water_consumption` | `energy_ledger:water_cost` |

Use the corresponding total-cost statistic when configuring cost tracking. These are external statistics, not the six summary sensor entities. If no bill has been saved for a resource, its statistics may not yet be offered.

**Choose monthly or yearly views.** A whole monthly bill is allocated to the selected month's first hour. Daily/hourly graphs therefore show an accounting spike, not measured daily usage. No invented daily breakdown is generated.

For electricity, treat the bill as the whole-home grid total and smart plugs as individual-device breakdowns. Do not add the same measured household total and its bill as two grid sources: that double-counts consumption.

## 5. Privacy and access

The integration contains no cloud client, telemetry or outbound network code. Bill data stays with Home Assistant in its `.storage` ledger, Recorder statistics and backups. Summary entities expose totals, bill count and latest accounting month, but no longer expose complete bill rows. Installation/update tooling and unrelated HA integrations can still use the internet; this integration is not a firewall. No live packet-capture claim is made.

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

The 43 tests cover corrections, repeated entry, deletion, independent monthly totals, malformed input, sparse long history, incomplete hours, timezone windows, stored-row integrity, translations and import boundaries. Manager regressions execute the real manager classes against isolated Store and SQLite Recorder doubles: old hourly tails, backdated baselines, version-2 projection migration, ten concurrent corrections, restart recovery, failed Store writes and failed Recorder operations. These tests are not live Home Assistant acceptance, a comprehensive stress test or hassfest certification. Source-level no-network tests are not packet capture. The implementation uses HA's `async_add_external_statistics` API, cumulative sums and hourly UTC timestamps.

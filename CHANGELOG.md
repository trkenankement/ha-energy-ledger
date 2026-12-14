# Changelog

## 0.7.2

- Entegrasyon kaldırılıp yeniden eklendiğinde yeni ve boş defter ilk kurulumda Enerji istatistiklerini artık silmez. Önceki bir kurulumdan kalan ve fatura içeren bir dosya bulunursa Onarımlar'da bunu alma önerisi çıkar: faturalar şu anki deftere kopyalanır, geri okunarak doğrulanır ve istatistikler bu faturalardan yeniden oluşturulur. Eski dosya yalnızca okunur; değiştirilmez ve silinmez.
- Removing and re-adding the integration no longer wipes the Energy statistics: a new, empty ledger does not clear them on first setup. If a bill file from an earlier installation that holds bills is found, Repairs offers to adopt it: the bills are copied into the current ledger, verified by reading them back, and the statistics are rebuilt from them. The old file is only read; it is never changed or deleted.
- Saat dilimi artık kurulumda sabitlenmez, Home Assistant ayarını izler. Saat dilimi değiştirildiğinde faturalar Ay görünümünde bir aya kaymaz: defter yeni saat dilimini doğrular, kaydeder ve istatistikleri yeni saat diliminin ay başlarına göre yeniden oluşturur. Tam saatlik UTC farkı kullanmayan bir saat dilimi seçilirse defter önceki saat dilimini korur ve günlüğe bir uyarı yazar.
- The time zone is no longer fixed at setup; it follows Home Assistant's setting. After a time zone change bills no longer shift by a month in the Month view: the ledger validates and saves the new zone and rebuilds the statistics at its month starts. If the new zone does not use whole-hour UTC offsets, the ledger keeps its previous zone and logs a warning.
- CI, duman testlerini ayrıca en yeni pytest-homeassistant-custom-component ve onun sabitlediği en yeni Home Assistant ile de çalıştırır. Bu iş yalnızca bilgi amaçlıdır; başarısız olursa iş akışını durdurmaz.
- CI also runs the smoke tests against the newest pytest-homeassistant-custom-component and the Home Assistant it pins. That job is informational: a failure there does not fail the workflow.
- Duman testleri Excel aktarımını uçtan uca dener: doldurulmuş şablon Home Assistant'ın dosya yükleme uç noktasına gönderilir, inceleme ekranından geçirilir ve kaydedilen faturalar, geri alma kaydı, sensörler ve istatistikler kontrol edilir.
- The smoke tests cover the Excel import end to end: a filled-in template is posted to Home Assistant's file upload endpoint, taken through the review step and saved, then the bills, the undo journal, the sensors and the statistics are checked.
- Dependabot, GitHub Actions sürümlerini haftada bir, tek bir toplu güncelleme olarak ve yalnızca en az beş günlük sürümler için önerir.
- Dependabot proposes GitHub Actions updates weekly, as one grouped pull request and only for releases at least five days old.
- Fatura ekle formu da dönemi Excel ve yapıştırılan metin gibi 2026/01 ve 01.2026 biçimlerinde kabul eder.
- The Add bill form accepts the periods 2026/01 and 01.2026, like Excel and pasted text.
- Excel aktarım formu, HACS kurulumunda bulunmayan bir depo yolunu göstermek yerine hazır şablonun indirme bağlantısını verir.
- The Excel import form links the template for download instead of naming a repository path that HACS installations do not have.

## 0.7.1

- Fatura dosyasını yazarken veya doğrulama için geri okurken bir depolama hatası oluşursa form “Kayıt işlemi doğrulanamadı” uyarısını gösterir. Bellekteki faturalar ve Recorder istatistikleri ancak kayıt doğrulandıktan sonra güncellenir.
- If storage fails while saving a bill or reading it back for verification, the form reports an unverified save. In-memory bills and Recorder statistics update only after verification succeeds.

## 0.7.0

0.6.1 was not published as a release; its changes ship in 0.7.0.

- A Recorder error or timeout after a bill was saved no longer shows "could not be verified" or "Unknown error". Statistics are rebuilt in the background and retried hourly; only a real Store write problem reports "write could not be verified", in every confirmation step.
- Every save is read back and verified, not only saves that involve an Excel undo journal.
- A bill file that is valid JSON but not a recognised ledger stops setup with a translated error and a Repairs issue that explains the file was not changed, instead of being overwritten with an empty ledger. (A file that is not valid JSON at all is renamed to `.corrupt.<time>` by Home Assistant itself; the bills stay in that file.)
- Excel and text import errors name the row, the column and the reason (for example an unknown kind, a formula or an amount with a thousands separator) instead of a generic message. An unrecognised header row has its own message.
- Real workbooks import more reliably: notes, formulas and other values beside columns A–E are ignored, unused shared strings are not checked, cell hyperlinks are allowed (never opened; external workbook links, OLE objects, connections and macros are still refused), and Excel's binary numbers are rounded to 15 significant digits and six decimals, shown in the review. Text cells stay strict.
- Accept Sm3/Sm³ as m³ and the periods 2026/01 and 01.2026 in Excel and pasted text. Pasted text accepts the same case-insensitive Turkish and English headers and kinds as Excel, in any column order.
- The import review warns when one import enters natural gas in both m³ and kWh.
- The Excel template offers drop-down lists for Tür (Elektrik, Doğal Gaz, Su) and Birim (kWh, m³), number formats for Tüketim and Tutar, the header "Tutar (TL)" and a second sheet "Nasıl doldurulur" with rules and examples. Only the first sheet is imported.
- Clearer wording in Turkish and English: "Fatura dönemi (tüketim ayı)" / "Bill period (consumption month)" with a hint that it is not the due date, "Fatura tutarı (KDV dahil)" / "Bill amount (incl. VAT)", advice to use one natural gas unit for every month, a privacy note on the first screen and the allowed values on the import screens. Excel and pasted text also accept "natural gas", "dogalgaz", "period" and "amount".
- Summary sensors have translated names (for example "Elektrik tüketimi (tüm kayıtlar)", "Doğal gaz tüketimi (kWh)") and are grouped under one "Fatura Defteri" / "Energy Ledger" service device. Amounts show two decimals and consumption one. Unique IDs are unchanged, so existing entity IDs and history stay. The manager is kept in the config entry's runtime data; the Configure menu explains when the integration is not loaded.
- Reviews in Turkish show numbers with a decimal comma and the currency symbol (for example "12,5 m³ · 240,00 ₺"). The undo review lists restored and removed bills under translated headings. The delete list uses the same newest-first drop-down as the edit list. Add bill suggests the previous month and the kind entered last (Electricity at first).
- README and README.tr: a five-step HACS quick start, a table of accepted Excel/text names, ready-to-paste monthly statistics-graph cards, "set the view to Month or Year", a placeholder list of screenshots to add, upgrade notes and a note that the brand script runs only on Windows.
- Manifest: keys in hassfest order, `iot_class` is `calculated` (bills are entered by hand, nothing is polled or pushed) and `single_config_entry` is set, so Home Assistant itself refuses a second ledger with a translated message. CI runs hassfest and the HACS action, pinned by commit SHA.
- CI runs smoke tests in `tests_ha/` against a real Home Assistant 2026.10.0 (pytest-homeassistant-custom-component 0.13.371): setup with a Recorder, the user flow and the one-entry limit, recording one bill through the options flow, sensor state, external statistics metadata and unload.

## 0.6.1

- Select an existing bill and edit its prefilled values with an explicit old/new review.
- Preview and undo the last Excel import that changed records, including after Home Assistant restarts. Subsequent edits are preserved.
- No change to the accounting month model, sidebar or Energy statistic IDs.

## 0.6.0

- Remove the duplicate sidebar dashboard and its custom endpoints. Use the built-in Energy dashboard for reports.
- Add local Excel import to the native administrator configuration flow, sharing validation and explicit review with text import.
- Keep the config entry, private Store and Recorder statistics unchanged. Turkish display name: Fatura Defteri.

## 0.5.2

- Add bill entry and correction to the legacy panel.

## 0.5.1

- Enter or import natural gas bills using native kWh or m³. Keep one bill per resource and month and publish a single gas cost series; usage uses separate energy and volume statistics. Never convert or sum different units.
- Upgrade the private ledger file to Store 2.1 on its original key. Preserve legacy m³ quantities, costs, deletions and the Recorder projection marker. Use a pre-upgrade backup if rolling back to an older release.
- Distinguish units in the Energy Ledger panel and give mixed gas history separate consumption views. The administrator-only dashboard schema is versioned to prevent old open panels from misreading the new units.
- Verify migration, corrections, deduplication and per-unit history via isolated tests. Live Home Assistant acceptance is pending.

## 0.5.0

- Add a local, bilingual administrator sidebar panel. Recent bills and native bill management are prominent; year and utility filters, monthly cost/usage charts and an expandable bill breakdown are available below. Support narrow screens, keyboard navigation and the Home Assistant light/dark preference.
- Keep all bill writes in the existing Home Assistant Configure flow. The panel uses a read-only, administrator-checked WebSocket response containing only the selected year's active bills. No changes to storage, Recorder, summary entities or the built-in Energy dashboard.
- Verify the dashboard with isolated protocol tests and a synthetic browser fixture. Live Home Assistant acceptance is pending.

## 0.4.2

- Use Home Assistant private, atomic ledger file writes. Migrate Store 1.1/1.2 to 1.3 while preserving bill rows, deletion markers and the Recorder projection marker. This does not encrypt the ledger or restrict Home Assistant readers of its summary entities or projected history.
- Abort stale correction, batch-import and deletion confirmations if any bill under review changed. Review current values before a second confirmation. Unrelated bills do not invalidate the review.
- Reject malformed persisted payloads instead of treating them as an empty ledger, and bound decimal and period normalization.
- Keep CI actions pinned and disable persisted checkout credentials for tests.
- All 43 repository tests pass in isolated fixtures; live Home Assistant deployment is not verified.

## 0.4.1

- Fix incorrect historical monthly consumption and cost after corrections, deletion and backdated imports by clearing and rebuilding the six owned Recorder series; obsolete hourly tails and former baseline points no longer survive an edit.
- Persist bills with a pending-projection marker before the rebuild. Interrupted work is retried after startup or by hourly refresh; unchanged bills avoid unnecessary rebuilding.
- Upgrade Recorder projection to version 3 after HA starts to repair history from earlier releases. Keep the Store schema, storage key and all bill records unchanged.
- Add 13 manager regressions with isolated Store/SQLite Recorder doubles for monthly totals, unrelated-series preservation, migration, concurrency and failure recovery. All 40 repository tests pass locally; live Home Assistant acceptance is pending.

## 0.4.0

- Add an explicit Home Assistant Store `1.1 -> 1.2` migration that validates the complete legacy payload before saving and preserves every bill and deletion marker.
- Keep the existing `energy_ledger.<config-entry-id>` storage key stable and enable atomic Store writes so code updates do not replace the ledger with a partial file.
- Keep Recorder projection migration independent from ledger storage migration; only the six owned statistics can be rebuilt and bill rows remain the source of truth.
- Pin GitHub Actions dependencies to reviewed immutable commit SHAs and add a contract test that rejects mutable action tags.

Upgrading does not require re-entering bills. Take a full Home Assistant backup before deployment; a downgrade to an older integration should use that backup if the older code cannot interpret a future storage schema.

## 0.3.0

- Replace the dense hour-by-hour projection with sparse cumulative points at the baseline, bill months and latest completed hour. Projection work now scales with bill count instead of ledger age.
- Migrate 0.2.x projections by clearing and rebuilding only the six `energy_ledger:*` statistics; bill records remain in local storage and unrelated statistics are untouched.
- Remove the 3,660-day projection failure mode so retained historical records do not make integration setup fail as they age.
- Stop exposing full bill rows in summary entity attributes. Summary states now disclose only the total, bill count, latest month and owned statistic ID; Recorder history and old backups may still retain earlier attributes.
- Validate persisted ledger shape, duplicate keys and tombstones before projection.
- Separate the 360-row import limit from a 10,000-row retained-ledger safety limit so a rolling 120-month entry window does not expire older valid records.
- Reject unsupported non-hour-aligned timezones during setup instead of allowing an unusable installation.
- Handle stale delete confirmations and revalidation failures as form errors.
- Add sparse-history, incomplete-hour, timezone-window, storage-integrity and migration-contract scenarios.

This version is locally tested against Home Assistant 2026.10.1 but has not been installed on the user's live Home Assistant or released through HACS.

## 0.2.0

- Bulk bill entry through the native Home Assistant Configure menu, with a full review before confirmation.
- Explicit resource and unit validation, decimal comma support, input limits, and duplicate resource/month rejection within a batch.
- Existing bills for the same resource/month are replaced; omitted months and other resources are preserved.
- Readable single-bill and batch confirmation summaries.
- Local integration icons for light and dark themes, including high-resolution variants.
- Updated English and Turkish forms and guides.
- Expanded synthetic tests for bulk validation, replacement, repeat imports, and brand assets.

Existing features remain: monthly electricity, gas and water consumption/cost records; confirmed correction and deletion; local persistent storage; six summary entities; historical Energy statistics without cloud access or telemetry.

Monthly bills are accounting entries, not measured daily usage. HACS end-to-end installation has not yet been verified. No personal bills, Home Assistant backups or credentials are included in the repository.

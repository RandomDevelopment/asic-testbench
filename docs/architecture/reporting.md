# Frozen reports

A customer needs a result that can be tied to a physical unit. A technician needs to reconstruct how it was obtained. Both read the same issued version. Later inventory changes, print attempts and safety observations must never change an issued file.

[ADR-0009](../adr/ADR-0009-independent-report-and-print-state.md) explains the split between reports and printing. [Report data tests](../../tests/Unit/ReportDataTest.php) cover missing evidence, audience restrictions and supported versions. If physical facts and finalization share a timestamp, the order is uncertain. Use an attributed correction instead of guessing.

## Text artifacts

Use **Reports > View versions** to download a specific customer or internal export. Compare its file hash to the corresponding artifact in the history export. The snapshot hash identifies the common source data. A customer copy excludes operator notes and private configuration. Restrict internal exports when adding roles.

The [text checks](../../tests/Unit/TextReportTest.php) compare the renderer with retained examples. Preserve old schema and template versions when changing the format.

## PDF artifacts

Keep the renderer offline and use only the bundled fonts. Review [font and dependency provenance](../licenses/report-pdf.md) when changing the renderer, font set or rasterizer. Reproducing exact bytes requires the same locked dependencies and PHP image.

Inspect the PDF, extracted text and pages under `/artifacts/report-pages-*` before accepting a new [page baseline](../../tests/Unit/PdfRenderedPageTest.php). Check legibility, clipping, page breaks and missing glyphs. A host without Poppler cannot establish layout compatibility.

## Attributed corrections and history

Choose **Correct current report physical facts** and check the chassis or owner records. Enter a reason. An empty value means unknown. Corrections affect the report only. Inventory changes and reprints require separate actions.

If someone else corrects the report or a safety event creates a new version, reload and review the current one before editing. While exports are pending, refresh **View versions** after the queue worker runs. The scheduler retries missing files. Do not submit another correction to restart rendering.

A history export identifies the current version at the time of the read. Download again to include later versions. Use forward recovery with the retained backup when rolling back application code. The [database checks](../../tests/Database/ReportTest.php) exercise concurrent corrections, recovery and immutable exports. See [printer recovery](../development/printing.md) for uncertain jobs.

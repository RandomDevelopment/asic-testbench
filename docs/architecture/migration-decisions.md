# Migration decisions

Nick Foster accepted the eleven [architecture decisions](../adr/index.md) on 2026-10-03. The [acceptance record](../adr/acceptance-2026-10-03.json) identifies the reviewed revision. [PR #73](https://github.com/RandomDevelopment/asic-testbench/pull/73) was merged by Nickfost on `2026-10-04T01:18:06Z` as commit `819ef06974ff0e11998f99d09c735fc76b32b8dc`. Issue #6 remains open for operator closure. Issue #4 is waived and PR #71 was closed without merging. Issue #5 is complete and its replay corpus is the offline fixture source.

The [threat model](threat-model.md#control-and-test-evidence) maps those decisions to code and tests. Acceptance grants no hardware or deployment authority.

The [legacy catalog](../migration/legacy-script-catalog.md) explains why unit-specific scripts mixed discovery, mutation, reporting and stopping. Use historical captures to investigate failures. Require sanitized replay and separately approved hardware evidence for success, failure, interruption and identity mismatch before claiming production compatibility.

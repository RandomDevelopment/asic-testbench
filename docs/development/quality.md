# Quality checks

Use `./scripts/testing/run.sh quality` for formatting, syntax and policy. Run `analyse` separately. The `application` command covers unit and feature tests. Use `test` to include the MariaDB suites. The `security` command needs network access for a current Composer audit. See the [CI task plan](ci-fleet.md#avoiding-repeated-work) for the required checks.

Increase static analysis strictness when focused tests demonstrate the rule. Give each exception a scope, reason, owner and removal condition.

Review computed callables and credentials by hand. The [policy checks](../../scripts/testing/policy.php) cannot resolve every call or detect every secret. A conditional assignment can leave an earlier callable reachable. Use distinct variables to avoid ambiguous targets. Custom Blade directives that introduce execution need compiler support and a regression test.

Look in `artifacts/testing/<unique-project>/` for the result, separate command logs and JUnit files. Check the exit code and cleanup. Remove ignored source caches before collecting exact-commit evidence. A dirty or unknown checkout cannot establish which revision passed. Keep artifacts out of Git and redact credentials and customer data.

When opting into shared database setup, restore temporary triggers and preserve seeded lock rows. Migration tests must start with a fresh schema. In disposable tests with a frozen clock, signal `schedule:interrupt` before `schedule:run` so the scheduler exits after the due events.

For later feature PRs, report the test-first revision and failing command, focused passing command, complete suite at the exact final head, formatter and static-analysis results, and any unavailable checks. Repeated runs must leave no project containers, networks, volumes, or test databases. No quarantined tests count as application evidence.

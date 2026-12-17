Keep hardware work separately authorized.

- For PRs, use self-hosted `docker-ci` runners in the `trusted-private-ci` runner group only when the PR comes from this repository. Never add `pull_request_target`, issue, or comment triggers, or any path that runs untrusted code on those runners or with access to secrets.
- Show only real miners and real results in the app UI. Do not use replay, fixture, sample, or synthetic data in the app UI.

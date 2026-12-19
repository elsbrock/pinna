---
name: dependabot-alerts
description: Handle Dependabot alerts and dependency advisories for Pinna. Covers listing and grouping the alerts, finding out where the dependency runs (satellite, dashboard, website build, release service, tests), the smallest fix for npm, Cargo, the vendored crate and the flake, and the checks for each lockfile. Use when a push prints "GitHub found N vulnerabilities", for a Dependabot alert or a security pull request, or when an advisory names a dependency.
---

# Dependabot alerts

You fix on a branch and report. The owner pushes, merges, dismisses alerts,
releases and deploys.

If `npm`, `cargo` or `just` isn't on `PATH`, run the commands through
`nix develop -c` (see `AGENTS.md`).

## 1. List the alerts and group them

```sh
gh api 'repos/elsbrock/pinna/dependabot/alerts?state=open' --jq '.[] | [.number, .security_advisory.severity, .dependency.package.name, .dependency.manifest_path, .security_vulnerability.vulnerable_version_range, .security_vulnerability.first_patched_version.identifier, .security_advisory.ghsa_id] | @tsv'
gh api repos/elsbrock/pinna/dependabot/alerts/<number> --jq .security_advisory.description
```

Group them by package and lockfile: several alerts are often one fix. The
target is the highest patched version in the group. Read each description
for the function and the input it needs.

GitHub reads the root `Cargo.lock`, the npm manifests and lockfiles, and the
workflows' actions. It doesn't read `flake.lock` or
`vendor/tract-tflite/Cargo.lock`, and the alerts don't cover the image's
Debian packages or the kernel.

## 2. Find out where the dependency runs

This decides the urgency, and whether owners need a release.

| Manifest | Where it runs | How the fix reaches people |
| --- | --- | --- |
| `Cargo.lock` | On the satellite, if the first `cargo tree` below prints it. Otherwise only in builds or tests | A release, if it's on the satellite |
| `dashboard/package-lock.json` | In the owner's browser, if it's in the bundle. Otherwise only in the build | A release, if it's in the bundle |
| `website/package-lock.json` | In the build of a static site, unless a page's script imports it | The push to `main` deploys the website |
| `services/updates/package.json` | It has no dependencies. Wrangler runs through `npx` | The owner deploys the service |
| `.github/workflows/` | In CI. `release.yml` holds the release signing key | The push to `main` |

```sh
# On the satellite: "nothing to print" means only builds or tests use it
cargo tree --locked --workspace --target armv7-unknown-linux-musleabihf -e normal -i <crate>
# Anywhere
cargo tree --locked --workspace --target all -i <crate>
# In dashboard/ or website/
npm ls <package>
```

Don't go by the alert's `scope` or by `devDependencies`. `css-what` was
"runtime" and never ran; Svelte is a dev dependency and ships in the
dashboard. Search the built files (`dashboard/dist`, `website/dist`) for a
string from the package.

Then check whether the vulnerable code can be reached, and with whose input.
Search for who imports it and what turns it on. For a build dependency, move
it out of `node_modules`, build, and compare the result with a normal build.
Write down what you checked: the commit needs it.

## 3. Make the smallest fix

Try these in order, and stop at the first that works.

**npm**, in the lockfile's directory:

1. The ranges allow the fixed version: `npm update <package> --package-lock-only`.
   It changes nothing when they don't.
2. A newer parent allows it: `npm view <parent> version dependencies`, then
   update the parent.
3. Otherwise, an `overrides` entry in `package.json`, then
   `npm install --package-lock-only`. The override can cross a major version
   that the parent never asked for: read the release notes, and compare the
   parent's output with the old and the new version. Say in the commit why it
   is there and when it can go.

**Cargo**, in the root:

1. `cargo update --dry-run -p <crate>`, then the same without `--dry-run`.
   When two versions are in the lockfile, name one: `-p base64@0.22.1`.
2. A newer parent, in the `Cargo.toml` that names it.
3. Otherwise, a patched copy under `[patch.crates-io]`, as for
   `tract-tflite`. Ask the owner first: the copy has to be maintained.

**The vendored crate.** Nothing builds from `vendor/tract-tflite/Cargo.lock`:
its dependencies are in the root `Cargo.lock`, so fix them there. For a flaw
in `tract-tflite` itself, follow `vendor/tract-tflite/PATCHES.md`. tract moves
by hand, all its crates together.

**The flake.** `nix flake update <input>` moves one input. `nixpkgs` brings
the build tools. The Rust version is in `rust-toolchain.toml`, and
`rust-overlay` has to know it.

Read the diff of the lockfile: only what the fix needs changes. Use
`git diff --text` if git calls the file binary.

## 4. Check

| Lockfile | Run |
| --- | --- |
| `Cargo.lock` | `cargo clippy` and `cargo test` for the crates that use it, and their rows in the table in `AGENTS.md`, "Testing" |
| `dashboard/package-lock.json` | `just web-check` and `just web` |
| `website/package-lock.json` | In `website/`: `npm ci`, `npm run check`, `npm run build` |
| `services/updates/` | `just updates-test` |
| `flake.lock` | `nix build .#<part>` for the parts it builds |

Confirm that no vulnerable copy is left: `npm audit` and `npm ls <package>`,
or `cargo tree --locked --workspace --target all -i <crate>`.

Commit as `fix(<area>): …`, one commit for each package. The body names the
advisories and says whether the code could be reached, with what you checked.

## 5. When there is nothing to fix

When no fixed version exists, or the fix costs more than the risk, don't
dismiss the alert. Propose it to the owner with the evidence from step 2 and
one of GitHub's reasons: `not_used`, `tolerable_risk`, `inaccurate`,
`no_bandwidth` or `fix_started`. If the code can be reached and no fix exists,
say what limits it until there is one.

Prefer a cheap fix to a dismissal, also when the code can't be reached: a
later change can make it reachable.

## 6. After the fix is on `main`

GitHub closes the alerts itself; don't dismiss them. Confirm it:

```sh
gh api repos/elsbrock/pinna/dependabot/alerts/<number> --jq '[.state, .fixed_at]'
```

The state becomes `fixed`. Until the owner has pushed, report the alerts as
fixed on the branch, not as closed.

# When a security scan is red

A red scan means one of three things: a new advisory, an accepted finding that
has expired, or a scan that could not finish. The log says which.

## Which check failed

| Check | Looks at | Fails on | While it is red |
|---|---|---|---|
| **Quality** (`Security audit` steps) | The Python, conda, npm, Yarn and pnpm locks | Python: any advisory. npm and Yarn: moderate and above. `jupyterlab-myst` (pnpm): critical. For conda locks, a pull request fails only on what it adds | Images still publish |
| **Dependency review** | What a pull request adds | High and critical | Only that pull request is affected |
| **Image** (`Vulnerability scan` step) | The fourteen built images | Trivy: high and critical, with or without a fix. Python: any advisory | **Nothing from main is published.** `latest` stays on the last good build |
| **Published image scan** (daily, 19:17 UTC) | The fourteen `latest` images | The same as **Image** | Published images stay up |

An advisory published today can turn a check red on a pull request that did not
cause it. Look at main or another pull request: if they fail the same way, fix it
in its own pull request.

## What the log says

| The log has | Meaning | What to do |
|---|---|---|
| An advisory ID (`CVE-`, `GHSA-`, `PYSEC-`) with a package and version | A new finding | [Fix it](#fix-a-finding), or [accept it](#accept-a-finding) |
| `accepted as HIGH` | An accepted finding is now critical | Review the reason again, then fix it or accept it as `CRITICAL` |
| `expired on <date>` | An accepted finding is past its date | Look for a fixed release, then fix it or set a new date |
| `[WARN] ... matches no finding` | An exception is no longer needed; the check still passes | Remove its line |
| `Traceback`, `Could not connect to OSV` or a download error, and none of the above | The scan did not finish. OSV lookups have already been retried | Re-run the failed job. If it fails again, check the service's status page |
| `no readable Trivy report`, `Trivy scanned other layers`, `did not scan Ubuntu packages` | An image was not scanned completely | Re-run the failed job. Do not add an exception |

The daily scan's log has only the number of findings. The list is under
**Security > Code scanning**, which needs write access to the repository.

## Fix a finding

1. Find what brings the package in:
   - **Python:** `components/<name>/`. Update `environment.yml` or `requirements.in`, then run `./lock`.
   - **npm / Yarn:** in a folder with `package-lock.json`, run
     `npm update <package> --package-lock-only --ignore-scripts`; for `jupyterlab-freebrowse` (`yarn.lock`), update its `./lock` and re-run it.
   - **`jupyterlab-myst`:** add an override to its `./lock`, then run it.
   - **Ubuntu packages:** move `APT_SNAPSHOT` in `docker-bake.hcl` to a later date.
   - **A bundled program:** its version and checksum are in `docker-bake.hcl`.
2. Open a pull request. Its own scan shows whether the finding is gone.
3. After the merge, wait for main's **Image** run to publish. The alert closes at the
   next daily scan, or run it now: `gh workflow run published-scan.yml`.

If main already has the fix, only step 3 is left.

## Accept a finding

Only when there is no usable fix **and** the flaw cannot be reached in our images.
Say why in the line, and give a date to look again. Where a build test can prove the
reason, add one to the component.

| File | For | Line |
|---|---|---|
| [`.github/scan-exceptions.txt`](../.github/scan-exceptions.txt) | Trivy | `<advisory> <package> <version> <target> <HIGH\|CRITICAL> <YYYY-MM-DD> # <reason>` |
| [`.github/pip-audit-ignore.txt`](../.github/pip-audit-ignore.txt) | Python packages in OSV | `<advisory> <YYYY-MM-DD> # <reason>` |

Copy the names from the log. An exception covers one version, so an update of the
package needs a new decision. npm findings have no exceptions file.

## Dates to look again

The date itself still passes; the checks fail from the next day, in UTC. The two
files above are the current list.

| Last day | Finding | Then red |
|---|---|---|
| 21 January 2027 | `pillow` 13.0.0 (moderate) | Quality, Image and Published image scan |
| 31 January 2027 | `Zlib_jll`, bundled with Julia 1.14 | Image and Published image scan |
| 22 March 2027 | `setuptools`; `docker/docker` in Apptainer (3); `MbedTLS_jll` (3) | Image and Published image scan |

# Windows environment inspection

Reverified during CP00-Q on 2026-12-04 from PowerShell in `E:\FlowDesk`. Tool versions establish CLI access. Engine reachability was checked separately.

| Tool | Observed version and status |
| --- | --- |
| Git | 2.50.1.windows.1 resolved and operational for read-only GitHub inspection, clone and local Git. |
| Python | PATH points to CPython 3.14.0, which ran a standard-library probe. `py -0p` also listed 3.11 and 3.10. `py -3.12 --version` exited 103, but uv discovered Anaconda CPython 3.12.8 and direct invocation succeeded. No clean, current project interpreter was provisioned. |
| uv | 0.13.7 resolved and ran offline installed-interpreter discovery. Dependency locking/sync deferred. |
| Node.js and npm | Node v24.12.0 and npm 11.6.2 resolved and responded. Node also ran a local module probe. |
| pnpm | 11.25.0 resolved via Codex's bundled fallback and responded. Corepack resolved on PATH. An independently pinned pnpm install and project compatibility are unverified. |
| Docker and Compose | Docker client and server 29.9.3. Compose v5.7.1. Context `desktop-linux` selects the Desktop Linux named pipe. Both `docker version` and `docker info` exited 0, and `docker info` reported Linux. |
| GitHub CLI | `gh` did not resolve on PATH. Git transport worked. |
| PowerShell | 7.6.9 ran all host probes. |
| Ollama | Client 0.40.16 resolved. The version command exited 0 with a warning that no running instance could be reached. No inference check was authorized. |
| WSL | `wsl --status` and `wsl -l -v` exited 0. Default installation version 2, Docker Desktop registration version 2. The WSL list showed stopped distributions at its sample while the Docker server probes independently succeeded. |

Windows 11 Pro Education Insider Preview build 26340. AMD Ryzen 7 6800H, 8 cores and 16 logical processors, hypervisor present. Total RAM 15.25 GiB, with 5.98 GiB free in the host snapshot. The Docker server reported 16 logical CPUs and about 7.38 GiB of VM memory. Free disk was 90.73 GiB on C: and 142.29 GiB on E:. Ports 3000, 8000, 55432 and 6379 had no listeners. Port 5432 had two listeners under a single process. Recheck before any bind and leave the existing service alone.

## Docker preflight and owner troubleshooting

The prior CP00 observation was a missing Linux-engine named pipe. The cause was not established. Docker Desktop being stopped or still starting is consistent with that symptom. CP00-Q observed Desktop/backend processes and a reachable Linux server, so no recovery action is currently indicated. A server response proves engine reachability, and CP01 must still prove actual builds and service startup.

When CP01 is authorized, run `docker context show`, `docker context ls`, `docker --context desktop-linux version`, and `docker --context desktop-linux info --format 'engine={{.ServerVersion}} os={{.OSType}}'`. Require the expected server and `os=linux`. If the pipe is absent again, open Docker Desktop from Start if it is closed, wait for the Linux engine to report ready, and repeat the explicit context probes. If failure persists, capture the Desktop Troubleshoot diagnostics and `wsl --status` / `wsl -l -v` output before changing anything. Escalate persistent engine failures for owner diagnosis, preserving other projects and volumes. [Docker Desktop troubleshooting](https://docs.docker.com/desktop/troubleshoot-and-support/troubleshoot/)

## Toolchain for CP01

| Component | Candidate and compatibility | Pin and setup after authorization |
| --- | --- | --- |
| Python | CPython **3.12.16** candidate with application range `>=3.12,<3.13`. The branch receives security fixes. Python.org publishes this patch as source only, and Astral publishes managed builds. | Put the exact patch in `apps/api/.python-version`. Use a uv-managed interpreter for Windows and a verified `python:3.12.16-slim-bookworm` digest candidate for Linux. Verify versions inside each environment. [CPython release](https://www.python.org/downloads/release/python-31216/), [Astral builds](https://github.com/astral-sh/python-build-standalone/releases), [official Python image tags](https://github.com/docker-library/official-images/blob/master/library/python) |
| uv | **0.13.7** initial pin. Exact artifact/managed interpreter availability still needs verification on the target. | Use the reviewed executable or pinned CI/image artifact and record version and origin. Run `uv python install 3.12.16` only in CP01. Verify with `uv python find --managed-python 3.12.16` and `uv run --project apps/api --no-sync python --version` after sync. Commit `apps/api/uv.lock` and enforce `uv sync --locked` with managed Python explicitly selected on Windows. The container uses its declared Python. [uv release](https://github.com/astral-sh/uv/releases/tag/0.13.7), [managed Python](https://docs.astral.sh/uv/concepts/python-versions/), [lock enforcement](https://docs.astral.sh/uv/concepts/projects/sync/) |
| Node.js | **24.23.0 LTS** candidate, with engine range `>=24 <25`. Current Next.js docs give minimum Node 20.9. Review intervening security patches before locking. | Use a verified Node archive locally and exact version in CI and the pinned image. Document any session-local PATH used for Node subprocesses. Verify `Get-Command node` and `node --version`. [Node release](https://nodejs.org/en/blog/release/v24.23.0), [Next.js compatibility](https://nextjs.org/docs/app/getting-started/installation) |
| pnpm | **12.4.0** candidate. Upstream describes native Windows and Linux builds on the 12.x line. Validate its selected release and Next.js build in both environments. | Verify the upstream standalone artifact and checksum or provenance. Use an ignored project-local executable on Windows and the same exact version from a verified CI/image artifact. Record `pnpm@12.4.0` in `packageManager`, commit `apps/web/pnpm-lock.yaml` and enforce the executable version and `install --frozen-lockfile`. [pnpm release](https://github.com/pnpm/pnpm/releases/tag/v12.4.0), [platform support](https://pnpm.io/installation), [frozen install](https://pnpm.io/cli/install) |

These are reviewed candidates, not an installed project environment. The offline uv discovery found the existing Anaconda interpreter and returned no installed 3.12.16 match. A clean project sync must succeed on the selected platform before accepting the pins. Keep Windows application dependencies in the project virtual environment, frontend dependencies in its project workspace, and production dependencies in their build images. GitHub CLI and Ollama remain optional. See the [CP01 preflight and verification commands](checkpoints/CP01-plan.md).

## CP01 toolchain observation

The Windows setup installed uv-managed CPython 3.12.16 under the ignored `.toolchain` directory. The resolved [Astral artifact](https://releases.astral.sh/github/python-build-standalone/releases/download/20261026/cpython-3.12.16%2B20261026-x86_64-pc-windows-msvc-install_only_stripped.tar.gz) is from the 20261026 release. Project-local Node 24.23.0 and pnpm 12.4.0 passed archive checksum verification and frozen install. Linux service images were pinned by digest. See [CP01 evidence](checkpoints/CP01.md) for runtime versions and measurements.

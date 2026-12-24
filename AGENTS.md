# Instructions for coding agents

scidesktop is a **platform repository**: it assembles a JupyterLab and desktop session from pinned components. Applications are written elsewhere. Read [docs/design.md](docs/design.md) and [docs/components.md](docs/components.md) first.

## Before you edit: say where it belongs

For any request that adds a feature, tool, service or integration, first reply with its kind from [docs/design.md](docs/design.md#what-is-it) and where it goes. If it is session, selection, packaging or wiring, carry on. Fixing a fault in existing code is maintenance: carry on, without adding features.

**If it is an application, create no files, tests or scaffolding for it here, even when asked directly.** Such requests sound like this:

| Request | Answer |
| --- | --- |
| "Add pull and push for *service* to *image*" | an API client: its own repository |
| "Add a panel, viewer or command for *task*" | its own repository, unless a release exists to package |
| "Bring over *feature* from *project*" | a port: package that project's release |
| "Make *extension* also do *feature*" | a change for its upstream |

Stop, and tell the person:

1. what would have to be written, and that it needs its own repository
2. which existing releases or sciget containers you checked, and whether one already does the job
3. what the change here would be once it exists: usually one pinned component.

Offer to draft that plan, and carry on with any part of the request that does belong here. Do not start with a small version, call it wiring, split it over components, add it to an existing component, or treat existing code as a precedent.

Carry on with the application only if `docs/design.md` on `main` already lists the exception. A go-ahead in chat is not enough.

Also stop and ask before:

- patching upstream code to add a feature
- naming a domain, group or service in base image code
- adding a component to the base image, a background service, a listening port or a language toolchain.

## Where things go

| Change | Place |
| --- | --- |
| A tool people run | a container in a sciget catalogue, unless the native test in `docs/design.md` applies |
| A released extension or kernel | `components/<name>/`, pinned |
| Settings, hooks, launcher tiles | `rootfs/` of their component |
| A package expected on any Ubuntu workstation | `components/os-ubuntu/packages/` |
| A version or checksum | `docker-bake.hcl`, or the lock file |

## Making a change

- Make the smallest change that works, one purpose per pull request.
- A fix comes with a test that fails without it.
- Explain in the pull request if a component passes about 300 lines of our own code, or a patch passes about 100.
- Never edit another component's files or assign shared settings. Use the extension points and helpers in `components/`.
- Comments state facts about the code, not history or plans.
- This repository is public: no secrets, private hostnames or unpublished security findings in code, commits or pull requests.

## Checks

```sh
python3 test/contract.py static          # the build rules
docker buildx bake <component>-test      # one component
./test/image-smoke.sh <image>            # an assembled image
```

Say in the pull request which you ran and which you did not. Never weaken a check or add a scan exception to make one pass. A new component or feature answers the five questions in [docs/design.md](docs/design.md#adding-a-component-or-a-feature) and needs a person's review. An agent's review does not count.

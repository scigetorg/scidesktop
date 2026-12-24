# Design: what belongs in scidesktop

scidesktop is a platform. It assembles a browser session (JupyterLab, a desktop and the services behind them) and gives other software places to plug in. It is not where that software is written.

This page decides **whether** something belongs here. [components.md](components.md) covers how to build a component once it does, [images.md](images.md) how images are assembled, and [base-image.md](base-image.md) the layers.

## The rule

**scidesktop holds the code that runs the session, and the packaging of software released elsewhere. Software with its own features has its own repository and releases, including software we write, and scidesktop installs a pinned release.**

An existing component is not a precedent. Components older than this page are reviewed against it separately.

## What is it?

Ask about the code that would be maintained here, not the product it installs. Take each part of a mixed request separately. Ask in order; the first yes decides.

| | Question | Kind | Here? |
| --- | --- | --- | --- |
| 1 | Does the session need it to start, stop, be reached, be diagnosed, or find and open installed tools, whichever tools those are? | **Session** | yes |
| 2 | Is it only data that chooses or configures tools: a catalogue, package list, settings, agent instructions? | **Selection** | yes |
| 3 | Does it only install, start, configure or proxy software released elsewhere, without adding features for users? | **Packaging** or **wiring** | yes |
| 4 | Anything else | **Application** | no |

If in doubt, ask **what does the work the user wants?** Opening a configured address is wiring; browsing a data service and copying its files is an application. Showing progress while a tool opens is session code; managing that tool's jobs is an application.

Other signs of an application: it speaks an outside service's API, it was ported from another project, it would work without scidesktop, or users would ask for features in it by name.

The answer is the same for a new component, a feature added to an existing one, a hook, a helper or a patch. Size is a prompt, not the test: a change that takes a component past about 300 lines of our own code, patches included (not tests, lock files or data), explains why.

Also not here:

- **Clients for one group's service.** The client belongs to the project or group that owns the service.
- **Forks.** A patch is narrow, names its upstream issue or pull request, and says when it can go. One that adds a feature is a fork: it goes upstream or in its own repository. One over about 100 changed lines explains why it is not a fork. Scripts injected at run time count as patches.
- **Content.** Courses, datasets, notebooks and workflow collections are fetched from their own repository at a pinned commit.

## Where new software goes

Take the first that fits.

1. **A package expected on any Ubuntu workstation:** `os-ubuntu`. Research and domain tools never go there, even when apt has them.
2. **An extension, a kernel, or a service the session itself uses:** a component that installs the pinned release. A tool with a web page is still a tool: see 4.
3. **Libraries for a domain's notebooks:** one locked `<domain>-env` kernel in that domain's image. It holds what people import. Command-line tools follow 4, even when they come with a library.
4. **A tool people run:** a container in a sciget catalogue. It is native only if a session service or kernel cannot work without it, it starts containers or cluster jobs itself, or it fails in a container. Say which. Convenience is not a reason.
5. **Something we must write:** its own repository first, then 2 or 4.

## Base image or domain image

- The base holds what every domain needs. Every image pays for it in size, start time, updates and tests.
- Code in a base component does not name a domain, group or image. A domain image adds those through an extension point. The shared sources that tools are delivered from (sciget catalogues, CVMFS repositories) are configuration, and may be named.
- An optional service starts on demand, or when an operator turns it on. An image that starts one by default needs an exception. A service that listens needs its own login, or a listener other users cannot reach.

## Extension points

A component never writes into another's folder. It uses another only through a documented command or [shared place](components.md#shared-places). What it cannot work without is listed in its `needs`; anything optional has a fallback. If that is not enough, build the missing extension point as its own change. The same code in a second component is also a sign that one is missing.

## Dependencies we own

An in-house project used here has its own repository, a named owner, tests and versioned releases. It installs without scidesktop, and is pinned and updated here like any other dependency.

## Exceptions

An exception is merged into this table in its own pull request, before the code it allows. It covers only the scope written here. After the review date it is renewed or removed.

| Component | Scope and reason | Owner | Review by | Ends when |
| --- | --- | --- | --- | --- |

## Adding a component or a feature

The pull request states:

1. which kind each part is, and the question above that decided it
2. where the software is released, or why it is session code
3. how it runs, and why any native part cannot be a container
4. which images get it, and for the base, why every domain needs it
5. who will maintain it.

It needs an approving review from a person other than its author. If it is for a particular group, that includes the person responsible for that group's project.

# Preparing a release

Version 1.0.1 fixes temporary test storage cleanup and preserves named live tables and exclusive scoped cleanup. An existing v2 namespace retains its format until the first durable table preparation. Qualify file-only reopen and the table extension separately on disposable stores. Preserve all previous tags and artifacts. GitHub Releases records actual publication status; the changelog states capability scope, not authority to publish.

## Build local artifacts

Work from this standalone package directory with `uv` installed. The managed runtime, development lockfile and build backend version are declared here. These commands build local artifacts and do not upload them.

```bash
uv sync --locked --managed-python
```

Create a fresh directory for the artifacts and clean-install check:

```bash
CASTLE_RELEASE_DIR=$(mktemp -d "${TMPDIR:-/tmp}/castle-release.XXXXXX")
```

```bash
uv build --out-dir "$CASTLE_RELEASE_DIR/dist"
```

Inspect both the wheel and source archive before approving them. Each must include the MIT license; the source archive must include the package source, README, changelog and this procedure. The wheel must contain only package modules, distribution metadata and license material. Neither artifact may include stores, private inputs, credentials, repository planning or execution evidence. Check the metadata version against `castle.__version__`, record the archive hashes and tool versions, and retain the exact artifacts being considered for publication.

## Disposable clean-install check

Create an environment outside this checkout so an import cannot accidentally come from the source directory:

```bash
uv venv --managed-python --python 3.12 "$CASTLE_RELEASE_DIR/venv"
```

Install the exact wheel without resolving runtime dependencies:

```bash
uv pip install --python "$CASTLE_RELEASE_DIR/venv/bin/python" --no-deps "$CASTLE_RELEASE_DIR/dist/castle-1.0.1-py3-none-any.whl"
```

```bash
cd "$CASTLE_RELEASE_DIR"
```

```bash
./venv/bin/python -c 'import castle; print(castle.__version__, castle.__file__)'
```

Expect version `1.0.1` and a module path inside this new environment. Inspect the actual command inventory:

```bash
./venv/bin/castle --help
```

Create only disposable input:

```bash
mkdir source
```

```bash
printf 'disposable release smoke input\n' > source/example.txt
```

```bash
./venv/bin/castle init --root store
```

```bash
./venv/bin/castle ingest --root store --source source --source-id release-smoke
```

```bash
./venv/bin/castle stat --root store
```

```bash
./venv/bin/castle verify --root store
```

Expect one stored object and a clean verification. Rebuild and verify the derived index:

```bash
./venv/bin/castle rebuild-index --root store
```

```bash
./venv/bin/castle verify --root store
```

Repeat artifact installation and the smoke on each release platform. Repository maintainers run `./bin/check` on macOS and Linux against the exact candidate. The README’s disposable excision walkthrough supplies the library recovery demo; its human acceptance remains separate from the CLI smoke.

## Maintainer release decisions

For an authorized release, the worker selects and records the SemVer bump and rationale from the changes since the last release. Use a patch for compatible fixes, a minor version for compatible additions and a major version for incompatible changes. Honor any version constraint set by the owner. Version selection grants no authority to change compatibility, waive a check or publish.

Before tagging or uploading, verify the candidate commit, capabilities and artifact hashes against the authorized scope. Run the clean-install smoke on each supported platform and record results. A registry release would require separate authorization, name availability and publication credentials.

Persisted schema identifiers are part of the data format, not cosmetic package labels. Any change requires an explicit compatibility and migration design. No release step here migrates live stores or grants permission to operate on real data.

Record the accepted commit, artifact hashes, build/runtime versions and macOS/Linux results. Publish only the inspected wheel and source archive plus their inspected SHA256SUMS file. This procedure does not itself create a tag, upload a package, change a remote or rewrite history.


## Namespace release qualification

Before tagging or uploading, record the exact artifacts and verify the release disclosures. The repository's `.github/scripts/package-qualify.py` is the shared local/CI qualification driver: provide the resolved installed uv via --uv and an absent external directory via --output. It builds and independently allowlists the wheel/sdist, checks metadata/license/backend, records exact hashes, safely unpacks the validated sdist and builds its wheel with the pinned backend. Each wheel is installed without runtime dependency resolution into its own external environment, then the existing installed smoke exercises CAS-only commands, namespace create/replace/retry, stable IDs, empty directories, snapshot export, Delete retention, historical inventory/preview and explicit-root library Excise/recovery. The source archive itself is not claimed to be installed bytes; the rebuilt wheel's hash/generator records that chain.

Record the native and Linux candidate/artifact/runtime/filesystem results and all Darwin-only cases unrun on Linux. Consult NAMESPACE_ENVIRONMENT.md for the complete host/protected qualification matrix. Local synthetic tests, process kills and injected sync failures do not certify hardware power loss, physical erasure, native VFS coverage, encrypted custody or external backups. Manual namespace error/naming/retry-window judgment and a qualified consumer release remain open owner criteria. No command here tags, publishes, uploads or operates on live data.


## Publication decision procedure

The intended existing destination is the public wolfmcnally/castle GitHub repository and its GitHub Releases assets. The prepared release target is version 1.1.0, tag v1.1.0. Query implementation and local qualification do not authorize pushing, tagging or publishing this candidate. The owner must currently authorize the release, tagging and public distribution at this destination within the stated scope. The worker inspects the source commit and all unpushed history, verifies the wheel, source archive and matching SHA256SUMS, and checks the capability, platform and privacy disclosures. Record the commit and hashes and publish only those verified files. An ordinary release within that authorization needs no second approval of its version, commit or hashes. Stop for an owner decision on any exception, new disclosure, changed scope, additional artifact or new destination. No package registry or PyPI publication is included. Preparation alone authorizes no tag, source push, release creation or upload; all previously published release bytes must remain unchanged. GitHub Releases records publication status.

Before publication, review [plain privacy and publication limits](NAMESPACE_ENVIRONMENT.md#plain-privacy-and-publication-limits), the source/history disclosure findings, actual platform results/skips and the exact retained artifact hashes. Source history and release-package allowlists are separate scopes. Manual namespace usability remains an owner judgment; encrypted custody, native VFS/device hardware power loss, physical erasure, live-data adoption and external copies remain unqualified and outside the proposed claim.


## Delete/Excise corrective release

The operator's scoped instruction for version 0.2.1 is: “I approve a full tagged release of Castle with the Delete/Excise improvements.” It authorizes the qualified release at the existing public GitHub destination, including its commit/tag and inspected wheel, source archive and SHA256SUMS; it does not authorize PyPI, live stores, new access or downstream adoption. Preserve previous releases. Record this exact instruction in the phase END block rather than requesting the same permission again.

Before tag/release publication, compare every qualified package/source input against the committed candidate, confirm clean checkout/current remote state, push master and observe actual required CI success for that exact commit. Then create/push the scoped tag, verify tag-triggered qualification, and create the release with only those three exact assets. On an uncertain external outcome, inspect remote refs/release/assets before any retry and never duplicate an upload blindly. Download all assets and compare bytes/hashes, verify remote master/tag identity and public release visibility. Record real warnings/skips and qualification limits; synthetic tests do not certify physical erasure or hardware power loss.

Installed wheel and source-rebuilt-wheel smokes additionally exercise Delete retention, historical inventory, exact closure preview, library Excise of actual new/replaced bytes and file metadata, one epoch/revision advance, successor CLI agreement and repeated explicit-root recovery. This is the public workflow, not direct SQL seeding or a source import fallback.


## Read-only release scope

The operator authorized autonomous delivery of the read-only namespace improvement and its existing GitHub release route. Version 0.3.0 is the additive API release; preserve every earlier tag and asset. Qualify the exact public source tree and inspected wheel/sdist/SHA256SUMS, observe exact master and tag CI, and verify all downloaded assets. No PyPI, live-store operation, new grant, protected deployment or caller-repository adoption is included. Private execution records remain in their original durable home and are not public release inputs.


## Touched-record release scope

The operator directed delivery of Castle as soon as possible after the touched-record namespace work, through the existing GitHub release route; the operator's standing direction lets agents commit and push qualified work. Version 0.4.0 changes the namespace database format to v2, so existing namespaces need the explicit backed-up migration before they open; content-store formats are unchanged. Qualify the exact public source tree and inspected wheel/sdist/SHA256SUMS on macOS and Linux, observe exact master and tag CI, and verify all downloaded assets. Preserve every earlier tag and asset. No PyPI, live-store migration, new grant, protected deployment or caller-repository adoption is included.

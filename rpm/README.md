# Build openEuler RPMs

Run from `rpm/` in an openEuler VM or container as a **non-root** user. Install Git, GNU tar, `rpmbuild`, `rpmdevtools`, and the `BuildRequires` in the [CRIU](criu/criu.spec) and [ckptd](ckptd/ckptd.spec) specs. Initialize the CRIU submodule before building CRIU.

```sh
bash build.sh criu     # CRIU and its subpackages
bash build.sh ckptd    # Python checkpoint manager only
bash build.sh          # both, equivalent to build.sh all
```

The script uses `rpm/rpmbuild/` relative to the repository root. Find architecture-specific binaries under `RPMS/<arch>/`, architecture-independent packages under `RPMS/noarch/`, and source packages under `SRPMS/`. The script lists RPM paths when it finishes; the list can include older builds.

## What goes into the archives?

CRIU comes from `git archive HEAD` in the submodule. Uncommitted edits, compiled objects, and build-generated architecture symlinks are excluded. `ckptd` comes from the working directory with Python and pytest caches excluded. Use a clean checkout for release builds and keep the Python project version aligned with its spec.

## Release workflow

The [GitHub Actions workflow](../.github/workflows/build-rpm.yml) builds in an openEuler container. A `v*` tag on the parent repository supplies the package version and triggers a release upload. A manual run on a branch uploads a workflow artifact instead. Review the workflow for the exact dependency list and build-user setup.

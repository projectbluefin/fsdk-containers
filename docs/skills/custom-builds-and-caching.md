---
name: custom-builds-and-caching
version: "1.1"
last_updated: 2026-10-16
id: custom-builds-and-caching
one_line_purpose: Configure custom BuildStream builds and CAS cache servers for forks and CI.
entry_point: docs/skills/custom-builds-and-caching.md
category: ci-ops
mcp_compliance_level: partial
optimization_status: draft
status: active
dependencies: []
tags: [buildstream, caching, cas, forks]
description: "Guide for developers and agents to configure custom BuildStream builds and cache servers, including GHA caching."
metadata:
  type: procedure
---

# Custom Builds and Caching

This guide explains how developers and LLM agents who clone or fork this repository can configure their own custom builds, maintain them in GitHub Actions, and utilize caching (both the public GNOME and FSDK caches and their own custom caches).

## Caching Architecture

BuildStream 2 is designed with a strong cache-sharing model. In `project.conf`, the repository is pre-configured with two public, read-only (pull-only) cache servers:
- **GNOME Build Meta Cache:** `https://gbm.gnome.org:11003` (provides pre-built core elements from GNOME and FSDK)
- **Project Bluefin Cache:** `https://cache.projectbluefin.io:11001` (provides pre-built base and runtime elements for fsdk-containers)

Because these are pre-configured in `project.conf`, any local build or GitHub Actions workflow automatically pulls pre-built layers. You do not need to rebuild the entire Freedesktop SDK from scratch.

Adding a pull cache is a trust-policy change, not only a performance tweak.
Extending the FSDK junction's artifact remotes trusts that cache's writers for
the entire toolchain (including gcc, glibc and OpenSSL), not just this project's
images. Require explicit maintainer approval for that broader trust boundary;
green image builds and general backlog authorization do not establish it.
Read-only PR jobs also cannot prove push coverage: inspect the trusted runner's
user configuration for each project before claiming junction artifacts are shared.

---

## Local Custom Builds

When running custom builds locally, you can configure your own writeable cache or override/augment the defaults using the BuildStream user configuration file.

### User Configuration File
The user configuration is located at `~/.config/buildstream.conf`.

### Setting Up a Custom Local Push Cache
To push your locally built artifacts to your own self-hosted BuildStream CAS (Content Addressable Storage) server, add the following to `~/.config/buildstream.conf`:

```yaml
projects:
  fsdk-containers:
    artifacts:
      # Set to false to keep using the GNOME/Bluefin public pull-caches alongside your own
      override-project-caches: false
      servers:
      - url: https://your-custom-cas-server:11001
        push: true
        auth:
          server-cert: /path/to/server.crt
          client-cert: /path/to/client.crt
          client-key: /path/to/client.key
```

The `projects:` key matches the BuildStream project name, so this entry only
covers `fsdk-containers` elements. Junctioned elements (`freedesktop-sdk.bst:*`,
including patched FSDK elements such as the printing stack) belong to project
`freedesktop-sdk` and are not pushed by it. To push those too, add the same
`artifacts:` block under `freedesktop-sdk:` (and `gnome:` for
gnome-build-meta elements), or use a top-level `artifacts:` block that applies to every project.

If you do not have certificates (e.g. testing over localhost or a secure private network), you can omit the `auth` section or use an unencrypted server:

```yaml
projects:
  fsdk-containers:
    artifacts:
      override-project-caches: false
      servers:
      - url: http://localhost:11001
        push: true
```

---

## GitHub Actions: Fork and Custom Build Configuration

When a user or agent forks or clones this repository, the GitHub Actions workflows (`.github/workflows/build.yml`) run automatically under their own GitHub namespace.

### 1. Registry Destination (GHCR)
The workflows are pre-configured to dynamically detect the repository owner and publish to their GitHub Container Registry:
- Image name template: `ghcr.io/${{ github.repository_owner }}/<image>`
- Push credentials: Uses the built-in `${{ secrets.GITHUB_TOKEN }}` which has write access.
- Publication only runs on `push`/`workflow_dispatch` from `main`; manual runs on
  other branches build and verify only. `pull_request` jobs are
  read-only (`contents: read`, no login/push anywhere in them), so fork PRs
  build but never publish.

**Agent action required:** Ensure that GHA Workflow permissions are set to "Read and write permissions" (under Repository Settings > Actions > General > Workflow permissions) so the `GITHUB_TOKEN` is allowed to push packages.

### 2. Speeding Up Builds with GitHub Actions Local Cache
By default, the workflow does not cache the local build artifacts produced by BuildStream because they can be large. However, for active development branches, you can speed up builds by adding GHA's `actions/cache` to cache BuildStream's local directory (`~/.cache/buildstream`).

The production image matrix intentionally relies on the shared BuildStream
pull caches above instead: a GitHub Actions cache becomes available only after
its job finishes, so it cannot make concurrent image matrix siblings faster,
and repository cache quota is limited. Prefer a remote CAS for artifacts that
must be shared across CI targets; use a local Actions cache only for
short-lived, measured branch workflows and partition its key by architecture
and BuildStream descriptors.

Add the step to the per-arch `build` job in `.github/workflows/oci-images.yml`
(the actual OCI build/manifest reusable workflow; `build.yml` is only the
caller) after checkout:

```yaml
      - name: Cache BuildStream Local Directory
        uses: actions/cache@55cc8345863c7cc4c66a329aec7e433d2d1c52a9 # v6
        with:
          path: ~/.cache/buildstream
          key: bst-cache-${{ runner.os }}-${{ runner.arch }}-${{ hashFiles('project.conf', 'elements/**') }}
          restore-keys: |
            bst-cache-${{ runner.os }}-${{ runner.arch }}-
```

*Note: GitHub Actions has a 10GB total cache limit per repository. BuildStream
local caches can grow quickly. `runner.arch` matters: the x86_64 and aarch64
legs both report `runner.os == Linux`, so an os-only key cross-contaminates
arches. Monitor usage.*

### 3. Setting Up Custom Push CAS in GitHub Actions
For enterprise or heavy development workflows, using a remote BuildStream CAS (remote cache server) is recommended. To set this up in GitHub Actions:

1. Deploy a BuildStream CAS server (using BuildGrid, BuildBarn, or a simple `buildstream-share` container).
2. Store the CAS client certificates as GHA secrets in your repository:
   - `BST_CLIENT_CERT`
   - `BST_CLIENT_KEY`
   - `BST_SERVER_CERT`
3. Modify the workflow step to write these secrets to the runner's filesystem and create a custom user configuration. For example:

```yaml
      - name: Configure Custom BuildStream Push Cache
        run: |
          mkdir -p ~/.config
          mkdir -p ~/.certs
          echo "${{ secrets.BST_CLIENT_CERT }}" > ~/.certs/client.crt
          echo "${{ secrets.BST_CLIENT_KEY }}" > ~/.certs/client.key
          echo "${{ secrets.BST_SERVER_CERT }}" > ~/.certs/server.crt
          
          cat <<EOF > ~/.config/buildstream.conf
          projects:
            fsdk-containers:
              artifacts:
                override-project-caches: false
                servers:
                - url: https://your-custom-cas-server:11001
                  push: true
                  auth:
                    server-cert: /home/runner/.certs/server.crt
                    client-cert: /home/runner/.certs/client.crt
                    client-key: /home/runner/.certs/client.key
          EOF
```

This configuration ensures BuildStream pushes newly compiled artifacts back to your server, dramatically reducing subsequent build times.

## Maintaining Custom Builds (For AI Agents)

When an AI agent is tasked with maintaining or updating a custom build of these images in a fork or clone:

1. **Verify the baseline:** Run `just validate` to ensure the project graph resolves correctly using the public pull caches.
2. **Setup a devcontainer:** If working on a remote machine, utilize the devcontainer settings to ensure you are running in a consistent workspace environment (utilizing `podman` and `just`).
3. **Configure the target registry:** Ensure `image_registry` in the `Justfile` or `BUILD_IMAGE_REGISTRY` environment variable is pointing to the custom registry where you have push permission.
4. **Trigger tests:** After modifying elements, always execute `just build && just verify` before pushing or creating a PR. No build should be pushed to a testing branch without verified local or remote test results.

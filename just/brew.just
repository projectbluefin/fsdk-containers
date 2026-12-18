# -- Homebrew nspawn machine image -------------------------------------------
# NOT distroless: a full dev-environment raw EROFS machine plus the compatible
# machinectl import-tar rootfs (see docs/skills/nspawn-machine-image.md).
# Release pin lives in elements/brew/brew-prefix.bst (`track:`); Renovate bumps it there.
brew_version := `sed -n 's/^  track: //p' elements/brew/brew-prefix.bst`
brew_commit := `grep '^  ref:' elements/brew/brew-prefix.bst | cut -d g -f 2`

# Consumer/source behavior tests only; no image build.
[group('brew')]
brew-check:
    python3 -m unittest discover -s tests -p 'test_brew*.py' -v

# Build both Brew machine formats (not OCI).
[group('brew')]
build-brew:
    #!/usr/bin/env bash
    set -euo pipefail
    echo "==> Fetching gnome-build-meta junction..."
    for attempt in 1 2 3 4 5; do
        if just bst source fetch gnome-build-meta.bst; then
            break
        fi
        echo "bst source fetch failed (attempt ${attempt}/5)" >&2
        if [[ "$attempt" -eq 5 ]]; then exit 1; fi
        sleep 15
    done
    just bst build oci/brew-nspawn.bst

# Export raw EROFS + the existing rootfs tar + SHA256SUMS to dist/.
[group('brew')]
export-brew: build-brew
    rm -rf dist
    just bst artifact checkout oci/brew-nspawn.bst --directory dist
    @echo "==> wrote:" && ls -lh dist/

# Verify actual rootfs symlink targets, Git identity, Ruby and ELF closure in both.
[group('brew')]
verify-brew: export-brew
    python3 scripts/verify_brew.py dist "{{brew_version}}" "{{brew_commit}}"

# Boot the raw machine with no external network; exercise real guest user scopes.
[group('brew')]
verify-brew-boot: verify-brew
    sudo tests/brew-boot.sh "dist/homebrew-env-{{brew_version}}.raw.zst"

# Install and configure the local brew nspawn container (requires sudo).
[group('brew')]
install-brew format="raw": verify-brew
    #!/usr/bin/env bash
    set -euo pipefail
    case "{{format}}" in raw|tar) ;; *) echo 'format must be raw or tar' >&2; exit 1;; esac
    T="dist/homebrew-env-{{brew_version}}.{{format}}.zst"
    [ -f "$T" ] || { echo "FAIL: $T not found"; exit 1; }

    # Seed only a pristine prefix, never overwrite the owner's installed tools.
    sudo mkdir -p /home/linuxbrew/.linuxbrew
    if ! sudo test -x /home/linuxbrew/.linuxbrew/bin/brew; then
        if [[ -n $(sudo find /home/linuxbrew/.linuxbrew -mindepth 1 -print -quit) ]]; then
            echo 'Existing nonempty Linuxbrew prefix is not initialized; refusing overwrite' >&2
            exit 1
        fi
        stage=$(mktemp -d)
        trap 'sudo rm -rf "$stage"' EXIT
        if [[ "{{format}}" == raw ]]; then
            zstd -dc "$T" > "$stage/machine.raw"
            fsck.erofs --extract="$stage/root" "$stage/machine.raw"
            seed="$stage/root/usr/share/bluefin/homebrew-seed"
        else
            mkdir -p "$stage/root"
            tar --zstd --no-same-owner -xf "$T" -C "$stage/root"
            seed="$stage/root/home/linuxbrew/.linuxbrew"
        fi
        sudo cp -a "$seed/." /home/linuxbrew/.linuxbrew/
    fi
    sudo chown -R 1001:1001 /home/linuxbrew

    echo "==> Importing brew container as machine 'homebrew'..."
    if sudo machinectl list-images --no-legend | grep -q "^homebrew\b"; then
        echo "==> Removing existing homebrew machine image..."
        sudo machinectl terminate homebrew >/dev/null 2>&1 || true
        sudo machinectl remove homebrew || true
    fi
    sudo machinectl import-{{format}} "$T" homebrew

    echo "==> Setting up nspawn configuration at /etc/systemd/nspawn/homebrew.nspawn..."
    sudo mkdir -p /etc/systemd/nspawn
    { \
        echo "[Exec]"; \
        echo "PrivateUsers=no"; \
        echo "ResolvConf=bind-host"; \
        echo "DropCapability=CAP_SYS_ADMIN CAP_SYS_PTRACE CAP_NET_ADMIN CAP_SYS_RAWIO CAP_SYS_MODULE CAP_AUDIT_CONTROL"; \
        echo "SystemCallFilter=~@mount @reboot @swap @obsolete"; \
        echo "NoNewPrivileges=yes"; \
        echo ""; \
        echo "[Files]"; \
        echo "Volatile=overlay"; \
        echo "Bind=/home/linuxbrew"; \
        echo ""; \
        echo "[Network]"; \
        echo "VirtualEthernet=no"; \
    } | sudo tee /etc/systemd/nspawn/homebrew.nspawn >/dev/null

    # The host bind supplies the single writable owner; the image stays immutable.

    echo "==> Starting homebrew container..."
    sudo machinectl start homebrew
    echo "==> Waiting for systemd inside the container to boot..."
    sleep 3
    echo "==> Homebrew container successfully installed and booted!"
    echo "==> You can now run brew commands using: just run-brew <command>"

# Run a brew command inside the imported homebrew container (e.g. just run-brew install hello).
[group('brew')]
[positional-arguments]
run-brew *ARGS:
    #!/usr/bin/env bash
    set -euo pipefail
    if ! sudo machinectl list --no-legend | grep -q "^homebrew\b"; then
        if sudo machinectl list-images --no-legend | grep -q "^homebrew\b"; then
            echo "==> Starting homebrew container..."
            sudo machinectl start homebrew
            sleep 2
        else
            echo "ERROR: homebrew container is not installed. Run 'just install-brew' first." >&2
            exit 1
        fi
    fi
    sudo systemd-run --quiet --pipe --wait --machine=homebrew --uid=linuxbrew \
        --expand-environment=no --working-directory=/home/linuxbrew \
        --setenv=HOME=/home/linuxbrew --setenv=HOMEBREW_NO_INSTALL_CLEANUP=1 \
        -- /home/linuxbrew/.linuxbrew/bin/brew "$@"

# Stop and remove the homebrew container and its files (requires sudo).
[group('brew')]
uninstall-brew:
    #!/usr/bin/env bash
    set -euo pipefail
    echo "==> Stopping homebrew container..."
    sudo machinectl terminate homebrew >/dev/null 2>&1 || true
    echo "==> Removing homebrew machine image..."
    sudo machinectl remove homebrew >/dev/null 2>&1 || true
    echo "==> Cleaning up /etc/systemd/nspawn/homebrew.nspawn..."
    sudo rm -f /etc/systemd/nspawn/homebrew.nspawn
    echo "==> Done. Note: /home/linuxbrew is left intact. Remove it manually if desired."


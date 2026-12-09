#!/usr/bin/env bash
set -euo pipefail

if [[ "${GITHUB_ACTIONS:-}" != true || -z "${RUNNER_TEMP:-}" ]]; then
    echo "This provisioning script is intended for a disposable GitHub runner." >&2
    exit 1
fi

key="$RUNNER_TEMP/postgresql-archive-key.asc"
curl --fail --show-error --silent --retry 3 \
    https://www.postgresql.org/media/keys/ACCC4CF8.asc --output "$key"
fingerprint="$(gpg --batch --with-colons --show-keys --fingerprint "$key" | awk -F: '$1 == "fpr" { print $10; exit }')"
if [[ "$fingerprint" != B97B0AFCAA1A47F044F244A07FCC7D46ACCC4CF8 ]]; then
    echo "The PGDG APT key fingerprint differs from the official fingerprint." >&2
    exit 1
fi
sudo install -m 0644 "$key" /usr/share/keyrings/sql-optimizer-lab-pgdg.asc
sudo install -d /etc/postgresql-common
printf 'create_main_cluster = false\n' | sudo tee /etc/postgresql-common/createcluster.conf >/dev/null
cat <<'EOF' | sudo tee /etc/apt/sources.list.d/sql-optimizer-lab-pgdg.sources >/dev/null
Types: deb
URIs: https://apt.postgresql.org/pub/repos/apt
Suites: noble-pgdg
Architectures: amd64
Components: main
Signed-By: /usr/share/keyrings/sql-optimizer-lab-pgdg.asc
EOF
sudo apt-get -o Acquire::Retries=3 update
packages=(
    'postgresql-18=18.7-1.pgdg24.04+5'
    'postgresql-client-18=18.7-1.pgdg24.04+5'
    'libpq5=18.7-1.pgdg24.04+2'
)
if dpkg-query -W -f='${db:Status-Status}' libpq-dev 2>/dev/null | grep -Fxq installed; then
    packages+=('libpq-dev=18.7-1.pgdg24.04+2')
fi
sudo apt-get -o Acquire::Retries=3 install -y --no-install-recommends --allow-downgrades "${packages[@]}"
bin=/usr/lib/postgresql/18/bin
version="$("$bin/postgres" --version)"
if [[ "$version" != "postgres (PostgreSQL) 18.7" && "$version" != "postgres (PostgreSQL) 18.7 ("* ]]; then
    echo "Expected native PostgreSQL 18.7, got $version" >&2
    exit 1
fi
printf '%s\n' "$version"
dpkg-query -W postgresql-18 postgresql-client-18 libpq5
printf 'SQL_LAB_PG_BIN=%s\n' "$bin" >>"$GITHUB_ENV"

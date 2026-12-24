#!/bin/sh
# Initialize a NEW instance without loading synthetic business data. Does not start ERP.
set -eu
if [ "$#" -ne 3 ]; then
  echo 'Usage: sh deployment/initialize-instance.sh username display-name /absolute/protected/initial-password-file' >&2
  exit 2
fi
edm_admin_username=$1
edm_admin_name=$2
edm_password_file=$3
case "$edm_password_file" in /*) ;; *) echo 'Password file must have an absolute path' >&2; exit 2 ;; esac
test -f "$edm_password_file"
edm_project_root=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
cd "$edm_project_root"
# Existing accounts cause bootstrap_admin to refuse; they are never replaced or reset.
docker compose run --rm web python manage.py migrate --noinput
docker compose run --rm -v "$edm_password_file:/run/edm-initial-password:ro" web python manage.py bootstrap_admin --username "$edm_admin_username" --name "$edm_admin_name" --password-file /run/edm-initial-password
echo 'Administrator created without demonstration data. Start the service after configuring HTTPS and access hosts.'

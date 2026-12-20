#!/bin/sh
# Application roles for the Northgate database. Passwords come from the environment
# (per lab seed); an empty value leaves the role unable to sign in.
set -e
psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname "$POSTGRES_DB" \
    -v app="${NS_DB_NS_APP_PASSWORD:-}" \
    -v catalog="${NS_DB_NS_CATALOG_PASSWORD:-}" \
    -v staff="${NS_DB_NS_STAFF_PASSWORD:-}" \
    -v rota="${NS_DB_NS_ROTA_PASSWORD:-}" \
    -v owner="${NS_DB_NS_OWNER_PASSWORD:-}" \
    -v inventory="${NS_DB_NS_INVENTORY_PASSWORD:-}" \
    -v stock="${NS_DB_NS_STOCK_PASSWORD:-}" \
    -v reports="${NS_DB_NS_REPORTS_PASSWORD:-}" \
    -v referee="${NS_DB_LAB_REFEREE_PASSWORD:-}" <<'SQL'
CREATE ROLE ns_app LOGIN PASSWORD :'app';
CREATE ROLE ns_catalog LOGIN PASSWORD :'catalog';
CREATE ROLE ns_staff LOGIN PASSWORD :'staff';
CREATE ROLE ns_rota LOGIN PASSWORD :'rota';
CREATE ROLE ns_owner LOGIN PASSWORD :'owner';
CREATE ROLE ns_inventory LOGIN PASSWORD :'inventory';
CREATE ROLE ns_stock LOGIN PASSWORD :'stock';
CREATE ROLE ns_reports LOGIN PASSWORD :'reports';
CREATE ROLE lab_referee LOGIN PASSWORD :'referee';
SQL

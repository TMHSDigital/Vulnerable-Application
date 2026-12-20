'use strict';
const { Pool } = require('pg');

// Every connection setting is spelled out here, from the environment only.
function settings(user, password) {
  return Object.freeze({
    host: process.env.PGHOST || 'ns-db',
    port: Number(process.env.PGPORT || 5432),
    database: process.env.PGDATABASE || 'northgate',
    user,
    password,
    connectionString: undefined,
    ssl: false,
    options: undefined,
    application_name: 'northgate-shop',
    fallback_application_name: undefined,
    client_encoding: undefined,
    binary: false,
    statement_timeout: 15000,
    query_timeout: undefined,
    lock_timeout: undefined,
    idle_in_transaction_session_timeout: undefined,
    connectionTimeoutMillis: 5000,
    keepAlive: false,
    keepAliveInitialDelayMillis: 0,
    replication: undefined,
    stream: undefined,
    types: undefined,
    max: 10,
    min: 0,
    idleTimeoutMillis: 30000,
    maxUses: Infinity,
    maxLifetimeSeconds: 0,
    allowExitOnIdle: false,
    verify: undefined,
  });
}

const pool = new Pool(settings(process.env.PGUSER || 'ns_app', process.env.PGPASSWORD));
// Read-only connection for the public catalogue pages.
const catalog = new Pool(settings(process.env.CATALOG_PGUSER || 'ns_catalog', process.env.CATALOG_PGPASSWORD));

for (const p of [pool, catalog]) {
  p.on('error', (err) => console.error('idle database client error:', err.message));
}

async function query(text, params) {
  return pool.query(text, params);
}

async function one(text, params) {
  const { rows } = await pool.query(text, params);
  return rows[0] || null;
}

async function all(text, params) {
  const { rows } = await pool.query(text, params);
  return rows;
}

async function tx(fn) {
  const client = await pool.connect();
  try {
    await client.query('BEGIN');
    const result = await fn(client);
    await client.query('COMMIT');
    return result;
  } catch (err) {
    await client.query('ROLLBACK').catch(() => {});
    throw err;
  } finally {
    client.release();
  }
}

const catalogue = {
  async all(text, params) {
    const { rows } = await catalog.query(text, params);
    return rows;
  },
};

module.exports = { pool, catalog, catalogue, query, one, all, tx };

'use strict';
const { loadEnvFile } = require('./envfile');

loadEnvFile(process.env.SHOP_ENV_FILE || '/data/shop.env');

const http = require('http');
const app = require('./app');
const config = require('./config');

const server = http.createServer(app);
// Sits behind shop-cache, which keeps connections open between requests.
server.keepAliveTimeout = 65000;
server.headersTimeout = 66000;
server.listen(config.port, () => console.log(`shop listening on ${config.port}`));

for (const signal of ['SIGTERM', 'SIGINT']) {
  process.on(signal, () => server.close(() => process.exit(0)));
}

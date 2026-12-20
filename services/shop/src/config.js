'use strict';

module.exports = {
  port: Number(process.env.PORT || 3000),
  sessionMinutes: Number(process.env.SESSION_MINUTES || 60),
  currency: process.env.CURRENCY || 'GBP',
  inventoryUrl: process.env.INVENTORY_URL || 'http://inventory.northgate.internal:8080',
  smtp: {
    host: process.env.SMTP_HOST || 'mail.northgate.internal',
    port: Number(process.env.SMTP_PORT || 1025),
    from: process.env.MAIL_FROM || 'Northgate Supply Co. <shop@northgate.test>',
  },
  db: {
    host: process.env.PGHOST || 'ns-db',
    port: Number(process.env.PGPORT || 5432),
    user: process.env.PGUSER || 'ns_app',
    database: process.env.PGDATABASE || 'northgate',
  },
  apiTokenAlgorithms: (process.env.API_TOKEN_ALGORITHMS || 'RS256,HS256').split(','),
  welcomeCardCents: 500,
};

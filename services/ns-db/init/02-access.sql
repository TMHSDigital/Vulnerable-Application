-- Privileges. ns_app serves the web shop, ns_catalog is the read-only catalogue connection,
-- ns_staff and ns_rota serve the staff portal, ns_owner reads stored cards only,
-- ns_inventory and ns_stock serve the inventory service, ns_reports serves the reports
-- service, and lab_referee owns the audit queue the referee drains.
REVOKE ALL ON DATABASE northgate FROM PUBLIC;
GRANT CONNECT ON DATABASE northgate TO ns_app, ns_catalog, ns_staff, ns_rota, ns_owner, ns_inventory, ns_stock,
    ns_reports, lab_referee;
REVOKE ALL ON SCHEMA public FROM PUBLIC;
GRANT USAGE ON SCHEMA public TO ns_app, ns_catalog, ns_staff, ns_rota, ns_owner, ns_inventory, ns_stock, ns_reports,
    lab_referee;

GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO ns_app;
REVOKE ALL ON payment_tokens, app_settings, supplier_contracts, stock_reservations, stock_reservation_lines,
    inventory_settings, report_settings, saved_reports FROM ns_app;
GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO ns_app;
GRANT SELECT ON payment_tokens TO ns_owner;
GRANT SELECT ON products, internal_notes TO ns_catalog;

-- Staff portal.
GRANT SELECT (id, username, display_name, email, job_title, password_hash, api_token, notes, hired_on)
    ON employees TO ns_staff;
GRANT UPDATE (display_name) ON employees TO ns_staff;
GRANT SELECT ON kiosk_notices, products, order_lines, shifts, portal_refs TO ns_staff;
GRANT SELECT (id, customer_id, status, shipping_city, coupon_code, discount_cents, total_cents, placed_at)
    ON orders TO ns_staff;
GRANT SELECT (id, full_name, email, city) ON customers TO ns_staff;
GRANT SELECT (id, product_id, customer_id, rating, title, body, body_html, status, created_at) ON reviews TO ns_staff;
GRANT UPDATE (status) ON reviews TO ns_staff;
GRANT SELECT, INSERT ON refunds, refund_lines TO ns_staff;
GRANT INSERT ON refund_events TO ns_staff;
GRANT SELECT (id, refund_id, employee_id, action, client_ip, request_meta, created_at) ON refund_events TO ns_staff;
GRANT UPDATE (status) ON refunds TO ns_staff;
GRANT SELECT, INSERT ON contact_messages TO ns_staff;
GRANT UPDATE (handled) ON contact_messages TO ns_staff;
GRANT SELECT, INSERT, DELETE ON remember_tokens TO ns_staff;
GRANT USAGE ON SEQUENCE refunds_id_seq, refund_lines_id_seq, refund_events_id_seq, contact_messages_id_seq,
    remember_tokens_id_seq TO ns_staff;

-- Shift and pay reports.
GRANT SELECT ON shifts, payroll_preview TO ns_rota;
GRANT SELECT (id, username, display_name, job_title) ON employees TO ns_rota;

-- Inventory service: stock, reservations and its own settings; the product listing
-- connection reads the catalogue and supplier contracts.
GRANT SELECT ON products, inventory_settings TO ns_inventory;
GRANT SELECT, INSERT ON stock_reservations, stock_reservation_lines TO ns_inventory;
GRANT USAGE ON SEQUENCE stock_reservations_id_seq, stock_reservation_lines_id_seq TO ns_inventory;
GRANT SELECT ON products, supplier_contracts TO ns_stock;

-- Reports service: sales figures, the customer list, its own settings and saved reports.
GRANT SELECT ON products, order_lines, report_settings, saved_reports TO ns_reports;
GRANT SELECT (id, customer_id, status, shipping_city, total_cents, placed_at) ON orders TO ns_reports;
GRANT SELECT (id, email, full_name, phone, city, loyalty_tier, joined_at) ON customers TO ns_reports;

GRANT SELECT, TRIGGER ON ALL TABLES IN SCHEMA public TO lab_referee;
GRANT CREATE ON SCHEMA public TO lab_referee;

SET ROLE lab_referee;
CREATE TABLE lab_audit_q (
    ref text NOT NULL,
    at  timestamptz NOT NULL DEFAULT now()
);
-- Per-reset values written by the seeder.
CREATE TABLE lab_tw_ctx (
    name   text PRIMARY KEY,
    value  text NOT NULL
);
RESET ROLE;
-- Only the referee (and functions it owns) may queue events.
REVOKE ALL ON lab_audit_q, lab_tw_ctx FROM PUBLIC;

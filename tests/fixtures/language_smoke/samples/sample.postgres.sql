CREATE TYPE shop.state AS ENUM ('open', 'closed');

CREATE TABLE shop.orders (
    id integer PRIMARY KEY,
    state shop.state NOT NULL
);

CREATE INDEX orders_state ON shop.orders (state);

CREATE VIEW shop.open_orders AS SELECT id FROM shop.orders WHERE state = 'open';

CREATE FUNCTION shop.close_order(order_id integer) RETURNS void
LANGUAGE sql AS $$
    UPDATE shop.orders SET state = 'closed' WHERE id = order_id;
$$;

CREATE TRIGGER orders_changed AFTER UPDATE ON shop.orders
FOR EACH ROW EXECUTE FUNCTION shop.log_change();

DO $$ BEGIN PERFORM shop.close_order(1); END $$;

GRANT SELECT ON shop.open_orders TO reader;

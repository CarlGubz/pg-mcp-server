-- Demo database: a small online store (fictional data).
DROP TABLE IF EXISTS order_items, orders, products, customers, app_users, support_notes CASCADE;

CREATE TABLE customers (
    id          SERIAL PRIMARY KEY,
    name        TEXT NOT NULL,
    city        TEXT NOT NULL,
    segment     TEXT NOT NULL CHECK (segment IN ('retail', 'sme', 'enterprise')),
    created_at  DATE NOT NULL
);
COMMENT ON TABLE customers IS 'Store customers';

CREATE TABLE products (
    id        SERIAL PRIMARY KEY,
    sku       TEXT UNIQUE NOT NULL,
    name      TEXT NOT NULL,
    category  TEXT NOT NULL,
    price_php NUMERIC(10, 2) NOT NULL
);

CREATE TABLE orders (
    id           SERIAL PRIMARY KEY,
    customer_id  INT NOT NULL REFERENCES customers(id),
    status       TEXT NOT NULL CHECK (status IN ('pending', 'paid', 'shipped', 'cancelled')),
    ordered_at   DATE NOT NULL
);
CREATE INDEX orders_customer_idx ON orders (customer_id);

CREATE TABLE order_items (
    order_id    INT NOT NULL REFERENCES orders(id),
    product_id  INT NOT NULL REFERENCES products(id),
    quantity    INT NOT NULL CHECK (quantity > 0),
    PRIMARY KEY (order_id, product_id)
);

-- Contains a sensitive column: the server masks it automatically
CREATE TABLE app_users (
    id             SERIAL PRIMARY KEY,
    email          TEXT NOT NULL,
    password_hash  TEXT NOT NULL,
    role           TEXT NOT NULL
);

-- Writable table for the optional execute_write demo
CREATE TABLE support_notes (
    id          SERIAL PRIMARY KEY,
    customer_id INT REFERENCES customers(id),
    note        TEXT NOT NULL,
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);

INSERT INTO customers (name, city, segment, created_at) VALUES
  ('Bayanihan Bakeshop', 'Quezon City', 'sme', '2025-03-02'),
  ('Lakbay Travel Co.', 'Makati', 'enterprise', '2025-01-15'),
  ('Ana Reyes', 'Cebu City', 'retail', '2025-06-20'),
  ('Mabuhay Prints', 'Pasig', 'sme', '2025-08-11'),
  ('Jose Santos', 'Davao City', 'retail', '2025-09-30');

INSERT INTO products (sku, name, category, price_php) VALUES
  ('NB-14', 'Notebook Pro 14', 'laptops', 54990.00),
  ('MS-01', 'Wireless Mouse', 'accessories', 899.00),
  ('KB-02', 'Mechanical Keyboard', 'accessories', 3499.00),
  ('MN-27', '27-inch Monitor', 'monitors', 12990.00),
  ('HS-05', 'Noise-cancelling Headset', 'audio', 6990.00);

INSERT INTO orders (customer_id, status, ordered_at) VALUES
  (1, 'paid', '2026-10-03'), (2, 'shipped', '2026-10-05'), (2, 'paid', '2026-11-12'),
  (3, 'cancelled', '2026-11-14'), (4, 'shipped', '2026-11-20'), (5, 'pending', '2026-12-01');

INSERT INTO order_items (order_id, product_id, quantity) VALUES
  (1, 2, 3), (1, 3, 1), (2, 1, 5), (2, 4, 5), (3, 5, 10), (4, 2, 1), (5, 4, 2), (5, 3, 2), (6, 1, 1);

INSERT INTO app_users (email, password_hash, role) VALUES
  ('admin@example.com', '$2b$12$examplehashexamplehashexampleha', 'admin'),
  ('analyst@example.com', '$2b$12$anotherhashanotherhashanotherha', 'analyst');

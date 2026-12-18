-- AutoSphere business database (autosphere_biz): CRM + inventory.
-- Runs as the NOLOGIN owner role, so tables and views are not owned by a superuser.
SET ROLE autosphere_owner;

CREATE SCHEMA org;
CREATE SCHEMA crm;
CREATE SCHEMA inventory;

CREATE TABLE org.dealership (
    dealership_id text PRIMARY KEY CHECK (dealership_id ~ '^D[0-9]{2}$'),
    name          text NOT NULL,
    city          text NOT NULL,
    state         text NOT NULL,
    region        text NOT NULL CHECK (region IN ('North', 'South', 'East', 'West'))
);

CREATE TABLE inventory.vehicle_model (
    model_id    text PRIMARY KEY,
    name        text NOT NULL UNIQUE,
    body_type   text NOT NULL CHECK (body_type IN ('Hatchback', 'Sedan', 'SUV', 'MUV', 'Pickup')),
    segment     text NOT NULL,
    launch_year integer NOT NULL
);

CREATE TABLE inventory.vehicle_variant (
    variant_id            text PRIMARY KEY,
    model_id              text NOT NULL REFERENCES inventory.vehicle_model,
    name                  text NOT NULL,
    fuel_type             text NOT NULL CHECK (fuel_type IN ('Petrol', 'Diesel', 'EV', 'Hybrid', 'CNG')),
    transmission          text NOT NULL CHECK (transmission IN ('Manual', 'Automatic')),
    seating               integer NOT NULL,
    ex_showroom_price_inr integer NOT NULL CHECK (ex_showroom_price_inr > 0),
    dealer_cost_inr       integer NOT NULL CHECK (dealer_cost_inr > 0)  -- restricted column
);

CREATE TABLE inventory.inventory_unit (
    vin           text PRIMARY KEY CHECK (length(vin) = 17),
    variant_id    text NOT NULL REFERENCES inventory.vehicle_variant,
    dealership_id text NOT NULL REFERENCES org.dealership,
    colour        text NOT NULL,
    status        text NOT NULL CHECK (status IN ('available', 'reserved', 'sold')),
    received_on   date NOT NULL
);
CREATE INDEX ON inventory.inventory_unit (dealership_id, status);

CREATE TABLE crm.customer (
    customer_id        text PRIMARY KEY CHECK (customer_id ~ '^C[0-9]{4}$'),
    full_name          text NOT NULL,  -- PII
    phone              text NOT NULL,  -- PII
    email              text NOT NULL,  -- PII
    city               text NOT NULL,
    home_dealership_id text NOT NULL REFERENCES org.dealership,
    segment            text NOT NULL,
    created_on         date NOT NULL
);
CREATE INDEX ON crm.customer (home_dealership_id);

CREATE TABLE crm.customer_preference (
    customer_id text NOT NULL REFERENCES crm.customer,
    pref_key    text NOT NULL,
    pref_value  text NOT NULL,
    PRIMARY KEY (customer_id, pref_key)
);

CREATE TABLE crm.lead (
    lead_id             text PRIMARY KEY,
    customer_id         text NOT NULL REFERENCES crm.customer,
    dealership_id       text NOT NULL REFERENCES org.dealership,
    interested_model_id text NOT NULL REFERENCES inventory.vehicle_model,
    stage               text NOT NULL,
    source              text NOT NULL,
    created_on          date NOT NULL
);

CREATE TABLE crm.purchase (
    purchase_id    text PRIMARY KEY,
    customer_id    text NOT NULL REFERENCES crm.customer,
    vin            text NOT NULL UNIQUE REFERENCES inventory.inventory_unit,
    dealership_id  text NOT NULL REFERENCES org.dealership,
    purchased_on   date NOT NULL,
    price_paid_inr integer NOT NULL
);
CREATE INDEX ON crm.purchase (customer_id);

-- Views: the only relations the platform's read-only role can query (architecture §6.4).
CREATE VIEW inventory.v_available_stock AS
SELECT m.name AS model_name, v.variant_id, v.name AS variant_name, m.body_type, v.fuel_type,
       v.transmission, v.seating, v.ex_showroom_price_inr, v.dealer_cost_inr,
       d.dealership_id, d.name AS dealership_name, d.city, d.region,
       count(*)::integer AS units_available
FROM inventory.inventory_unit u
JOIN inventory.vehicle_variant v USING (variant_id)
JOIN inventory.vehicle_model m USING (model_id)
JOIN org.dealership d USING (dealership_id)
WHERE u.status = 'available'
GROUP BY m.name, v.variant_id, v.name, m.body_type, v.fuel_type, v.transmission, v.seating,
         v.ex_showroom_price_inr, v.dealer_cost_inr, d.dealership_id, d.name, d.city, d.region;

CREATE VIEW crm.v_customer_profile AS
SELECT c.customer_id, c.full_name, c.phone, c.email, c.city, c.home_dealership_id,
       d.name AS home_dealership_name, c.segment, c.created_on
FROM crm.customer c JOIN org.dealership d ON d.dealership_id = c.home_dealership_id;

CREATE VIEW crm.v_customer_purchases AS
SELECT p.customer_id, p.purchase_id, p.vin, m.name AS model_name, v.name AS variant_name,
       m.body_type, v.fuel_type, p.dealership_id, p.purchased_on, p.price_paid_inr
FROM crm.purchase p
JOIN inventory.inventory_unit u USING (vin)
JOIN inventory.vehicle_variant v ON v.variant_id = u.variant_id
JOIN inventory.vehicle_model m ON m.model_id = v.model_id;

CREATE VIEW crm.v_customer_preferences AS
SELECT customer_id, pref_key, pref_value FROM crm.customer_preference;

CREATE VIEW crm.v_leads AS
SELECT l.lead_id, l.customer_id, l.dealership_id, m.name AS interested_model, l.stage, l.source,
       l.created_on
FROM crm.lead l JOIN inventory.vehicle_model m ON m.model_id = l.interested_model_id;

CREATE VIEW org.v_dealerships AS
SELECT dealership_id, name, city, state, region FROM org.dealership;

RESET ROLE;

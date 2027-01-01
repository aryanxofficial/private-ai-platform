-- Loads generated CSVs (python -m autosphere.data) into autosphere_biz.
-- The seed directory is mounted read-only at /seed. Order follows foreign keys.
-- Runs as superuser because COPY FROM a server file requires it; the tables stay owned
-- by autosphere_owner.

COPY org.dealership (dealership_id, name, city, state, region) FROM '/seed/org_dealership.csv' WITH (FORMAT csv, HEADER true);
COPY inventory.vehicle_model (model_id, name, body_type, segment, launch_year) FROM '/seed/inventory_vehicle_model.csv' WITH (FORMAT csv, HEADER true);
COPY inventory.vehicle_variant (variant_id, model_id, name, fuel_type, transmission, seating, ex_showroom_price_inr, dealer_cost_inr) FROM '/seed/inventory_vehicle_variant.csv' WITH (FORMAT csv, HEADER true);
COPY inventory.inventory_unit (vin, variant_id, dealership_id, colour, status, received_on) FROM '/seed/inventory_inventory_unit.csv' WITH (FORMAT csv, HEADER true);
COPY crm.customer (customer_id, full_name, phone, email, city, home_dealership_id, segment, created_on) FROM '/seed/crm_customer.csv' WITH (FORMAT csv, HEADER true);
COPY crm.customer_preference (customer_id, pref_key, pref_value) FROM '/seed/crm_customer_preference.csv' WITH (FORMAT csv, HEADER true);
COPY crm.lead (lead_id, customer_id, dealership_id, interested_model_id, stage, source, created_on) FROM '/seed/crm_lead.csv' WITH (FORMAT csv, HEADER true);
COPY crm.purchase (purchase_id, customer_id, vin, dealership_id, purchased_on, price_paid_inr) FROM '/seed/crm_purchase.csv' WITH (FORMAT csv, HEADER true);


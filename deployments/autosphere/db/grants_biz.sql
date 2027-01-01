-- Least-privilege grants for the platform's read-only business role (architecture §5.1, §6.4).
-- byon_biz_ro may read the v_* views only: no base tables, no writes.
SET ROLE autosphere_owner;
GRANT USAGE ON SCHEMA org, crm, inventory TO byon_biz_ro;
GRANT SELECT ON
    inventory.v_available_stock,
    crm.v_customer_profile,
    crm.v_customer_purchases,
    crm.v_customer_preferences,
    crm.v_leads,
    org.v_dealerships
TO byon_biz_ro;
RESET ROLE;

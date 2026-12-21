-- AutoSphere Service Management database (autosphere_service).
-- A separate system: it shares only customer_id and vin with CRM, with no foreign keys.
SET ROLE autosphere_owner;

CREATE SCHEMA service;

CREATE TABLE service.dealership (
    dealership_id text PRIMARY KEY,
    name          text NOT NULL,
    city          text NOT NULL,
    state         text NOT NULL,
    region        text NOT NULL
);

CREATE TABLE service.appointment (
    appointment_id text PRIMARY KEY,
    customer_id    text NOT NULL,
    vin            text NOT NULL,
    dealership_id  text NOT NULL,
    service_type   text NOT NULL,
    status         text NOT NULL CHECK (status IN
                   ('pending', 'scheduled', 'in_progress', 'awaiting_parts', 'completed', 'cancelled')),
    scheduled_for  date NOT NULL,
    created_on     date NOT NULL
);
CREATE INDEX ON service.appointment (customer_id);
CREATE INDEX ON service.appointment (dealership_id, status);

CREATE TABLE service.repair_line (
    line_id        text PRIMARY KEY,
    appointment_id text NOT NULL REFERENCES service.appointment,
    description    text NOT NULL,
    part_number    text,          -- empty when no part was used
    labour_hours   numeric(4, 1) NOT NULL,
    cost_inr       integer NOT NULL
);
CREATE INDEX ON service.repair_line (appointment_id);

CREATE TABLE service.maintenance_due (
    vin          text NOT NULL,
    customer_id  text NOT NULL,
    service_type text NOT NULL,
    due_on       date NOT NULL,
    PRIMARY KEY (vin, service_type)
);

RESET ROLE;

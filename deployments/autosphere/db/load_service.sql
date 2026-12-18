-- Loads generated CSVs into autosphere_service. The seed directory is mounted at /seed.
SET ROLE autosphere_owner;
COPY service.appointment (appointment_id, customer_id, vin, dealership_id, service_type, status, scheduled_for, created_on) FROM '/seed/service_appointment.csv' WITH (FORMAT csv, HEADER true);
COPY service.repair_line (line_id, appointment_id, description, part_number, labour_hours, cost_inr) FROM '/seed/service_repair_line.csv' WITH (FORMAT csv, HEADER true);
COPY service.maintenance_due (vin, customer_id, service_type, due_on) FROM '/seed/service_maintenance_due.csv' WITH (FORMAT csv, HEADER true);
RESET ROLE;

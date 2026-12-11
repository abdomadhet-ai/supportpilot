-- Runs once, the first time the database volume is created.
CREATE EXTENSION IF NOT EXISTS vector;

CREATE DATABASE supportpilot_test OWNER supportpilot;
\connect supportpilot_test
CREATE EXTENSION IF NOT EXISTS vector;

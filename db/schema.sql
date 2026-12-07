-- Banking transfer system schema for CockroachDB
CREATE DATABASE IF NOT EXISTS bank;
USE bank;

-- UUID primary keys (random) spread rows/ranges evenly across nodes
-- and avoid the write hotspot that SERIAL / sequential ids create.
CREATE TABLE IF NOT EXISTS accounts (
    id         UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    owner      STRING NOT NULL,
    balance    DECIMAL(18,2) NOT NULL DEFAULT 0 CHECK (balance >= 0),
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- idempotency_key UNIQUE => the same request can never be applied twice.
CREATE TABLE IF NOT EXISTS transfers (
    id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    idempotency_key UUID NOT NULL UNIQUE,
    from_account    UUID NOT NULL REFERENCES accounts (id),
    to_account      UUID NOT NULL REFERENCES accounts (id),
    amount          DECIMAL(18,2) NOT NULL CHECK (amount > 0),
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    CHECK (from_account <> to_account),
    INDEX transfers_from_idx (from_account),
    INDEX transfers_to_idx (to_account)
);

-- Keep 3 replicas of every range: the cluster survives the loss of 1 node (Raft quorum 2/3).
ALTER DATABASE bank CONFIGURE ZONE USING num_replicas = 3;

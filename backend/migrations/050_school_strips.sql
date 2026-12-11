-- 教学班级 / 按桌登记 / 同纸揭纸样本 / 补条库存与领条回执
-- 对应题面：每班 12 桌各送一张四格版；同种浅纹纸连用 20 个班；
-- 最后一条补条的并发领取、回执幂等重试与缺条台账。

CREATE TABLE paper_types (
    code text PRIMARY KEY,
    name text NOT NULL DEFAULT '',
    note text NOT NULL DEFAULT '',
    created_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE track_classes (
    code text PRIMARY KEY,
    title text NOT NULL DEFAULT '',
    paper_code text REFERENCES paper_types(code) ON DELETE SET NULL,
    edition text NOT NULL DEFAULT 'LINE-F4' REFERENCES track_editions(code),
    expected_desks integer NOT NULL DEFAULT 12 CHECK (expected_desks BETWEEN 1 AND 200),
    created_by bigint REFERENCES users(id),
    created_at timestamptz NOT NULL DEFAULT now()
);

ALTER TABLE track_sheets ADD COLUMN IF NOT EXISTS class_code text REFERENCES track_classes(code) ON DELETE SET NULL;
ALTER TABLE track_sheets ADD COLUMN IF NOT EXISTS desk_code text;
ALTER TABLE track_sheets ADD COLUMN IF NOT EXISTS paper_code text REFERENCES paper_types(code) ON DELETE SET NULL;

CREATE TABLE track_desks (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    class_code text NOT NULL REFERENCES track_classes(code) ON DELETE CASCADE,
    desk_code text NOT NULL,
    plate_code text NOT NULL UNIQUE REFERENCES track_sheets(code) ON DELETE RESTRICT,
    route_kind text NOT NULL DEFAULT 'main' CHECK (route_kind IN ('main','branch','mixed')),
    route_tiles jsonb NOT NULL DEFAULT '[]'::jsonb,
    waiting_count integer NOT NULL DEFAULT 0 CHECK (waiting_count >= 0),
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (class_code, desk_code)
);

CREATE INDEX track_desks_class ON track_desks(class_code);
CREATE INDEX track_desks_plate ON track_desks(plate_code);

-- 揭纸样本：往届同纸样本与本班揭纸实耗同表。
-- 带投影特征时可直接训练；sheet/tile 唯一用于把某张版的揭纸真值幂等落账。
CREATE TABLE peel_samples (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    paper_code text NOT NULL REFERENCES paper_types(code) ON DELETE CASCADE,
    class_code text REFERENCES track_classes(code) ON DELETE SET NULL,
    sheet text,
    tile text NOT NULL DEFAULT '',
    longest_gap double precision CHECK (longest_gap IS NULL OR (longest_gap BETWEEN 0 AND 25)),
    light_fraction double precision CHECK (light_fraction IS NULL OR (light_fraction BETWEEN 0 AND 1)),
    contrast double precision CHECK (contrast IS NULL OR (contrast BETWEEN 0 AND 100)),
    edge_hops integer CHECK (edge_hops IS NULL OR (edge_hops BETWEEN 0 AND 40)),
    broken boolean NOT NULL,
    source text NOT NULL DEFAULT 'peel',
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (sheet, tile)
);

CREATE INDEX peel_samples_paper ON peel_samples(paper_code);
CREATE INDEX peel_samples_class ON peel_samples(class_code);

-- 补条库存：每条都有唯一原条号，领出后状态流转，重试必须回到同一条号。
CREATE TABLE strip_items (
    strip_ref text PRIMARY KEY,
    paper_code text REFERENCES paper_types(code) ON DELETE SET NULL,
    state text NOT NULL DEFAULT 'available' CHECK (state IN ('available','issued')),
    created_at timestamptz NOT NULL DEFAULT now(),
    issued_at timestamptz,
    claim_id bigint
);

CREATE INDEX strip_items_available ON strip_items(state, strip_ref) WHERE state = 'available';

-- 领条申请/回执。receipt 是回执号与幂等键；pending 仅为并发占位，正常响应前必终结。
CREATE TABLE strip_claims (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    receipt text NOT NULL UNIQUE,
    batch_key text NOT NULL DEFAULT '',
    class_code text REFERENCES track_classes(code) ON DELETE SET NULL,
    desk_code text,
    sheet_code text REFERENCES track_sheets(code) ON DELETE SET NULL,
    tile text,
    requester bigint REFERENCES users(id),
    waiting_count integer NOT NULL DEFAULT 0 CHECK (waiting_count >= 0),
    critical boolean NOT NULL DEFAULT false,
    outcome text NOT NULL DEFAULT 'pending' CHECK (outcome IN ('pending','granted','shortage')),
    strip_ref text UNIQUE REFERENCES strip_items(strip_ref) ON DELETE SET NULL,
    reason text NOT NULL DEFAULT '',
    idempotent_replay boolean NOT NULL DEFAULT false,
    created_at timestamptz NOT NULL DEFAULT now(),
    resolved_at timestamptz
);

CREATE INDEX strip_claims_class_desk ON strip_claims(class_code, desk_code);
CREATE INDEX strip_claims_batch ON strip_claims(batch_key);
CREATE INDEX strip_claims_outcome ON strip_claims(outcome);

ALTER TABLE strip_items
    ADD CONSTRAINT strip_items_claim_fk FOREIGN KEY (claim_id) REFERENCES strip_claims(id) ON DELETE SET NULL;

-- 缺条台账：库存不足时每桌记缺一条。
CREATE TABLE strip_shortages (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    claim_id bigint NOT NULL UNIQUE REFERENCES strip_claims(id) ON DELETE CASCADE,
    class_code text,
    desk_code text NOT NULL,
    sheet_code text,
    tile text,
    waiting_count integer NOT NULL DEFAULT 0,
    reason text NOT NULL DEFAULT 'out_of_stock',
    created_at timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX strip_shortages_class ON strip_shortages(class_code, desk_code);

CREATE SEQUENCE IF NOT EXISTS strip_ref_seq START WITH 1 INCREMENT BY 1;

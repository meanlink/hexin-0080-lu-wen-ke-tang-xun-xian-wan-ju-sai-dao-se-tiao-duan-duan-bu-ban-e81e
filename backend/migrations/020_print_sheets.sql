CREATE TABLE track_sheets(
    code text PRIMARY KEY, edition text NOT NULL REFERENCES track_editions(code),
    author bigint NOT NULL REFERENCES users(id),
    state text NOT NULL DEFAULT 'collecting' CHECK(state IN ('collecting','queued','mending','ready','issued')),
    job_id bigint REFERENCES jobs(id), checked_by bigint REFERENCES users(id),
    UNIQUE(code,edition)
);
CREATE TABLE print_samples(
    sheet text NOT NULL,
    edition text NOT NULL,
    tile text NOT NULL,
    longest_gap double precision NOT NULL CHECK(longest_gap BETWEEN 0 AND 25),
    light_fraction double precision NOT NULL CHECK(light_fraction BETWEEN 0 AND 1),
    contrast double precision NOT NULL CHECK(contrast BETWEEN 0 AND 100),
    edge_hops integer NOT NULL CHECK(edge_hops BETWEEN 0 AND 40),
    PRIMARY KEY(sheet,tile),
    FOREIGN KEY(sheet,edition) REFERENCES track_sheets(code,edition),
    FOREIGN KEY(edition,tile) REFERENCES track_strokes(edition,tile)
);

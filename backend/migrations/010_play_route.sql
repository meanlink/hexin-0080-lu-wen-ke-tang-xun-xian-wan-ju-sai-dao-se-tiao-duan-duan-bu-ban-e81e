CREATE TABLE track_editions(
    code text PRIMARY KEY, class_name text NOT NULL, gate text NOT NULL, checkpoint text NOT NULL, finish text NOT NULL
);
CREATE TABLE track_strokes(
    edition text NOT NULL REFERENCES track_editions(code),
    tile text NOT NULL,
    entry_node text NOT NULL,
    exit_node text NOT NULL,
    PRIMARY KEY(edition,tile),
    CHECK(entry_node<>exit_node)
);
CREATE TABLE line_examples(
    code text PRIMARY KEY,
    longest_gap double precision NOT NULL,
    light_fraction double precision NOT NULL,
    contrast double precision NOT NULL,
    edge_hops integer NOT NULL,
    broken boolean NOT NULL
);

CREATE TABLE print_patches(
    sheet text NOT NULL,
    tile text NOT NULL,
    patch_ref text NOT NULL UNIQUE,
    longest_gap double precision NOT NULL CHECK(longest_gap BETWEEN 0 AND 25),
    entry_node text NOT NULL,
    exit_node text NOT NULL,
    placed_by bigint NOT NULL REFERENCES users(id),
    PRIMARY KEY(sheet,tile),
    FOREIGN KEY(sheet,tile) REFERENCES print_detections(sheet,tile)
);

CREATE TABLE print_detections(
    sheet text NOT NULL,
    tile text NOT NULL,
    gap_probability double precision NOT NULL CHECK(gap_probability BETWEEN 0 AND 1),
    broken boolean NOT NULL,
    PRIMARY KEY(sheet,tile),
    FOREIGN KEY(sheet,tile) REFERENCES print_samples(sheet,tile)
);

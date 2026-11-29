"""The sample files bundled with the frontend (frontend/public/sample-data).

In the hosted showcase these are the only source files a visitor can store. The hashes are the
SHA-256 of each file's content; a test keeps them in step with the files.
"""

SAMPLE_FILE_HASHES: frozenset[str] = frozenset({
    "7cbabb85d447d8a6c1d98382723b9cec325e9077b5fd039e4cd884fc2c6b1b98",  # sample_invoices.csv
    "f80725b0f015695c734d084c7a4a30d9f290568dc97f20abd28e2dd030edb5d8",  # sample_materials.csv
})

# Larger than every sample, uncompressed. Caps what a visitor's upload can make the server read.
SAMPLE_MAX_BYTES = 8 * 1024 * 1024

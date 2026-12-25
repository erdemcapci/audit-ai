"""The sample files bundled with the frontend (frontend/public/sample-data).

In the hosted showcase these are the only source files a visitor can store. The hashes are the
SHA-256 of each file's content; a test keeps them in step with the files.
"""

SAMPLE_FILE_HASHES: frozenset[str] = frozenset({
    "7cbabb85d447d8a6c1d98382723b9cec325e9077b5fd039e4cd884fc2c6b1b98",  # sample_invoices.csv
    "f80725b0f015695c734d084c7a4a30d9f290568dc97f20abd28e2dd030edb5d8",  # sample_materials.csv
    "78653bdb5edf7263aecbb79082d30147136397581049d5b878e39388da9fbdb6",  # sample_approvals.csv
    "12972fb53d68faf6046201b4da4352a00caf69d2cb7432fa2e760fa6d12576c3",  # sample_suppliers.csv
    "95c24f0966aaaa5be20cc8f26899176c61e0fb7f4031b688760999ca346bdc0d",  # sample_bank_detail_changes.csv
    "3a9c2efd41e3834a48cc3cc9149ccb2e16af7e82a47785e73845a69f1a616189",  # sample_orders_and_receipts.csv
    "9a93e00cfdc7b42aa226505454e7704619c3a16f6c273edcd3ba6336085ea6f9",  # sample_invoices_and_payments.csv
})

# Larger than every sample, uncompressed. Caps what a visitor's upload can make the server read.
SAMPLE_MAX_BYTES = 8 * 1024 * 1024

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
    "5472a15944c35ef8374257ad8b3d7a5c303681ffaa5e2c732ea1541c9ab66dca",  # expense_policy.csv
    "88542c53e526205f01428727c21849c541a6128f9663586ceca520dfbacb4994",  # expense_claims.csv
    "418a8a8be526301268b749f4f1a3d3b824406ef6754b9c2cc939bf83c40c1597",  # exchange_rates.csv
    "440f029e01cd5726f63754a9d3e4a3583ee7c9c31f9b40e32a3c022a658341fe",  # expense_approvals.csv
    "87692790f39da9ede976c0921fec99b2a82eb8da4c04b468c8b145c2f74c97f7",  # expense_payments.csv
    "24b1b93ec32307061b9a9187e9dcd6d22034fe8287c1feb2b9aa3259aa803f72",  # approval_authority.csv
})

# Larger than every sample, uncompressed. Caps what a visitor's upload can make the server read.
SAMPLE_MAX_BYTES = 8 * 1024 * 1024
